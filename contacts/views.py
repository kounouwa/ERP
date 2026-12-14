import json
from threading import Lock
from uuid import UUID

from django import forms
from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST
from operations.services import access_profile

from .models import ContactSubmission

# Fixed pool for the local, single-process rate limiter.
source_locks = tuple(Lock() for _ in range(64))


class ContactForm(forms.ModelForm):
    class Meta:
        model = ContactSubmission
        fields = ("name", "email", "phone", "organization", "subject", "message")


@never_cache
@require_GET
def csrf(request):
    return JsonResponse({"csrfToken": get_token(request)})


@require_POST
def submit_contact(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "请先登录。"}, status=401)
    if not access_profile(request.user) or (settings.ERP_LAN_MODE and request.user.is_superuser):
        return JsonResponse({"error": "当前账号没有提交权限。"}, status=403)
    if request.content_type != "application/json":
        return JsonResponse({"error": "请提交 JSON 数据。"}, status=415)
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeError):
        return JsonResponse({"error": "无法读取提交内容。"}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({"error": "提交内容必须是一个对象。"}, status=400)
    try:
        request_id = UUID(request.headers.get("Idempotency-Key", ""))
    except ValueError:
        return JsonResponse({"error": "缺少有效的表单提交编号。"}, status=400)
    values = {field: data.get(field, "") for field in ContactForm.base_fields}
    invalid = {field: ["请填写文本。"] for field, value in values.items() if not isinstance(value, str)}
    if invalid:
        return JsonResponse({"errors": invalid}, status=422)
    form = ContactForm(values)
    if not form.is_valid():
        return JsonResponse({"errors": dict(form.errors)}, status=422)
    key = f"contact-submit:{request.META.get('REMOTE_ADDR', 'local')}"
    with source_locks[hash(key) % len(source_locks)]:
        submission = ContactSubmission.objects.filter(request_id=request_id).first()
        created = False
        if submission is None:
            cache.add(key, 0, timeout=60)
            try:
                count = cache.incr(key)
            except ValueError:
                # The previous window can expire between add and incr.
                cache.add(key, 1, timeout=60)
                count = 1
            if count > 10:
                return JsonResponse({"error": "提交过于频繁，请稍后重试。"}, status=429,
                                    headers={"Retry-After": "60"})
            submission, created = ContactSubmission.objects.get_or_create(
                request_id=request_id, defaults=form.cleaned_data,
            )
    if not created and any(getattr(submission, key) != value for key, value in form.cleaned_data.items()):
        return JsonResponse({"error": "提交编号已被使用。"}, status=409)
    return JsonResponse({"id": submission.pk, "status": submission.status}, status=201 if created else 200)
