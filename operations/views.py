import csv
import io
import json
from functools import wraps
from decimal import Decimal, InvalidOperation

from django.contrib.auth import authenticate, get_user_model, login, logout, update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.apps import apps
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.models import Q, Sum
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from . import forecasts, forms, monthly, revenue
from .allocation import allocate, pending_for
from .deletions import delete_draft, delete_instance
from .models import (
    ActionLog, Allocation, AllocationRule, Budget, CompletionForecast, Cost, Entry,
    ExpenseCategory, FinalAccount, FinalAccountDraft, FinancialVersion, Project, ProjectAssignment,
    ProjectMilestone, ProjectMonthlyPlan, ProjectStage, ProjectTask, Review, Role, StaffProfile, SystemParameter,
    UsageGuideResult,
)
from .organization import mutate as mutate_organization, organization_data
from .reports import REPORTS, parse_filters, response as report_response
from .locking import lock_project, serialize_sqlite_write
from .services import (
    ADMIN_ROLE, access_profile, allows_person_amounts, allows_rates, applicable_staff_rates, approved,
    authorized_departments,
    budget_warning_percent, daily_limit_error, daily_minutes_limit, effective_department,
    can_publish_project_actual, contributor_counts, employee_company, entries_for, entry_review_logs, financial_projects,
    money, project_roles, projects_for,
    entry_day_total, entry_day_totals, entry_minutes, project_delegate_review_enabled, restricted_labor_projects,
    restricts_labor_hours,
    requires_resource_review, review_departments, review_lines, scope_company, totals,
    visible_rates,
)
from .business_numbers import ORGANIZATION_NUMBERS, ORG_SERIES, SERIES
from .submissions import submit
from .versions import latest, latest_refs, project_data, record, track_budget, track_cost, track_entry

ROLE_MENUS = {
    Role.MEMBER: ("home", "projects", "timesheets", "reports"),
    Role.LEAD: ("home", "projects", "budgets", "timesheets", "costs", "reports", "monthly"),
    Role.FINANCE: ("home", "organization", "projects", "budgets", "timesheets", "costs", "reports", "monthly"),
    Role.RESOURCE: ("home", "organization", "projects", "timesheets", "reports"),
    Role.MANAGEMENT: ("home", "reports", "monthly"),
    ADMIN_ROLE: ("home", "organization", "projects", "budgets", "timesheets", "costs", "reports", "system", "monthly"),
}
DELIVERY_MENUS = ("workbench", "portfolio", "requirements", "topics", "stories", "iterations",
                  "system-versions", "workflow-templates", "delivery-audit")
ENTRY_ROLES = (Role.MEMBER, Role.LEAD, Role.RESOURCE, Role.FINANCE)
OPERATIONS = {
    "budget": (Role.LEAD,), "edit-budget": (Role.LEAD,), "revise-budget": (Role.LEAD,),
    "freeze": (Role.FINANCE,), "return-budget": (Role.FINANCE,),
    "entry": ENTRY_ROLES, "revise": ENTRY_ROLES, "review": (Role.LEAD, Role.RESOURCE),
    "confirm-entry": (), "coordinate": (Role.RESOURCE,), "post": (Role.FINANCE,),
    "allocate": (Role.FINANCE,), "close": (Role.FINANCE,),
}


def error(message, status=400, **fields):
    return JsonResponse({"error": message, **fields}, status=status)


FINAL_DRAFT_ROLES = (Role.FINANCE, ADMIN_ROLE)


def final_draft_data(draft, can_view_amount):
    if draft is None:
        return None
    return {"id": draft.pk, "amount": draft.amount if can_view_amount else None,
            "budget": draft.budget_id, "note": draft.note, "updatedAt": draft.updated_at}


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
            "roleLabel": "超级管理员" if user.is_superuser else (profile.get_role_display() if profile else ""),
            "company": scope_company(profile),
            "canViewRates": bool(profile and allows_rates(profile)),
            "canViewPersonAmounts": bool(profile and allows_person_amounts(profile)),
            "environment": settings.ERP_ENVIRONMENT,
            "reports": [kind for kind, (_, roles) in REPORTS.items() if profile and profile.role in roles],
            "menus": (*ROLE_MENUS.get(profile.role if profile else None, ()),
                      *(DELIVERY_MENUS if user.is_superuser else ())),
            "guideSeen": UsageGuideResult.objects.filter(user=user).exists()}


@never_cache
@require_http_methods(["GET", "POST"])
def session(request):
    roles = list(Role.choices)
    if not settings.ERP_LAN_MODE:
        roles.append((ADMIN_ROLE, "超级管理员"))
    if request.method == "GET":
        profile = access_profile(request.user)
        account = identity(request.user) if profile and profile.role in dict(roles) else None
        return JsonResponse({"account": account, "roles": roles, "stages": list(forms.STAGES), "tasks": []})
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
def change_password(request):
    """Signed-in accounts change their own password; other sessions are signed out by Django."""
    if not request.user.is_authenticated:
        return error("请先登录。", 401)
    if access_profile(request.user) is None:
        return error("该账号未分配业务角色。", 403)
    data = parse(request)
    if data is None:
        return error("请填写当前密码和新密码。")
    current, new = data.get("currentPassword"), data.get("newPassword")
    if not all(isinstance(value, str) and value and len(value) <= 256 for value in (current, new)):
        return error("请填写当前密码和新密码。")
    key = f"erp-password-change:{request.user.pk}"
    cache.add(key, 0, 600)
    try:
        attempts = cache.incr(key)
    except ValueError:
        cache.add(key, 1, 600)
        attempts = 1
    if attempts > 10:
        return error("尝试过于频繁，请稍后重试。", 429)
    if not request.user.check_password(current):
        return error("当前密码不正确。", 422)
    if new == current:
        return error("新密码不能与当前密码相同。", 422)
    try:
        validate_password(new, request.user)
    except ValidationError as failure:
        return error(" ".join(failure.messages), 422)
    request.user.set_password(new)
    request.user.save(update_fields=["password"])
    update_session_auth_hash(request, request.user)
    cache.delete(key)
    ActionLog.objects.create(actor=request.user, action="change-password",
                             target=f"user:{request.user.pk}", details={})
    return JsonResponse({"changed": True})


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


@business_view("POST")
def usage_guide(request, profile):
    outcome = (parse(request) or {}).get("outcome")
    if outcome not in UsageGuideResult.Outcome.values:
        return error("请选择完成或跳过使用引导。")
    result, _ = UsageGuideResult.objects.get_or_create(user=request.user, defaults={"outcome": outcome})
    return JsonResponse({"outcome": result.outcome})


def entry_data(entry, user, profile, logs, delegate_enabled=None, day_minutes=None, day_limit=None,
               labor_cost=None):
    history, current = logs
    admin = profile.role == ADMIN_ROLE
    lines = review_lines(entry, user, profile, current, delegate_enabled)
    editable = ((admin or entry.author_id == user.pk) and not entry.posted
                and Review.RETURNED in (entry.project_review, entry.resource_review))
    can_view_expense = entry.author_id == user.pk or allows_person_amounts(profile)
    hide_hours = entry.posted and restricts_labor_hours(profile)
    minutes = entry_minutes(entry.minutes, entry.imported_hours)
    resource_required = requires_resource_review(entry)
    return {
        "id": entry.pk, "project": entry.project_id, "projectCode": entry.project.code,
        "authorId": entry.author_id,
        "author": entry.author.first_name or entry.author.get_username(), "day": entry.day,
        "mine": entry.author_id == user.pk,
        "stage": entry.stage, "task": entry.task, "description": entry.description,
        "department": entry.department_snapshot, "minutes": None if hide_hours else entry.minutes,
        "hours": None if hide_hours else format(minutes / 60, ".2f"),
        "laborCost": labor_cost if can_view_expense else None,
        "dayMinutes": None if hide_hours else day_minutes,
        "dayLimit": day_limit,
        "overDailyLimit": bool(not hide_hours and day_minutes is not None and day_limit and day_minutes > day_limit),
        "importedHours": None if hide_hours else entry.imported_hours,
        "ownershipConfirmed": entry.ownership_confirmed,
        "expense": entry.expense if can_view_expense else None,
        "expenseCategory": entry.expense_category, "resourceNote": entry.resource_note,
        "projectReview": entry.get_project_review_display(), "resourceReview": entry.get_resource_review_display(),
        "resourceReviewRequired": resource_required,
        "singleDepartmentReview": not resource_required,
        "posted": entry.posted, "reviewLines": lines,
        "reviewNotes": history, "edit": editable,
        "withdrawn": entry.withdrawn, "withdrawReason": entry.withdraw_reason,
        "canDelete": bool(admin or profile.role in (Role.FINANCE, Role.LEAD, Role.MEMBER)) and not entry.posted
            and entry.project_review == Review.PENDING and entry.resource_review == Review.PENDING
            and not entry.withdrawn and not FinalAccount.objects.filter(project=entry.project_id).exists()
            and (admin or profile.role == Role.FINANCE or entry.author_id == user.pk or
                 (profile.role == Role.LEAD and entry.project.lead_id == user.pk)),
        "coordinate": (admin or entry.department_at_occurrence_id in review_departments(profile))
                        and entry.author_id != user.pk and not entry.posted,
        "confirmOwnership": admin and not entry.ownership_confirmed and not entry.posted,
        "post": (profile.role in (Role.FINANCE, ADMIN_ROLE) and entry.ownership_confirmed
                 and approved(entry) and not entry.posted and (admin or entry.project.company_id == scope_company(profile))),
    }


@business_view("GET")
def entry_quota(request, profile):
    """Per-person, per-day shared quota and effective rate preview for the entry form."""
    user = request.user
    admin = profile.role == ADMIN_ROLE
    raw_day = request.GET.get("day")
    day = parse_date(raw_day) if raw_day else None
    if day is None or day.year < 1900 or day > timezone.localdate():
        return error("请选择不晚于今天的有效日期。", 422)
    raw_author = request.GET.get("author")
    if raw_author and (not raw_author.isascii() or not raw_author.isdigit()):
        return error("人员筛选无效。", 422)
    author_id = int(raw_author) if raw_author else user.pk
    if author_id != user.pk and not (admin or user.is_superuser):
        return error("只能查看本人的当日工时额度。", 403)
    author = get_user_model().objects.filter(pk=author_id, is_active=True).first()
    if author is None:
        return error("人员不存在。", 404)
    exclude_id = None
    raw_exclude = request.GET.get("exclude")
    if raw_exclude:
        if not raw_exclude.isascii() or not raw_exclude.isdigit():
            return error("记录筛选无效。", 422)
        exclude_id = int(raw_exclude)
        target = Entry.objects.filter(pk=exclude_id, author_id=author_id, withdrawn=False, posted=False).first()
        if target is None or (not admin and target.author_id != user.pk):
            return error("只能从当日额度中排除正在修改的本人未入账记录。", 403)
    limit = daily_minutes_limit()
    records = (Entry.objects.filter(author_id=author_id, day=day, withdrawn=False)
               .exclude(pk=exclude_id).select_related("project").order_by("pk"))
    used_decimal = sum((entry_minutes(entry.minutes, entry.imported_hours) for entry in records), Decimal(0))
    used = int(used_decimal)
    rows = [{"id": entry.pk, "project": entry.project_id, "projectCode": entry.project.code,
             "task": entry.task, "hours": format(entry_minutes(entry.minutes, entry.imported_hours) / 60, ".2f")}
            for entry in records]
    rate_data = None
    rate_error = ""
    raw_project = request.GET.get("project")
    if raw_project:
        if not raw_project.isascii() or not raw_project.isdigit():
            return error("项目筛选无效。", 422)
        project = projects_for(user, profile).filter(pk=int(raw_project)).first()
        if project is None:
            return error("没有该项目的有效工时填报权限。", 403)
        department = effective_department(author, day)
        rates = applicable_staff_rates(author, day, project.company_id,
                                       department.company_id if department else None)
        if len(rates) > 1:
            rate_error = "该员工在发生日存在重叠费率，请先由有权限的人员核对。"
        elif not rates:
            rate_error = "该员工在发生日没有有效的小时费率，请先维护费率后再入账或估算。"
        else:
            rate = rates[0]
            rate_data = {"id": rate.pk, "hourlyRate": format(rate.hourly_rate, "f"),
                         "startsOn": rate.starts_on, "endsOn": rate.ends_on, "currency": rate.currency}
    return JsonResponse({
        "day": day, "authorId": author_id, "limitMinutes": limit, "usedMinutes": used,
        "remainingMinutes": max(limit - used, 0), "overMinutes": max(used - limit, 0),
        "overLimit": used > limit, "entries": rows,
        "rate": rate_data, "rateError": rate_error,
    })


@business_view("GET")
def workbench(request, profile):
    """Compact role workbench counts plus personal home panels for member/resource roles."""
    user = request.user
    today = timezone.localdate()
    month_start = today.replace(day=1)
    month_end = (month_start.replace(year=month_start.year + 1, month=1, day=1)
                 if month_start.month == 12
                 else month_start.replace(month=month_start.month + 1, day=1))
    pending_entries = list(
        entries_for(user, profile).filter(posted=False, withdrawn=False)
        .select_related("project", "author", "department_at_occurrence").order_by("pk"))
    logs = entry_review_logs(pending_entries)
    delegate_enabled = project_delegate_review_enabled()
    project_reviews = resource_reviews = 0
    pending_review_items = []
    task_candidates = []
    for entry in pending_entries:
        lines = review_lines(entry, user, profile,
                             logs.get(f"entry:{entry.pk}", ([], []))[1], delegate_enabled)
        project_reviews += "project_review" in lines
        resource_reviews += "resource_review" in lines
        task_hours = format(entry_minutes(entry.minutes, entry.imported_hours) / 60, ".2f")
        task_author = entry.author.first_name or entry.author.get_username()
        if "project_review" in lines or "resource_review" in lines:
            task_candidates.append((1, entry.day, entry.pk, {
                "id": entry.pk, "kind": "review", "kindLabel": "待审核", "tone": "primary",
                "title": f"{entry.project.code} · {entry.project.name}",
                "note": f"{task_author} · {entry.day} · {task_hours} 小时",
                "href": f"/timesheets/?queue=review&project={entry.project_id}",
            }))
        if entry.author_id == user.pk and Review.RETURNED in (entry.project_review, entry.resource_review):
            task_candidates.append((0, entry.day, entry.pk, {
                "id": entry.pk, "kind": "returned", "kindLabel": "待重提", "tone": "warn",
                "title": f"{entry.project.code} · {entry.project.name}",
                "note": f"{entry.day} · {task_hours} 小时 · 修改后重新提交",
                "href": f"/timesheets/?queue=returned&project={entry.project_id}",
            }))
        if (profile.role in (Role.FINANCE, ADMIN_ROLE) and entry.ownership_confirmed
                and approved(entry)):
            task_candidates.append((2, entry.day, entry.pk, {
                "id": entry.pk, "kind": "post", "kindLabel": "待入账", "tone": "primary",
                "title": f"{entry.project.code} · {entry.project.name}",
                "note": f"{task_author} · {entry.day} · {task_hours} 小时",
                "href": f"/timesheets/?queue=post&project={entry.project_id}",
            }))
        if profile.role == Role.RESOURCE and ("project_review" in lines or "resource_review" in lines):
            pending_review_items.append({
                "id": entry.pk, "day": entry.day.isoformat(),
                "author": entry.author.first_name or entry.author.get_username(),
                "projectCode": entry.project.code, "projectName": entry.project.name,
                "hours": format(entry_minutes(entry.minutes, entry.imported_hours) / 60, ".2f"),
                "lines": lines,
            })
    pending_review_items.sort(key=lambda item: (item["day"], item["id"]), reverse=True)
    pending_review_items = pending_review_items[:6]
    tasks = []
    task_seen = set()
    for _, _, entry_id, payload in sorted(
            task_candidates, key=lambda item: (item[0], -item[1].toordinal(), -item[2])):
        if entry_id in task_seen:
            continue
        task_seen.add(entry_id)
        tasks.append(payload)
        if len(tasks) >= 6:
            break
    returned_entries = sum(1 for entry in pending_entries
                           if entry.author_id == user.pk and Review.RETURNED in (entry.project_review, entry.resource_review))
    my_open_entries = sum(1 for entry in pending_entries if entry.author_id == user.pk)
    to_post = 0
    if profile.role in (Role.FINANCE, ADMIN_ROLE):
        to_post = sum(1 for entry in pending_entries if entry.ownership_confirmed and approved(entry))
    month_rows = Entry.objects.filter(author=user, withdrawn=False, day__gte=month_start, day__lt=month_end)
    month_minutes = sum((entry_minutes(minutes, imported) for minutes, imported in
                         month_rows.values_list("minutes", "imported_hours")), Decimal(0))
    pending_forecast_reviews = 0
    if profile.role in forecasts.REVIEW_ROLES:
        pending_forecast_reviews = forecasts.scoped_snapshots(user, profile).filter(
            project__archived=False, review__isnull=True,
            review_status=CompletionForecast.REVIEW_DRAFT).count()
    pending_allocations = 0
    if profile.role in (Role.FINANCE, ADMIN_ROLE):
        batches = Allocation.objects.filter(status="pending")
        if profile.role != ADMIN_ROLE:
            batches = batches.filter(Q(company_id=scope_company(profile)) | Q(company__isnull=True)) \
                if scope_company(profile) else batches.none()
        pending_allocations = batches.count()
    assigned_projects = projects_for(user, profile).filter(archived=False).count()
    limit = daily_minutes_limit()
    used_today = entry_day_total(user.pk, today)
    home = None
    if profile.role in (Role.MEMBER, Role.RESOURCE):
        status_labels = {"pending": "待审核", "toPost": "待入账", "posted": "已入账", "returned": "被退回"}

        def own_status(entry):
            if entry.posted:
                return "posted"
            if Review.RETURNED in (entry.project_review, entry.resource_review):
                return "returned"
            if entry.ownership_confirmed and approved(entry):
                return "toPost"
            return "pending"

        month_daily = {}
        entry_status = {"pending": 0, "toPost": 0, "posted": 0, "returned": 0}
        for entry in month_rows.select_related("project"):
            minutes = entry_minutes(entry.minutes, entry.imported_hours)
            month_daily[entry.day] = month_daily.get(entry.day, Decimal(0)) + minutes
            entry_status[own_status(entry)] += 1
        recent = list(Entry.objects.filter(author=user, withdrawn=False).select_related("project")
                      .order_by("-day", "-pk")[:5])
        recent_logs = entry_review_logs(recent)
        recent_entries = []
        for entry in recent:
            status = own_status(entry)
            _, current_logs = recent_logs.get(f"entry:{entry.pk}", ([], []))
            return_note = ""
            if status == "returned":
                for log in reversed(current_logs):
                    details = log.details or {}
                    if details.get("decision") == Review.RETURNED and details.get("note"):
                        return_note = details["note"]
                        break
            recent_entries.append({
                "id": entry.pk, "day": entry.day.isoformat(),
                "project": entry.project_id, "projectCode": entry.project.code, "projectName": entry.project.name,
                "hours": format(entry_minutes(entry.minutes, entry.imported_hours) / 60, ".2f"),
                "status": status, "statusLabel": status_labels[status], "returnNote": return_note,
            })
        home = {
            "monthDaily": [{"day": day.isoformat(), "minutes": int(minutes)}
                           for day, minutes in sorted(month_daily.items())],
            "entryStatus": entry_status,
            "recentEntries": recent_entries,
        }
        if profile.role == Role.RESOURCE:
            department_ids = authorized_departments(profile)
            staff_count = 0
            if department_ids:
                staff_count = StaffProfile.objects.filter(
                    Q(home_department_id__in=department_ids) |
                    Q(user__appointments__department_id__in=department_ids),
                    user__is_active=True,
                ).distinct().count()
            lead_projects = projects_for(user, profile).filter(archived=False).filter(
                Q(lead=user) | Q(alternate=user)).count()
            home["reviewQueue"] = pending_review_items
            home["orgSummary"] = {
                "departments": len(department_ids), "staff": staff_count,
                "leadProjects": lead_projects,
            }
    return JsonResponse({
        "role": profile.role, "month": month_start.isoformat()[:7],
        "daily": {"limitMinutes": limit, "usedMinutes": int(used_today),
                  "remainingMinutes": max(limit - int(used_today), 0)},
        "counts": {
            "pendingProjectReviews": project_reviews,
            "pendingResourceReviews": resource_reviews,
            "returnedEntries": returned_entries, "myOpenEntries": my_open_entries,
            "toPost": to_post, "pendingForecastReviews": pending_forecast_reviews,
            "pendingAllocations": pending_allocations,
            "assignedProjects": assigned_projects,
            "myMonthHours": format(month_minutes / 60, ".2f"),
        },
        "tasks": tasks,
        "home": home,
    })


def _ledger_paging(request, key, default_size=20, maximum=100):
    """Opt-in pagination for one ledger collection; legacy callers still receive full arrays."""
    if f"{key}_page" not in request.GET and f"{key}_size" not in request.GET:
        return None
    try:
        page = max(1, int(request.GET.get(f"{key}_page", "1")))
    except (TypeError, ValueError):
        page = 1
    try:
        size = min(max(1, int(request.GET.get(f"{key}_size", str(default_size)))), maximum)
    except (TypeError, ValueError):
        size = default_size
    return page, size, (page - 1) * size


def _pagination_payload(page, size, total):
    return {"page": page, "pageSize": size, "total": total, "hasMore": page * size < total}


def _entry_queue_matches(row, queue):
    if not queue:
        return True
    if queue == "review":
        return bool(row.get("reviewLines"))
    if queue == "post":
        return bool(row.get("post"))
    if queue == "returned":
        return bool(row.get("edit"))
    if queue == "overtime":
        return bool(row.get("overDailyLimit"))
    if queue == "ownership":
        return not row.get("ownershipConfirmed")
    if queue == "posted":
        return bool(row.get("posted"))
    return True


@business_view("GET")
def ledger(request, profile):
    user = request.user
    admin = profile.role == ADMIN_ROLE
    page = request.GET.get("page")
    entries_paging = _ledger_paging(request, "entries")
    projects_paging = _ledger_paging(request, "projects")
    budgets_paging = _ledger_paging(request, "budgets")
    costs_paging = _ledger_paging(request, "costs")
    pagination = {}
    if page and ("reports" if page == "final-accounts" else page) not in ROLE_MENUS[profile.role]:
        return error("当前角色没有此页面权限。", 403)
    projects = list(projects_for(user, profile).filter(archived=False)
                    .select_related("company", "owner_department", "lead", "alternate").order_by("code"))
    project_map = {project.pk: project for project in projects}
    finance_ids = list(financial_projects(user, profile).values_list("pk", flat=True))
    finance_set = set(finance_ids)
    display_entries = []
    recent_entries = []
    entry_project_options = []
    if page in (None, "home", "timesheets"):
        entries_query = entries_for(user, profile).select_related("project", "author").order_by("-day", "-pk")
        entry_project = request.GET.get("project", "").strip()
        entry_from = request.GET.get("from", "").strip()
        entry_to = request.GET.get("to", "").strip()
        entry_search = request.GET.get("search", "").strip()
        if entries_paging:
            if entry_project.isdigit():
                entries_query = entries_query.filter(project_id=int(entry_project))
            from_day = parse_date(entry_from) if entry_from else None
            to_day = parse_date(entry_to) if entry_to else None
            if from_day:
                entries_query = entries_query.filter(day__gte=from_day)
            if to_day:
                entries_query = entries_query.filter(day__lte=to_day)
            if entry_search:
                entries_query = entries_query.filter(
                    Q(project__code__icontains=entry_search) | Q(author__first_name__icontains=entry_search)
                    | Q(author__username__icontains=entry_search) | Q(task__icontains=entry_search)
                    | Q(description__icontains=entry_search) | Q(department_snapshot__icontains=entry_search))

        def serialize_entries(source):
            entries = list(source)
            if not entries:
                return []
            reviews = entry_review_logs(entries)
            delegate_enabled = project_delegate_review_enabled()
            author_ids = {entry.author_id for entry in entries}
            days = {entry.day for entry in entries}
            related_entries = list(
                Entry.objects.filter(withdrawn=False, author_id__in=author_ids, day__in=days)
                .only("author_id", "day", "minutes", "imported_hours"))
            day_totals = entry_day_totals(related_entries)
            limit = daily_minutes_limit()
            entry_ids = [entry.pk for entry in entries]
            posted_labor = {row["entry_id"]: row["total"] for row in
                            Cost.objects.filter(entry_id__in=entry_ids, kind="labor")
                            .values("entry_id").annotate(total=Sum("amount"))}
            rate_cache = {}
            rows = []
            for entry in entries:
                labor = None
                if entry.author_id == user.pk or allows_person_amounts(profile):
                    if entry.posted:
                        labor = money(posted_labor.get(entry.pk, Decimal("0.00")))
                    else:
                        minutes = entry_minutes(entry.minutes, entry.imported_hours)
                        if minutes:
                            department = entry.department_at_occurrence or effective_department(entry.author, entry.day)
                            key = (entry.author_id, entry.day, entry.project.company_id,
                                   department.company_id if department else None)
                            if key not in rate_cache:
                                rate_cache[key] = applicable_staff_rates(
                                    entry.author, entry.day, entry.project.company_id, key[3])
                            rates = rate_cache[key]
                            if len(rates) == 1 and rates[0].currency == "CNY":
                                labor = money(minutes / 60 * rates[0].hourly_rate)
                        else:
                            labor = money(Decimal("0.00")) if entry.expense else None
                day_minutes = day_totals.get((entry.author_id, entry.day))
                rows.append(entry_data(entry, user, profile,
                    reviews.get(f"entry:{entry.pk}", ([], [])), delegate_enabled,
                    day_minutes=day_minutes, day_limit=limit, labor_cost=labor))
            return rows

        display_entries = serialize_entries(entries_query)
        if entries_paging:
            queue = request.GET.get("queue", "")
            if queue:
                display_entries = [row for row in display_entries if _entry_queue_matches(row, queue)]
            entry_total = len(display_entries)
            entry_page, entry_size, entry_offset = entries_paging
            display_entries = display_entries[entry_offset:entry_offset + entry_size]
            pagination["entries"] = _pagination_payload(entry_page, entry_size, entry_total)
            recent_entries = serialize_entries(
                entries_for(user, profile).filter(author=user).select_related("project", "author")
                .order_by("-day", "-pk")[:5])
            entry_project_options = [
                [project_id, code] for project_id, code in
                entries_for(user, profile).values_list("project_id", "project__code")
                .distinct().order_by("project__code")
            ]

    frozen = {}
    budgets = Budget.objects.filter(project_id__in=finance_ids, project__archived=False).select_related("project").order_by("-pk")
    for budget in budgets.filter(frozen=True):
        frozen.setdefault(budget.project_id, budget)
    cost_totals = totals(finance_ids)
    restricted_projects = restricted_labor_projects(finance_ids, profile)
    counts = contributor_counts(finance_ids) if profile.role == Role.LEAD and not allows_person_amounts(profile) else {}
    warning_percent = budget_warning_percent() if finance_ids else 100
    finals = {item.project_id: item for item in FinalAccount.objects.filter(project_id__in=project_map)
              .select_related("budget")}
    final_drafts = ({item.project_id: item for item in FinalAccountDraft.objects.filter(project_id__in=finance_ids, withdrawn=False)}
                    if profile.role in FINAL_DRAFT_ROLES else {})
    result = []
    today = timezone.localdate()
    for project in projects:
        final = finals.get(project.pk)
        open_project = bool(project.ownership_confirmed and project.company_id and project.owner_department_id
                            and not project.archived and final is None)
        roles = project_roles(user, project, today) if open_project and (admin or profile.role in ENTRY_ROLES) else set()
        lead = admin or (profile.role == Role.LEAD and ProjectAssignment.LEAD in roles)
        can_enter = (admin or bool(roles & {ProjectAssignment.LEAD, ProjectAssignment.MEMBER})) and (
            admin or scope_company(profile) == project.company_id)
        row = {
            "id": project.pk, "code": project.code, "name": project.name,
            "company": project.company.name if project.company_id else "待确认公司",
            "companyId": project.company_id,
            "department": project.owner_department.name if project.owner_department_id else project.department,
            "departmentId": project.owner_department_id, "ownershipConfirmed": project.ownership_confirmed,
            "phase": project.phase, "description": project.description, "archived": project.archived,
            "closed": final is not None, "canBudget": open_project and lead, "canEnter": open_project and can_enter,
        }
        if project.pk in finance_set:
            costs = cost_totals[project.pk]
            total = sum(costs.values())
            baseline = frozen.get(project.pk)
            published = project.pk not in restricted_projects and can_publish_project_actual(profile, total, counts.get(project.pk, 0))
            row.update({"costs": costs if published and (allows_person_amounts(profile) or profile.role != Role.LEAD) else None,
                        "total": total if published else None, "baseline": baseline.amount if baseline else None,
                        "overBudget": bool(published and baseline and total > baseline.amount),
                        "budgetWarning": bool(published and baseline and baseline.amount and warning_percent < 100
                                              and total * 100 >= baseline.amount * warning_percent),
                        "final": {"id": final.pk, "amount": final.amount if published else None,
                                  "difference": final.amount - final.budget.amount if published else None,
                                  "budget": final.budget_id} if final else None,
                        "baselineId": baseline.pk if baseline else None,
                        "finalDraft": final_draft_data(final_drafts.get(project.pk), published)})
        result.append(row)

    summary = {}
    if profile.role in (Role.MANAGEMENT, ADMIN_ROLE):
        for row in result:
            project = project_map[row["id"]]
            key = (project.company_id, project.owner_department_id or project.department)
            group = summary.setdefault(key, {"company": project.company.name if project.company_id else "待确认公司",
                "department": row["department"], "projects": 0, "budgets": 0, "cost": 0,
                "finalized": 0, "variance": 0, "laborBreakdownRestricted": False})
            group["projects"] += 1
            group["budgets"] += row.get("baseline") or 0
            group["cost"] += row.get("total") or 0
            group["laborBreakdownRestricted"] |= project.pk in restricted_projects
            if row.get("final"):
                group["finalized"] += 1
                group["variance"] += row["final"]["difference"] or 0
        for group in summary.values():
            if group["laborBreakdownRestricted"]:
                group["cost"] = group["variance"] = None
        if profile.role == Role.MANAGEMENT:
            return JsonResponse({"summary": list(summary.values())})

    show_accounting = profile.role in (Role.FINANCE, ADMIN_ROLE) and page in (None, "costs", "home")
    cost_details = []
    if show_accounting and page != "home":
        cost_query = Cost.objects.filter(project_id__in=finance_ids)
        if costs_paging:
            cost_kind = request.GET.get("cost", "").strip()
            cost_search = request.GET.get("search", "").strip()
            if cost_kind:
                cost_query = cost_query.filter(kind=cost_kind)
            if cost_search:
                cost_query = cost_query.filter(project__code__icontains=cost_search)
            cost_total = cost_query.count()
            cost_page, cost_size, cost_offset = costs_paging
            cost_query = cost_query.order_by("-pk")[cost_offset:cost_offset + cost_size]
            pagination["costs"] = _pagination_payload(cost_page, cost_size, cost_total)
        else:
            cost_query = cost_query.order_by("-pk")
        cost_details = list(cost_query.values(
            "id", "project_id", "project__code", "kind", "amount", "entry_id", "allocation_id",
            "department_id", "occurred_on", "source_version_id",
        ))
    if not allows_person_amounts(profile):
        for cost in cost_details:
            if cost["kind"] != "allocated":
                cost["amount"] = None
    batches = Allocation.objects.none()
    if show_accounting:
        batches = Allocation.objects.all() if admin else Allocation.objects.filter(company_id=scope_company(profile)) if scope_company(profile) else batches
    allocations = []
    for batch in batches.order_by("-pk"):
        row = dict(id=batch.pk, reference=batch.reference, department=batch.department,
            department_ref_id=batch.department_ref_id, start=batch.start, end=batch.end,
            amount=batch.amount, status=batch.status, method=batch.method, weights=batch.weights,
            beneficiary_ids=batch.beneficiary_ids, rule_version__source_id=batch.rule_version.source_id if batch.rule_version_id else None)
        row["canDelete"] = (profile.role in (Role.FINANCE, ADMIN_ROLE) and batch.status == "pending"
            and not batch.rule_version_id
            and not Cost.objects.filter(allocation=batch).exists()
            and not FinalAccount.objects.filter(project__costs__allocation=batch).exists()
            and (admin or batch.company_id == scope_company(profile)))
        allocations.append(row)
    budget_rows = budgets if page in (None, "budgets", "home") else []
    budget_payloads = []
    for item in budget_rows:
        budget_payloads.append(dict(
            id=item.pk, project=item.project_id, code=item.project.code, amount=item.amount,
            note=item.note, frozen=item.frozen, frozenAt=item.frozen_at, adjusts=item.adjusts_id,
            returnedReason=item.returned_reason, revises=item.revises_id,
            withdrawn=item.withdrawn, withdrawReason=item.withdraw_reason,
            canDelete=bool(admin or profile.role in (Role.FINANCE, Role.LEAD)) and not item.frozen
                and not item.returned_reason and not item.withdrawn
                and not (item.project_id in frozen and frozen[item.project_id].pk > item.pk)
                and item.project_id not in finals
                and not FinancialVersion.objects.filter(kind='budget', source_id=item.pk)
                    .exclude(action__in=('created', 'updated', 'budget', 'revision_draft', 'monthly_draft')).exists()
                and not FinalAccountDraft.objects.filter(budget=item, withdrawn=False).exists()
                and (admin or profile.role == Role.FINANCE or
                     (profile.role == Role.LEAD and project_map.get(item.project_id) and
                      project_map[item.project_id].lead_id == user.pk)),
            canEdit=(not item.frozen and not item.returned_reason and item.project_id not in finals
                and not item.withdrawn and not item.lines.exists()
                and not (item.project_id in frozen and frozen[item.project_id].pk > item.pk)
                and (admin or (project_map.get(item.project_id) and
                    ProjectAssignment.LEAD in project_roles(user, project_map[item.project_id], timezone.localdate())
                    and latest("budget", item.pk) is not None
                    and (latest("budget", item.pk).actor or {}).get("id") == user.pk))),
            canRevise=bool(
                (item.frozen and frozen.get(item.project_id) == item) or
                (item.returned_reason and not (item.project_id in frozen and frozen[item.project_id].pk > item.pk))
            ) and not item.withdrawn and not item.lines.exists()
                and any(row["id"] == item.project_id and row["canBudget"] for row in result),
            monthly=item.lines.exists(),
            current=frozen.get(item.project_id) == item,
            canReview=(not item.lines.exists() and not item.frozen and not item.returned_reason
                       and not item.withdrawn and item.project_id not in finals
                       and (item.project_id not in frozen or frozen[item.project_id].pk < item.pk)),
        ))
    if budgets_paging:
        budget_status = request.GET.get("status", "").strip()
        budget_search = request.GET.get("search", "").strip().lower()

        def budget_state(row):
            if row["returnedReason"]:
                return "returned"
            if row["current"]:
                return "current"
            if row["frozen"]:
                return "frozen"
            if row["canReview"]:
                return "review"
            return "superseded"

        if budget_status:
            budget_payloads = [row for row in budget_payloads if budget_state(row) == budget_status]
        if budget_search:
            budget_payloads = [row for row in budget_payloads
                               if any(budget_search in str(value or "").lower()
                                      for value in (row["code"], f"B-{row['id']}", row["note"]))]
        budget_total = len(budget_payloads)
        budget_page, budget_size, budget_offset = budgets_paging
        budget_payloads = budget_payloads[budget_offset:budget_offset + budget_size]
        pagination["budgets"] = _pagination_payload(budget_page, budget_size, budget_total)

    projects_payload = result
    all_projects_payload = []
    if projects_paging:
        project_search = request.GET.get("search", "").strip().lower()
        if project_search:
            projects_payload = [row for row in result if any(
                project_search in str(value or "").lower()
                for value in (row["code"], row["name"], row["department"], row["phase"]))]
        project_total = len(projects_payload)
        project_page, project_size, project_offset = projects_paging
        projects_payload = projects_payload[project_offset:project_offset + project_size]
        pagination["projects"] = _pagination_payload(project_page, project_size, project_total)
        all_projects_payload = [{"id": row["id"], "code": row["code"], "name": row["name"],
                                 "companyId": row["companyId"], "canBudget": row["canBudget"],
                                 "canEnter": row["canEnter"]} for row in result]
    return JsonResponse({
        "projects": projects_payload,
        "entries": display_entries,
        "recentEntries": recent_entries,
        "entryProjectOptions": entry_project_options,
        "summary": list(summary.values()),
        "costDetails": cost_details,
        "budgets": budget_payloads,
        "allProjects": all_projects_payload,
        "pagination": pagination,
        "allocations": list(allocations),
    })


def project_catalog(project):
    stages = ProjectStage.objects.filter(active=True).filter(
        Q(project=project) | Q(project__isnull=True, company_id__in=[project.company_id]) |
        Q(project__isnull=True, company__isnull=True)
    )
    names = list(dict.fromkeys(stages.values_list("name", flat=True)))
    tasks = ProjectTask.objects.filter(active=True, stage__in=stages).filter(
        Q(project=project) | Q(project__isnull=True)).order_by("name", "pk")
    categories = ExpenseCategory.objects.filter(company=project.company, active=True).order_by("code")
    return {"stages": names or list(forms.STAGES), "tasks": list(tasks.values("id", "stage__name", "name")),
            "expenseCategories": list(categories.values("id", "code", "name"))}


@business_view("POST")
def delete_action(request, profile, entity, object_id):
    return delete_draft(request, profile, entity, object_id)


@business_view("GET")
def catalog(request, profile, project_id):
    project = projects_for(request.user, profile).filter(pk=project_id).first()
    if project is None and entries_for(request.user, profile).filter(project_id=project_id, author=request.user).exists():
        project = Project.objects.get(pk=project_id)
    if project is None:
        return error("没有该项目资料的查看权限。", 403)
    payload = project_catalog(project)
    if request.user.is_superuser:
        staff = StaffProfile.objects.filter(active=True, user__is_active=True).select_related(
            "user", "home_department").order_by("user__first_name", "user__username")
        people = [{
            "id": item.user_id, "name": item.user.first_name or item.user.get_username(),
            "username": item.user.get_username(), "employeeCode": item.employee_code,
            "department": item.home_department.name if item.home_department_id else "", "role": item.role,
        } for item in staff]
        if not any(person["id"] == request.user.pk for person in people):
            people.insert(0, {
                "id": request.user.pk, "name": request.user.first_name or request.user.get_username(),
                "username": request.user.get_username(), "employeeCode": "",
                "department": "当前账号", "role": profile.role,
            })
        payload["people"] = people
        payload["me"] = {"id": request.user.pk, "username": request.user.get_username()}
    return JsonResponse(payload)


@business_view("GET")
def organization(request, profile):
    if profile.role not in (ADMIN_ROLE, Role.RESOURCE, Role.FINANCE):
        return error("当前角色没有组织数据查看权限。", 403)
    return organization_data(request.user, profile)


@business_view("GET")
def project_planning(request, profile, project_id):
    unavailable = revenue_storage_unavailable()
    if unavailable:
        return unavailable
    project = projects_for(request.user, profile).filter(pk=project_id).first()
    if project is None:
        return error("没有该项目的查看权限。", 403)
    closed = FinalAccount.objects.filter(project=project).exists()
    can_read_draft = profile.role in FINAL_DRAFT_ROLES
    draft_details = {}
    if can_read_draft:
        draft = FinalAccountDraft.objects.filter(project=project, withdrawn=False).first()
        budgets = Budget.objects.filter(project=project, frozen=True).order_by("-pk")
        draft_details = {
            "finalDraft": final_draft_data(draft, not restricted_labor_projects([project.pk], profile)),
            "frozenBudgets": [{"id": item.pk, "amount": item.amount, "frozenAt": item.frozen_at,
                               "current": index == 0} for index, item in enumerate(budgets)],
        }
    return JsonResponse({"project": {"id": project.pk, "code": project.code, "contract": project.contract_amount,
        "start": project.starts_on, "end": project.ends_on},
        "milestones": list(ProjectMilestone.objects.filter(project=project, active=True).order_by("due_on", "pk")
            .values("id", "name", "due_on", "amount", "weight", "progress", "evidence")),
        "monthlyPlans": list(ProjectMonthlyPlan.objects.filter(project=project, active=True).order_by("month")
            .values("id", "month", "labor_cost", "direct_cost", "allocated_cost", "actual")),
        "finalDraft": None, **draft_details, "canEdit": can_read_draft and not closed})


@business_view("POST")
@serialize_sqlite_write
def project_planning_action(request, profile, project_id, action):
    unavailable = revenue_storage_unavailable()
    if unavailable:
        return unavailable
    if profile.role not in (Role.FINANCE, ADMIN_ROLE):
        return error("只有财务可维护项目成本计划、里程碑和预决算。", 403)
    project = financial_projects(request.user, profile).filter(pk=project_id).first()
    if project is None:
        return error("项目不在当前财务授权范围内。", 403)
    data = parse(request)
    if data is None:
        return error("请提交有效的 JSON。", 422)
    try:
        with transaction.atomic():
            project = lock_project(project.pk)
            if FinalAccount.objects.select_for_update().filter(project=project).exists():
                return error("项目已最终决算并锁定。", 409)
            if action == "final-draft":
                budget_id = data.get("budget")
                budget = Budget.objects.filter(pk=budget_id, project=project, frozen=True).first() if type(budget_id) is int else None
                if budget is None:
                    return error("请选择该项目有效的冻结预算版本。", 422)
                if project.entries.filter(posted=False, withdrawn=False).exists() or pending_for(project):
                    return error("须先处理全部待审工时和待分摊成本。", 409)
                amount = project.costs.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
                draft, created = FinalAccountDraft.objects.get_or_create(project=project, defaults={
                    "budget": budget, "amount": amount, "note": str(data.get("note", ""))[:255],
                    "created_by": request.user, "updated_by": request.user})
                if not created:
                    draft.budget, draft.amount = budget, amount
                    draft.note = str(data.get("note", ""))[:255]
                    draft.updated_by = request.user
                    draft.withdrawn = False
                    draft.withdrawn_at = None
                    draft.withdrawn_by = None
                    draft.withdraw_reason = ''
                    draft.save()
                record("final_draft", draft, "saved", request.user,
                    {"budget": budget.pk, "amount": amount, "note": draft.note}, project.pk)
                ActionLog.objects.create(actor=request.user, action="final_draft", target=f"project:{project.pk}",
                                         details={"draft": draft.pk, "amount": str(amount)})
                data = final_draft_data(draft, not restricted_labor_projects([project.pk], profile))
                return JsonResponse({**data, "saved": True}, status=201 if created else 200)
            if action == "milestones":
                items = data.get("items")
                if not isinstance(items, list) or len(items) > 120:
                    return error("里程碑列表格式无效。", 422)
                prepared = []
                total_amount = Decimal("0.00")
                total_weight = Decimal("0.0000")
                ids = set()
                for row in items:
                    if not isinstance(row, dict):
                        return error("里程碑行格式无效。", 422)
                    name, evidence = str(row.get("name", "")).strip(), str(row.get("evidence", "")).strip()
                    due_on = parse_date(str(row.get("dueOn", "")))
                    amount = revenue._amount(row.get("amount"))
                    weight = Decimal(str(row.get("weight", "0")))
                    progress = Decimal(str(row.get("progress", "0")))
                    milestone_id = row.get("id")
                    if (not name or len(name) > 120 or len(evidence) > 255 or not due_on
                        or weight < 0 or weight > 100 or progress < 0 or progress > 100):
                        return error("里程碑名称、日期、权重或进度无效。", 422)
                    if project.starts_on and due_on < project.starts_on or project.ends_on and due_on > project.ends_on:
                        return error("里程碑日期必须在项目起止日期内。", 422)
                    if milestone_id:
                        if type(milestone_id) is not int or milestone_id in ids or not ProjectMilestone.objects.filter(pk=milestone_id, project=project, active=True).exists():
                            return error("里程碑编号重复或不属于当前项目。", 422)
                        ids.add(milestone_id)
                    total_amount += amount
                    total_weight += weight
                    prepared.append((milestone_id, name, due_on, amount, weight, progress, evidence))
                if total_amount != project.contract_amount or total_weight not in (Decimal("0"), Decimal("100")):
                    return error("里程碑金额须按分合计等于合同额，权重合计须为 0 或 100。", 422)
                kept = set()
                for milestone_id, name, due_on, amount, weight, progress, evidence in prepared:
                    item = ProjectMilestone.objects.filter(pk=milestone_id, project=project).first() if milestone_id else ProjectMilestone(project=project)
                    item.name, item.due_on, item.amount, item.weight, item.progress, item.evidence = name, due_on, amount, weight, progress, evidence
                    item.active = True
                    item.full_clean()
                    item.save()
                    kept.add(item.pk)
                    record("milestone", item, "saved", request.user,
                        {"name": name, "due_on": due_on, "amount": amount, "weight": weight,
                         "progress": progress, "evidence": evidence}, project.pk)
                for removed in ProjectMilestone.objects.filter(project=project, active=True).exclude(pk__in=kept):
                    removed.active = False
                    removed.save(update_fields=("active",))
                    record("milestone", removed, "deactivated", request.user,
                        {"name": removed.name, "due_on": removed.due_on, "amount": removed.amount,
                         "weight": removed.weight, "progress": removed.progress, "evidence": removed.evidence}, project.pk)
                return JsonResponse({"saved": len(prepared)})
            if action == "monthly-plans":
                items = data.get("items")
                if not isinstance(items, list) or len(items) > 120:
                    return error("月计划列表格式无效。", 422)
                prepared = []
                plan_min, plan_max = monthly.monthly_plan_limits()
                plan_warnings = []
                seen_months = set()
                for row in items:
                    month = parse_date(str(row.get("month", ""))) if isinstance(row, dict) else None
                    if not month or month.day != 1:
                        return error("月份必须使用每月 1 日。", 422)
                    if month in seen_months:
                        return error("月计划不能包含重复月份。", 422)
                    seen_months.add(month)
                    item = ProjectMonthlyPlan.objects.filter(project=project, month=month).first()
                    if item and item.actual:
                        return error("已入账月份计划不可修改。", 409)
                    if project.starts_on and month < project.starts_on.replace(day=1) or project.ends_on and month > project.ends_on.replace(day=1):
                        return error("计划月份必须处于项目执行周期内。", 422)
                    try:
                        components = [Decimal(str(row.get(key, "0"))) for key in ("laborCost", "directCost", "allocatedCost")]
                    except (InvalidOperation, TypeError, ValueError):
                        return error("成本计划金额格式无效。", 422)
                    if any(not amount.is_finite() or amount < 0 or amount != amount.quantize(Decimal("0.01")) for amount in components):
                        return error("月计划金额须为非负两位小数。", 422)
                    total = sum(components, Decimal("0.00"))
                    if plan_min and total < Decimal(str(plan_min)):
                        plan_warnings.append(f"{month:%Y-%m} 合计 {total:.2f} 元低于建议下限 {Decimal(str(plan_min)):.2f} 元")
                    if plan_max and total > Decimal(str(plan_max)):
                        plan_warnings.append(f"{month:%Y-%m} 合计 {total:.2f} 元高于建议上限 {Decimal(str(plan_max)):.2f} 元")
                    prepared.append((item, month, components))
                for item, month, components in prepared:
                    item = item or ProjectMonthlyPlan(project=project, month=month)
                    item.labor_cost, item.direct_cost, item.allocated_cost = components
                    item.active = True
                    item.full_clean()
                    item.save()
                    record("monthly_plan", item, "saved", request.user,
                        {"month": month, "labor_cost": item.labor_cost, "direct_cost": item.direct_cost,
                         "allocated_cost": item.allocated_cost, "active": True}, project.pk)
                keep_months = [month for _, month, _ in prepared]
                removed = ProjectMonthlyPlan.objects.filter(project=project, active=True, actual=False)
                if keep_months:
                    removed = removed.exclude(month__in=keep_months)
                for item in removed:
                    item.active = False
                    item.save(update_fields=("active",))
                    record("monthly_plan", item, "deactivated", request.user,
                        {"month": item.month, "labor_cost": item.labor_cost, "direct_cost": item.direct_cost,
                         "allocated_cost": item.allocated_cost, "active": False}, project.pk)
                return JsonResponse({"saved": len(items), "warnings": plan_warnings,
                                     "limitNote": "月计划金额区间仅作软提醒，已按输入金额保存。"})
            return error("项目计划操作不存在。", 404)
    except (ValueError, InvalidOperation) as exc:
        return error(str(exc), 422)
    except ValidationError as exc:
        return error(" ".join(exc.messages), 422)


@business_view("POST")
@serialize_sqlite_write
@transaction.atomic
def organization_action(request, profile, action):
    data = parse(request)
    if data is None:
        return error("请输入有效的 JSON 数据。")
    if action in ('revoke-department-scope', 'revoke-management-scope'):
        entity = 'department-scope' if action == 'revoke-department-scope' else 'management-scope'
        object_id = data.get('id')
        if type(object_id) is not int or object_id <= 0:
            return error("请选择有效的授权记录。", 422)
        reason = str(data.get('reason') or '撤销授权').strip()[:255]
        return delete_instance(request.user, profile, entity, object_id, reason)
    authorized = profile.role == ADMIN_ROLE or action == 'allocation-rule' and profile.role == Role.FINANCE
    if authorized and (action in ORGANIZATION_NUMBERS or action in ('stage', 'task')) and (not data.get('id') or action == 'staff' and data.get('submissionId')):
        number = {}
        if action in ORGANIZATION_NUMBERS:
            prefix, field = ORGANIZATION_NUMBERS[action]
            model_name, model_field, _ = (SERIES | ORG_SERIES)[prefix]
            number = {'number_field': field, 'number_model': apps.get_model('operations', model_name),
                      'prefix': prefix, 'model_field': model_field}
        scope = f'organization:{action}' if profile.role == ADMIN_ROLE else f'organization:{action}:{scope_company(profile)}'
        return submit(request.user, scope, data,
                      lambda payload: mutate_organization(action, request.user, profile, payload), **number)
    return mutate_organization(action, request.user, profile, data)


@business_view("GET")
def report(request, profile, kind):
    try:
        return report_response(kind, request, profile)
    except DatabaseError as exc:
        # A database migrated only through the legacy pilot level can still open
        # reports while the additive project fields await the approved upgrade.
        if "no such column" in str(exc).lower() or "unknown column" in str(exc).lower():
            return JsonResponse({"kind": kind, "rows": [], "totals": {}, "filtersAvailable": {
                "companies": [], "departments": [], "projects": [], "people": [],
            }, "legacyStorage": True})
        raise


@business_view("GET")
def report_csv(request, profile, kind):
    return report_response(kind, request, profile, as_csv=True)


@business_view("GET")
def forecast_summary(request, profile):
    if profile.role not in forecasts.FORECAST_ROLES:
        return error("当前角色没有预计完工成本权限。", 403)
    unavailable = forecast_storage_unavailable()
    if unavailable:
        return unavailable
    if request.GET.get("person"):
        return error("预计完工成本按项目统计。")
    try:
        filters = parse_filters("project", request, profile)
    except ValueError as exc:
        return error(str(exc))
    return JsonResponse(forecasts.summary(request.user, profile, filters))


@business_view("GET")
def revenue_summary(request, profile):
    if profile.role not in (Role.MANAGEMENT, Role.FINANCE, ADMIN_ROLE):
        return error("当前角色没有公司经营收入权限。", 403)
    unavailable = revenue_storage_unavailable()
    if unavailable:
        return unavailable
    result = revenue.summary(request.user, profile, request.GET)
    if "error" in result:
        return error(result["error"], 400)
    return JsonResponse(result)


@business_view("GET")
def revenue_project(request, profile, project_id):
    unavailable = revenue_storage_unavailable()
    if unavailable:
        return unavailable
    rows = revenue.evidence_rows(request.user, profile, project_id)
    if rows is None:
        return error("项目不在当前授权范围内。", 404)
    return JsonResponse({"evidence": rows})


@business_view("POST")
def revenue_action(request, profile, action):
    unavailable = revenue_storage_unavailable()
    if unavailable:
        return unavailable
    data = parse(request)
    if data is None:
        return error("请提交有效的 JSON 数据。")
    if action == "evidence":
        return revenue.create_evidence(request.user, profile, data)
    if action == "recognize":
        return revenue.recognize(request.user, profile, data)
    if action == "correction":
        return revenue.correct(request.user, profile, data)
    return error("收入操作不存在。", 404)


def revenue_storage_unavailable():
    from .models import FinalAccountDraft, ProjectMilestone, ProjectMonthlyPlan, RevenueCorrection, RevenueEvidence, RevenueRecognition
    required = (FinalAccountDraft, ProjectMilestone, ProjectMonthlyPlan, RevenueCorrection, RevenueEvidence, RevenueRecognition)
    try:
        tables = connection.introspection.table_names()
        available = all(model._meta.db_table in tables for model in required)
        if available:
            columns = {item.name for item in connection.introspection.get_table_description(
                connection.cursor(), Project._meta.db_table)}
            available = {"project_type", "contract_amount", "revenue_method", "starts_on", "ends_on"}.issubset(columns)
    except DatabaseError:
        available = False
    if available:
        return None
    return error("经营收入数据库结构尚未就绪，请先在独立数据库完成 operations.0014 升级。", 503,
                 code="revenue_storage_unavailable")


@business_view("GET")
def forecast_history(request, profile, project_id, version=None):
    if profile.role not in forecasts.FORECAST_ROLES:
        return error("当前角色没有预计完工成本权限。", 403)
    unavailable = forecast_storage_unavailable()
    if unavailable:
        return unavailable
    project = financial_projects(request.user, profile).filter(pk=project_id).first()
    if project is None:
        return error("请选择有预测权限的项目。", 403)
    if version is None:
        return JsonResponse(forecasts.project_history(request.user, profile, project))
    snapshots = forecasts.scoped_snapshots(request.user, profile)
    snapshot = snapshots.filter(project=project, version=version).first()
    if snapshot is None:
        return error("预测版本不存在。", 404)
    return JsonResponse(forecasts.snapshot_detail(snapshot, profile, request.user))


@business_view("POST")
def forecast_capture(request, profile, project_id):
    if profile.role not in forecasts.FORECAST_ROLES:
        return error("当前角色没有预计完工成本权限。", 403)
    unavailable = forecast_storage_unavailable()
    if unavailable:
        return unavailable
    data = parse(request)
    if data is None:
        return error("请输入有效的 JSON 数据。")
    try:
        snapshot, created = forecasts.capture(request.user, profile, project_id, data)
    except PermissionError as exc:
        return error(str(exc), 403)
    except forecasts.ForecastConflict as exc:
        return error(str(exc), 409)
    except ValueError as exc:
        return error(str(exc), 422)
    return JsonResponse(forecasts.snapshot_data(snapshot, profile, request.user), status=201 if created else 200)


@business_view("GET")
def forecast_baseline(request, profile, project_id):
    if profile.role not in forecasts.FORECAST_ROLES:
        return error("当前角色没有预计完工成本权限。", 403)
    unavailable = forecast_storage_unavailable()
    if unavailable:
        return unavailable
    project = financial_projects(request.user, profile).filter(pk=project_id).first()
    if project is None:
        return error("请选择有预测权限的项目。", 403)
    raw_cutoff = request.GET.get("cutoff")
    cutoff = parse_date(raw_cutoff) if raw_cutoff else timezone.localdate()
    if cutoff is None or cutoff.year < 1900 or cutoff > timezone.localdate():
        return error("预测截止日无效。", 422)
    try:
        return JsonResponse(forecasts.forecast_baseline(request.user, profile, project, cutoff))
    except forecasts.ForecastConflict as exc:
        return error(str(exc), 409)


@business_view("GET")
def forecast_comparison(request, profile, project_id):
    if profile.role not in forecasts.FORECAST_ROLES:
        return error("当前角色没有预计完工成本权限。", 403)
    unavailable = forecast_storage_unavailable()
    if unavailable:
        return unavailable
    project = financial_projects(request.user, profile).filter(pk=project_id).first()
    if project is None:
        return error("请选择有预测权限的项目。", 403)
    raw_version = request.GET.get("version")
    if raw_version:
        if not raw_version.isascii() or not raw_version.isdigit():
            return error("预测版本无效。", 422)
        version = int(raw_version)
    else:
        version = None
    try:
        result = forecasts.comparison(request.user, profile, project, version)
    except ValueError as exc:
        return error(str(exc), 404)
    except forecasts.ForecastConflict as exc:
        return error(str(exc), 409)
    return JsonResponse(result)


@business_view("GET")
def forecast_comparison_csv(request, profile, project_id):
    if profile.role not in forecasts.FORECAST_ROLES:
        return error("当前角色没有预计完工成本权限。", 403)
    unavailable = forecast_storage_unavailable()
    if unavailable:
        return unavailable
    project = financial_projects(request.user, profile).filter(pk=project_id).first()
    if project is None:
        return error("请选择有预测权限的项目。", 403)
    raw_version = request.GET.get("version")
    if raw_version:
        if not raw_version.isascii() or not raw_version.isdigit():
            return error("预测版本无效。", 422)
        version = int(raw_version)
    else:
        version = None
    try:
        result = forecasts.comparison(request.user, profile, project, version)
    except ValueError as exc:
        return error(str(exc), 404)
    if result.get("amountsRestricted"):
        return error("当前账号没有查看预测偏差金额的权限。", 403)
    if not result.get("version"):
        return error("该项目暂无预测版本。", 409)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["项目编号", "项目名称", "预测版本", "比较截止日", "月份", "成本类别", "剩余估算",
                     "截止日后已入账", "待入账", "偏差", "执行率(%)"])
    base = [project.code, project.name, result["version"], result["cutoff"]]
    for row in result["rows"]:
        writer.writerow(base + [row["month"], row["label"], row["forecast"], row["actual"],
                               row["pending"], row["variance"], row["execution"] or ""])
    for kind, total in result.get("totalsByKind", {}).items():
        writer.writerow(base + ["合计", forecasts.KIND_LABELS[kind], total["forecast"], total["actual"],
                               total["pending"], total["variance"], total["execution"] or ""])
    summary_data = result.get("summary") or {}
    writer.writerow(base + ["版本汇总", "", summary_data.get("forecastRemaining", ""),
                           summary_data.get("actualAfterCutoff", ""), summary_data.get("pending", ""),
                           summary_data.get("variance", ""), summary_data.get("execution") or ""])
    response = HttpResponse("\ufeff" + output.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="erp-forecast-comparison-{project.pk}.csv"'
    ActionLog.objects.create(actor=request.user, action="export", target="forecast-comparison",
                             details={"project": project.pk, "version": result["version"], "rows": len(result["rows"])})
    return response


@business_view("POST")
def forecast_review(request, profile, project_id, version):
    if profile.role not in forecasts.REVIEW_ROLES:
        return error("只有财务或系统管理员可以复核预计完工成本版本。", 403)
    unavailable = forecast_storage_unavailable()
    if unavailable:
        return unavailable
    data = parse(request)
    if data is None:
        return error("请输入有效的 JSON 数据。")
    try:
        item = forecasts.review(request.user, profile, project_id, version, data)
    except PermissionError as exc:
        return error(str(exc), 403)
    except forecasts.ForecastConflict as exc:
        return error(str(exc), 409)
    except ValueError as exc:
        return error(str(exc), 422)
    return JsonResponse(forecasts.snapshot_detail(item.snapshot, profile, request.user), status=201)


@business_view("POST")
def forecast_variance_note(request, profile, project_id):
    if profile.role not in forecasts.FORECAST_ROLES:
        return error("当前角色没有预测偏差说明权限。", 403)
    unavailable = forecast_storage_unavailable()
    if unavailable:
        return unavailable
    data = parse(request)
    if data is None:
        return error("请输入有效的 JSON 数据。")
    try:
        note = forecasts.record_variance_note(request.user, profile, project_id, data)
    except PermissionError as exc:
        return error(str(exc), 403)
    except ValueError as exc:
        return error(str(exc), 422)
    return JsonResponse({"id": note.pk, "month": note.month.isoformat()[:7], "kind": note.kind,
                         "reason": note.reason, "updatedAt": note.updated_at}, status=201)


def forecast_storage_unavailable():
    try:
        available = CompletionForecast._meta.db_table in connection.introspection.table_names()
    except DatabaseError:
        available = False
    if available:
        return None
    return error("预计完工成本数据库结构尚未就绪，请联系管理员完成已批准的数据库升级。", 503,
                 code="forecast_storage_unavailable")


@business_view("GET")
def system(request, profile):
    if profile.role != ADMIN_ROLE:
        return error("只有系统管理员可以查看系统配置和操作日志。", 403)
    users = get_user_model().objects.select_related("erp_profile").order_by("username")
    logs = ActionLog.objects.select_related("actor").order_by("-pk")
    action = request.GET.get("action", "")[:40]
    target = request.GET.get("target", "")[:80]
    before = request.GET.get("before", "")
    if action:
        logs = logs.filter(action=action)
    if target:
        logs = logs.filter(target__icontains=target)
    if before:
        if not before.isascii() or not before.isdigit() or len(before) > 18:
            return error("日志页码无效。", 422)
        logs = logs.filter(pk__lt=int(before))
    page = list(logs[:101])
    from .remediation import missing_rates, suspicious_test_projects
    return JsonResponse({
        "users": [{"id": user.pk, "username": user.get_username(), "name": user.first_name or user.get_username(),
                   "active": user.is_active, "staff": user.is_staff, "superuser": user.is_superuser,
                   "role": user.erp_profile.role if hasattr(user, "erp_profile") else "",
                   "company": user.erp_profile.company.name if hasattr(user, "erp_profile") and user.erp_profile.company_id else ""}
                  for user in users],
        "logs": [{"id": item.pk, "actor": item.actor.first_name or item.actor.get_username(),
                  "action": item.action, "target": item.target, "details": item.details,
                  "createdAt": item.created_at} for item in page[:100]],
        "nextLogPage": page[99].pk if len(page) > 100 else None,
        "reports": [{"id": kind, "name": definition[0], "roles": sorted(definition[1])}
                    for kind, definition in REPORTS.items()],
        "roles": [{"id": role, "name": label} for role, label in Role.choices],
        "menus": [{"id": key, "name": label, "roles": [role for role, keys in ROLE_MENUS.items() if key in keys]}
                  for key, label in (("home", "工作台"), ("organization", "组织管理"), ("projects", "项目管理"),
                    ("budgets", "预算管理"), ("timesheets", "工时与费用"), ("costs", "财务核算"),
                    ("reports", "财务报表"), ("system", "系统管理"), ("monthly", "月度项目工作"))],
        "operations": [{"id": action, "roles": [*roles, ADMIN_ROLE]} for action, roles in OPERATIONS.items()],
        "approval": {"projectLine": "项目负责人按发生日有效项目分派审批",
                     "delegateLine": "有效期内的代理人可承担项目线审批",
                     "delegateEnabled": project_delegate_review_enabled(),
                     "departmentLine": "发生日主部门的授权部门负责人独立审批",
                     "selfReviewForbidden": True, "bothLinesRequired": True},
        "parameters": list(SystemParameter.objects.values("key", "label", "value", "updated_at")),
        "budgetWarningPercent": budget_warning_percent(),
        "monthlyMarginPercent": rule.value if (rule := monthly.margin_rule()) else None,
        "dailyMinutesLimit": daily_minutes_limit(),
        "monthlyPlanMin": monthly.monthly_plan_limits()[0],
        "monthlyPlanMax": monthly.monthly_plan_limits()[1],
        "testDataWarnings": [{"id": item.pk, "code": item.code, "name": item.name}
                             for item in suspicious_test_projects()],
        "missingRateStaff": missing_rates(),
        "dictionary": {"stages": list(forms.STAGES), "projectStages": list(
            ProjectStage.objects.values("id", "name", "company_id", "project_id", "active")),
            "expenseCategories": list(ExpenseCategory.objects.values(
                "id", "company_id", "code", "name", "active"))},
        "storage": {"database": "MySQL" if settings.DATABASES["default"]["ENGINE"].endswith("mysql") else "SQLite",
                    "timezone": settings.TIME_ZONE, "language": settings.LANGUAGE_CODE},
    })


def event(user, action, target, details=None):
    ActionLog.objects.create(actor=user, action=action, target=target, details=details or {})


@business_view("GET")
def history(request, profile, kind, source_id, version_id=None):
    user = request.user
    if kind not in {"entry", "project", "budget", "cost", "allocation", "allocation_rule", "final", "rate",
                    "milestone", "monthly_plan", "final_draft"}:
        return error("版本类型不存在。", 404)
    admin = profile.role == ADMIN_ROLE
    project_id = None
    if kind == "rate":
        if not visible_rates(user, profile).filter(pk=source_id).exists():
            return error("没有该费率的查看权限。", 403)
    elif kind in ("allocation", "allocation_rule"):
        if profile.role not in (Role.FINANCE, ADMIN_ROLE):
            return error("当前角色不能查看分摊批次。", 403)
        rows = (Allocation.objects.all() if kind == "allocation" else AllocationRule.objects.all())
        if not admin:
            company = scope_company(profile)
            company_field = "company_id" if kind == "allocation" else "department__company_id"
            rows = rows.filter(**{company_field: company}) if company else rows.none()
        if not rows.filter(pk=source_id).exists():
            return error("没有该分摊记录的查看权限。", 403)
    else:
        allowed = {
            "entry": ENTRY_ROLES,
            "project": ENTRY_ROLES,
            "budget": (Role.LEAD, Role.FINANCE),
            "cost": (Role.LEAD, Role.FINANCE),
            "final": (Role.LEAD, Role.FINANCE),
            "milestone": (Role.LEAD, Role.FINANCE),
            "monthly_plan": (Role.FINANCE,),
            "final_draft": FINAL_DRAFT_ROLES,
        }
        if profile.role not in (*allowed[kind], ADMIN_ROLE):
            return error("当前角色不能查看此类版本。", 403)
        if kind == "entry":
            entry_posted = entries_for(user, profile).filter(pk=source_id).values_list("posted", flat=True).first()
            if entry_posted is None:
                return error("没有该投入记录的查看权限。", 403)
        else:
            project_id = FinancialVersion.objects.filter(kind=kind, source_id=source_id).values_list(
                "project_id", flat=True).first()
            projects = projects_for(user, profile) if kind in ("project", "milestone") else financial_projects(user, profile)
            if project_id is None or not projects.filter(pk=project_id).exists():
                return error("没有该项目版本的查看权限。", 403)

    versions = FinancialVersion.objects.filter(kind=kind, source_id=source_id).order_by("-number")
    if version_id is not None:
        versions = versions.filter(pk=version_id)
    rows = list(versions.values("id", "number", "action", "actor", "payload", "created_at"))
    can_view_rate = allows_rates(profile)
    can_view_person_amount = allows_person_amounts(profile)
    hide_hours = restricts_labor_hours(profile)
    final_restricted = kind in ("final", "final_draft") and (
        (profile.role == Role.LEAD and not can_view_person_amount) or restricted_labor_projects([project_id], profile)
    )
    for row in rows:
        payload = row["payload"]
        if not can_view_rate:
            for key in ("rate", "rate_id", "rate_version", "rate_version_id"):
                payload.pop(key, None)
            if "basis" in payload:
                for key in ("rate", "rate_id", "rate_reference", "rate_version_id"):
                    payload["basis"].pop(key, None)
        if not can_view_person_amount:
            payload.pop("basis", None)
            if kind == "cost" and (payload.get("kind") or payload.get("category")) != "allocated":
                payload.pop("amount", None)
                payload.pop("person_id", None)
            if kind == "final":
                for cost_row in payload.get("costs", []):
                    cost_row.pop("amount", None)
            own_entry = (payload.get("author") or {}).get("id") == user.pk
            if kind == "entry" and not own_entry:
                payload.pop("expense", None)
        if final_restricted:
            for key in ("amount", "difference"):
                payload.pop(key, None)
        if kind == "entry" and entry_posted and hide_hours:
            for key in ("minutes", "imported_hours"):
                payload.pop(key, None)
        if kind == "cost" and hide_hours and payload.get("basis", {}).get("rule") == Allocation.HOURS:
            payload.pop("basis")
        if kind == "allocation" and (
            (not can_view_person_amount and payload.get("rule", "").startswith("department_"))
            or (hide_hours and payload.get("rule", "").startswith("hours_"))
        ):
            for key in ("inputs", "weights"):
                payload.pop(key, None)
            for beneficiary in payload.get("beneficiaries", []):
                beneficiary.pop("weight", None)
                beneficiary.pop("rounding_cent", None)
        if kind == "project" and not financial_projects(user, profile).filter(pk=source_id).exists():
            row["actor"] = None
            row["payload"] = {key: payload[key] for key in ("id", "code", "name", "department", "phase",
                              "ownership_confirmed", "description") if key in payload}
    if not rows:
        return error("没有可查看的历史版本。", 404)
    return JsonResponse({"versions": rows})


def valid_entry_dimensions(project, values):
    catalog = project_catalog(project)
    if values["stage"] not in catalog["stages"]:
        return "请选择已配置的项目阶段。"
    task_names = [item["name"] for item in catalog["tasks"] if item["stage__name"] == values["stage"]]
    if task_names and values["task"] not in task_names:
        return "请选择该阶段已配置的任务。"
    if values["expense"]:
        categories = catalog["expenseCategories"]
        code = values["expense_category"]
        matching = next((item["code"] for item in categories if code in (item["name"], item["code"])), None)
        if categories and matching is None:
            return "请选择本公司已配置的费用类别。"
        values["expense_category"] = matching or "未分类"
    else:
        values["expense_category"] = ""
    return None


@business_view("POST")
@serialize_sqlite_write
@transaction.atomic
def change(request, profile, action):
    user = request.user
    admin = profile.role == ADMIN_ROLE
    data = parse(request)
    if data is None:
        return error("请输入有效的 JSON 数据。")
    if action not in OPERATIONS:
        return error("操作不存在。", 404)
    if not admin and profile.role not in OPERATIONS[action]:
        return error("当前角色没有操作权限。", 403)
    if action in ('allocate', 'budget', 'revise-budget', 'entry'):
        number = {'number_field': 'reference', 'number_model': Allocation, 'prefix': 'ALLOC'} if action == 'allocate' else {}
        scope = f'{profile.role}:{scope_company(profile)}:{action}'
        return submit(user, scope, data, lambda payload: change_record(user, profile, action, payload), **number)
    return change_record(user, profile, action, data)


def change_record(user, profile, action, data):
    admin = profile.role == ADMIN_ROLE
    if action == "allocate":
        form = forms.AllocationForm(data)
        if not form.is_valid():
            return error("请检查填写内容。", 422, fields=dict(form.errors))
        try:
            with transaction.atomic():
                return allocate(user, profile, form.cleaned_data)
        except ValueError as exc:
            return error(str(exc), 422)
        except PermissionError as exc:
            return error(str(exc), 403)
        except IntegrityError:
            return error("分摊单号已被使用。", 409)

    project_id = data.get("project")
    if type(project_id) is not int or project_id <= 0:
        return error("请选择项目。")
    if action in ("review", "revise", "coordinate", "confirm-entry", "post"):
        project_allowed = entries_for(user, profile).filter(pk=data.get("id") if type(data.get("id")) is int else None,
                                                           project_id=project_id).exists()
        if action == "post" and not admin:
            project_allowed = project_allowed and financial_projects(user, profile).filter(pk=project_id).exists()
    else:
        project_allowed = projects_for(user, profile).filter(pk=project_id).exists()
    if not project_allowed:
        return error("请选择项目。", 403)
    project = lock_project(project_id)
    if FinalAccount.objects.select_for_update().filter(project=project).exists():
        return error("项目已决算并锁定，不能直接修改。", 409)
    if project.archived and action in ("budget", "entry"):
        return error("已归档项目不能新增预算和投入。", 409)

    item = None
    proxy_entry = False
    if action in ("edit-budget", "revise-budget", "freeze", "return-budget", "revise", "review", "coordinate", "confirm-entry", "post"):
        pk = data.get("id")
        if type(pk) is not int or pk <= 0:
            return error("请选择记录。")
        model = Budget if action in ("edit-budget", "revise-budget", "freeze", "return-budget") else Entry
        item = model.objects.filter(pk=pk, project=project).first()
        if item is None:
            return error("记录不存在。", 404)

    if action in ("edit-budget", "revise-budget", "freeze", "return-budget"):
        if item.withdrawn:
            return error("该预算草稿已撤回，不能继续编辑或审核。", 409)
        has_lines = item.lines.exists()
        if has_lines and action in ("edit-budget", "revise-budget"):
            return error("请在月度项目工作中编辑或修订这份预算。", 409)
        if has_lines:
            _, draft, _ = monthly.budget_state(project)
            author_version = latest("budget", item.pk)
            if (draft != item or not author_version or author_version.action != "monthly_submitted"
                    or type(data.get("version")) is not int or data["version"] != author_version.pk):
                return error("只可审核当前已提交版本，请刷新月度项目工作。", 409)
        elif action == "freeze" and project.budgets.filter(frozen=True, lines__isnull=False).exists():
            return error("请在月度项目工作中提交和冻结完整的预算版本。", 409)

    form_class = {"budget": forms.BudgetForm, "edit-budget": forms.BudgetForm,
                  "revise-budget": forms.BudgetForm, "entry": forms.EntryForm, "revise": forms.EntryForm,
                  "return-budget": forms.ResourceNoteForm, "review": forms.ReviewForm,
                  "coordinate": forms.ResourceNoteForm, "post": forms.PostForm}.get(action)
    values = {}
    if form_class:
        form = form_class(data)
        if not form.is_valid():
            return error("请检查填写内容。", 422, fields=dict(form.errors))
        values = form.cleaned_data

    if action == "budget":
        if not project.ownership_confirmed or not project.company_id or not project.owner_department_id:
            return error("请先确认项目公司和主责部门。", 409)
        if not admin and ProjectAssignment.LEAD not in project_roles(user, project, timezone.localdate()):
            return error("只有有效期内的项目负责人可编制本项目预算。", 403)
        baseline = project.budgets.filter(frozen=True).order_by("-pk").first()
        item = Budget.objects.create(project=project, adjusts=baseline, **values)
    elif action == "revise-budget":
        if not project.ownership_confirmed or not project.company_id or not project.owner_department_id:
            return error("请先确认项目公司和主责部门。", 409)
        if not admin and ProjectAssignment.LEAD not in project_roles(user, project, timezone.localdate()):
            return error("只有有效期内的项目负责人可修订预算。", 403)
        if (item.withdrawn or (not item.frozen and not item.returned_reason)
                or project.budgets.filter(frozen=True, pk__gt=item.pk).exists()):
            return error("只能从当前冻结基线或未被替代的退回版本修订预算。", 409)
        baseline = project.budgets.filter(frozen=True).order_by("-pk").first()
        item = Budget.objects.create(project=project, adjusts=baseline, revises=item, **values)
    elif action == "edit-budget":
        if item.frozen or item.returned_reason or project.budgets.filter(frozen=True, pk__gt=item.pk).exists():
            return error("只能编辑尚未处理的预算草稿。", 409)
        if not admin and ProjectAssignment.LEAD not in project_roles(user, project, timezone.localdate()):
            return error("只有有效期内的项目负责人可编辑预算。", 403)
        original = FinancialVersion.objects.filter(kind="budget", source_id=item.pk,
            action__in=("budget", "revision_draft")).order_by("-number").first()
        if not admin and (not original or (original.actor or {}).get("id") != user.pk):
            return error("只能编辑本人编制的预算草稿。", 403)
        item.amount = values["amount"]
        item.note = values["note"]
        item.save(update_fields=("amount", "note"))
    elif action in ("freeze", "return-budget"):
        if item.frozen or item.returned_reason or project.budgets.filter(frozen=True, pk__gt=item.pk).exists():
            return error("此版本已处理或已被更新的冻结版本替代。", 409)
        author_version = FinancialVersion.objects.filter(kind="budget", source_id=item.pk,
            action__in=("budget", "revision_draft", "updated")).order_by("-number").first()
        if author_version and (author_version.actor or {}).get("id") == user.pk:
            return error("预算编制人不能审核本人编制的版本。", 403)
        if action == "freeze":
            item.frozen = True
            item.frozen_at = timezone.now()
            baseline = project.budgets.filter(frozen=True).order_by("-pk").first()
            item.adjusts = baseline
            item.save(update_fields=("frozen", "frozen_at", "adjusts"))
        else:
            item.returned_reason = values["note"]
            item.save(update_fields=("returned_reason",))
    elif action in ("entry", "revise"):
        if not project.ownership_confirmed or not project.company_id or not project.owner_department_id:
            return error("请先确认项目公司和主责部门。", 409)
        if item and item.withdrawn:
            return error("该投入草稿已撤回，不能继续修改。", 409)
        if item and ((not admin and item.author_id != user.pk) or item.posted or
                     Review.RETURNED not in (item.project_review, item.resource_review)):
            return error("只能修改本人被退回且未入账的记录。", 403)
        author = item.author if item else user
        raw_author = data.get("author") if action == "entry" and item is None else None
        if raw_author is not None:
            if type(raw_author) is not int or raw_author <= 0:
                return error("所选人员无效。", 422)
            if raw_author != user.pk:
                if not user.is_superuser:
                    return error("只有系统管理员可以代员工填报投入。", 403)
                candidate = get_user_model().objects.filter(pk=raw_author, is_active=True).first()
                candidate_profile = getattr(candidate, "erp_profile", None)
                if candidate is None or candidate_profile is None or not candidate_profile.active:
                    return error("所选人员不存在或已停用。", 422)
                author = candidate
                proxy_entry = True
        if not (admin or proxy_entry) and not project_roles(author, project, values["day"]) & {
            ProjectAssignment.MEMBER, ProjectAssignment.LEAD,
        }:
            return error("只有发生日有效的项目负责人或已分派成员可填报。", 403)
        dimension_error = valid_entry_dimensions(project, values)
        if dimension_error:
            return error(dimension_error, 422)
        get_user_model().objects.select_for_update().get(pk=author.pk)
        used = Entry.objects.filter(author=author, day=values["day"], withdrawn=False).exclude(pk=item.pk if item else None)
        used_minutes = sum(entry_minutes(minutes, imported) for minutes, imported in used.values_list("minutes", "imported_hours"))
        limit_error = daily_limit_error(used_minutes, Decimal(values["minutes"]))
        if limit_error:
            return error(limit_error, 422)
        department = effective_department(author, values["day"])
        if not department or department.company_id != project.company_id:
            return error("发生日须有与项目同公司的有效主部门任职。", 422)
        values.update(department_at_occurrence=department, department_snapshot=department.name,
                      ownership_confirmed=True)
        if item is None:
            item = Entry.objects.create(project=project, author=author, **values)
        else:
            values.update(project_review=Review.PENDING, resource_review=Review.PENDING, imported_hours=None)
            for key, value in values.items():
                setattr(item, key, value)
            item.save(update_fields=list(values))
    elif action == "review":
        _, prior = entry_review_logs([item]).get(f"entry:{item.pk}", ([], []))
        lines = review_lines(item, user, profile, prior)
        if not lines:
            return error("须由未参与该审核的授权人员处理，填报人不能自审。", 403)
        line = data.get("line") or lines[0]
        if line not in lines:
            return error("请选择可处理的审核线。", 422)
        if values["decision"] == Review.APPROVED:
            get_user_model().objects.select_for_update().get(pk=item.author_id)
            limit_error = daily_limit_error(entry_day_total(item.author_id, item.day), Decimal(0))
            if limit_error:
                return error("该人员当日累计工时不满足上限，请退回并调整后再审核。" + limit_error, 422)
        setattr(item, line, values["decision"])
        item.save(update_fields=[line])
        values["line"] = line
    elif action == "confirm-entry":
        if item.posted or item.ownership_confirmed:
            return error("只能确认未入账的待确认投入。", 409)
        get_user_model().objects.select_for_update().get(pk=item.author_id)
        department = effective_department(item.author, item.day)
        if not project.ownership_confirmed or not department or department.company_id != project.company_id:
            return error("请先确认项目主责部门和员工发生日同公司的主部门任职。", 422)
        item.department_at_occurrence = department
        item.department_snapshot = department.name
        item.ownership_confirmed = True
        item.save(update_fields=("department_at_occurrence", "department_snapshot", "ownership_confirmed"))
    elif action == "coordinate":
        if item.author_id == user.pk or item.posted:
            return error("只能协调其他人员尚未入账的投入。", 403)
        if not admin and item.department_at_occurrence_id not in review_departments(profile):
            return error("当前账号没有该人员发生日主部门的协调权限。", 403)
        item.resource_note = values["note"]
        item.save(update_fields=["resource_note"])
    elif action == "post":
        if item.posted or not approved(item) or not item.ownership_confirmed:
            return error("仅双审通过且未入账的投入可以核算。", 409)
        get_user_model().objects.select_for_update().get(pk=item.author_id)
        limit_error = daily_limit_error(entry_day_total(item.author_id, item.day), Decimal(0))
        if limit_error:
            return error("该人员当日累计工时超过上限，暂不能入账；请先调整或退回相关记录。" + limit_error, 422)
        rate = None
        has_time = bool(item.imported_hours or item.minutes)
        if has_time:
            rates = applicable_staff_rates(item.author, item.day, project.company_id,
                                          item.department_at_occurrence.company_id if item.department_at_occurrence_id else None)
            if len(rates) > 1:
                return error("发生日存在重叠费率，请先由有权限的人员核对。", 422)
            rate = rates[0] if rates else None
            if rate is None:
                return error("请先维护该员工在发生日有效的小时费率。", 422)
            if values["rate"] is not None:
                if not allows_rates(profile):
                    return error("当前角色无权核对费率数值。", 403)
                if values["rate"] != rate.hourly_rate:
                    return error("入账费率必须与发生日有效费率一致。", 422)
        hours = entry_minutes(item.minutes, item.imported_hours) / 60
        labor = money(rate.hourly_rate * hours) if rate else 0
        if labor >= 10 ** 12:
            return error("计算金额超出系统上限。", 422)
        approved_version = latest("entry", item.pk)
        item.posted = True
        item.save(update_fields=["posted"])
        posted_version = track_entry(item, action, user, rate=rate.hourly_rate if rate else None,
                                     rate_id=rate.pk if rate else None,
                                     approved_version_id=approved_version.pk if approved_version else None)
        for kind, amount in (("labor", labor), ("expense", item.expense)):
            if amount or kind == "labor" and has_time:
                cost = Cost.objects.create(project=project, entry=item, kind=kind, amount=amount,
                    person=item.author, department=item.department_at_occurrence, company_id=project.company_id,
                    occurred_on=item.day,
                    source_version=posted_version)
                track_cost(cost, user, posted_version,
                           rule="minutes_rate_v1" if kind == "labor" else "entry_expense_v1")
    else:
        frozen = Budget.objects.filter(project=project, frozen=True).order_by("-pk").first()
        if (not project.ownership_confirmed or not frozen or project.entries.filter(posted=False, withdrawn=False).exists()
                or pending_for(project)):
            return error("需确认项目归属、冻结预算并处理全部待审投入和部门待分摊成本后才可决算。", 409)
        draft = FinalAccountDraft.objects.select_for_update().filter(project=project, withdrawn=False).select_related("budget").first()
        current_cost = project.costs.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        if draft is None:
            return error("请先保存项目决算预填写，再进行最终确认。", 409)
        if draft.budget_id != frozen.pk or draft.amount != current_cost:
            return error("成本或冻结预算已变化，请重新保存决算预填写。", 409)
        item = FinalAccount.objects.create(project=project, budget=frozen, amount=draft.amount, locked=True)
        budget_version = latest("budget", frozen.pk)
        costs = list(project.costs.order_by("pk").values("id", "kind", "amount"))
        refs = latest_refs("cost", [row["id"] for row in costs])
        for cost in costs:
            cost["version_id"] = refs.get(cost["id"])
        record("final", item, action, user, {
            "project": project_data(project), "budget_id": frozen.pk,
            "budget_version_id": budget_version.pk if budget_version else None, "budget_amount": frozen.amount,
            "amount": item.amount, "difference": item.amount - frozen.amount, "confirmed_at": item.confirmed_at,
            "draft_id": draft.pk, "draft_note": draft.note, "costs": costs,
            "rule": "posted_costs_at_confirmation_v1", "locked": item.locked,
        }, project.pk)

    if action in ("budget", "freeze", "return-budget", "revise-budget", "edit-budget"):
        version_action = {"revise-budget": "revision_draft", "edit-budget": "updated"}.get(action, action)
        track_budget(item, version_action, user)
    elif action in ("entry", "revise", "review", "coordinate", "confirm-entry"):
        track_entry(item, action, user, review=values if action == "review" else None)

    details = values if action in ("review", "coordinate", "return-budget") else (
        {"rate_id": rate.pk} if action == "post" and rate else {}
    )
    if proxy_entry:
        details = {**details, "onBehalfOf": author.pk, "onBehalfOfName": author.first_name or author.get_username()}
    entry_actions = ("review", "revise", "post", "coordinate", "confirm-entry")
    target = f"entry:{item.pk}" if action in entry_actions else f"{action}:{item.pk}"
    event(user, action, target, details)
    return JsonResponse({"id": item.pk})
