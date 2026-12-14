import json
from functools import wraps

from django.contrib.auth import authenticate, get_user_model, login, logout
from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from . import forms
from .models import ActionLog, Allocation, Budget, Cost, Entry, FinalAccount, FinancialVersion, Project, Review, Role
from .services import (
    ADMIN_ROLE, access_profile, approved, entry_department, entry_review_logs,
    money, projects_for, resource_scope, review_lines, split_amount, totals,
)
from .versions import latest, latest_refs, project_data, record, track_budget, track_cost, track_entry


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
    profile = access_profile(user)
    return {"username": user.get_username(), "name": user.first_name or user.get_username(),
            "role": profile.role if profile else None, "superuser": user.is_superuser,
            "roleLabel": "超级管理员" if user.is_superuser else (profile.get_role_display() if profile else "")}


@never_cache
@require_http_methods(["GET", "POST"])
def session(request):
    roles = list(Role.choices)
    if not settings.ERP_LAN_MODE:
        roles.append((ADMIN_ROLE, "超级管理员"))
    if request.method == "GET":
        profile = access_profile(request.user)
        account = identity(request.user) if profile and profile.role in dict(roles) else None
        return JsonResponse({"account": account, "roles": roles, "stages": forms.STAGES})
    data = parse(request) or {}
    username, password, role = (data.get(key) for key in ("username", "password", "role"))
    if not all(isinstance(value, str) and value and len(value) <= limit
               for value, limit in ((username, 150), (password, 256), (role, 16))) or role not in dict(roles):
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
    profile = access_profile(user) if user else None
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
            profile = access_profile(request.user)
            if profile is None:
                return error("该账号未分配业务角色。", 403)
            if settings.ERP_LAN_MODE and profile.role == ADMIN_ROLE:
                return error("请在本机登录超级管理员。", 403)
            return view(request, profile, *args, **kwargs)
        return endpoint
    return decorate


def entry_data(entry, user, profile, logs):
    history, current = logs
    admin = profile.role == ADMIN_ROLE
    editable = ((admin or entry.author_id == user.pk) and not entry.posted
                and Review.RETURNED in (entry.project_review, entry.resource_review))
    return {
        "id": entry.pk, "project": entry.project_id, "projectCode": entry.project.code,
        "author": entry.author.first_name or entry.author.get_username(), "day": entry.day,
        "stage": entry.stage, "task": entry.task, "description": entry.description,
        "minutes": entry.minutes, "expense": entry.expense, "resourceNote": entry.resource_note,
        "projectReview": entry.get_project_review_display(), "resourceReview": entry.get_resource_review_display(),
        "posted": entry.posted, "reviewLines": review_lines(entry, user, profile, current),
        "reviewNotes": history,
        "edit": editable, "coordinate": profile.role in (Role.RESOURCE, ADMIN_ROLE) and entry.author_id != user.pk
        and not entry.posted,
        "post": profile.role in (Role.FINANCE, ADMIN_ROLE) and approved(entry) and not entry.posted,
    }


@business_view("GET")
def ledger(request, profile):
    user = request.user
    admin = profile.role == ADMIN_ROLE
    projects = list(projects_for(user, profile).order_by("code"))
    ids = [project.pk for project in projects]
    entries = Entry.objects.filter(project_id__in=ids).select_related("project", "author__erp_profile")
    if profile.role == Role.MEMBER:
        entries = entries.filter(author=user)
    elif profile.role == Role.RESOURCE:
        entries = entries.filter(resource_scope(profile.department))
    display_entries = []
    if profile.role != Role.MANAGEMENT:
        entries = list(entries.order_by("-day", "-pk"))
        reviews = entry_review_logs(entries)
        for entry in entries:
            display_entries.append(entry_data(entry, user, profile, reviews.get(f"entry:{entry.pk}", ([], []))))
    budgets = (Budget.objects.filter(project_id__in=ids).order_by("pk")
               if profile.role not in (Role.MEMBER, Role.MANAGEMENT) else Budget.objects.none())
    frozen = dict(Budget.objects.filter(project_id__in=ids, frozen=True).order_by("pk")
                  .values_list("project_id", "amount")) if profile.role != Role.MEMBER else {}
    cost_totals = totals(ids) if profile.role != Role.MEMBER else {}
    finals = {item.project_id: item for item in FinalAccount.objects.filter(project_id__in=ids).select_related("budget")}
    result = []
    for project in projects:
        closed = project.pk in finals
        leads = admin or (profile.role == Role.LEAD and project.lead_id == user.pk)
        row = {"id": project.pk, "code": project.code, "name": project.name, "department": project.department,
               "canBudget": leads and not closed, "canEnter": (leads or profile.role == Role.MEMBER) and not closed}
        if project.pk in cost_totals:
            costs = cost_totals[project.pk]
            final = finals.get(project.pk)
            row |= {"costs": costs, "total": sum(costs.values()), "baseline": frozen.get(project.pk),
                    "final": {"id": final.pk, "amount": final.amount, "difference": final.amount - final.budget.amount,
                              "budget": final.budget_id} if final else None}
        result.append(row)
    summary = {}
    if profile.role in (Role.MANAGEMENT, ADMIN_ROLE):
        for row in result:
            group = summary.setdefault(row["department"], {"department": row["department"],
                "projects": 0, "budgets": 0, "cost": 0, "finalized": 0, "variance": 0})
            group["projects"] += 1
            group["budgets"] += row["baseline"] or 0
            group["cost"] += row["total"]
            if row["final"]:
                group["finalized"] += 1
                group["variance"] += row["final"]["difference"]
        if not admin:
            return JsonResponse({"summary": list(summary.values())})
    return JsonResponse({"projects": result, "entries": display_entries, "summary": list(summary.values()),
                         "costDetails": list(Cost.objects.filter(project_id__in=ids).order_by("pk")
                             .values("id", "project_id", "project__code", "kind", "amount"))
                             if profile.role in (Role.FINANCE, ADMIN_ROLE) else [],
                         "budgets": [dict(id=b.pk, project=b.project_id, code=b.project.code, amount=b.amount,
                                          note=b.note, frozen=b.frozen) for b in budgets.select_related("project")],
                         "allocations": list(Allocation.objects.order_by("-pk").values())
                         if profile.role in (Role.FINANCE, ADMIN_ROLE) else []})


def event(user, action, target, details=None):
    ActionLog.objects.create(actor=user, action=action, target=target, details=details or {})


@business_view("GET")
def history(request, profile, kind, source_id, version_id=None):
    user = request.user
    allowed = {
        "entry": (Role.LEAD, Role.MEMBER, Role.RESOURCE, Role.FINANCE),
        "project": (Role.LEAD, Role.FINANCE, Role.RESOURCE),
        "budget": (Role.LEAD, Role.FINANCE, Role.RESOURCE),
        "cost": (Role.LEAD, Role.FINANCE, Role.RESOURCE),
        "allocation": (Role.FINANCE,),
        "final": (Role.LEAD, Role.FINANCE, Role.RESOURCE),
    }
    if kind not in allowed or profile.role not in (*allowed[kind], ADMIN_ROLE):
        return error("当前角色不能查看此类版本。", 403)
    versions = FinancialVersion.objects.filter(kind=kind, source_id=source_id).order_by("-number")
    if version_id is not None:
        versions = versions.filter(pk=version_id)
    if kind != "allocation":
        versions = versions.filter(project_id__in=projects_for(user, profile).values("pk"))
    if kind == "entry" and profile.role in (Role.MEMBER, Role.RESOURCE):
        if profile.role == Role.MEMBER:
            versions = versions.filter(payload__author__id=user.pk)
        else:
            versions = versions.filter(payload__author__department=profile.department)
    rows = list(versions.values("id", "number", "action", "actor", "payload", "created_at"))
    for row in rows:
        # Rate is an accounting input, not a general timesheet field.
        if profile.role not in (Role.FINANCE, ADMIN_ROLE):
            row["payload"].pop("rate", None)
            if kind == "cost":
                row["payload"].pop("basis", None)
    if not rows:
        return error("没有可查看的历史版本。", 404)
    return JsonResponse({"versions": rows})


@business_view("POST")
@transaction.atomic
def change(request, profile, action):
    user = request.user
    admin = profile.role == ADMIN_ROLE
    data = parse(request)
    if data is None:
        return error("请输入有效的 JSON 数据。")
    if action == "allocate":
        if profile.role not in (Role.FINANCE, ADMIN_ROLE):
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
    if not admin and profile.role not in role_rules[action]:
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
        if not admin and project.lead_id != user.pk:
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
        if item and ((not admin and item.author_id != user.pk) or item.posted or
                     Review.RETURNED not in (item.project_review, item.resource_review)):
            return error("仅可修改本人被退回且未入账的记录。", 403)
        # Serialize daily totals across projects for the same person.
        author_id = item.author_id if item else user.pk
        get_user_model().objects.select_for_update().get(pk=author_id)
        used = Entry.objects.filter(author_id=author_id, day=values["day"]).exclude(pk=item.pk if item else None)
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
        _, prior = entry_review_logs([item]).get(f"entry:{item.pk}", ([], []))
        lines = review_lines(item, user, profile, prior)
        if not lines:
            return error("需由有权限且未通过另一审核线的人员审核，填报人不能自审。", 403)
        line = data.get("line") if admin else lines[0]
        if line not in lines:
            return error("请选择可处理的审核线。", 422)
        setattr(item, line, values["decision"])
        item.save(update_fields=[line])
        values["line"] = line
    elif action == "coordinate":
        if (item.author_id == user.pk or item.posted
                or (not admin and profile.department != entry_department(item))):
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
        # Record the exact approved version before adding posted state.
        approved_version = latest("entry", item.pk)
        item.posted = True
        item.save(update_fields=["posted"])
        posted_version = track_entry(item, action, user, rate=values["rate"],
                                     approved_version_id=approved_version.pk if approved_version else None)
        for kind, amount in (("labor", labor), ("expense", item.expense)):
            if amount:
                cost = Cost.objects.create(project=project, entry=item, kind=kind, amount=amount)
                track_cost(cost, user, posted_version,
                           rule="minutes_rate_v1" if kind == "labor" else "entry_expense_v1")
    else:
        frozen = Budget.objects.filter(project=project, frozen=True).last()
        if not frozen or project.entries.filter(posted=False).exists() or Allocation.objects.filter(
            department=project.department, status="pending"
        ).exists():
            return error("需冻结预算、处理完全部投入及部门待分摊成本后才可确认决算。", 409)
        item = FinalAccount.objects.create(project=project, budget=frozen,
                                           amount=project.costs.aggregate(total=Sum("amount"))["total"] or 0)
        budget_version = latest("budget", frozen.pk)
        costs = list(project.costs.order_by("pk").values("id", "kind", "amount"))
        refs = latest_refs("cost", [row["id"] for row in costs])
        for cost in costs:
            cost["version_id"] = refs.get(cost["id"])
        record("final", item, action, user, {
            "project": project_data(project), "budget_id": frozen.pk,
            "budget_version_id": budget_version.pk if budget_version else None, "budget_amount": frozen.amount,
            "amount": item.amount, "difference": item.amount - frozen.amount, "confirmed_at": item.confirmed_at,
            "costs": costs, "rule": "posted_costs_at_confirmation_v1",
        }, project.pk)

    if action in ("budget", "freeze"):
        track_budget(item, action, user)
    elif action in ("entry", "revise", "review", "coordinate"):
        track_entry(item, action, user, review=values if action == "review" else None)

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
    inputs = list(Entry.objects.filter(project_id__in=ids, posted=True, day__range=(batch.start, batch.end),
        minutes__gt=0).order_by("pk").values("id", "project_id", "minutes", "day"))
    entry_refs = latest_refs("entry", [row["id"] for row in inputs])
    weights = {}
    for row in inputs:
        row["version_id"] = entry_refs.get(row["id"])
        pk = row["project_id"]
        weights[pk] = weights.get(pk, 0) + row["minutes"]
    closed = bool(weights) and FinalAccount.objects.filter(project_id__in=weights).exists()
    shares = split_amount(batch.amount, weights) if weights and not closed else {}
    # Do not silently redirect a closed project's share to other projects.
    if shares:
        batch.status = "posted"
        batch.save(update_fields=["status"])
    by_id = {project.pk: project for project in projects}
    batch_version = record("allocation", batch, "allocate", user, {
        "reference": batch.reference, "department": batch.department, "start": batch.start, "end": batch.end,
        "amount": batch.amount, "status": batch.status, "rule": "posted_minutes_largest_remainder_v1",
        "reason": "closed_project" if closed else ("zero_weight" if not weights else ""),
        "inputs": inputs, "beneficiaries": [
            {"project": project_data(by_id[pk]), "minutes": weights.get(pk, 0), "amount": shares.get(pk, 0)}
            for pk in ids
        ],
    })
    for pk, amount in shares.items():
        if amount:
            cost = Cost.objects.create(project=by_id[pk], allocation=batch, kind="allocated", amount=amount)
            track_cost(cost, user, batch_version, minutes=weights[pk], total_minutes=sum(weights.values()))
    event(user, "allocate", f"allocation:{batch.pk}", {"status": batch.status})
    return JsonResponse({"id": batch.pk, "status": batch.status})
