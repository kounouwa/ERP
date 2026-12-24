import calendar
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_date

from .models import (FinalAccount, Project, RevenueCorrection, RevenueEvidence,
                     RevenueRecognition, Role, StaffRate)
from .services import ADMIN_ROLE, financial_projects, scope_company
from .locking import lock_project, serialize_sqlite_write


def _money(value):
    return format(value or Decimal("0.00"), ".2f")


def _day(value):
    parsed = parse_date(value) if isinstance(value, str) else None
    if parsed is None:
        raise ValueError("日期格式无效。")
    return parsed


def _amount(value):
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("金额格式无效。")
    if not parsed.is_finite() or parsed <= 0 or parsed >= Decimal("100000000000000"):
        raise ValueError("金额必须大于 0。")
    if parsed != parsed.quantize(Decimal("0.01")):
        raise ValueError("金额最多支持两位小数。")
    return parsed


def _projects(user, profile):
    projects = financial_projects(user, profile).select_related("owner_department", "company")
    if profile.role != ADMIN_ROLE:
        projects = projects.filter(company_id=scope_company(profile))
    return projects


def _reject_closed_project(project):
    if FinalAccount.objects.select_for_update().filter(project=project).exists():
        return JsonResponse({"error": "项目已最终决算并锁定，收入凭据、确认和冲销不可继续写入。"}, status=409)
    return None


def summary(user, profile, query):
    from .models import Cost, Entry, ProjectMonthlyPlan

    today = timezone.localdate()
    first_month = today.replace(day=1)
    months = []
    for offset in range(3):
        month_number = first_month.month + offset
        year = first_month.year + (month_number - 1) // 12
        month = (month_number - 1) % 12 + 1
        months.append(date(year, month, 1))
    filters = {}
    year = today.year
    quarter = None
    try:
        if query.get("year"):
            year = int(query["year"])
        if query.get("quarter"):
            quarter = int(query["quarter"])
    except (ValueError, TypeError):
        return {"error": "年度或季度筛选值无效。"}
    if not 1900 <= year <= 9999 or quarter not in (None, 1, 2, 3, 4):
        return {"error": "年度或季度筛选值无效。"}
    project_type = query.get("type", "").strip()
    department_id = query.get("department", "").strip()
    search = query.get("q", "").strip()[:120]
    projects = _projects(user, profile)
    if project_type:
        projects = projects.filter(project_type=project_type)
    if department_id.isdigit():
        projects = projects.filter(owner_department_id=int(department_id))
    elif department_id:
        projects = projects.filter(owner_department__name=department_id)
    if search:
        people_matches = Project.objects.filter(
            assignments__user__is_active=True,
        ).filter(Q(assignments__user__first_name__icontains=search)
                 | Q(assignments__user__username__icontains=search)
                 | Q(assignments__user__erp_profile__employee_code__icontains=search)).values("pk")
        projects = projects.filter(Q(code__icontains=search) | Q(name__icontains=search)
                                   | Q(project_type__icontains=search) | Q(pk__in=people_matches))
    projects = projects.distinct().order_by("code")
    ids = list(projects.values_list("pk", flat=True))
    closed_project_ids = set(FinalAccount.objects.filter(project_id__in=ids).values_list("project_id", flat=True))
    rows = []
    confirmed_total = Decimal("0.00")
    accepted_total = Decimal("0.00")
    invoiced_total = Decimal("0.00")
    forecasts = {month: Decimal("0.00") for month in months}
    department_rows = {}
    annual_start, annual_end = date(year, 1, 1), date(year, 12, 31)
    if quarter:
        period_start = date(year, (quarter - 1) * 3 + 1, 1)
        period_end = date(year, period_start.month + 2,
                          calendar.monthrange(year, period_start.month + 2)[1])
    else:
        period_start, period_end = annual_start, annual_end
    annual_budget = quarter_budget = Decimal("0.00")
    period_cost = labor_cost = Decimal("0.00")
    for project in projects:
        evidence = list(RevenueEvidence.objects.filter(project=project, withdrawal__isnull=True).prefetch_related(
            "recognitions__corrections"))
        confirmed = Decimal("0.00")
        for item in evidence:
            recognized = sum((row.amount - sum((correction.amount for correction in row.corrections.all()), Decimal("0.00"))
                              for row in item.recognitions.all()), Decimal("0.00"))
            if item.kind == RevenueEvidence.SIGNATURE:
                accepted_total += recognized
            elif item.kind == RevenueEvidence.INVOICE:
                invoiced_total += recognized
            if item.kind == project.revenue_method:
                confirmed += recognized
                month = item.expected_on.replace(day=1)
                if month in forecasts and item.expected_on >= today:
                    forecasts[month] += item.amount - recognized
        confirmed_total += confirmed
        department_name = project.owner_department.name if project.owner_department_id else project.department
        plan_query = ProjectMonthlyPlan.objects.filter(project=project, active=True, month__year=year)
        lifetime_plans = list(ProjectMonthlyPlan.objects.filter(project=project, active=True))
        lifetime_plan = sum((p.labor_cost + p.direct_cost + p.allocated_cost for p in lifetime_plans), Decimal("0.00"))
        annual_plan = sum((p.labor_cost + p.direct_cost + p.allocated_cost for p in plan_query), Decimal("0.00"))
        period_plans = list(plan_query.filter(month__gte=period_start.replace(day=1), month__lte=period_end.replace(day=1)))
        planned = sum((p.labor_cost + p.direct_cost + p.allocated_cost for p in period_plans), Decimal("0.00"))
        frozen_budget = project.budgets.filter(frozen=True).order_by("-frozen_at", "-pk").first()
        baseline = frozen_budget.amount if frozen_budget else lifetime_plan
        annual_share = (baseline * annual_plan / lifetime_plan).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if lifetime_plan else Decimal("0.00")
        period_share = (baseline * planned / lifetime_plan).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if lifetime_plan else Decimal("0.00")
        annual_budget += annual_share
        quarter_budget += period_share
        actual_costs = Cost.objects.filter(project=project, occurred_on__gte=period_start,
                                           occurred_on__lte=period_end)
        cost_total = actual_costs.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        actual_labor = actual_costs.filter(kind="labor").aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        actual_hours = Decimal(Entry.objects.filter(project=project, posted=True, day__gte=period_start,
                                                    day__lte=period_end).aggregate(total=Sum("minutes"))["total"] or 0) / Decimal("60")
        planned_labor = sum((p.labor_cost for p in period_plans), Decimal("0.00"))
        planned_hours = Decimal("0.00")
        if planned_labor:
            assigned_ids = project.assignments.filter(legacy=False).values_list("user_id", flat=True)
            rates = [StaffRate.objects.filter(user_id=person_id, starts_on__lte=period_end)
                .filter(Q(ends_on__isnull=True) | Q(ends_on__gte=period_start))
                .order_by("-starts_on").values_list("hourly_rate", flat=True).first()
                for person_id in assigned_ids]
            rates = [rate for rate in rates if rate]
            if rates:
                planned_hours = (planned_labor / (sum(rates, Decimal("0.00")) / len(rates))).quantize(Decimal("0.01"))
        period_cost += cost_total
        labor_cost += actual_labor
        person_rows = []
        for assignment in project.assignments.filter(legacy=False, user__is_active=True).select_related("user", "user__erp_profile", "user__erp_profile__position"):
            person_minutes = Entry.objects.filter(project=project, author=assignment.user, posted=True,
                day__gte=period_start, day__lte=period_end).aggregate(total=Sum("minutes"))["total"] or 0
            person_rows.append({"name": assignment.user.first_name or assignment.user.get_username(),
                "employeeCode": assignment.user.erp_profile.employee_code if hasattr(assignment.user, "erp_profile") else "",
                "position": assignment.user.erp_profile.position.name if hasattr(assignment.user, "erp_profile") and assignment.user.erp_profile.position_id else "",
                "role": assignment.get_role_display(), "hours": _money(Decimal(person_minutes) / Decimal("60"))})
        rows.append({"id": project.pk, "code": project.code, "name": project.name,
            "department": department_name, "departmentId": project.owner_department_id,
            "closed": project.pk in closed_project_ids,
            "type": project.get_project_type_display(), "typeCode": project.project_type,
            "contract": _money(project.contract_amount), "confirmed": _money(confirmed),
            "method": project.get_revenue_method_display(), "plan": _money(period_share),
            "monthlyPlan": _money(planned),
            "actualCost": _money(cost_total), "variance": _money(cost_total - planned),
            "plannedLabor": _money(planned_labor), "actualLabor": _money(actual_labor),
            "plannedHours": _money(planned_hours), "actualHours": _money(actual_hours),
            "people": person_rows})
        bucket = department_rows.setdefault(department_name, {"department": department_name, "projects": 0,
            "confirmed": Decimal("0.00"), "plan": Decimal("0.00"), "actualCost": Decimal("0.00")})
        bucket["projects"] += 1
        bucket["confirmed"] += confirmed
        bucket["plan"] += period_share
        bucket["actualCost"] += cost_total
    annual_revenue = _period_income(ids, annual_start, annual_end)
    quarter_revenue = _period_income(ids, period_start, period_end)
    period_revenue = quarter_revenue if quarter else annual_revenue
    return {"confirmedTotal": _money(confirmed_total), "acceptedTotal": _money(accepted_total),
        "invoicedTotal": _money(invoiced_total), "forecast": [{"month": month.isoformat()[:7], "amount": _money(amount)} for month, amount in forecasts.items()], "forecastTotal": _money(sum(forecasts.values(), Decimal("0.00"))), "projects": rows,
        "departments": [{**item, "confirmed": _money(item["confirmed"]), "plan": _money(item["plan"]),
                         "actualCost": _money(item["actualCost"]), "variance": _money(item["actualCost"] - item["plan"])} for item in department_rows.values()],
        "filters": {"year": year, "quarter": quarter, "type": project_type, "department": department_id, "q": search},
        "annualBudget": _money(annual_budget), "quarterBudget": _money(quarter_budget),
        "annualRevenue": _money(annual_revenue), "quarterRevenue": _money(quarter_revenue),
        "periodRevenue": _money(period_revenue),
        "operatingDifference": _money(period_revenue - period_cost),
        "totalCost": _money(period_cost), "laborCost": _money(labor_cost),
        "periodBudget": _money(quarter_budget), "costVariance": _money(period_cost - quarter_budget),
        "period": {"start": period_start.isoformat(), "end": period_end.isoformat()}}


def evidence_rows(user, profile, project_id):
    project = _projects(user, profile).filter(pk=project_id).first()
    if project is None:
        return None
    closed = FinalAccount.objects.filter(project=project).exists()
    items = RevenueEvidence.objects.filter(project=project, withdrawal__isnull=True).prefetch_related("recognitions__corrections").order_by("expected_on", "pk")
    return _evidence_detail(items, can_write=_can_write(profile) and not closed)


def _evidence_detail(items, can_write):
    rows = []
    for item in items:
        recognitions = []
        confirmed = Decimal("0.00")
        for row in item.recognitions.all():
            correction_rows = list(row.corrections.select_related("created_by").order_by("created_at", "pk"))
            corrected = sum((correction.amount for correction in correction_rows), Decimal("0.00"))
            net = row.amount - corrected
            confirmed += net
            recognitions.append({"id": row.pk, "amount": _money(row.amount), "corrected": _money(corrected),
                "net": _money(net), "recognizedOn": row.recognized_on,
                "corrections": [{"id": correction.pk, "amount": _money(correction.amount),
                    "date": correction.corrected_on, "reason": correction.reason,
                    "actor": correction.created_by.first_name or correction.created_by.get_username(),
                    "createdAt": correction.created_at} for correction in correction_rows]})
        rows.append({"id": item.pk, "kind": item.kind, "reference": item.reference,
            "amount": _money(item.amount), "expectedOn": item.expected_on, "confirmed": _money(confirmed),
            "remaining": _money(item.amount - confirmed), "recognitions": recognitions,
            "canWrite": can_write,
            "canDelete": bool(can_write and not item.recognitions.exists()
                              and not FinalAccount.objects.filter(project=item.project).exists())})
    return rows


def _period_income(project_ids, start, end):
    recognized = RevenueRecognition.objects.filter(evidence__project_id__in=project_ids,
        recognized_on__gte=start, recognized_on__lte=end).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    reversed_amount = RevenueCorrection.objects.filter(recognition__evidence__project_id__in=project_ids,
        corrected_on__gte=start, corrected_on__lte=end).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    return recognized - reversed_amount


def _can_write(profile):
    return profile.role in (Role.FINANCE, ADMIN_ROLE)


@serialize_sqlite_write
def create_evidence(user, profile, data):
    if not _can_write(profile):
        return JsonResponse({"error": "只有财务可维护收入凭据。"}, status=403)
    project = _projects(user, profile).filter(pk=data.get("project")).first()
    if project is None:
        return JsonResponse({"error": "项目不在当前授权范围内。"}, status=404)
    kind = str(data.get("kind", ""))
    reference = str(data.get("reference", "")).strip()
    if kind not in dict(RevenueEvidence.KINDS) or kind != project.revenue_method:
        return JsonResponse({"error": "凭据类型必须与项目收入确认方式一致。"}, status=422)
    if not reference or len(reference) > 100:
        return JsonResponse({"error": "凭据编号不能为空且最多 100 个字符。"}, status=422)
    try:
        amount = _amount(data.get("amount"))
        expected_on = _day(data.get("expectedOn"))
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=422)
    try:
        with transaction.atomic():
            project = lock_project(project.pk)
            prior = RevenueEvidence.objects.select_for_update().filter(project=project, kind=kind,
                                                                       reference=reference).first()
            if prior:
                if (prior.amount, prior.expected_on) == (amount, expected_on):
                    return JsonResponse({"id": prior.pk, "replayed": True})
                return JsonResponse({"error": "凭据编号已用于不同内容。"}, status=409)
            closed = _reject_closed_project(project)
            if closed:
                return closed
            prior_amount = RevenueEvidence.objects.filter(project=project, withdrawal__isnull=True).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
            if prior_amount + amount > project.contract_amount:
                return JsonResponse({"error": "凭据金额超过项目合同未分配余额。"}, status=422)
            revenue = RevenueEvidence.objects.create(project=project, kind=kind, reference=reference, amount=amount, expected_on=expected_on, created_by=user)
    except IntegrityError:
        prior = RevenueEvidence.objects.filter(project=project, kind=kind, reference=reference).first()
        if prior and (prior.amount, prior.expected_on) == (amount, expected_on):
            return JsonResponse({"id": prior.pk, "replayed": True})
        return JsonResponse({"error": "凭据编号已用于其他收入记录。"}, status=409)
    return JsonResponse({"id": revenue.pk}, status=201)


@serialize_sqlite_write
def recognize(user, profile, data):
    if not _can_write(profile):
        return JsonResponse({"error": "只有财务可确认收入。"}, status=403)
    project = _projects(user, profile).filter(pk=data.get("project")).first()
    if project is None:
        return JsonResponse({"error": "项目不在当前授权范围内。"}, status=404)
    key = str(data.get("requestKey", "")).strip()
    if not key or len(key) > 80:
        return JsonResponse({"error": "请提供不超过 80 个字符的确认幂等编号。"}, status=422)
    try:
        amount = _amount(data.get("amount"))
        recognized_on = _day(data.get("recognizedOn"))
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=422)
    try:
        with transaction.atomic():
            project = lock_project(project.pk)
            evidence = RevenueEvidence.objects.select_for_update().filter(
                pk=data.get("evidence"), project=project, kind=project.revenue_method,
                withdrawal__isnull=True,
            ).first()
            if evidence is None:
                return JsonResponse({"error": "收入依据无效。"}, status=404)
            prior = RevenueRecognition.objects.filter(evidence=evidence, request_key=key).first()
            if prior:
                if (prior.amount, prior.recognized_on) == (amount, recognized_on):
                    return JsonResponse({"id": prior.pk, "replayed": True})
                return JsonResponse({"error": "幂等编号已用于不同金额或日期。"}, status=409)
            closed = _reject_closed_project(project)
            if closed:
                return closed
            evidence_confirmed = sum((row.amount - (row.corrections.aggregate(total=Sum("amount"))["total"] or Decimal("0.00"))
                                      for row in evidence.recognitions.all()), Decimal("0.00"))
            if evidence_confirmed + amount > evidence.amount:
                return JsonResponse({"error": "确认金额超过该凭据剩余金额。"}, status=422)
            project_confirmed = sum((row.amount - (row.corrections.aggregate(total=Sum("amount"))["total"] or Decimal("0.00"))
                for row in RevenueRecognition.objects.filter(evidence__project=project)), Decimal("0.00"))
            if project_confirmed + amount > project.contract_amount:
                return JsonResponse({"error": "确认金额超过项目合同金额。"}, status=422)
            item = RevenueRecognition.objects.create(evidence=evidence, request_key=key, amount=amount, recognized_on=recognized_on, created_by=user)
    except IntegrityError:
        prior = RevenueRecognition.objects.filter(evidence_id=data.get("evidence"), evidence__project=project,
                                                  request_key=key).first()
        if prior and (prior.amount, prior.recognized_on) == (amount, recognized_on):
            return JsonResponse({"id": prior.pk, "replayed": True})
        return JsonResponse({"error": "收入已由相同确认编号提交。"}, status=409)
    return JsonResponse({"id": item.pk}, status=201)


@serialize_sqlite_write
def correct(user, profile, data):
    if not _can_write(profile):
        return JsonResponse({"error": "只有财务可冲销收入确认。"}, status=403)
    project = _projects(user, profile).filter(pk=data.get("project")).first()
    if project is None:
        return JsonResponse({"error": "项目不在当前授权范围内。"}, status=404)
    key = str(data.get("requestKey", "")).strip()
    reason = str(data.get("reason", "")).strip()
    if not key or len(key) > 80 or not reason or len(reason) > 255:
        return JsonResponse({"error": "请填写冲销幂等编号和不超过 255 字的原因。"}, status=422)
    try:
        amount = _amount(data.get("amount"))
        corrected_on = _day(data.get("correctedOn"))
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=422)
    try:
        with transaction.atomic():
            project = lock_project(project.pk)
            recognition = RevenueRecognition.objects.select_for_update().filter(
                pk=data.get("recognition"), evidence__project=project,
                evidence__kind=project.revenue_method).first()
            if recognition is None:
                return JsonResponse({"error": "收入确认记录无效。"}, status=404)
            prior = RevenueCorrection.objects.filter(recognition=recognition, request_key=key).first()
            if prior:
                if (prior.amount, prior.corrected_on, prior.reason) == (amount, corrected_on, reason):
                    return JsonResponse({"id": prior.pk, "replayed": True})
                return JsonResponse({"error": "幂等编号已用于其他冲销。"}, status=409)
            closed = _reject_closed_project(project)
            if closed:
                return closed
            corrected = recognition.corrections.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
            if corrected + amount > recognition.amount:
                return JsonResponse({"error": "冲销金额超过原确认记录剩余金额。"}, status=422)
            if corrected_on < recognition.recognized_on:
                return JsonResponse({"error": "冲销日期不能早于原收入确认日期。"}, status=422)
            item = RevenueCorrection.objects.create(recognition=recognition, request_key=key, amount=amount,
                corrected_on=corrected_on, reason=reason, created_by=user)
    except IntegrityError:
        prior = RevenueCorrection.objects.filter(recognition_id=data.get("recognition"),
            recognition__evidence__project=project, request_key=key).first()
        if prior and (prior.amount, prior.corrected_on, prior.reason) == (amount, corrected_on, reason):
            return JsonResponse({"id": prior.pk, "replayed": True})
        return JsonResponse({"error": "收入冲销已由相同确认编号提交。"}, status=409)
    return JsonResponse({"id": item.pk}, status=201)
