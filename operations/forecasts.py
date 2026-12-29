import hashlib
import json
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import OuterRef, Q, Subquery
from django.utils import timezone
from django.utils.dateparse import parse_date

from .allocation import eligible_projects, pending_for
from .models import (
    ActionLog, AllocationRule, Budget, CompletionForecast, Cost, Entry, ExpenseCategory, FinalAccount,
    ForecastReview, ForecastVarianceNote, ProjectMonthlyPlan, Role,
)
from .services import (
    ADMIN_ROLE, allows_labor_basis, allows_person_amounts, allows_rates, applicable_staff_rates, effective_department,
    entry_minutes, financial_projects, money, project_roles, scope_company,
)
from .versions import latest


FORECAST_ROLES = (Role.LEAD, Role.FINANCE, ADMIN_ROLE)
REVIEW_ROLES = (Role.FINANCE, ADMIN_ROLE)
KINDS = frozenset(("labor", "expense", "allocated"))
KIND_LABELS = {"labor": "直接人工", "expense": "直接费用", "allocated": "间接分摊"}
ZERO = Decimal("0.00")
INPUT_NUMBER = forms.DecimalField(max_digits=14, decimal_places=2, min_value=0)
SUMMARY_FIELDS = ("project", "version", "cutoff", "created_at", "actor_name", "actual_amount", "remaining_amount")


class ForecastConflict(ValueError):
    pass


def scoped_snapshots(user, profile):
    projects = financial_projects(user, profile).values("pk")
    snapshots = CompletionForecast.objects.filter(project_id__in=projects)
    if profile.role != ADMIN_ROLE:
        snapshots = snapshots.filter(company_id=scope_company(profile))
    return snapshots


def end_of_day(day):
    return timezone.make_aware(datetime.combine(day + timedelta(days=1), time.min))


def as_money(value):
    return format(value, ".2f")


def review_of(snapshot):
    return getattr(snapshot, "review", None)


def review_status(snapshot):
    review = review_of(snapshot)
    return review.decision if review else snapshot.review_status


def next_month(day):
    if day.month == 12:
        return date(day.year + 1, 1, 1)
    return date(day.year, day.month + 1, 1)


def snapshot_data(snapshot, profile, user=None):
    review = review_of(snapshot)
    status = review.decision if review else snapshot.review_status
    data = {
        "id": snapshot.pk, "project": snapshot.project_id, "version": snapshot.version,
        "cutoff": snapshot.cutoff, "recordedAt": snapshot.created_at.astimezone(UTC), "recordedBy": snapshot.actor_name,
        "reviewStatus": status, "reviewNote": review.note if review else "",
        "reviewedBy": review.actor_name if review else "",
        "reviewedAt": review.created_at.astimezone(UTC) if review else None,
        "canReview": bool(profile.role in REVIEW_ROLES and status == CompletionForecast.REVIEW_DRAFT
                          and review is None and (user is None or snapshot.created_by_id != user.pk)),
    }
    if allows_person_amounts(profile):
        data.update(actual=as_money(snapshot.actual_amount), remaining=as_money(snapshot.remaining_amount),
                    eac=as_money(snapshot.actual_amount + snapshot.remaining_amount))
    else:
        data["amountsRestricted"] = True
    return data


def summary(user, profile, filters):
    cutoff = min(filters["to"] or timezone.localdate(), timezone.localdate())
    projects = financial_projects(user, profile).filter(archived=False)
    for key, field in (("project", "pk"), ("company", "company_id"), ("department", "owner_department_id")):
        if key in filters:
            projects = projects.filter(**{field: filters[key]})
    snapshots = scoped_snapshots(user, profile).filter(
        project_id__in=projects.values("pk"), cutoff__lte=cutoff, created_at__lt=end_of_day(cutoff),
    ).filter(Q(review__isnull=True, review_status=CompletionForecast.REVIEW_APPROVED) |
             Q(review__decision="approved"))
    if "department" in filters:
        snapshots = snapshots.filter(department_id=filters["department"])
    newest = snapshots.filter(project_id=OuterRef("project_id")).order_by("-cutoff", "-version")
    selected = list(snapshots.select_related("review").filter(pk=Subquery(newest.values("pk")[:1]))
                    .only(*SUMMARY_FIELDS, "review_status", "created_by_id", "review__decision", "review__note",
                          "review__actor_name", "review__created_at")
                    .order_by("project_id"))
    totals = None
    if selected:
        actual = sum((item.actual_amount for item in selected), ZERO)
        remaining = sum((item.remaining_amount for item in selected), ZERO)
        if allows_person_amounts(profile):
            totals = {"actual": as_money(actual), "remaining": as_money(remaining), "eac": as_money(actual + remaining)}
    return {
        "cutoff": cutoff, "projectCount": projects.count(), "forecastCount": len(selected), "totals": totals,
        "firstForecastCutoff": min((item.cutoff for item in selected), default=None),
        "lastForecastCutoff": max((item.cutoff for item in selected), default=None),
        "amountsRestricted": not allows_person_amounts(profile),
        "rows": [snapshot_data(item, profile, user) for item in selected],
    }


def available_rules(project):
    rules = AllocationRule.objects.filter(department__company_id=project.company_id, department__active=True,
                                          department__legacy=False, active=True).select_related("department")
    today = timezone.localdate()
    return [rule for rule in rules.order_by("code", "pk") if eligible_projects(
        rule.department, rule.method, rule.weights, rule.beneficiary_ids,
    ).filter(pk=project.pk).exists() and (rule.starts_on is None or rule.starts_on <= today)
        and (rule.ends_on is None or rule.ends_on >= today)]


def can_capture(project):
    return (project.ownership_confirmed and project.company_id and project.owner_department_id
            and not project.owner_department.legacy and project.owner_department.company_id == project.company_id
            and not project.archived and not FinalAccount.objects.filter(project=project).exists())


def project_history(user, profile, project):
    enabled = bool(can_capture(project))
    can_price = allows_labor_basis(profile)
    can_schedule = can_price or profile.role == Role.LEAD
    people = []
    if enabled and can_schedule:
        match = Q(project_assignments__project=project, project_assignments__legacy=False)
        if not project.assignments.exists():
            match = Q(pk__in=(project.lead_id, project.alternate_id)) | Q(erp_projects=project)
        people = [{"id": person.pk, "name": person.first_name or person.get_username()}
                  for person in get_user_model().objects.filter(match, is_active=True, erp_profile__active=True)
                  .distinct().order_by("first_name", "username", "pk")]
    versions = (scoped_snapshots(user, profile).filter(project=project).select_related("review")
                .order_by("-cutoff", "-version"))
    return {"canCapture": enabled, "canPricePeople": can_price, "canScheduleHours": can_schedule,
            "reviewer": profile.role in REVIEW_ROLES, "canReview": profile.role in REVIEW_ROLES, "people": people,
            "categories": list(ExpenseCategory.objects.filter(company_id=project.company_id, active=True)
                               .order_by("code").values("id", "code", "name")) if enabled else [],
            "rules": [{"id": rule.pk, "code": rule.code, "name": rule.name, "department": rule.department.name}
                      for rule in available_rules(project)] if enabled else [],
            "versions": [snapshot_data(item, profile, user) for item in versions]}


def snapshot_detail(snapshot, profile, user=None):
    if not allows_person_amounts(profile):
        return {**snapshot_data(snapshot, profile, user), "estimates": [], "actualSources": None,
                "hasRestrictedEstimates": True}
    estimates = snapshot.estimates
    rate_restricted = False
    if not allows_rates(profile):
        rate_restricted = any(line["sourceType"] == "scheduled_hours" for line in estimates)
        estimates = [
            {key: line[key] for key in ("kind", "sourceType", "person", "personName", "workDate", "amount")}
            if line["sourceType"] == "scheduled_hours" else line
            for line in estimates
        ]
    return {
        **snapshot_data(snapshot, profile, user), "estimates": estimates,
        "actualSources": snapshot.actual_sources, "hasRestrictedRate": rate_restricted,
    }


def forecast_baseline(user, profile, project, cutoff):
    if not allows_person_amounts(profile):
        return {"amountsRestricted": True}
    frozen = project.budgets.filter(frozen=True).order_by("-pk").first()
    actuals = posted_actuals(project, cutoff)
    actual_by_kind = {kind: ZERO for kind in KINDS}
    for row in actuals:
        actual_by_kind[row["kind"]] += row["amount"]
    actual_total = sum((row["amount"] for row in actuals), ZERO)
    plan_start = cutoff.replace(day=1)
    plans = list(ProjectMonthlyPlan.objects.filter(project=project, active=True, actual=False,
                                                   month__gt=plan_start).order_by("month"))
    plan_by_kind = {"labor": sum((row.labor_cost for row in plans), ZERO),
                    "expense": sum((row.direct_cost for row in plans), ZERO),
                    "allocated": sum((row.allocated_cost for row in plans), ZERO)}
    budget_amount = frozen.amount if frozen else None
    remaining_budget = max(budget_amount - actual_total, ZERO) if budget_amount is not None else None
    return {
        "cutoff": cutoff, "frozenBudget": budget_amount, "frozenBudgetId": frozen.pk if frozen else None,
        "actualByKind": {key: as_money(value) for key, value in actual_by_kind.items()},
        "actualTotal": as_money(actual_total), "remainingBudget": as_money(remaining_budget) if remaining_budget is not None else None,
        "futurePlanByKind": {key: as_money(value) for key, value in plan_by_kind.items()},
        "futurePlanTotal": as_money(sum(plan_by_kind.values(), ZERO)),
        "futurePlanMonths": [row.month for row in plans],
        "basis": "剩余预算 = 最新冻结年度预算 - 截止日累计已入账成本；后续月计划仅汇总截止月之后的有效未入账月份。",
    }


def read_day(value, label):
    try:
        day = parse_date(value) if isinstance(value, str) and len(value) == 10 else None
    except ValueError:
        day = None
    if day is None or day.year < 1900:
        raise ValueError(f"请填写有效的{label}。")
    return day


def read_text(line, key, label, limit):
    value = line.get(key)
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError(f"请填写{label}，最多 {limit} 字。")
    return value.strip()


def read_number(value, label):
    try:
        if value is not None and not isinstance(value, bool):
            return INPUT_NUMBER.clean(value)
    except ValidationError:
        pass
    raise ValueError(f"请填写有效的非负{label}，最多两位小数。")


def read_id(value, label):
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError(f"请选择有效的{label}。")
    return value


def priced_labor(project, cutoff, line, profile):
    if not (allows_labor_basis(profile) or profile.role == Role.LEAD):
        raise PermissionError("按人员工时计价需要现有费率和逐人金额权限。")
    day = read_day(line.get("workDate"), "预计工作日期")
    if day <= cutoff:
        raise ValueError("预计工作日期必须晚于预测截止日。")
    person = get_user_model().objects.select_for_update().filter(
        pk=read_id(line.get("person"), "项目人员"), is_active=True, erp_profile__active=True,
    ).first()
    department = effective_department(person, day) if person else None
    if not department or department.company_id != project.company_id or not project_roles(person, project, day):
        raise ValueError("该人员在预计工作日期没有有效的同公司任职和项目分派。")
    hours = read_number(line.get("hours"), "预计工时")
    if not hours:
        raise ValueError("请输入大于零的预计工时，零剩余请使用金额估算并写明依据。")
    rates = applicable_staff_rates(person, day, project.company_id, department.company_id)
    if len(rates) != 1 or rates[0].currency != "CNY" or rates[0].hourly_rate < 0:
        raise ValueError("预计工作日期需要唯一有效的人民币小时费率。请核对费率或填写金额估算及依据。")
    rate = rates[0]
    rate_version = latest("rate", rate.pk)
    amount = money(hours * rate.hourly_rate)
    if amount >= 10**12:
        raise ValueError("人工估算金额超出系统上限。")
    return {"sourceType": "scheduled_hours", "person": person.pk, "personName": person.first_name or person.get_username(),
            "workDate": day, "hours": hours, "amount": amount,
            "rate": {"id": rate.pk, "version": rate_version.pk if rate_version else None,
                     "startsOn": rate.starts_on, "endsOn": rate.ends_on, "hourlyRate": rate.hourly_rate,
                     "currency": rate.currency}}


def manual_estimate(project, kind, line):
    amount = read_number(line.get("amount"), "估算金额")
    result = {"amount": amount, "sourceType": "manual_amount"}
    if kind == "expense":
        raw_category = line.get("category")
        if raw_category in (None, "", "unclassified"):
            result["category"] = {"id": None, "code": "UNCLASSIFIED", "name": "未分类"}
        else:
            category = ExpenseCategory.objects.filter(pk=read_id(raw_category, "直接费用类别"),
                                                       company_id=project.company_id, active=True).first()
            if category is None:
                raise ValueError("请选择本公司已启用的直接费用类别，或选择未分类。")
            result["category"] = {"id": category.pk, "code": category.code, "name": category.name}
    if kind == "allocated" and line.get("rule") is not None:
        rule_id = read_id(line.get("rule"), "分摊规则")
        rule = next((item for item in available_rules(project) if item.pk == rule_id), None)
        version = latest("allocation_rule", rule_id) if rule else None
        payload = version.payload if version else None
        if not payload or not payload["active"] or payload["department"] != rule.department_id or not eligible_projects(
            rule.department, payload["method"], payload["weights"], payload["beneficiaries"],
        ).filter(pk=project.pk).exists():
            raise ValueError("请选择适用于本项目的已版本化分摊规则，或记录估算金额的来源。")
        result["rule"] = {"id": rule.pk, "version": version.pk, "code": payload["code"], "name": payload["name"],
                          "department": rule.department.name, "method": payload["method"]}
    return result


def read_estimates(project, cutoff, lines, profile):
    if not isinstance(lines, list) or not 3 <= len(lines) <= 30:
        raise ValueError("请填写 3 至 30 条剩余工作估算，每类至少一条。")
    estimates = []
    for number, line in enumerate(lines, start=1):
        if not isinstance(line, dict) or not isinstance(line.get("kind"), str) or line["kind"] not in KINDS:
            raise ValueError(f"第 {number} 条估算的成本类别无效。")
        kind = line["kind"]
        source_type = line.get("sourceType")
        no_remaining = line.get("noRemaining") is True
        try:
            if no_remaining:
                detail = {"amount": ZERO, "sourceType": "manual_amount"}
                if kind == "expense":
                    detail["category"] = {"id": None, "code": "UNCLASSIFIED", "name": "未分类"}
            elif kind == "labor" and source_type == "scheduled_hours":
                detail = priced_labor(project, cutoff, line, profile)
            elif source_type == "manual_amount":
                detail = manual_estimate(project, kind, line)
            else:
                raise ValueError("估算方式无效。")
            if detail["amount"] == ZERO:
                source = str(line.get("source") or "").strip() or "零估算确认"
                assumption = str(line.get("assumption") or "").strip() or "无剩余工作，确认该类别剩余估算为零。"
                if len(source) > 160 or len(assumption) > 300:
                    raise ValueError("估算来源最多 160 字，假设最多 300 字。")
            else:
                source = read_text(line, "source", "来源或可核对的资料引用", 160)
                assumption = read_text(line, "assumption", "估算假设或明确为零的原因", 300)
        except ValueError as exc:
            raise ValueError(f"第 {number} 条估算：{exc}") from None
        if source_type == "scheduled_hours" and not no_remaining:
            month = detail["workDate"].isoformat()[:7]
        else:
            raw_month = line.get("month")
            if raw_month in (None, ""):
                month = next_month(cutoff).isoformat()[:7]
            elif isinstance(raw_month, str) and len(raw_month) == 7 and raw_month[4] == "-":
                try:
                    parsed = date.fromisoformat(raw_month + "-01")
                except ValueError:
                    parsed = None
                if parsed is None or parsed.isoformat()[:7] < cutoff.isoformat()[:7]:
                    raise ValueError(f"第 {number} 条估算：预计发生月份不能早于预测截止月。")
                month = raw_month
            else:
                raise ValueError(f"第 {number} 条估算：预计发生月份格式无效。")
        estimates.append({"kind": kind, "month": month, "source": source, "assumption": assumption, **detail})
    if {line["kind"] for line in estimates} != KINDS:
        raise ValueError("请覆盖直接人工、直接费用和间接分摊。确认无剩余时请录入零并写明原因。")
    return estimates


def posted_cost_query(project):
    return (Cost.objects.filter(project=project, kind__in=KINDS)
            .filter(Q(company_id=project.company_id) | Q(company__isnull=True))
            .filter(Q(entry__isnull=True) | Q(entry__posted=True))
            .filter(Q(allocation__isnull=True) | Q(allocation__status="posted")))


def posted_actuals(project, cutoff):
    # Older posted ledger records may predate Cost.posted_at; their occurrence date remains the cutoff basis.
    costs = posted_cost_query(project).filter(Q(posted_at__lt=end_of_day(cutoff)) | Q(posted_at__isnull=True))
    if costs.filter(occurred_on__isnull=True).exclude(amount=0).exists():
        raise ForecastConflict("项目存在缺少发生日期的已入账成本，请核对台账后再记录预测。")
    return list(costs.filter(occurred_on__lte=cutoff).order_by("pk").values(
        "id", "kind", "amount", "occurred_on", "posted_at", "source_version_id",
    ))


def month_text(day):
    return day.strftime("%Y-%m")


def pending_entries(project, cutoff):
    """Unposted entries after the snapshot date, valued with their effective rate when available."""
    rows = []
    unvalued = 0
    pending = (Entry.objects.filter(project=project, day__gt=cutoff, withdrawn=False, posted=False)
               .select_related("author", "department_at_occurrence").order_by("day", "pk"))
    for entry in pending:
        kind_amounts = {"labor": ZERO, "expense": entry.expense, "allocated": ZERO}
        minutes = entry_minutes(entry.minutes, entry.imported_hours)
        if minutes:
            department = entry.department_at_occurrence or effective_department(entry.author, entry.day)
            rates = applicable_staff_rates(entry.author, entry.day, project.company_id,
                                           department.company_id if department else None)
            if len(rates) == 1 and rates[0].currency == "CNY":
                kind_amounts["labor"] = money(minutes / 60 * rates[0].hourly_rate)
            else:
                unvalued += 1
        if sum(kind_amounts.values(), ZERO) == ZERO:
            continue
        rows.append({"id": entry.pk, "month": month_text(entry.day), "amounts": kind_amounts})
    return rows, unvalued


def _empty_comparison():
    return {"forecast": ZERO, "actual": ZERO, "pending": ZERO}


def comparison(user, profile, project, version=None):
    snapshots = scoped_snapshots(user, profile).filter(project=project).select_related("review")
    if version is not None:
        snapshot = snapshots.filter(version=version).first()
        if snapshot is None:
            raise ValueError("预测版本不存在。")
    else:
        snapshot = (snapshots.filter(Q(review__isnull=True, review_status=CompletionForecast.REVIEW_APPROVED) |
                                     Q(review__decision="approved")).order_by("-cutoff", "-version").first()
                    or snapshots.order_by("-cutoff", "-version").first())
    if not allows_person_amounts(profile):
        return {"project": project.pk, "amountsRestricted": True, "rows": [], "totalsByKind": {},
                "months": [], "summary": None, "version": snapshot.version if snapshot else None,
                "reviewStatus": review_status(snapshot) if snapshot else None}
    cutoff = snapshot.cutoff if snapshot else timezone.localdate()
    comparisons = {}
    if snapshot is not None:
        for line in snapshot.estimates:
            kind = line["kind"]
            month = line.get("month")
            if not month:
                if line.get("sourceType") == "scheduled_hours" and line.get("workDate"):
                    month = str(line["workDate"])[:7]
                else:
                    month = next_month(snapshot.cutoff).isoformat()[:7]
            amount = Decimal(str(line["amount"]))
            if amount == ZERO:
                continue
            bucket = comparisons.setdefault((month, kind), _empty_comparison())
            bucket["forecast"] += amount
    actuals = list(posted_cost_query(project).filter(
        occurred_on__gt=cutoff, occurred_on__lte=timezone.localdate()).order_by("pk")
        .values("id", "kind", "amount", "occurred_on", "source_version_id"))
    for row in actuals:
        key = (month_text(row["occurred_on"]), row["kind"])
        comparisons.setdefault(key, _empty_comparison())["actual"] += row["amount"]
    pending_rows, unvalued = pending_entries(project, cutoff)
    for row in pending_rows:
        for kind, amount in row["amounts"].items():
            if amount:
                key = (row["month"], kind)
                comparisons.setdefault(key, _empty_comparison())["pending"] += amount
    months = sorted({month for month, _ in comparisons})
    rows = []
    totals_by_kind = {}
    for month in months:
        for kind in ("labor", "expense", "allocated"):
            bucket = comparisons.get((month, kind))
            if not bucket:
                continue
            compared = bucket["actual"] + bucket["pending"]
            forecast = bucket["forecast"]
            execution = (compared * 100 / forecast) if forecast > 0 else None
            rows.append({"month": month, "kind": kind, "label": KIND_LABELS[kind],
                         "forecast": as_money(forecast), "actual": as_money(bucket["actual"]),
                         "pending": as_money(bucket["pending"]), "compared": as_money(compared),
                         "variance": as_money(forecast - compared),
                         "execution": f"{execution:.2f}" if execution is not None else None})
            total = totals_by_kind.setdefault(kind, {key: ZERO for key in
                                                     ("forecast", "actual", "pending", "compared", "variance")})
            total["forecast"] += forecast
            total["actual"] += bucket["actual"]
            total["pending"] += bucket["pending"]
            total["compared"] += compared
            total["variance"] += forecast - compared
    for total in totals_by_kind.values():
        forecast = total["forecast"]
        total["execution"] = f"{total['compared'] * 100 / forecast:.2f}" if forecast > 0 else None
        for key in ("forecast", "actual", "pending", "compared", "variance"):
            total[key] = as_money(total[key])
    summary_data = None
    if snapshot is not None:
        remaining = snapshot.remaining_amount
        actual_after = sum((Decimal(row["actual"]) for row in rows), ZERO)
        pending_after = sum((Decimal(row["pending"]) for row in rows), ZERO)
        compared_all = actual_after + pending_after
        summary_data = {
            "version": snapshot.version, "cutoff": snapshot.cutoff,
            "reviewStatus": review_status(snapshot),
            "actualToCutoff": as_money(snapshot.actual_amount),
            "forecastRemaining": as_money(remaining),
            "actualAfterCutoff": as_money(actual_after), "pending": as_money(pending_after),
            "variance": as_money(remaining - compared_all),
            "execution": f"{compared_all * 100 / remaining:.2f}" if remaining > 0 else None,
            "eac": as_money(snapshot.actual_amount + remaining),
        }
    if snapshot is not None:
        notes = {(month_text(note.month), note.kind): note for note in
                 ForecastVarianceNote.objects.filter(snapshot=snapshot).select_related("updated_by")}
        for row in rows:
            note = notes.get((row["month"], row["kind"]))
            row["reason"] = note.reason if note else ""
            row["reasonBy"] = (note.updated_by.first_name or note.updated_by.get_username()) if note else ""
            row["reasonAt"] = note.updated_at.astimezone(UTC) if note else None
    return {"project": project.pk, "projectCode": project.code, "amountsRestricted": False,
            "version": snapshot.version if snapshot else None,
            "reviewStatus": review_status(snapshot) if snapshot else None,
            "cutoff": snapshot.cutoff if snapshot else None,
            "months": months, "rows": rows, "totalsByKind": totals_by_kind,
            "summary": summary_data, "pendingEntries": len(pending_rows),
            "unvaluedPendingEntries": unvalued, "pendingAllocations": len(pending_for(project)),
            "actualAfterCutoff": len(actuals),
            "basis": "剩余估算按预计发生月份归类；已入账实际为比较截止日后的发生成本；待入账为截止日后未入账投入按现行有效费率与填报费用计算的参考金额。偏差=剩余估算-（已入账实际+待入账）。"}


@transaction.atomic
def capture(user, profile, project_id, data):
    project = financial_projects(user, profile).select_for_update().filter(pk=project_id).first()
    if project is None:
        raise PermissionError("请选择有预测权限的项目。")
    try:
        raw_id = data.get("requestId")
        request_id = UUID(raw_id) if isinstance(raw_id, str) and len(raw_id) == 36 else None
    except ValueError:
        request_id = None
    if request_id is None:
        raise ValueError("提交编号无效。")
    cutoff = read_day(data.get("cutoff"), "预测截止日")
    if cutoff > timezone.localdate():
        raise ValueError("预测截止日不能晚于今天。")
    raw_lines = data.get("estimates")
    digest = hashlib.sha256(json.dumps([cutoff.isoformat(), raw_lines], sort_keys=True).encode()).hexdigest()
    previous = project.completion_forecasts.filter(request_id=request_id, company_id=project.company_id).first()
    if previous:
        if previous.request_digest != digest:
            raise ForecastConflict("该提交编号已用于其他估算。请检查已记录的版本后重新提交。")
        return previous, False
    if not can_capture(project):
        raise ForecastConflict("仅可对已确认归属且未归档、未决算的项目记录预测。")
    estimates = read_estimates(project, cutoff, raw_lines, profile)
    actuals = posted_actuals(project, cutoff)
    last_version = project.completion_forecasts.order_by("-version").values_list("version", flat=True).first()
    snapshot = CompletionForecast.objects.create(
        project=project, company_id=project.company_id, department_id=project.owner_department_id, cutoff=cutoff,
        version=(last_version or 0) + 1,
        actual_amount=sum((row["amount"] for row in actuals), ZERO),
        remaining_amount=sum((line["amount"] for line in estimates), ZERO), estimates=estimates,
        actual_sources=actuals, created_by=user, actor_name=user.get_username(), request_id=request_id,
        request_digest=digest,
        review_status=(CompletionForecast.REVIEW_APPROVED if profile.role in REVIEW_ROLES
                       else CompletionForecast.REVIEW_DRAFT),
    )
    ActionLog.objects.create(actor=user, action="capture-forecast", target=f"forecast:{snapshot.pk}",
                             details={"project": project.pk, "cutoff": cutoff.isoformat(), "version": snapshot.version,
                                      "reviewStatus": snapshot.review_status})
    return snapshot, True


@transaction.atomic
def review(user, profile, project_id, version, data):
    if profile.role not in REVIEW_ROLES:
        raise PermissionError("只有财务或系统管理员可以复核预计完工成本版本。")
    project = financial_projects(user, profile).select_for_update().filter(pk=project_id).first()
    if project is None:
        raise PermissionError("请选择有复核权限的项目。")
    snapshot = scoped_snapshots(user, profile).select_for_update().filter(
        project=project, version=version).first()
    if snapshot is None:
        raise ValueError("预测版本不存在。")
    if snapshot.created_by_id == user.pk:
        raise PermissionError("填报人不能复核自己提交的预测版本。")
    if ForecastReview.objects.filter(snapshot=snapshot).exists():
        raise ForecastConflict("该预测版本已经复核，复核结果不可修改；如需调整请提交新版本。")
    decision = data.get("decision")
    if decision not in ("approved", "returned"):
        raise ValueError("请选择复核通过或退回修改。")
    note = data.get("note", "")
    if not isinstance(note, str) or len(note.strip()) > 300 or (decision == "returned" and not note.strip()):
        raise ValueError("请填写复核说明；退回时必填，最多 300 字。")
    item = ForecastReview.objects.create(
        snapshot=snapshot, decision=decision, note=note.strip(), reviewer=user,
        actor_name=user.get_username(),
    )
    ActionLog.objects.create(actor=user, action="review-forecast", target=f"forecast:{snapshot.pk}",
                             details={"project": project.pk, "version": snapshot.version,
                                      "decision": decision, "review": item.pk})
    return item


@transaction.atomic
def record_variance_note(user, profile, project_id, data):
    if profile.role not in FORECAST_ROLES:
        raise PermissionError("当前角色没有预测偏差说明权限。")
    if not allows_person_amounts(profile):
        raise PermissionError("保存偏差原因需要查看预测和实际金额的权限。")
    project = financial_projects(user, profile).select_for_update().filter(pk=project_id).first()
    if project is None:
        raise PermissionError("请选择有预测权限的项目。")
    version = data.get("version")
    if type(version) is not int or version < 1:
        raise ValueError("请选择有效的预测版本。")
    snapshot = scoped_snapshots(user, profile).filter(project=project, version=version).first()
    if snapshot is None:
        raise ValueError("预测版本不存在。")
    kind = data.get("kind")
    if kind not in KINDS:
        raise ValueError("请选择有效的成本类别。")
    raw_month = data.get("month")
    if not isinstance(raw_month, str) or len(raw_month) != 7 or raw_month[4] != "-":
        raise ValueError("请选择有效的预计月份。")
    try:
        month = date.fromisoformat(raw_month + "-01")
    except ValueError:
        raise ValueError("请选择有效的预计月份。") from None
    reason = data.get("reason")
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 500:
        raise ValueError("请填写不超过 500 字的偏差原因。")
    result = comparison(user, profile, project, version)
    if not any(row["month"] == raw_month and row["kind"] == kind for row in result["rows"]):
        raise ValueError("该版本在所选月份和类别没有预测或实际数据，无法记录偏差原因。")
    note, created = ForecastVarianceNote.objects.update_or_create(
        snapshot=snapshot, month=month, kind=kind,
        defaults={"reason": reason.strip(), "updated_by": user, "updated_at": timezone.now()},
    )
    ActionLog.objects.create(actor=user, action="forecast-variance-note", target=f"forecast:{snapshot.pk}",
                             details={"project": project.pk, "version": version, "month": raw_month,
                                      "kind": kind, "created": created})
    return note
