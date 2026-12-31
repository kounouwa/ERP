from calendar import monthrange
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace

from django.db.models import Prefetch, Q
from django.utils import timezone

from .allocation import pending_for
from .models import (BudgetLine, FinancialVersion, MarginAlertReview, ProjectAssignment,
                     RevenueCorrection, RevenueEvidence, RevenueRecognition, Review, Role, SystemParameter)
from .services import (ADMIN_ROLE, allows_person_amounts, assigned_projects, financial_projects,
                       approvals_complete, restricted_labor_projects)
from .versions import latest, record

ROLES = (Role.LEAD, Role.FINANCE, Role.MANAGEMENT, ADMIN_ROLE)
FINANCE = (Role.FINANCE, ADMIN_ROLE)
AMOUNTS = ('software_revenue', 'hardware_revenue', 'labor_cost', 'procurement_cost', 'other_cost',
           'unclassified_cost')
MARGIN_RULE = 'monthly_margin_warning_percent'
ZERO = Decimal('0.00')
CENT = Decimal('0.01')
MONEY_LIMIT = Decimal('1000000000000')
PLAN_MIN_RULE = 'monthly_plan_min_total'
PLAN_MAX_RULE = 'monthly_plan_max_total'


def month_value(value):
    if not isinstance(value, str) or len(value) != 7 or value[4] != '-':
        raise ValueError('请选择有效月份。')
    month = date.fromisoformat(value + '-01')
    if month.year < 1900 or month.year > 9998:
        raise ValueError('请选择有效月份。')
    return month


def month_key(month):
    return month.isoformat()[:7]


def previous_month(month):
    return month.replace(month=month.month - 1) if month.month > 1 else date(month.year - 1, 12, 1)


def month_suggestions(project, preferred):
    start = project.starts_on.replace(day=1) if project.starts_on else preferred
    end = project.ends_on.replace(day=1) if project.ends_on else max(start, preferred).replace(month=12)
    if start > end:
        start = end
    return [month_key(date(n // 12, n % 12 + 1, 1))
            for n in range(start.year * 12 + start.month - 1,
                           min(end.year * 12 + end.month, start.year * 12 + start.month - 1 + 120))]


def annual_budget_months(project, budget):
    """Deterministically spread an annual frozen total over the project period."""
    if project.starts_on:
        start = project.starts_on.replace(day=1)
    elif budget.frozen_at:
        start = timezone.localtime(budget.frozen_at).date().replace(month=1, day=1)
    elif budget.created_at:
        start = timezone.localtime(budget.created_at).date().replace(month=1, day=1)
    else:
        start = timezone.localdate().replace(month=1, day=1)
    if project.ends_on:
        end = project.ends_on.replace(day=1)
    else:
        end = date(start.year + (start.month - 1 + 11) // 12, (start.month - 1 + 11) % 12 + 1, 1)
    if end < start:
        end = start
    months = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month) and len(months) < 120:
        months.append(date(year, month, 1))
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return months


def annual_baseline_line(project, budget, month):
    months = annual_budget_months(project, budget)
    if month not in months or budget.amount <= 0:
        return None
    cents = int(budget.amount * 100)
    base, remainder = divmod(cents, len(months))
    index = months.index(month)
    share = base + (1 if index >= len(months) - remainder else 0)
    return SimpleNamespace(
        software_revenue=ZERO, hardware_revenue=ZERO, labor_cost=ZERO, procurement_cost=ZERO,
        other_cost=ZERO, unclassified_cost=(Decimal(share) / 100).quantize(CENT),
        note='年度冻结预算按项目执行月份自动拆分，待分类/未分摊，尚未确认成本类别',
        month=month,
    )


def persist_annual_baseline(project, user):
    budget = project.budgets.filter(frozen=True).order_by('-pk').first()
    if budget is None:
        raise ValueError('请先冻结年度预算，再生成月度明细。')
    if budget.lines.exists():
        raise ValueError('该冻结预算已有月度明细，无需重复生成。')
    months = annual_budget_months(project, budget)
    rows = [annual_baseline_line(project, budget, month) for month in months]
    rows = [row for row in rows if row is not None]
    if not rows:
        raise ValueError('该年度预算没有可生成的月度明细，请核对冻结金额和项目周期。')
    BudgetLine.objects.bulk_create([
        BudgetLine(budget=budget, month=row.month, software_revenue=row.software_revenue,
                   hardware_revenue=row.hardware_revenue, labor_cost=row.labor_cost,
                   procurement_cost=row.procurement_cost, other_cost=row.other_cost,
                   unclassified_cost=row.unclassified_cost,
                   note=row.note, updated_by=user)
        for row in rows
    ])
    return budget, rows


def month_baseline(project, month):
    # Later versions that carry this month's amounts forward preserve its review basis.
    budgets = list(project.budgets.filter(frozen=True).order_by('-pk').prefetch_related(
        Prefetch('lines', queryset=BudgetLine.objects.all().order_by('month'), to_attr='all_lines')))
    if not budgets:
        return None, None
    latest = budgets[0]
    if not latest.all_lines:
        # Historical annual-only frozen versions still provide a usable, exact
        # proportional monthly comparison before the one-click baseline is saved.
        line = annual_baseline_line(project, latest, month)
        return (latest, budget_figures(line)) if line is not None else (None, None)
    active, chosen = None, None
    for budget in budgets:
        candidate = next((line for line in budget.all_lines if line.month == month), None)
        if candidate is None:
            break
        if active and any(getattr(candidate, key) != getattr(active, key) for key in AMOUNTS):
            break
        active, chosen = candidate, budget
    return chosen, budget_figures(active)


def amount(value):
    if not isinstance(value, (str, int, float)) or type(value) is bool or len(str(value)) > 32:
        raise ValueError('金额格式无效。')
    try:
        parsed = Decimal(str(value))
        if not parsed.is_finite() or not ZERO <= parsed < MONEY_LIMIT or parsed.quantize(CENT) != parsed:
            raise ValueError('金额须为非负数，最多两位小数，并且小于一万亿元。')
    except InvalidOperation as exc:
        raise ValueError('金额格式无效。') from exc
    return parsed.quantize(CENT)


def prepare_lines(project, rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 120:
        raise ValueError('月度预算须包含 1 至 120 个月。')
    items = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('预算行格式无效。')
        month = month_value(row.get('month'))
        if month in items:
            raise ValueError('预算月份重复。')
        if ((project.starts_on and month < project.starts_on.replace(day=1)) or
                (project.ends_on and month > project.ends_on.replace(day=1))):
            raise ValueError('预算月份须处于项目起止日期内。')
        note = row.get('note', '')
        if not isinstance(note, str) or len(note) > 255:
            raise ValueError('月度说明最多 255 字。')
        items[month] = {**{
            key: ZERO if key == 'unclassified_cost' and row.get(key) is None else amount(row.get(key))
            for key in AMOUNTS
        }, 'note': note.strip()}
    for key in AMOUNTS:
        if sum(item[key] for item in items.values()) >= MONEY_LIMIT:
            raise ValueError('预算累计金额超出系统上限。')
    total = sum(item['labor_cost'] + item['procurement_cost'] + item['other_cost'] +
                item['unclassified_cost'] for item in items.values())
    if total >= MONEY_LIMIT:
        raise ValueError('预算累计成本超出系统上限。')
    return items, total


def project_scope(user, profile):
    if profile.role == Role.LEAD:
        return assigned_projects(user, profile, (ProjectAssignment.LEAD,)).filter(
            company__isnull=False, archived=False)
    return financial_projects(user, profile).filter(archived=False)


def project_ready(project):
    return project.ownership_confirmed and bool(project.company_id and project.owner_department_id)


def budget_state(project):
    frozen = project.budgets.filter(frozen=True).order_by('-pk').first()
    draft = (project.budgets.filter(frozen=False, returned_reason='', withdrawn=False, lines__isnull=False)
             .filter(pk__gt=frozen.pk if frozen else 0).distinct().order_by('-pk').first())
    latest_return = (project.budgets.filter(frozen=False, withdrawn=False, lines__isnull=False)
                     .exclude(returned_reason='').filter(pk__gt=frozen.pk if frozen else 0).distinct()
                     .order_by('-pk').first())
    if latest_return and draft and latest_return.pk < draft.pk:
        latest_return = None
    return frozen, draft, latest_return


def budget_token(frozen, draft, returned):
    tokens = []
    for item in (frozen, draft, returned):
        version = latest('budget', item.pk) if item else None
        tokens.append(version.pk if version else -item.pk if item else 0)
    return ':'.join(map(str, tokens))


def submitted(budget):
    version = latest('budget', budget.pk)
    return bool(version and version.action == 'monthly_submitted')


def lines_snapshot(budget):
    return [{**row, 'month': month_key(row['month'])} for row in
            budget.lines.values('month', *AMOUNTS, 'note')]


def write_lines(budget, rows, user):
    budget.lines.exclude(month__in=rows).delete()
    for month, row in rows.items():
        BudgetLine.objects.update_or_create(budget=budget, month=month, defaults={**row, 'updated_by': user})


def margin(revenue, cost):
    return (revenue - cost) * 100 / revenue if revenue > 0 else None


def figures(income, labor, direct, other, **details):
    unclassified = details.pop('unclassified', ZERO)
    cost = labor + direct + other + unclassified if labor is not None else None
    return {**details, 'revenue': income, 'labor': labor, 'direct': direct, 'other': other,
            'unclassified': unclassified, 'cost': cost,
            'gross': income - cost if income is not None and cost is not None else None,
            'margin': round(rate, 2) if income is not None and cost is not None and (rate := margin(income, cost)) is not None else None}


def budget_figures(line):
    if line is None:
        return None
    return figures(line.software_revenue + line.hardware_revenue, line.labor_cost, line.procurement_cost,
                   line.other_cost, unclassified=line.unclassified_cost,
                   software=line.software_revenue, hardware=line.hardware_revenue)


def budget_info(item):
    if item is None:
        return None
    version = latest('budget', item.pk)
    return {'id': item.pk, 'note': item.note, 'returnedReason': item.returned_reason,
            'version': version.pk if version else None, 'frozenAt': item.frozen_at, 'lines': lines_snapshot(item)}


def month_actual(project, profile, month):
    end = month.replace(day=monthrange(month.year, month.month)[1])
    costs = list(project.costs.filter(occurred_on__range=(month, end)).order_by('pk')
                 .values_list('id', 'kind', 'amount', 'person_id', 'entry__author_id'))
    income = list(RevenueRecognition.objects.filter(evidence__project=project, recognized_on__range=(month, end))
                  .order_by('pk').values_list('id', 'amount'))
    corrections = list(RevenueCorrection.objects.filter(recognition__evidence__project=project,
                        corrected_on__range=(month, end)).order_by('pk').values_list('id', 'amount'))
    pending = list(project.entries.filter(day__range=(month, end), posted=False, withdrawn=False).order_by('pk')
                   .values_list('id', 'project_review', 'resource_review', 'ownership_confirmed'))
    undated = list(project.costs.filter(occurred_on__isnull=True).order_by('pk').values_list('id', flat=True))
    evidence = RevenueEvidence.objects.filter(project=project, expected_on__lte=end,
                                               withdrawal__isnull=True)
    pending_revenue = []
    for item in evidence.prefetch_related('recognitions').order_by('pk'):
        if sum((r.amount for r in item.recognitions.all() if r.recognized_on <= end), ZERO) < item.amount:
            pending_revenue.append(item.pk)
    totals = defaultdict(lambda: ZERO)
    for _, kind, value, _, _ in costs:
        totals[kind] += value
    revenue = sum((x[1] for x in income), ZERO) - sum((x[1] for x in corrections), ZERO)
    project_hidden = bool(restricted_labor_projects([project.pk], profile))
    if profile.role == Role.LEAD and not allows_person_amounts(profile):
        # A period is a smaller disclosure cell than the existing project total.
        project_hidden |= bool(totals['labor'] + totals['expense'])
    if not allows_person_amounts(profile) and totals['expense']:
        # Individual direct expenses are also sensitive when split by month.
        project_hidden |= len({person or author for _, kind, _, person, author in costs
                               if kind == 'expense' and (person or author)}) < 2
    actual = figures(revenue, None if project_hidden else totals['labor'],
                      None if project_hidden else totals['expense'], totals['allocated'])
    allocations = sorted(batch.pk for batch in pending_for(project) if batch.start <= end and batch.end >= month)
    evidence_ids = {'pendingAllocations': allocations, 'costs': [row[0] for row in costs], 'recognized': [row[0] for row in income],
                    'reversed': [row[0] for row in corrections], 'pendingEntries': pending,
                    'undatedCosts': undated, 'pendingRevenue': pending_revenue}
    counts = {'pendingAllocations': len(allocations), 'pendingEntries': len(pending), 'pendingRevenue': len(pending_revenue), 'undated': len(undated),
              'costRecords': len(costs), 'revenueRecords': len(income) + len(corrections),
              'readyToPost': sum(approvals_complete(project_review, resource_review, confirmed, department_id,
                                                     project.owner_department_id, project.ownership_confirmed)
                                 for _, project_review, resource_review, confirmed, department_id in
                                 project.entries.filter(day__range=(month, end), posted=False, withdrawn=False)
                                 .values_list('id', 'project_review', 'resource_review',
                                              'ownership_confirmed', 'department_at_occurrence_id'))}
    return actual, evidence_ids, counts


def margin_rule(lock=False):
    rules = SystemParameter.objects.filter(key=MARGIN_RULE)
    if lock:
        rules = rules.select_for_update()
    item = rules.first()
    return item if item and type(item.value) is int and 0 <= item.value <= 100 else None


def monthly_plan_limits():
    values = dict(SystemParameter.objects.filter(key__in=(PLAN_MIN_RULE, PLAN_MAX_RULE))
                  .values_list('key', 'value'))
    def valid(key, fallback):
        value = values.get(key)
        return value if type(value) in (int, float) and 0 <= value < 10**12 else fallback
    return valid(PLAN_MIN_RULE, 10000), valid(PLAN_MAX_RULE, 50000)


def alert_for(project, month, frozen, plan, rule):
    if plan is None or rule is None:
        return None
    raw = margin(plan['revenue'], plan['cost'])
    if not (plan['gross'] < 0 or raw is not None and raw < rule.value):
        return None
    basis = {'frozenBudget': frozen.pk, 'ruleUpdatedAt': rule.updated_at.isoformat()}
    reviews = list(project.margin_alert_reviews.filter(month=month).order_by('pk'))
    matching = {row.kind: row for row in reviews if row.basis == basis}
    return {'threshold': rule.value, 'basis': basis, 'feedback': alert_note(matching.get(MarginAlertReview.FEEDBACK)),
            'confirmed': alert_note(matching.get(MarginAlertReview.CONFIRMED)),
            'history': [{**alert_note(row), 'kind': row.kind, 'current': row.basis == basis} for row in reviews]}


def alert_note(row):
    return {'id': row.pk, 'note': row.note, 'actor': row.actor_name, 'at': row.created_at} if row else None


def month_review(project, month, basis):
    versions = list(FinancialVersion.objects.filter(kind='monthly_final', source_id=project.pk,
                    payload__month=month_key(month)).order_by('number'))
    notes = [{'id': item.pk, 'action': item.action, 'actor': (item.actor or {}).get('name'),
              'at': item.created_at, 'note': item.payload['note'], 'current': item.payload['basis'] == basis}
             for item in versions]
    current = [item for item in notes if item['current']]
    return {'status': current[-1]['action'] if current else 'stale' if notes else 'draft',
            'notes': notes, 'current': current[-1] if current else None}


def account_state(project, profile, month, frozen, plan):
    actual, evidence, counts = month_actual(project, profile, month)
    version = latest('budget', frozen.pk) if frozen else None
    # Lists are used so the in-memory basis matches the JSON representation on read.
    evidence['pendingEntries'] = [list(row) for row in evidence['pendingEntries']]
    basis = {'frozenBudget': frozen.pk if frozen else None, 'frozenVersion': version.pk if version else None, **evidence}
    review = month_review(project, month, basis)
    blocked = bool(month >= timezone.localdate().replace(day=1) or plan is None or
                   counts['pendingEntries'] or counts['pendingRevenue'] or counts['pendingAllocations'] or counts['undated'])
    return actual, counts, basis, review, blocked


def lead_name(project, day):
    assignment = project.assignments.filter(role=ProjectAssignment.LEAD, legacy=False, starts_on__lte=day).filter(
        Q(ends_on__isnull=True) | Q(ends_on__gte=day)).select_related('user').order_by('-starts_on', 'pk').first()
    if not assignment and project.assignments.exists():
        return '待确认负责人'
    lead = assignment.user if assignment else project.lead
    return lead.first_name or lead.get_username()


def project_data(project):
    return {'id': project.pk, 'code': project.code, 'name': project.name, 'contract': project.contract_amount,
            'lead': lead_name(project, timezone.localdate()), 'start': project.starts_on, 'end': project.ends_on,
            'plannedCost': project.planned_cost, 'projectType': project.get_project_type_display(),
            'revenueMethod': project.get_revenue_method_display()}


def make_version(project, user, month, action, note, basis):
    return record('monthly_final', project, action, user, {'month': month_key(month), 'note': note, 'basis': basis}, project.pk)
