import calendar
import csv
import io
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_date

from .allocation import pending_for
from .models import ActionLog, Allocation, Budget, Cost, Department, ExpenseCategory, FinalAccount, Project, Role
from .services import (
    ADMIN_ROLE, allows_person_amounts, authorized_departments, budget_warning_percent,
    can_publish_project_actual, entries_for,
    entry_minutes, entry_review_logs, financial_projects, projects_for, restricted_labor_projects,
    restricts_labor_hours, scope_company,
)


REPORTS = {
    "company": ("公司综合", {Role.FINANCE, Role.MANAGEMENT, ADMIN_ROLE}),
    "department": ("部门成本", {Role.RESOURCE, Role.FINANCE, Role.MANAGEMENT, ADMIN_ROLE}),
    "project": ("项目成本", {Role.LEAD, Role.FINANCE, Role.MANAGEMENT, ADMIN_ROLE}),
    "budget": ("预算执行", {Role.LEAD, Role.FINANCE, Role.MANAGEMENT, ADMIN_ROLE}),
    "person": ("人员工时成本", {Role.MEMBER, Role.LEAD, Role.RESOURCE, Role.FINANCE, ADMIN_ROLE}),
    "expense": ("费用统计", {Role.LEAD, Role.FINANCE, ADMIN_ROLE}),
    "allocation": ("分摊明细", {Role.FINANCE, ADMIN_ROLE}),
    "final": ("项目决算", {Role.LEAD, Role.FINANCE, Role.MANAGEMENT, ADMIN_ROLE}),
}

MONEY_ROLES = {Role.LEAD, Role.FINANCE, Role.MANAGEMENT, ADMIN_ROLE}


def decimal_text(value):
    return format(value or Decimal("0.00"), ".2f")


def parse_filters(kind, request, profile):
    query = request.GET
    filters = {}
    for key in ("company", "department", "project", "person", "year", "month", "quarter"):
        value = query.get(key)
        if value:
            if not value.isascii() or not value.isdigit() or len(value) > 18 or int(value) <= 0:
                raise ValueError(f"{key}筛选值无效。")
            filters[key] = int(value)
    start = parse_date(query.get("from", "")) if query.get("from") else None
    end = parse_date(query.get("to", "")) if query.get("to") else None
    if query.get("from") and start is None or query.get("to") and end is None:
        raise ValueError("期间筛选日期无效。")
    if filters.get("year") and not 1900 <= filters["year"] <= 9999:
        raise ValueError("年份筛选无效。")
    if filters.get("quarter") and filters["quarter"] not in (1, 2, 3, 4):
        raise ValueError("季度必须为 1 到 4。")
    if filters.get("month") and filters["month"] not in range(1, 13):
        raise ValueError("月份筛选必须为 1 到 12。")
    if (filters.get("quarter") or filters.get("month")) and not filters.get("year"):
        raise ValueError("月份或季度筛选需要同时选择年份。")
    if filters.get("quarter") and filters.get("month"):
        raise ValueError("月份和季度筛选不能同时选择。")
    if filters.get("year"):
        if filters.get("month"):
            month = filters["month"]
            period_start = date(filters["year"], month, 1)
            period_end = date(filters["year"], month, calendar.monthrange(filters["year"], month)[1])
            start = period_start if not start or start < period_start else start
            end = period_end if not end or end > period_end else end
        elif filters.get("quarter"):
            month = (filters["quarter"] - 1) * 3 + 1
            period_start = date(filters["year"], month, 1)
            period_end = date(filters["year"], month + 2, calendar.monthrange(filters["year"], month + 2)[1])
            start = period_start if not start or start < period_start else start
            end = period_end if not end or end > period_end else end
        else:
            year_start, year_end = date(filters["year"], 1, 1), date(filters["year"], 12, 31)
            start = year_start if not start or start < year_start else start
            end = year_end if not end or end > year_end else end
    if start and end and start > end:
        raise ValueError("期间开始日期必须早于或等于结束日期。")
    filters["from"] = start
    filters["to"] = end
    if profile.role == Role.MEMBER and filters.get("person", request.user.pk) != request.user.pk:
        raise PermissionError("只能查看本人工时。")
    if "person" in filters:
        if profile.role == Role.MANAGEMENT or kind != "person" and not allows_person_amounts(profile):
            raise PermissionError("当前账号没有按人员筛选该报表的权限。")
        if kind in ("allocation", "budget", "final"):
            raise ValueError("该报表按项目或批次核算，不适用人员筛选。")
    return filters


def report_projects(kind, user, profile):
    if kind in ("person", "department") and profile.role in (Role.MEMBER, Role.RESOURCE, Role.LEAD):
        projects = projects_for(user, profile)
        if kind == "person":
            return Project.objects.filter(Q(pk__in=projects.values("pk")) | Q(costs__person=user)).distinct()
        return projects
    return financial_projects(user, profile)


def accessible_projects(kind, projects, profile, filters):
    if "company" in filters:
        projects = projects.filter(company_id=filters["company"])
    if "project" in filters:
        projects = projects.filter(pk=filters["project"])
    if "department" in filters:
        department_id = filters["department"]
        if profile.role == Role.RESOURCE and department_id not in authorized_departments(profile):
            raise PermissionError("当前角色没有该部门的查看权限。")
        if kind in ("budget", "final"):
            projects = projects.filter(owner_department_id=department_id)
        elif kind in ("company", "project"):
            projects = projects.filter(Q(owner_department_id=department_id) |
                                       Q(costs__department_id=department_id)).distinct()
    return projects


def scoped_costs(kind, user, profile, projects, filters):
    costs = Cost.objects.filter(project_id__in=projects.values("pk")).select_related(
        "project__company", "project__owner_department", "department", "person", "entry", "allocation", "source_version"
    ).order_by("occurred_on", "project_id", "pk")
    if profile.role == Role.MEMBER:
        costs = costs.filter(person=user, kind="labor")
    elif profile.role == Role.RESOURCE:
        costs = costs.filter(department_id__in=authorized_departments(profile))
    elif kind == "person" and profile.role == Role.LEAD:
        costs = costs.filter(Q(person=user) | Q(project_id__in=financial_projects(user, profile).values("pk")))
    if "department" in filters and kind not in ("budget", "final", "allocation"):
        costs = costs.filter(department_id=filters["department"])
    if "person" in filters:
        costs = costs.filter(person_id=filters["person"])
    if filters.get("from") and kind != "final":
        costs = costs.filter(occurred_on__gte=filters["from"])
    if filters.get("to") and kind != "final":
        costs = costs.filter(occurred_on__lte=filters["to"])
    return costs


def cost_source(cost, show_money, show_people, approvals, entry_ids, account):
    source = {
        "costId": cost.pk, "projectId": cost.project_id, "kind": cost.kind,
        "entryId": cost.entry_id, "allocationId": cost.allocation_id,
        "occurredOn": cost.occurred_on, "postedAt": cost.posted_at,
        "sourceVersionId": cost.source_version_id, "departmentId": cost.department_id,
        "department": (cost.entry.department_snapshot if cost.entry_id else
                       cost.department.name if cost.department_id else "待确认归属"),
        "ownershipConfirmed": bool(cost.department_id and not cost.department.legacy),
        "canViewEntry": cost.entry_id in entry_ids,
        "canViewAllocation": bool(cost.allocation_id and account),
    }
    if show_money or cost.kind == "allocated":
        source["amount"] = decimal_text(cost.amount)
    if show_people and cost.person_id:
        source["personId"] = cost.person_id
        source["person"] = cost.person.first_name or cost.person.get_username()
    if cost.entry_id:
        source["projectReview"] = cost.entry.get_project_review_display()
        source["departmentReview"] = cost.entry.get_resource_review_display()
        if cost.entry_id in entry_ids:
            source["approvals"] = approvals.get(f"entry:{cost.entry_id}", ([], []))[0]
    return source


def build_report(kind, request, profile):
    if kind not in REPORTS:
        return None, ("报表类型不存在。", 404)
    title, allowed = REPORTS[kind]
    if profile.role not in allowed:
        return None, ("当前角色没有该报表权限。", 403)
    try:
        filters = parse_filters(kind, request, profile)
        all_projects = report_projects(kind, request.user, profile).filter(archived=False)
        projects = accessible_projects(kind, all_projects, profile, filters)
    except ValueError as exc:
        return None, (str(exc), 400)
    except PermissionError as exc:
        return None, (str(exc), 403)

    show_person_amounts = allows_person_amounts(profile)
    show_money = profile.role in MONEY_ROLES or show_person_amounts
    restricted_lead = profile.role == Role.LEAD and not show_person_amounts
    show_people = profile.role != Role.MANAGEMENT
    can_view_sources = show_people and (profile.role != Role.RESOURCE or kind == "person")
    account = profile.role in (Role.FINANCE, ADMIN_ROLE)
    base_costs = scoped_costs(kind, request.user, profile, all_projects, {})
    costs = list(scoped_costs(kind, request.user, profile, projects, filters))
    entry_ids = set(entries_for(request.user, profile).filter(pk__in={cost.entry_id for cost in costs if cost.entry_id})
                    .values_list("pk", flat=True)) if can_view_sources else set()
    approvals = entry_review_logs([cost.entry for cost in costs if cost.entry_id in entry_ids])
    project_rows = {project.pk: project for project in projects.select_related("company", "owner_department", "lead")}
    project_ids = list(project_rows)
    cost_groups = defaultdict(list)
    restricted_projects = restricted_labor_projects(project_ids, profile) if show_money and kind in (
        "company", "department", "project", "budget", "final",
    ) else set()
    totals = defaultdict(lambda: {"labor": Decimal("0.00"), "expense": Decimal("0.00"), "allocated": Decimal("0.00")})
    for cost in costs:
        cost_groups[cost.project_id].append(cost)
        totals[cost.project_id][cost.kind] += cost.amount

    def project_cost(project_id):
        return sum(totals[project_id].values(), Decimal("0.00"))

    def amount(value):
        return decimal_text(value) if show_money else None

    def sources(records):
        if not can_view_sources:
            return []
        return [cost_source(item, show_person_amounts, show_people, approvals, entry_ids, account) for item in records]

    rows = []
    if kind == "company":
        grouped = defaultdict(list)
        for project_id, project in project_rows.items():
            grouped[(project.company_id, project.company.name if project.company_id else "待确认公司")].append(project_id)
        frozen_budgets = latest_frozen_map(project_ids, filters.get("to"))
        for (company_id, company_name), ids in grouped.items():
            company_costs = [cost for project_id in ids for cost in cost_groups[project_id]]
            company_budget = sum((frozen_budgets[pk].amount for pk in ids if pk in frozen_budgets), Decimal("0.00"))
            restricted = bool(restricted_projects.intersection(ids))
            rows.append({"id": company_id or "legacy", "company": company_name, "projects": len(ids),
                         "budget": amount(company_budget) if "person" not in filters else None,
                         "labor": amount(sum((totals[pk]["labor"] for pk in ids), Decimal("0.00"))) if not restricted else None,
                         "expense": amount(sum((totals[pk]["expense"] for pk in ids), Decimal("0.00"))) if not restricted else None,
                         "allocated": amount(sum((totals[pk]["allocated"] for pk in ids), Decimal("0.00"))) if not restricted else None,
                         "cost": amount(sum((project_cost(pk) for pk in ids), Decimal("0.00"))) if not restricted else None,
                         "sources": sources(company_costs), "laborBreakdownRestricted": restricted})
    elif kind == "department":
        grouped = defaultdict(lambda: {"name": "待确认归属", "projects": set(), "labor": Decimal("0.00"),
                                       "expense": Decimal("0.00"), "allocated": Decimal("0.00"), "sources": []})
        for cost in costs:
            department_id = cost.department_id
            key = department_id or "legacy"
            bucket = grouped[key]
            department = cost.department
            if department:
                bucket["name"] = f"{department.name}（待确认）" if department.legacy else department.name
            bucket["projects"].add(cost.project_id)
            bucket[cost.kind] += cost.amount
            bucket["sources"].append(cost)
        for key, bucket in grouped.items():
            restricted = bool(restricted_projects.intersection(bucket["projects"]))
            rows.append({"id": key, "department": bucket["name"], "projects": len(bucket["projects"]),
                         "labor": amount(bucket["labor"]) if not restricted else None,
                         "expense": amount(bucket["expense"]) if not restricted else None,
                         "allocated": amount(bucket["allocated"]) if not restricted else None,
                         "cost": amount(bucket["labor"] + bucket["expense"] + bucket["allocated"]) if not restricted else None,
                         "sources": sources(bucket["sources"]), "laborBreakdownRestricted": restricted})
    elif kind in ("project", "budget", "final"):
        budgets = latest_frozen_map(project_ids, filters.get("to"))
        warning_percent = budget_warning_percent()
        final_accounts = FinalAccount.objects.filter(project_id__in=project_ids).select_related("budget")
        if kind == "final" and filters.get("from"):
            final_accounts = final_accounts.filter(confirmed_at__date__gte=filters["from"])
        if filters.get("to"):
            final_accounts = final_accounts.filter(confirmed_at__date__lte=filters["to"])
        finals = {row.project_id: row for row in final_accounts}
        for project_id, project in project_rows.items():
            project_total = project_cost(project_id)
            budget = budgets.get(project_id)
            final = finals.get(project_id)
            restricted = project_id in restricted_projects
            if kind == "final" and final:
                budget = final.budget
            count = len({cost.person_id for cost in cost_groups[project_id]
                         if cost.person_id and cost.kind != "allocated"})
            publish_actual = not restricted and (not restricted_lead or (
                not filters["from"] and not filters["to"] and "department" not in filters
                and can_publish_project_actual(profile,
                    final.amount if kind == "final" and final else project_total, count)
            ))
            status = "已决算" if final else "预算未冻结" if not budget else "执行中"
            if status == "执行中" and publish_actual and budget:
                if project_total > budget.amount:
                    status = "超预算"
                elif budget.amount and warning_percent < 100 and project_total * 100 >= budget.amount * warning_percent:
                    status = "预算预警"
            row = {"id": project.pk, "code": project.code, "project": project.name,
                   "company": project.company.name if project.company_id else "待确认公司",
                   "department": project.owner_department.name if project.owner_department_id else project.department,
                   "ownershipConfirmed": project.ownership_confirmed,
                   "labor": amount(totals[project_id]["labor"]) if not restricted_lead and not restricted else None,
                   "expense": amount(totals[project_id]["expense"]) if not restricted_lead and not restricted else None,
                   "allocated": amount(totals[project_id]["allocated"]) if not restricted_lead and not restricted else None,
                   "cost": amount(project_total) if publish_actual else None,
                   "budget": amount(budget.amount if budget else Decimal("0.00")) if "person" not in filters else None,
                   "execution": format(project_total / budget.amount * 100, ".2f") if (
                       budget and budget.amount and show_money and publish_actual and "person" not in filters and
                       ("department" not in filters or kind == "budget")) else None,
                   "budgetId": budget.pk if budget else None,
                   "finalId": final.pk if final else None,
                   "final": amount(final.amount) if final and publish_actual and "person" not in filters else None,
                   "variance": amount(final.amount - final.budget.amount) if final and publish_actual and "person" not in filters else None,
                   "status": status,
                   "sources": sources(cost_groups[project_id]), "laborBreakdownRestricted": restricted}
            if kind == "budget":
                rows.append({key: row[key] for key in ("id", "code", "project", "company", "department", "budget", "budgetId", "cost", "execution", "status", "sources", "laborBreakdownRestricted")})
            elif kind == "final":
                if final:
                    rows.append({**{key: row[key] for key in ("id", "code", "project", "company", "department", "budget", "budgetId", "finalId", "final", "variance", "sources", "laborBreakdownRestricted")},
                                 "confirmedOn": timezone.localdate(final.confirmed_at)})
            else:
                rows.append(row)
    elif kind == "person":
        people = defaultdict(lambda: {"name": "未关联人员", "minutes": Decimal(0), "cost": Decimal("0.00"), "sources": []})
        for cost in costs:
            if cost.kind != "labor":
                continue
            key = cost.person_id or "unknown"
            person = people[key]
            if cost.person_id:
                person["name"] = cost.person.first_name or cost.person.get_username()
            if cost.entry_id:
                person["minutes"] += entry_minutes(cost.entry.minutes, cost.entry.imported_hours)
            person["cost"] += cost.amount
            person["sources"].append(cost)
        rate_basis_restricted = restricts_labor_hours(profile)
        for key, person in people.items():
            rows.append({"id": key, "person": person["name"],
                         "cost": amount(person["cost"]) if show_person_amounts else None,
                         "sources": sources(person["sources"]),
                         "hours": None if rate_basis_restricted else format(person["minutes"] / 60, ".2f")})
    elif kind == "expense":
        grouped = defaultdict(lambda: {"amount": Decimal("0.00"), "projects": set(), "sources": []})
        categories = {(category.company_id, category.code): category.name for category in
                      ExpenseCategory.objects.filter(company_id__in={p.company_id for p in project_rows.values()})}
        for cost in costs:
            if cost.kind != "expense":
                continue
            code = cost.entry.expense_category if cost.entry_id else "其他"
            category = categories.get((cost.company_id or cost.project.company_id, code), code)
            key = (category or "未分类", cost.occurred_on.strftime("%Y-%m") if cost.occurred_on else "未标期间")
            grouped[key]["amount"] += cost.amount
            grouped[key]["projects"].add(cost.project_id)
            grouped[key]["sources"].append(cost)
        for (category, period), bucket in grouped.items():
            rows.append({"id": f"{category}-{period}", "category": category, "period": period,
                         "projects": len(bucket["projects"]),
                         "amount": amount(bucket["amount"]) if not restricted_lead else None,
                         "sources": sources(bucket["sources"])})
    elif kind == "allocation":
        batches = Allocation.objects.all()
        if profile.role != ADMIN_ROLE:
            company_id = scope_company(profile)
            batches = batches.filter(company_id=company_id) if company_id else batches.none()
        if "company" in filters:
            batches = batches.filter(company_id=filters["company"])
        if "department" in filters:
            batches = batches.filter(department_ref_id=filters["department"])
        if filters.get("from"):
            batches = batches.filter(end__gte=filters["from"])
        if filters.get("to"):
            batches = batches.filter(start__lte=filters["to"])
        if "project" in filters:
            selected_project = project_rows.get(filters["project"])
            pending_ids = [batch.pk for batch in pending_for(selected_project)] if selected_project else []
            if selected_project:
                batches = batches.filter(Q(pk__in=pending_ids) |
                                         Q(cost__project_id=selected_project.pk)).distinct()
            else:
                batches = batches.none()
        by_batch = defaultdict(list)
        for cost in costs:
            if cost.allocation_id:
                by_batch[cost.allocation_id].append(cost)
        for batch in batches.order_by("-end", "-pk"):
            batch_costs = by_batch[batch.pk]
            paid = sum((item.amount for item in batch_costs), Decimal("0.00"))
            if batch.status == "posted" and not batch_costs and ("project" in filters or filters["from"] or filters["to"]):
                continue
            rows.append({"id": batch.pk, "reference": batch.reference, "department": batch.department,
                         "period": f"{batch.start} 至 {batch.end}", "method": batch.get_method_display(),
                         "amount": amount(batch.amount) if "project" not in filters else None,
                         "pendingAmount": amount(batch.amount) if batch.status == "pending" and "project" not in filters else None,
                         "postedAmount": amount(paid),
                         "status": "已入账" if batch.status == "posted" else "待分摊",
                         "sources": sources(batch_costs)})
    else:
        return None, ("报表类型不存在。", 404)

    aggregate_fields = ("cost", "amount", "postedAmount", "pendingAmount", "budget", "labor", "expense", "allocated", "hours")
    aggregate = {}
    has_restricted_labor = any(row.get("laborBreakdownRestricted") for row in rows)
    for field in aggregate_fields:
        if has_restricted_labor and field in ("cost", "labor", "expense", "allocated", "final", "variance"):
            continue
        values = [Decimal(row[field]) for row in rows if row.get(field) not in (None, "")]
        if values:
            aggregate[field] = decimal_text(sum(values, Decimal("0.00")))
    final_aggregate = {}
    final_project_count = sum(1 for row in rows if row.get("final") not in (None, ""))
    if not has_restricted_labor:
        for field in ("final", "variance"):
            values = [Decimal(row[field]) for row in rows if row.get(field) not in (None, "")]
            if values:
                final_aggregate[field] = decimal_text(sum(values, Decimal("0.00")))
    full_label = {
        "project": "全量成本/预算合计", "budget": "全量成本/预算合计",
        "company": "全量成本/预算合计", "department": "全量成本/预算合计",
        "person": "全量人员成本合计", "expense": "全量费用合计",
        "allocation": "全量批次金额合计", "final": "全部决算项目合计",
    }.get(kind, "全量合计")
    total_groups = [{
        "id": "all", "label": full_label, "scope": "当前筛选范围内全部明细行",
        "projectCount": len(rows), "values": aggregate,
    }]
    if final_aggregate:
        total_groups.append({
            "id": "closed", "label": "已决算项目决算/差异合计",
            "scope": f"仅统计当前筛选范围内 {final_project_count} 个已决算项目",
            "projectCount": final_project_count, "values": final_aggregate,
        })
    options = list(all_projects.select_related("company", "owner_department").order_by("code"))
    departments = {p.owner_department_id for p in options if p.owner_department_id}
    if profile.role == Role.RESOURCE:
        departments = set(authorized_departments(profile))
    elif kind == "allocation":
        allocation_departments = Department.objects.all() if profile.role == ADMIN_ROLE else Department.objects.filter(
            company_id=scope_company(profile)) if scope_company(profile) else Department.objects.none()
        departments = set(allocation_departments.values_list("pk", flat=True))
    elif show_people and kind not in ("final", "budget"):
        departments.update(base_costs.exclude(department_id=None).order_by().values_list("department_id", flat=True).distinct())
    show_person_filter = show_people and (kind == "person" or show_person_amounts and kind not in ("allocation", "budget", "final"))
    people = base_costs.exclude(person_id=None).order_by("person_id").values_list(
        "person_id", "person__first_name", "person__username").distinct() if show_person_filter else []
    return {"kind": kind, "title": title, "filters": {key: value.isoformat() if isinstance(value, date) else value
                                                         for key, value in filters.items()},
            "rows": rows, "totals": aggregate, "finalTotals": final_aggregate,
            "finalProjectCount": final_project_count, "totalGroups": total_groups,
            "totalsNote": "全量成本/预算合计统计当前筛选范围内全部项目；决算金额及差异仅统计已决算项目。",
            "sourcesAvailable": can_view_sources,
            "laborBreakdownRestricted": has_restricted_labor,
            "rateBasisRestricted": kind == "person" and restricts_labor_hours(profile),
            "filtersAvailable": {"companies": sorted({(p.company_id, p.company.name) for p in options if p.company_id}),
                                 "departments": list(Department.objects.filter(pk__in=departments).order_by("name", "pk")
                                                     .values_list("pk", "name")),
                                 "projects": [(p.pk, p.code, p.name) for p in options],
                                 "people": [(pk, name or username) for pk, name, username in people]}}, None


def latest_frozen_map(project_ids, through=None):
    result = {}
    budgets = Budget.objects.filter(project_id__in=project_ids, frozen=True)
    if through:
        budgets = budgets.filter(Q(frozen_at__date__lte=through) | Q(frozen_at__isnull=True, created_at__date__lte=through))
    for budget in budgets.order_by("project_id", "-pk"):
        result.setdefault(budget.project_id, budget)
    return result


def response(kind, request, profile, as_csv=False):
    payload, error = build_report(kind, request, profile)
    if as_csv:
        parameters = {key: value for key, value in request.GET.items() if key in
                      ("company", "department", "project", "person", "year", "month", "quarter", "from", "to")}
        ActionLog.objects.create(actor=request.user, action="export", target=f"report:{kind[:64]}", details={
            "format": "csv", "filters": {key: value[:40] for key, value in parameters.items()},
            "status": error[1] if error else 200, "rows": len(payload["rows"]) if payload else 0,
        })
    if error:
        message, status = error
        return JsonResponse({"error": message}, status=status)
    if not as_csv:
        return JsonResponse(payload)
    output = io.StringIO(newline="")
    writer = csv.writer(output)

    def safe_cell(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    fields = []
    for row in payload["rows"]:
        for field in row:
            if field != "sources" and field not in fields:
                fields.append(field)
    writer.writerow(fields + ["记录类型", "合计分组", "统计范围", "来源明细"])
    money_fields = {"cost", "amount", "postedAmount", "pendingAmount", "budget", "labor", "expense", "allocated",
                    "final", "variance", "hours"}
    def cell(field, value):
        if value is None:
            return ""
        if field in money_fields:
            return value
        return safe_cell(value)
    for row in payload["rows"]:
        writer.writerow([cell(field, row.get(field, "")) for field in fields] +
                        ["明细", "", ""] +
                        [safe_cell(json.dumps(row.get("sources", []), ensure_ascii=False, cls=DjangoJSONEncoder))])
    for group in payload.get("totalGroups", []):
        if not group.get("values"):
            continue
        writer.writerow([group["values"].get(field, "") for field in fields] +
                        ["合计", group["label"], group["scope"], ""])
    response = HttpResponse("\ufeff" + output.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="erp-report-{kind}.csv"'
    return response
