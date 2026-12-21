import hashlib
import json
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import OuterRef, Q, Subquery
from django.utils import timezone
from django.utils.dateparse import parse_date

from .allocation import eligible_projects
from .models import ActionLog, AllocationRule, CompletionForecast, Cost, ExpenseCategory, FinalAccount, Role
from .services import (
    ADMIN_ROLE, allows_labor_basis, allows_person_amounts, allows_rates, applicable_staff_rates, effective_department,
    financial_projects, money, project_roles, scope_company,
)
from .versions import latest


FORECAST_ROLES = (Role.FINANCE, ADMIN_ROLE)
KINDS = frozenset(("labor", "expense", "allocated"))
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


def snapshot_data(snapshot, profile):
    data = {
        "id": snapshot.pk, "project": snapshot.project_id, "version": snapshot.version,
        "cutoff": snapshot.cutoff, "recordedAt": snapshot.created_at.astimezone(UTC), "recordedBy": snapshot.actor_name,
    }
    if allows_person_amounts(profile):
        data.update(actual=as_money(snapshot.actual_amount), remaining=as_money(snapshot.remaining_amount),
                    eac=as_money(snapshot.actual_amount + snapshot.remaining_amount))
    else:
        data["amountsRestricted"] = True
    return data


def summary(user, profile, filters):
    cutoff = min(filters["to"] or timezone.localdate(), timezone.localdate())
    projects = financial_projects(user, profile)
    for key, field in (("project", "pk"), ("company", "company_id"), ("department", "owner_department_id")):
        if key in filters:
            projects = projects.filter(**{field: filters[key]})
    snapshots = scoped_snapshots(user, profile).filter(
        project_id__in=projects.values("pk"), cutoff__lte=cutoff, created_at__lt=end_of_day(cutoff),
    )
    if "department" in filters:
        snapshots = snapshots.filter(department_id=filters["department"])
    newest = snapshots.filter(project_id=OuterRef("project_id")).order_by("-cutoff", "-version")
    selected = list(snapshots.filter(pk=Subquery(newest.values("pk")[:1])).only(*SUMMARY_FIELDS).order_by("project_id"))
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
        "rows": [snapshot_data(item, profile) for item in selected],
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
    people = []
    if enabled and can_price:
        match = Q(project_assignments__project=project, project_assignments__legacy=False)
        if not project.assignments.exists():
            match = Q(pk__in=(project.lead_id, project.alternate_id)) | Q(erp_projects=project)
        people = [{"id": person.pk, "name": person.first_name or person.get_username()}
                  for person in get_user_model().objects.filter(match, is_active=True, erp_profile__active=True)
                  .distinct().order_by("first_name", "username", "pk")]
    versions = scoped_snapshots(user, profile).filter(project=project).only(*SUMMARY_FIELDS).order_by("-cutoff", "-version")
    return {"canCapture": enabled, "canPricePeople": can_price, "people": people,
            "categories": list(ExpenseCategory.objects.filter(company_id=project.company_id, active=True)
                               .order_by("code").values("id", "code", "name")) if enabled else [],
            "rules": [{"id": rule.pk, "code": rule.code, "name": rule.name, "department": rule.department.name}
                      for rule in available_rules(project)] if enabled else [],
            "versions": [snapshot_data(item, profile) for item in versions]}


def snapshot_detail(snapshot, profile):
    if not allows_person_amounts(profile):
        return {**snapshot_data(snapshot, profile), "estimates": [], "actualSources": None, "hasRestrictedEstimates": True}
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
        **snapshot_data(snapshot, profile), "estimates": estimates,
        "actualSources": snapshot.actual_sources, "hasRestrictedRate": rate_restricted,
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
    if not allows_labor_basis(profile):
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
    if kind == "expense" and (amount or line.get("category") is not None):
        category = ExpenseCategory.objects.filter(pk=read_id(line.get("category"), "直接费用类别"),
                                                   company_id=project.company_id, active=True).first()
        if category is None:
            raise ValueError("请选择本公司已启用的直接费用类别。")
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
        try:
            source = read_text(line, "source", "来源或可核对的资料引用", 160)
            assumption = read_text(line, "assumption", "估算假设或明确为零的原因", 300)
            if kind == "labor" and source_type == "scheduled_hours":
                detail = priced_labor(project, cutoff, line, profile)
            elif source_type == "manual_amount":
                detail = manual_estimate(project, kind, line)
            else:
                raise ValueError("估算方式无效。")
        except ValueError as exc:
            raise ValueError(f"第 {number} 条估算：{exc}") from None
        estimates.append({"kind": kind, "source": source, "assumption": assumption, **detail})
    if {line["kind"] for line in estimates} != KINDS:
        raise ValueError("请覆盖直接人工、直接费用和间接分摊。确认无剩余时请录入零并写明原因。")
    return estimates


def posted_actuals(project, cutoff):
    # Older posted ledger records may predate Cost.posted_at; their occurrence date remains the cutoff basis.
    costs = (Cost.objects.filter(project=project, kind__in=KINDS)
             .filter(Q(company_id=project.company_id) | Q(company__isnull=True))
             .filter(Q(entry__isnull=True) | Q(entry__posted=True))
             .filter(Q(allocation__isnull=True) | Q(allocation__status="posted"))
             .filter(Q(posted_at__lt=end_of_day(cutoff)) | Q(posted_at__isnull=True)))
    if costs.filter(occurred_on__isnull=True).exclude(amount=0).exists():
        raise ForecastConflict("项目存在缺少发生日期的已入账成本，请核对台账后再记录预测。")
    return list(costs.filter(occurred_on__lte=cutoff).order_by("pk").values(
        "id", "kind", "amount", "occurred_on", "posted_at", "source_version_id",
    ))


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
    )
    ActionLog.objects.create(actor=user, action="capture-forecast", target=f"forecast:{snapshot.pk}",
                             details={"project": project.pk, "cutoff": cutoff.isoformat(), "version": snapshot.version})
    return snapshot, True
