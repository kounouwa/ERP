from decimal import Decimal, InvalidOperation

from django.db.models import Q
from django.http import JsonResponse

from .models import (
    ActionLog, Allocation, AllocationRule, Budget, Cost, Department, Entry, FinalAccount, Project,
    ProjectAssignment,
)
from .services import ADMIN_ROLE, entry_minutes, scope_company, split_amount
from .versions import latest, latest_refs, project_data, record, track_cost


def rule_settings(method, weights, beneficiaries, department):
    if not isinstance(method, str) or method not in dict(Allocation.METHODS):
        raise ValueError("分摊规则无效。")
    if not isinstance(beneficiaries, list) or any(type(pk) is not int or pk < 1 for pk in beneficiaries):
        raise ValueError("请选择有效的受益项目。")
    beneficiaries = sorted(set(beneficiaries))
    weights = weights or {}
    if method == Allocation.CUSTOM:
        if not isinstance(weights, dict) or not weights:
            raise ValueError("请至少设置一个项目比例。")
        normalized = {}
        for key, raw in weights.items():
            try:
                pk = int(key)
                weight = Decimal(str(raw))
                if str(pk) != str(key) or pk < 1 or not weight.is_finite() or not 0 <= weight < 10**12:
                    raise ValueError
                if weight != weight.quantize(Decimal("0.00000001")):
                    raise ValueError
            except (InvalidOperation, TypeError, ValueError):
                raise ValueError("项目比例须为非负数字，支持最多八位小数。") from None
            normalized[str(pk)] = format(weight.normalize(), "f")
        if beneficiaries and not set(map(int, normalized)).issubset(beneficiaries):
            raise ValueError("项目比例必须属于受益范围。")
        weights = normalized
    elif weights:
        raise ValueError("仅自定义比例支持输入项目权重。")

    ids = set(beneficiaries) | set(map(int, weights))
    projects = Project.objects.filter(company_id=department.company_id, ownership_confirmed=True)
    if ids and projects.filter(pk__in=ids).count() != len(ids):
        raise ValueError("受益项目必须属于同一公司且已确认主责部门。")
    return method, weights, beneficiaries


def rule_payload(rule):
    return {"id": rule.pk, "code": rule.code, "name": rule.name, "department": rule.department_id,
            "company": rule.department.company_id, "method": rule.method, "weights": rule.weights,
            "beneficiaries": rule.beneficiary_ids, "active": rule.active,
            "starts_on": rule.starts_on, "ends_on": rule.ends_on,
            "startsOn": rule.starts_on, "endsOn": rule.ends_on}


def eligible_projects(department, method, weights, beneficiaries):
    projects = Project.objects.filter(company_id=department.company_id, ownership_confirmed=True)
    if beneficiaries or weights:
        return projects.filter(pk__in=beneficiaries or list(map(int, weights)))
    if method == Allocation.DEPARTMENT:
        return projects
    return projects.filter(owner_department=department)


def pending_for(project):
    batches = Allocation.objects.filter(status="pending").filter(Q(company=project.company) | Q(company__isnull=True))
    return [batch for batch in batches.select_related("department_ref") if pending_applies(batch, project)]


def pending_applies(batch, project):
    if batch.company_id is not None and batch.company_id != project.company_id:
        return False
    if batch.beneficiary_ids:
        return project.pk in batch.beneficiary_ids
    if batch.method == Allocation.CUSTOM and batch.weights:
        return str(project.pk) in batch.weights
    return (batch.method == Allocation.DEPARTMENT and batch.company_id == project.company_id
            or batch.department_ref_id is not None and batch.department_ref_id == project.owner_department_id
            or batch.company_id is None and batch.department == project.department)


def bases(batch, projects):
    ids = [project.pk for project in projects]
    weights = dict.fromkeys(ids, 0)
    period = (batch.start, batch.end)
    method = batch.method
    if method == Allocation.HOURS:
        inputs = list(Entry.objects.filter(project_id__in=ids, posted=True, day__range=period)
                      .filter(Q(minutes__gt=0) | Q(imported_hours__gt=0)).order_by("pk")
                      .values("id", "project_id", "minutes", "imported_hours", "day"))
        refs = latest_refs("entry", [row["id"] for row in inputs])
        for row in inputs:
            weights[row["project_id"]] += entry_minutes(row["minutes"], row["imported_hours"])
            row["version_id"] = refs.get(row["id"])
    elif method == Allocation.HEADCOUNT:
        inputs = list(ProjectAssignment.objects.filter(project_id__in=ids, role__in=("lead", "member"),
            legacy=False, starts_on__lte=batch.end).filter(Q(ends_on__isnull=True) | Q(ends_on__gte=batch.start))
            .order_by("pk").values("id", "project_id", "user_id", "role", "starts_on", "ends_on"))
        people = {(row["project_id"], row["user_id"]) for row in inputs}
        for project_id, _ in people:
            weights[project_id] += 1
    elif method == Allocation.BUDGET:
        budgets = Budget.objects.filter(project_id__in=ids, frozen=True).order_by("project_id", "-pk")
        baselines = {}
        for budget in budgets:
            baselines.setdefault(budget.project_id, budget)
        refs = latest_refs("budget", [budget.pk for budget in baselines.values()])
        inputs = []
        for project_id, budget in baselines.items():
            weights[project_id] = int(budget.amount * 100)
            inputs.append({"budget_id": budget.pk, "project_id": project_id, "amount": budget.amount,
                           "version_id": refs.get(budget.pk)})
    elif method == Allocation.DEPARTMENT:
        inputs = list(Cost.objects.filter(project_id__in=ids, department=batch.department_ref,
            kind__in=("labor", "expense"), occurred_on__range=period).order_by("pk")
            .values("id", "project_id", "kind", "amount", "source_version_id"))
        for row in inputs:
            weights[row["project_id"]] += int(row["amount"] * 100)
    else:
        inputs = []
        for key, weight in batch.weights.items():
            project_id = int(key)
            weights[project_id] = int(Decimal(weight) * 100000000)
            inputs.append({"project_id": project_id, "weight": weight})
    return weights, inputs


def allocate(user, profile, data):
    admin = profile.role == ADMIN_ROLE
    company_id = scope_company(profile)
    batches = Allocation.objects.select_for_update()
    reference = str(data.get("reference") or "").strip()
    batch = batches.filter(reference=reference).first() if reference else None
    if batch and not admin and batch.company_id != company_id:
        raise PermissionError("该公司无权使用此分摊单号。")

    departments = Department.objects.select_related("company").filter(legacy=False, company__isnull=False)
    departments = departments.filter(Q(active=True) | Q(pk=batch.department_ref_id)) if batch else departments.filter(active=True)
    if not admin:
        departments = departments.filter(company_id=company_id)
    if data.get("department_id"):
        department = departments.filter(pk=data["department_id"]).first()
    elif batch and not batch.rule_version_id:
        method = data.get("method") or Allocation.HOURS
        beneficiaries = data.get("beneficiaries") or []
        if not isinstance(beneficiaries, list) or any(type(pk) is not int or pk < 1 for pk in beneficiaries):
            raise ValueError("请选择有效的受益项目。")
        beneficiaries = sorted(set(beneficiaries))
        weights = data.get("weights") or {}
        if method == Allocation.CUSTOM and weights != batch.weights:
            try:
                if {str(pk): Decimal(str(weight)) for pk, weight in weights.items()} == {
                        str(pk): Decimal(str(weight)) for pk, weight in batch.weights.items()}:
                    weights = batch.weights
            except (AttributeError, InvalidOperation, ValueError):
                raise ValueError("项目比例格式无效。") from None
    else:
        matches = list(departments.filter(name=data["department"])[:2])
        department = matches[0] if len(matches) == 1 else None
    if department is None:
        raise ValueError("请选择本公司已确认的成本池部门。")
    Department.objects.select_for_update().get(pk=department.pk)

    configured_version = None
    if data.get("rule_id"):
        rule = AllocationRule.objects.select_for_update().filter(pk=data["rule_id"], department=department).first()
        if not rule or (not rule.active and not batch):
            raise ValueError("请选择本部门启用的分摊规则。")
        configured_version = batch.rule_version if batch else latest("allocation_rule", rule.pk)
        if not configured_version or configured_version.source_id != rule.pk:
            raise ValueError("此分摊单使用其他规则版本。")
        values = configured_version.payload
        method, weights, beneficiaries = values["method"], values["weights"], values["beneficiaries"]
        effective_start = values.get("starts_on")
        effective_end = values.get("ends_on")
        if effective_start and data["start"].isoformat() < str(effective_start)[:10]:
            raise ValueError("分摊期间早于该规则的生效日期。")
        if effective_end and data["end"].isoformat() > str(effective_end)[:10]:
            raise ValueError("分摊期间晚于该规则的失效日期。")
    else:
        method, weights, beneficiaries = rule_settings(data.get("method") or Allocation.HOURS,
            data.get("weights"), data.get("beneficiaries") or [], department)

    projects = list(eligible_projects(department, method, weights, beneficiaries)
                    .select_for_update().order_by("pk"))
    if not projects:
        raise ValueError("受益范围内没有已确认的项目。")
    if set(map(int, weights)) - {project.pk for project in projects}:
        raise ValueError("分摊规则中的受益项目已失效。")

    values = {"department": department.name[:80], "department_ref": department, "company_id": department.company_id,
              "start": data["start"], "end": data["end"], "amount": data["amount"], "method": method,
              "weights": weights, "beneficiary_ids": beneficiaries, "rule_version": configured_version}
    created = batch is None
    if created:
        if reference:
            batch, created = batches.get_or_create(reference=reference, defaults={**values, "created_by": user})
        else:
            batch = Allocation.objects.create(**values, created_by=user)
            created = True
    if not created:
        same_department = batch.department_ref_id == department.pk
        legacy = admin and batch.company_id is None and batch.department == department.name
        if ((not same_department and not legacy) or batch.status == "posted" or any(
                getattr(batch, key) != values[key] for key in (
                    "start", "end", "amount", "method", "weights", "beneficiary_ids", "rule_version",
                ))):
            return JsonResponse({"error": "分摊单号已入账或与原数据不符。"}, status=409)
        if legacy:
            batch.department_ref = department
            batch.company_id = department.company_id

    weights, inputs = bases(batch, projects)
    positive = {pk: weight for pk, weight in weights.items() if weight > 0}
    closed = set(FinalAccount.objects.filter(project_id__in=positive).values_list("project_id", flat=True))
    reason = "closed_project" if closed else ("zero_weight" if not positive else "")
    shares = split_amount(batch.amount, positive) if not reason else {}
    batch.status = "pending" if reason else "posted"
    batch.save(update_fields=("status", "department_ref", "company"))
    paid = sum(shares.values(), Decimal("0.00"))
    total_weight = sum(positive.values())
    floor_amounts = {pk: int(int(batch.amount * 100) * weight // total_weight) for pk, weight in positive.items()} if shares else {}
    version = record("allocation", batch, "allocate" if created else "retry", user, {
        "reference": batch.reference, "department": batch.department, "department_id": department.pk,
        "company_id": department.company_id, "start": batch.start, "end": batch.end, "amount": batch.amount,
        "status": batch.status, "rule": f"{method}_largest_remainder_v1", "reason": reason,
        "rule_version_id": batch.rule_version_id, "weights": {str(pk): weight for pk, weight in weights.items()},
        "inputs": inputs, "posted_amount": paid, "unallocated": batch.amount - paid,
        "beneficiaries": [{"project": project_data(project), "weight": weights[project.pk],
                           "amount": shares.get(project.pk, 0), "rounding_cent": (
                               int(shares[project.pk] * 100) - floor_amounts[project.pk] if project.pk in shares else 0
                           )} for project in projects],
    })
    for project in projects:
        amount = shares.get(project.pk)
        if amount:
            cost = Cost.objects.create(project=project, allocation=batch, kind="allocated", amount=amount,
                company_id=department.company_id, department=project.owner_department, occurred_on=batch.end,
                source_version=version)
            track_cost(cost, user, version, rule=method, weight=weights[project.pk], total_weight=total_weight)
    ActionLog.objects.create(actor=user, action="allocate", target=f"allocation:{batch.pk}",
                             details={"status": batch.status, "reason": reason})
    return JsonResponse({"id": batch.pk, "reference": batch.reference, "status": batch.status,
                         "reason": reason, "unallocated": batch.amount - paid})
