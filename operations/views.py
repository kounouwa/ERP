import json
from functools import wraps

from django.contrib.auth import authenticate, get_user_model, login, logout
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from . import forms
from .models import ActionLog, Allocation, Budget, Cost, Entry, FinalAccount, Project, Review, Role
from .services import approved, can_review, money, profile_for, projects_for, split_amount, totals


def error(message, status=400, **fields):
    return JsonResponse({"error": message, **fields}, status=status)


def parse(request):
    if request.content_type != "application/json":
        return None
    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeError):
        return None
    return data if isinstance(data, dict) else None


def identity(user):
    profile = profile_for(user)
    return {"username": user.get_username(), "name": user.first_name or user.get_username(),
            "role": profile.role if profile else None, "superuser": user.is_superuser,
            "roleLabel": profile.get_role_display() if profile else ("超级管理员" if user.is_superuser else "")}


@never_cache
@require_http_methods(["GET", "POST"])
def session(request):
    if request.method == "GET":
        return JsonResponse({"account": identity(request.user) if request.user.is_authenticated else None,
                             "roles": Role.choices, "stages": forms.STAGES})
    data = parse(request) or {}
    username, password, role = (data.get(key) for key in ("username", "password", "role"))
    if not all(isinstance(value, str) and value and len(value) <= limit
               for value, limit in ((username, 150), (password, 256), (role, 16))) or role not in Role.values:
        return error("请选择角色并填写账号及密码。")
    key = f"erp-role-login:{request.META.get('REMOTE_ADDR', 'local')}"
    cache.add(key, 0, 60)
    try:
        attempts = cache.incr(key)
    except ValueError:
        cache.add(key, 1, 60)
        attempts = 1
    if attempts > 20:
        return error("尝试过于频繁，请稍后重试。", 429)
    user = authenticate(request, username=username.strip(), password=password)
    profile = profile_for(user) if user else None
    if profile is None or profile.role != role:
        return error("角色、账号或密码不匹配。", 403)
    login(request, user)
    return JsonResponse({"account": identity(user)})


@never_cache
@require_POST
def sign_out(request):
    logout(request)
    return JsonResponse({"account": None})


def business_view(method):
    def decorate(view):
        @never_cache
        @require_http_methods([method])
        @wraps(view)
        def endpoint(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return error("请先登录。", 401)
            profile = profile_for(request.user)
            if profile is None:
                return error("该账号未分配业务角色。", 403)
            return view(request, profile, *args, **kwargs)
        return endpoint
    return decorate


def entry_data(entry, user, profile):
    line = can_review(entry, user, profile)
    editable = (entry.author_id == user.pk and not entry.posted
                and Review.RETURNED in (entry.project_review, entry.resource_review))
    return {
        "id": entry.pk, "project": entry.project_id, "projectCode": entry.project.code,
        "author": entry.author.first_name or entry.author.get_username(), "day": entry.day,
        "stage": entry.stage, "task": entry.task, "description": entry.description,
        "minutes": entry.minutes, "expense": entry.expense, "resourceNote": entry.resource_note,
        "projectReview": entry.get_project_review_display(), "resourceReview": entry.get_resource_review_display(),
        "posted": entry.posted, "review": bool(line) and getattr(entry, line) == Review.PENDING,
        "reviewNotes": getattr(entry, "review_notes", []),
        "edit": editable, "coordinate": profile.role == Role.RESOURCE and entry.author_id != user.pk
        and not entry.posted,
        "post": profile.role == Role.FINANCE and approved(entry) and not entry.posted,
    }


@business_view("GET")
def ledger(request, profile):
    user = request.user
    projects = list(projects_for(user, profile).order_by("code"))
    ids = [project.pk for project in projects]
    entries = Entry.objects.filter(project_id__in=ids).select_related("project", "author__erp_profile")
    if profile.role == Role.MEMBER:
        entries = entries.filter(author=user)
    elif profile.role == Role.RESOURCE:
        entries = entries.filter(author__erp_profile__department=profile.department)
    display_entries = []
    if profile.role != Role.MANAGEMENT:
        entries = list(entries.order_by("-day", "-pk"))
        review_notes = {}
        for action in ActionLog.objects.filter(action="review", target__in=[f"entry:{entry.pk}" for entry in entries]).order_by("pk"):
            review_notes.setdefault(action.target, []).append(action.details)
        for entry in entries:
            entry.review_notes = review_notes.get(f"entry:{entry.pk}", [])
            display_entries.append(entry_data(entry, user, profile))
    budgets = (Budget.objects.filter(project_id__in=ids).order_by("pk")
               if profile.role not in (Role.MEMBER, Role.MANAGEMENT) else Budget.objects.none())
    frozen = dict(Budget.objects.filter(project_id__in=ids, frozen=True).order_by("pk")
                  .values_list("project_id", "amount")) if profile.role != Role.MEMBER else {}
    cost_totals = totals(ids) if profile.role != Role.MEMBER else {}
    finals = {item.project_id: item for item in FinalAccount.objects.filter(project_id__in=ids).select_related("budget")}
    result = []
    for project in projects:
        closed = project.pk in finals
        leads = profile.role == Role.LEAD and project.lead_id == user.pk
        row = {"id": project.pk, "code": project.code, "name": project.name, "department": project.department,
               "canBudget": leads and not closed, "canEnter": (leads or profile.role == Role.MEMBER) and not closed}
        if project.pk in cost_totals:
            costs = cost_totals[project.pk]
            final = finals.get(project.pk)
            row |= {"costs": costs, "total": sum(costs.values()), "baseline": frozen.get(project.pk),
                    "final": {"amount": final.amount, "difference": final.amount - final.budget.amount,
                              "budget": final.budget_id} if final else None}
        result.append(row)
    if profile.role == Role.MANAGEMENT:
        summary = {}
        for row in result:
            group = summary.setdefault(row["department"], {"department": row["department"],
                "projects": 0, "budgets": 0, "cost": 0, "finalized": 0, "variance": 0})
            group["projects"] += 1
            group["budgets"] += row["baseline"] or 0
            group["cost"] += row["total"]
            if row["final"]:
                group["finalized"] += 1
                group["variance"] += row["final"]["difference"]
        return JsonResponse({"summary": list(summary.values())})
    return JsonResponse({"projects": result, "entries": display_entries,
                         "budgets": [dict(id=b.pk, project=b.project_id, code=b.project.code, amount=b.amount,
                                          note=b.note, frozen=b.frozen) for b in budgets.select_related("project")],
                         "allocations": list(Allocation.objects.order_by("-pk").values()) if profile.role == Role.FINANCE else []})


def event(user, action, target, details=None):
    ActionLog.objects.create(actor=user, action=action, target=target, details=details or {})


@business_view("POST")
@transaction.atomic
def change(request, profile, action):
    user = request.user
    data = parse(request)
    if data is None:
        return error("请输入有效的 JSON 数据。")
    if action == "allocate":
        if profile.role != Role.FINANCE:
            return error("只有财务人员可分摊。", 403)
        form = forms.AllocationForm(data)
        if not form.is_valid():
            return error("请检查填写内容。", 422, fields=dict(form.errors))
        return allocate(user, form.cleaned_data)

    role_rules = {
        "budget": (Role.LEAD,), "freeze": (Role.FINANCE,), "entry": (Role.MEMBER, Role.LEAD),
        "revise": (Role.MEMBER, Role.LEAD), "review": (Role.LEAD, Role.RESOURCE),
        "coordinate": (Role.RESOURCE,), "post": (Role.FINANCE,), "close": (Role.FINANCE,),
    }
    if action not in role_rules:
        return error("操作不存在。", 404)
    if profile.role not in role_rules[action]:
        return error("当前角色没有操作权限。", 403)
    project_id = data.get("project")
    if type(project_id) is not int or project_id <= 0:
        return error("请选择项目。")
    if not projects_for(user, profile).filter(pk=project_id).exists():
        return error("没有该项目的权限。", 403)
    project = Project.objects.select_for_update().get(pk=project_id)
    if FinalAccount.objects.filter(project=project).exists():
        return error("项目已决算，不能直接修改。", 409)

    item = None
    if action in ("freeze", "revise", "review", "coordinate", "post"):
        pk = data.get("id")
        if type(pk) is not int or pk <= 0:
            return error("请选择记录。")
        model = Budget if action == "freeze" else Entry
        item = model.objects.filter(pk=pk, project=project).first()
        if item is None:
            return error("记录不存在。", 404)

    form_class = {"budget": forms.BudgetForm, "entry": forms.EntryForm, "revise": forms.EntryForm,
                  "review": forms.ReviewForm, "coordinate": forms.ResourceNoteForm, "post": forms.PostForm}.get(action)
    values = {}
    if form_class:
        form = form_class(data)
        if not form.is_valid():
            return error("请检查填写内容。", 422, fields=dict(form.errors))
        values = form.cleaned_data

    if action == "budget":
        if project.lead_id != user.pk:
            return error("只有项目负责人可编制本项目预算。", 403)
        item = Budget.objects.create(project=project, **values)
    elif action == "freeze":
        if item.frozen or Budget.objects.filter(project=project, frozen=True, pk__gt=item.pk).exists():
            return error("此版本已冻结或已被更新的冻结版替代。", 409)
        item.frozen = True
        item.save(update_fields=["frozen"])
    elif action in ("entry", "revise"):
        if profile.role == Role.LEAD and project.lead_id != user.pk:
            return error("仅可填报自己负责的项目。", 403)
        if item and (item.author_id != user.pk or item.posted or
                     Review.RETURNED not in (item.project_review, item.resource_review)):
            return error("仅可修改本人被退回且未入账的记录。", 403)
        # Serialize daily totals across projects for the same person.
        get_user_model().objects.select_for_update().get(pk=user.pk)
        used = Entry.objects.filter(author=user, day=values["day"]).exclude(pk=item.pk if item else None)
        if (used.aggregate(sum=Sum("minutes"))["sum"] or 0) + values["minutes"] > 1440:
            return error("本人当天总工时不得超过 24 小时。", 422)
        if item is None:
            item = Entry.objects.create(project=project, author=user, **values)
        else:
            values |= {"project_review": Review.PENDING, "resource_review": Review.PENDING}
            for key, value in values.items():
                setattr(item, key, value)
            item.save(update_fields=list(values))
    elif action == "review":
        line = can_review(item, user, profile)
        if not line:
            return error("不能审核本人或范围外的投入。", 403)
        if getattr(item, line) != Review.PENDING:
            return error("这条审核已处理。", 409)
        setattr(item, line, values["decision"])
        item.save(update_fields=[line])
        values["line"] = line
    elif action == "coordinate":
        if (item.author_id == user.pk or item.posted
                or profile.department != getattr(profile_for(item.author), "department", None)):
            return error("只能协调本部门其他人员的投入。", 403)
        item.resource_note = values["note"]
        item.save(update_fields=["resource_note"])
    elif action == "post":
        if item.posted or not approved(item):
            return error("仅双审通过且未入账的投入可以核算。", 409)
        if item.minutes and (values["rate"] is None or values["rate"] <= 0):
            return error("请提供发生期间有效的小时费率。", 422)
        labor = money((values["rate"] or 0) * item.minutes / 60) if item.minutes else 0
        if labor >= 10 ** 12:
            return error("计算金额超出系统上限。", 422)
        for kind, amount in (("labor", labor), ("expense", item.expense)):
            if amount:
                Cost.objects.create(project=project, entry=item, kind=kind, amount=amount)
        item.posted = True
        item.save(update_fields=["posted"])
    else:
        frozen = Budget.objects.filter(project=project, frozen=True).last()
        if not frozen or project.entries.filter(posted=False).exists() or Allocation.objects.filter(
            department=project.department, status="pending"
        ).exists():
            return error("需冻结预算、处理完全部投入及部门待分摊成本后才可确认决算。", 409)
        item = FinalAccount.objects.create(project=project, budget=frozen,
                                           amount=project.costs.aggregate(total=Sum("amount"))["total"] or 0)

    details = values if action in ("review", "coordinate") else (
        {"rate": str(values["rate"])} if action == "post" else {}
    )
    event(user, action, f"{action}:{item.pk}" if action not in ("review", "revise", "post", "coordinate") else f"entry:{item.pk}", details)
    return JsonResponse({"id": item.pk})


def allocate(user, data):
    projects = list(Project.objects.select_for_update().filter(department=data["department"]).order_by("pk"))
    if not projects:
        return error("没有此部门的项目。", 422)
    try:
        with transaction.atomic():
            batch, created = Allocation.objects.select_for_update().get_or_create(reference=data["reference"],
                defaults=data)
    except IntegrityError:
        return error("分摊单号已被使用。", 409)
    if not created and (batch.status == "posted" or any(getattr(batch, key) != value for key, value in data.items())):
        return error("分摊单号已入账或与原数据不符。", 409)
    ids = [project.pk for project in projects]
    weights = dict(Entry.objects.filter(project_id__in=ids, posted=True, day__range=(batch.start, batch.end),
        minutes__gt=0).values("project_id").annotate(weight=Sum("minutes")).values_list("project_id", "weight"))
    # Do not silently redirect a closed project's share to other projects.
    if weights and not FinalAccount.objects.filter(project_id__in=weights).exists():
        for pk, amount in split_amount(batch.amount, weights).items():
            if amount:
                Cost.objects.create(project_id=pk, allocation=batch, kind="allocated", amount=amount)
        batch.status = "posted"
        batch.save(update_fields=["status"])
    event(user, "allocate", f"allocation:{batch.pk}", {"status": batch.status})
    return JsonResponse({"id": batch.pk, "status": batch.status})
