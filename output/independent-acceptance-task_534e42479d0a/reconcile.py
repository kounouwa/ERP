"""Read-only reconciliation of the thirty WDERP demonstration projects."""

import argparse
import csv
import hashlib
import hmac
import json
import os
import sys
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path


OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
CODES = [f'WD-{dept}-{n:02d}' for dept in ('AI', 'APP', 'DATA') for n in range(1, 11)]
PEOPLE = {f'WD{n:04d}': f'P{n:02d}' for n in range(1, 29)}
ZERO = Decimal('0.00')
DEMO = Path(os.environ['TEMP']) / 'wderp-demo-20261217.sqlite3'
SNAPSHOT = (Path(os.environ['LOCALAPPDATA']) / 'ERPWorkbench' / 'migration-backups'
            / 'demo-import-task_178477f4888e' / 'source.sqlite3')


def month(day, offset=0):
    year, index = divmod(day.year * 12 + day.month - 1 + offset, 12)
    return date(year, index + 1, 1)


def total(values):
    return sum(values, ZERO)


def money(value):
    return value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def encode(value):
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, 'f')
    raise TypeError(type(value).__name__)


def write_json(name, data):
    (OUT / name).write_text(json.dumps(data, default=encode, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def write_csv(name, rows):
    with (OUT / name).open('w', newline='', encoding='utf-8-sig') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


@contextmanager
def reader(sqlite):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT))
    os.environ['DJANGO_SETTINGS_MODULE'] = 'finance_site.settings'
    uri = sqlite.resolve(strict=True).as_uri() + '?mode=ro' if sqlite else None
    if uri:
        os.environ['ERP_DJANGO_DB'] = 'sqlite'
        os.environ['ERP_SQLITE_PATH'] = uri
    else:
        os.environ.pop('ERP_DJANGO_DB', None)
    import django
    from django.db import connection

    django.setup()
    if connection.vendor != ('sqlite' if sqlite else 'mysql'):
        raise RuntimeError('Unexpected database engine')
    if uri:
        connection.settings_dict['NAME'] = uri
    elif str(connection.settings_dict['PORT']) != '3307':
        raise RuntimeError('Unexpected formal database port')
    try:
        with connection.cursor() as cursor:
            if sqlite:
                cursor.execute('PRAGMA query_only = ON')
                cursor.execute('BEGIN')
            else:
                cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
                cursor.execute('START TRANSACTION READ ONLY')
            try:
                yield
            finally:
                cursor.execute('ROLLBACK')
    finally:
        connection.close()


def qa13_checks(models, projects, budgets, versions, plans, milestones, evidence, recognitions,
                corrections, finals, drafts, company_ids, clean_source):
    """Identify the documented QA13 changes by project and business values across PK mappings."""
    from django.db.models import Q

    day = date(2026, 12, 17)
    supplemental = {'WD-APP-03': ('01', ('25.37', '100.00')),
                    'WD-APP-04': ('01', ('0.01',)), 'WD-APP-06': ('01', ('18.00',))}
    allocation_ids = list(models.Allocation.objects.filter(company_id__in=company_ids,
                         reference='QA13-BATCH-EFFECTIVE').values_list('pk', flat=True))
    rule_ids = list(models.AllocationRule.objects.filter(department__company_id__in=company_ids,
                   code='QA13-EFFECTIVE').values_list('pk', flat=True))
    unscoped_versions = models.FinancialVersion.objects.filter(project_id__isnull=True)
    log_targets = ([f'allocation:{pk}' for pk in allocation_ids]
                   + [f'allocation-rule:{pk}' for pk in rule_ids])
    counts = {
        'test_allocation_rules': len(rule_ids),
        'test_allocation_batches': len(allocation_ids),
        'test_allocation_costs': models.Cost.objects.filter(allocation_id__in=allocation_ids).count(),
        'test_allocation_versions': (unscoped_versions.filter(kind='allocation', source_id__in=allocation_ids).count()
                                    + unscoped_versions.filter(kind='allocation_rule', source_id__in=rule_ids).count()),
        'test_budgets': 0, 'test_final_accounts': 0, 'test_final_drafts': 0, 'test_corrections': 0,
        'test_recognitions': 0, 'test_milestone_values': 0, 'test_plan_values': 0, 'test_project_versions': 0,
        'test_action_logs': 0,
    }
    for project in projects:
        pid, code = project['id'], project['code']
        if code in supplemental:
            suffix, amounts = supplemental[code]
            evidence_ids = {r['id'] for r in evidence[pid] if r['reference'] == f'DEMO-{code}-{suffix}'}
            original = {r['id'] for r in recognitions[pid] if r['evidence_id'] in evidence_ids
                        and r['request_key'].startswith(f'seed-{code}-{suffix}-')}
            confirmations = [r for r in recognitions[pid] if r['evidence_id'] in evidence_ids
                             and r['id'] not in original and r['recognized_on'] == day
                             and r['amount'] in set(map(Decimal, amounts))]
            reversals = [r for r in corrections[pid] if r['recognition_id'] in original
                         and r['corrected_on'] == day and r['amount'] == total(map(Decimal, amounts))
                         and '事项13' in r['reason']]
            counts['test_recognitions'] += len(confirmations)
            counts['test_corrections'] += len(reversals)
            if clean_source:
                recognitions[pid] = [r for r in recognitions[pid] if r not in confirmations]
                corrections[pid] = [r for r in corrections[pid] if r not in reversals]
        if code == 'WD-APP-04':
            test_budgets = [r for r in budgets[pid] if '事项13' in r['note'] and r['revises_id'] is not None]
            test_budget_ids = {r['id'] for r in test_budgets}
            test_finals = [r for r in finals[pid] if r['budget_id'] in test_budget_ids]
            test_drafts = [r for r in drafts[pid] if r['budget_id'] in test_budget_ids or '事项13' in r['note']]
            counts['test_budgets'] += len(test_budgets)
            counts['test_final_accounts'] += len(test_finals)
            counts['test_final_drafts'] += len(test_drafts)
            linked = {'budget': test_budget_ids, 'final': {r['id'] for r in test_finals},
                      'final_draft': {r['id'] for r in test_drafts}}
            history = [r for r in versions[pid] if r['source_id'] in linked.get(r['kind'], ())]
            counts['test_project_versions'] += len(history)
            log_targets.extend(f'{action}:{pk}' for pk in test_budget_ids
                               for action in ('freeze', 'revise-budget', 'edit-budget'))
            log_targets.extend(f'close:{r["id"]}' for r in test_finals)
            if test_drafts:
                counts['test_action_logs'] += models.ActionLog.objects.filter(
                    target=f'project:{pid}', action='final_draft').count()
            if clean_source:
                budgets[pid] = [r for r in budgets[pid] if r not in test_budgets]
                finals[pid] = [r for r in finals[pid] if r not in test_finals]
                drafts[pid] = [r for r in drafts[pid] if r not in test_drafts]
                versions[pid] = [r for r in versions[pid] if r not in history]
        if code == 'WD-APP-08':
            test_milestones = [r for r in milestones[pid] if r['due_on'] == date(2027, 2, 1)
                               and r['progress'] == Decimal('1.25') and '事项13' in r['evidence']]
            test_plans = [r for r in plans[pid] if r['month'] == date(2026, 12, 1)
                          and (r['labor_cost'], r['direct_cost'], r['allocated_cost'])
                          == tuple(map(Decimal, ('3491.25', '4436.68', '2131.83')))]
            history = [r for r in versions[pid] if r['kind'] in ('milestone', 'monthly_plan') and r['action'] == 'saved']
            counts['test_milestone_values'] += len(test_milestones)
            counts['test_plan_values'] += len(test_plans)
            counts['test_project_versions'] += len(history)
            if clean_source:
                for row in test_milestones:
                    row.update(progress=Decimal('35.00'), evidence='')
                for row in test_plans:
                    row.update(direct_cost=Decimal('4436.67'), allocated_cost=Decimal('2131.84'))
                versions[pid] = [r for r in versions[pid] if r not in history]
    counts['test_action_logs'] += models.ActionLog.objects.filter(
        Q(target__in=log_targets) | Q(actor__erp_profile__company_id__in=company_ids,
                                      target__icontains='QA13')).count()
    if clean_source:
        expected = dict(zip(counts, (1, 1, 0, 2, 1, 1, 1, 3, 4, 1, 1, 17, 9)))
        if counts != expected:
            raise RuntimeError('The documented QA13 source changes did not match')
    return counts


def collect(today, year, *, clean_source=False):
    from django.db.migrations.recorder import MigrationRecorder
    from django.db import connection
    from django.db.models import Q
    from operations import models as m
    from operations.revenue import summary as dashboard_summary
    from operations.services import employee_company, financial_projects

    projects = list(m.Project.objects.filter(code__in=CODES).order_by('code').values(
        'id', 'code', 'name', 'company_id', 'company__code', 'owner_department_id', 'owner_department__company_id',
        'owner_department__code', 'owner_department__name', 'owner_department__active', 'department',
        'cost_center__code', 'cost_center__department_id', 'cost_center__company_id', 'lead_id', 'alternate_id',
        'project_type', 'revenue_method', 'phase', 'starts_on', 'ends_on', 'contract_amount', 'planned_cost',
        'archived', 'ownership_confirmed'))
    migrations = list(MigrationRecorder(connection).migration_qs.filter(app='operations')
                      .order_by('name').values_list('name', flat=True))
    data = {'as_of': today, 'year': year, 'operations_migration': migrations[-1] if migrations else None,
            'found_projects': len(projects),
            'missing_codes': sorted(set(CODES) - {p['code'] for p in projects})}
    if not projects:
        return data

    ids = [p['id'] for p in projects]
    company_ids = {p['company_id'] for p in projects}
    dept_ids = {p['owner_department_id'] for p in projects}
    issues = []

    def check(code, condition, message):
        if not condition:
            issues.append(f'{code} {message}')

    def group(model, fields, key='project_id'):
        groups = defaultdict(list)
        for row in model.objects.filter(**{key + '__in': ids}).order_by().values(key, *fields.split()):
            groups[row[key]].append(row)
        return groups

    lookup = 'WD-'
    company_projects = m.Project.objects.filter(company_id__in=company_ids)
    code_or_name = Q(code__icontains=lookup) | Q(name__icontains=lookup)
    people_search = m.ProjectAssignment.objects.filter(user__is_active=True).filter(
        Q(user__first_name__icontains=lookup) | Q(user__username__icontains=lookup)
        | Q(user__erp_profile__employee_code__icontains=lookup)).values('project_id')
    dashboard = code_or_name | Q(project_type__icontains=lookup) | Q(pk__in=people_search)
    profiles = (m.StaffProfile.objects.filter(role=m.Role.MANAGEMENT, company_id__in=company_ids,
                                              active=True, user__is_active=True).select_related('user')
                .only('role', 'company_id', 'user__id'))
    dashboard_sets = set()
    for profile in profiles:
        profile.effective_company_id = employee_company(profile.user, today)
        if profile.effective_company_id not in company_ids:
            continue
        matches = (financial_projects(profile.user, profile).filter(company_id=profile.effective_company_id)
                   .filter(dashboard).order_by('code').values_list('code', flat=True))
        existing = set(matches.filter(code__in=CODES))
        dashboard_sets.add((len(existing), matches.count() - len(existing)))
    admin_matches = company_projects.filter(code_or_name)
    company_dashboard = company_projects.filter(dashboard)
    data['filter_evidence'] = {
        'companies': sorted({p['company__code'] or '' for p in projects}),
        'company_project_count': company_projects.count(),
        'admin_company_search_count': admin_matches.count(),
        'admin_company_search_extra': admin_matches.exclude(code__in=CODES).count(),
        'dashboard_company_search_count': company_dashboard.count(),
        'dashboard_company_search_extra': company_dashboard.exclude(code__in=CODES).count(),
        'admin_dashboard_search_extra': m.Project.objects.filter(dashboard).exclude(code__in=CODES).count(),
        'dashboard_departments_search_count': company_dashboard.filter(owner_department_id__in=dept_ids).count(),
        'management_scope_results': [{'target_projects': hits, 'extra_projects': extra}
                                     for hits, extra in sorted(dashboard_sets)],
    }

    assignments = group(m.ProjectAssignment, 'user_id role starts_on ends_on legacy')
    member_links = group(m.Project.members.through, 'user_id')
    people_ids = {r['user_id'] for rows in assignments.values() for r in rows}
    people = {r['user_id']: r for r in m.StaffProfile.objects.filter(user_id__in=people_ids).values(
        'user_id', 'user__is_active', 'employee_code', 'role', 'active', 'company_id', 'position_id',
        'position__code', 'home_department_id', 'home_department__code')}
    for row in people.values():
        row['alias'] = PEOPLE.get(row['employee_code'], 'unmapped')
    appointments = defaultdict(list)
    for row in m.EmployeeAppointment.objects.filter(user_id__in=people_ids).values(
            'user_id', 'company_id', 'department_id', 'position_id', 'starts_on', 'ends_on', 'is_primary', 'legacy'):
        appointments[row['user_id']].append(row)
    rates = defaultdict(list)
    for row in m.StaffRate.objects.filter(user_id__in=people_ids).values(
            'user_id', 'company_id', 'starts_on', 'ends_on', 'hourly_rate', 'currency'):
        rates[row['user_id']].append(row)

    def alias(uid):
        return people.get(uid, {}).get('alias', 'unmapped')

    def covers(row, day):
        return day and row['starts_on'] <= day and (row['ends_on'] is None or row['ends_on'] >= day)

    plans = group(m.ProjectMonthlyPlan, 'month labor_cost direct_cost allocated_cost active actual')
    tasks = group(m.ProjectTask, 'name active stage__name stage__active stage__company_id stage__project_id')
    milestones = group(m.ProjectMilestone, 'id name due_on amount weight progress evidence active')
    evidence = group(m.RevenueEvidence, 'id kind reference amount expected_on')
    recognitions = group(m.RevenueRecognition, 'id evidence_id amount recognized_on request_key', 'evidence__project_id')
    corrections = group(m.RevenueCorrection, 'recognition_id amount corrected_on reason', 'recognition__evidence__project_id')
    budgets = group(m.Budget, 'id amount frozen frozen_at created_at adjusts_id revises_id note')
    versions = group(m.FinancialVersion, 'id kind source_id number action payload')
    entries = group(m.Entry, 'id author_id department_at_occurrence_id department_snapshot ownership_confirmed day stage task minutes expense posted project_review resource_review')
    costs = group(m.Cost, 'id kind amount occurred_on department_id company_id entry_id person_id allocation_id allocation__reference allocation__company_id allocation__department_ref_id allocation__start allocation__end allocation__status allocation__method allocation__weights allocation__beneficiary_ids allocation__amount source_version_id')
    finals = group(m.FinalAccount, 'id budget_id amount locked')
    drafts = group(m.FinalAccountDraft, 'id budget_id amount note')
    completions = group(m.CompletionForecast, 'company_id department_id cutoff version actual_amount remaining_amount')

    data['qa13'] = qa13_checks(m, projects, budgets, versions, plans, milestones, evidence, recognitions,
                               corrections, finals, drafts, company_ids, clean_source)

    months = [month(today, offset) for offset in range(3)]
    periods = {'year': (date(year, 1, 1), date(year, 12, 31)), 'q4': (date(year, 10, 1), date(year, 12, 31))}
    project_rows, month_rows, people_rows, forecast_rows = [], [], [], []
    details = {}
    check('ALL', len(company_ids) == 1 and {p['company__code'] for p in projects} == {'WD-DEMO'},
          'expected WD-DEMO as the sole project company')
    check('ALL', {r['alias'] for r in people.values()} == set(PEOPLE.values())
          and len(people) == len(PEOPLE) and all(r['role'] == 'lead' for r in people.values()),
          'expected 28 distinct employees with their original global role')
    data['assigned_employee_accounts'] = {
        'active': sum(bool(r['user__is_active']) for r in people.values()),
        'inactive': sum(not r['user__is_active'] for r in people.values()),
    }
    for p in projects:
        pid, code, company, dept = p['id'], p['code'], p['company_id'], p['owner_department_id']
        first, last = p['starts_on'], p['ends_on']
        assigned = sorted(assignments[pid], key=lambda r: (r['role'], alias(r['user_id']), r['starts_on']))
        roles = Counter(r['role'] for r in assigned)
        member_ids = {r['user_id'] for r in assigned if r['role'] == 'member'}
        check(code, roles == {'lead': 1, 'member': 3} and len({r['user_id'] for r in assigned}) == 4,
              'expected four distinct assignments, one lead and three members')
        check(code, {r['user_id'] for r in assigned if r['role'] == 'lead'} == {p['lead_id']}
              and member_ids == {r['user_id'] for r in member_links[pid]} and p['alternate_id'] is None,
              'project lead, delegate or member relations differ from assignments')
        check(code, p['owner_department__company_id'] == p['cost_center__company_id'] == company
              and p['cost_center__department_id'] == dept and p['owner_department__active']
              and p['department'] == p['owner_department__name'] and p['owner_department__code'] == code.split('-')[1]
              and p['ownership_confirmed'] and not p['archived'], 'project company, department or cost center mismatch')
        assignment_details = []
        for r in assigned:
            uid = r['user_id']
            profile = people.get(uid, {})
            check(code, alias(uid) != 'unmapped' and profile.get('active')
                  and profile.get('company_id') == company and profile.get('home_department_id') == dept
                  and profile.get('position_id') and not r['legacy'] and r['starts_on'] == first and r['ends_on'] is None,
                  f'{alias(uid)} employee profile or assignment mismatch')
            effective = [a for a in appointments[uid] if covers(a, first) and a['company_id'] == company
                         and a['department_id'] == dept and a['position_id'] == profile.get('position_id')
                         and a['is_primary'] and not a['legacy']]
            check(code, len(effective) == 1, f'{alias(uid)} primary appointment mismatch at project start')
            row = {'code': code, 'person': alias(uid), 'assignment_role': r['role'], 'global_role': profile.get('role'),
                   'department': profile.get('home_department__code'), 'position': profile.get('position__code'),
                   'starts_on': r['starts_on'], 'ends_on': r['ends_on']}
            people_rows.append(row)
            assignment_details.append({**row, 'primary_appointments': sorted(
                ({'starts_on': a['starts_on'], 'ends_on': a['ends_on']} for a in effective),
                key=lambda a: (a['starts_on'], a['ends_on'] or date.max)),
                'company_rates': sorted(({'starts_on': rate['starts_on'], 'ends_on': rate['ends_on'],
                                         'rate': rate['hourly_rate'], 'currency': rate['currency']}
                                        for rate in rates[uid] if rate['company_id'] == company),
                                       key=lambda rate: (rate['starts_on'], rate['ends_on'] or date.max,
                                                         rate['rate'], rate['currency']))})

        active_plans = sorted((r for r in plans[pid] if r['active']), key=lambda r: r['month'])
        execution_months = []
        if first and last:
            cursor = month(first)
            while cursor <= last:
                execution_months.append(cursor)
                cursor = month(cursor, 1)
        check(code, bool(execution_months) and [r['month'] for r in active_plans] == execution_months,
              'execution months do not cover the continuous project duration')
        task_pairs = {(t['stage__name'], t['name']) for t in tasks[pid] if t['active'] and t['stage__active']
                      and t['stage__company_id'] == company and t['stage__project_id'] in (None, pid)}
        check(code, len(task_pairs) == len(tasks[pid]) == 1, 'project task or stage link mismatch')
        entry_by_id = {r['id']: r for r in entries[pid]}
        costs_by_month, entry_cost_kinds = defaultdict(list), defaultdict(list)
        cost_details = []
        allocation_ids = set()
        for c in costs[pid]:
            day, kind = c['occurred_on'], c['kind']
            check(code, day is not None and c['company_id'] == company and c['department_id'] == dept,
                  'cost date, company or department mismatch')
            if day:
                costs_by_month[month(day)].append(c)
            if kind in ('labor', 'expense'):
                entry = entry_by_id.get(c['entry_id'])
                entry_cost_kinds[c['entry_id']].append(kind)
                check(code, entry is not None and c['allocation_id'] is None, 'direct cost lacks its project entry')
                if entry and kind == 'labor':
                    applicable = [r for r in rates[entry['author_id']] if covers(r, entry['day'])
                                  and r['company_id'] == company and r['currency'] == 'CNY']
                    check(code, day == entry['day'] and c['person_id'] == entry['author_id'] and len(applicable) == 1
                          and c['amount'] == money(applicable[0]['hourly_rate'] * entry['minutes'] / 60),
                          'labor cost disagrees with date, employee, minutes or effective rate')
                if entry and kind == 'expense':
                    check(code, day == entry['day'] and c['person_id'] is None and c['amount'] == entry['expense'],
                          'expense cost differs from its source entry')
            elif kind == 'allocated':
                allocation_ids.add(c['allocation_id'])
                weights = c['allocation__weights'] or {}
                check(code, c['allocation_id'] is not None and c['entry_id'] is None and c['person_id'] is None
                      and c['allocation__company_id'] == company and c['allocation__department_ref_id'] == dept
                      and c['allocation__status'] == 'posted' and c['allocation__method'] == 'custom'
                      and c['allocation__beneficiary_ids'] == [pid] and set(weights) == {str(pid)}
                      and str(weights[str(pid)]) == '1' and day is not None
                      and c['allocation__start'] == c['allocation__end'] == month(day)
                      and c['allocation__amount'] == c['amount'], 'allocation beneficiary, weights, dates or amount mismatch')
            else:
                check(code, False, 'unexpected cost kind')
            cost_details.append({'date': day, 'kind': kind, 'amount': c['amount'],
                                 'person': alias(c['person_id']) if c['person_id'] else None,
                                 'allocation': c['allocation__reference'], 'has_source_version': c['source_version_id'] is not None})
        entry_details = []
        for r in entries[pid]:
            check(code, r['author_id'] in member_ids and r['department_at_occurrence_id'] == dept
                  and r['department_snapshot'] == p['department'] and r['ownership_confirmed'] and r['posted']
                  and r['project_review'] == r['resource_review'] == 'approved' and (r['stage'], r['task']) in task_pairs
                  and Counter(entry_cost_kinds[r['id']]) == {'labor': 1, 'expense': 1},
                  'entry member, department, task, approvals or direct cost linkage mismatch')
            entry_details.append({'date': r['day'], 'person': alias(r['author_id']),
                                  'minutes': r['minutes'], 'expense': r['expense']})
        project_months = []
        for r in active_plans:
            day = r['month']
            planned = {'labor': r['labor_cost'], 'expense': r['direct_cost'], 'allocated': r['allocated_cost']}
            occurred = costs_by_month[day]
            actual = {kind: total(c['amount'] for c in occurred if c['kind'] == kind) for kind in planned}
            check(code, Decimal('10000') <= total(planned.values()) <= Decimal('50000'), f'{day} monthly plan out of range')
            check(code, (planned == actual and Counter(c['kind'] for c in occurred) == dict.fromkeys(planned, 1))
                  if r['actual'] else not occurred, f'{day} posted flag or cost composition mismatch')
            row = {'code': code, 'month': day, 'posted': r['actual'], 'plan': total(planned.values()),
                   'plan_labor': planned['labor'], 'plan_direct': planned['expense'], 'plan_allocated': planned['allocated'],
                   'actual': total(actual.values()), 'actual_labor': actual['labor'], 'actual_direct': actual['expense'],
                   'actual_allocated': actual['allocated']}
            month_rows.append(row)
            project_months.append(row)
        check(code, set(costs_by_month).issubset(execution_months), 'cost month falls outside the plan')
        lifetime_plan = total(r['plan'] for r in project_months)
        check(code, lifetime_plan == p['planned_cost'], 'project planned cost differs from the monthly plan sum')

        ordered_budgets = sorted(budgets[pid], key=lambda r: (r['created_at'], r['id']))
        frozen = sorted((r for r in ordered_budgets if r['frozen']), reverse=True,
                        key=lambda r: (r['frozen_at'] is not None, r['frozen_at'], r['id']))
        keys = {r['id']: i for i, r in enumerate(ordered_budgets, 1)}
        frozen_amount = frozen[0]['amount'] if frozen else lifetime_plan
        if clean_source:
            check(code, len(ordered_budgets) == 2 and len(frozen) == 1, 'expected two budgets and a sole frozen baseline')
        if len(ordered_budgets) >= 2 and frozen:
            check(code, not ordered_budgets[0]['frozen'] and ordered_budgets[0]['amount'] == lifetime_plan
                  and any(r['adjusts_id'] == ordered_budgets[0]['id'] for r in frozen) and frozen[0]['frozen_at'] is not None
                  and frozen_amount == money(lifetime_plan * Decimal('1.04')), 'draft or frozen budget basis mismatch')
        budget_details = []
        for r in ordered_budgets:
            history = sorted((v['number'], v['action']) for v in versions[pid]
                             if v['kind'] == 'budget' and v['source_id'] == r['id'])
            check(code, bool(history) and all(r[f] is None or r[f] in keys for f in ('adjusts_id', 'revises_id')),
                  'budget history or same-project predecessor missing')
            budget_details.append({'amount': r['amount'], 'frozen': r['frozen'], 'adjusts': keys.get(r['adjusts_id']),
                                   'revises': keys.get(r['revises_id']), 'history': history})
        actual_total = total(c['amount'] for c in costs[pid])
        final_details = []
        for r in finals[pid]:
            check(code, bool(frozen) and r['budget_id'] == frozen[0]['id'] and r['locked']
                  and r['amount'] == actual_total, 'final account lock, budget or actual amount mismatch')
            basis_rows = [v['payload'] for v in versions[pid] if v['kind'] == 'final' and v['source_id'] == r['id']]
            basis = None
            if basis_rows:
                payload = basis_rows[0]
                budget_history = {v['id'] for v in versions[pid] if v['kind'] == 'budget' and v['source_id'] == r['budget_id']}
                draft_ids = {draft['id'] for draft in drafts[pid] if draft['budget_id'] == r['budget_id']}
                saved_costs = Counter((c['id'], c['kind'], Decimal(c['amount']), c.get('version_id'))
                                      for c in payload['costs'])
                actual_costs = Counter((c['id'], c['kind'], c['amount'], c['source_version_id']) for c in costs[pid])
                check(code, len(basis_rows) == 1 and payload['budget_id'] == r['budget_id']
                      and payload['budget_version_id'] in budget_history and payload['draft_id'] in draft_ids
                      and payload['project']['id'] == pid and payload['project']['code'] == code
                      and Decimal(payload['budget_amount']) == frozen_amount and Decimal(payload['amount']) == r['amount']
                      and Decimal(payload['difference']) == r['amount'] - frozen_amount
                      and payload['locked'] and saved_costs == actual_costs, 'final account version basis mismatch')
                basis = {'budget_amount': Decimal(payload['budget_amount']), 'amount': Decimal(payload['amount']),
                         'difference': Decimal(payload['difference']), 'costs': sum(saved_costs.values())}
            final_details.append({'budget': keys.get(r['budget_id']), 'amount': r['amount'],
                                  'locked': r['locked'], 'basis': basis})
        draft_details = [{'budget': keys.get(r['budget_id']), 'amount': r['amount']} for r in drafts[pid]]
        check(code, all(r['budget'] is not None for r in draft_details), 'final draft budget belongs outside the project')

        milestone_details = [{k: v for k, v in r.items() if k not in ('id', 'project_id')} for r in
                             sorted(milestones[pid], key=lambda r: (r['due_on'], r['name']))]
        items = sorted(evidence[pid], key=lambda r: r['reference'])
        check(code, len(milestone_details) == len(items) == 3 and total(r['weight'] for r in milestone_details) == 100
              and total(r['amount'] for r in milestone_details) == total(r['amount'] for r in items) == p['contract_amount']
              and first is not None and last is not None and all(r['active'] and first <= r['due_on'] <= last
                  for r in milestone_details) and Counter((r['due_on'], r['amount']) for r in milestone_details)
              == Counter((r['expected_on'], r['amount']) for r in items), 'milestone, evidence or contract mismatch')
        evidence_by_ref = {r['reference']: r for r in items}
        check(code, all(not r['evidence'] or (not clean_source and code == 'WD-APP-08'
              and '事项13' in r['evidence']) or (r['evidence'] in evidence_by_ref and
              evidence_by_ref[r['evidence']]['expected_on'] == r['due_on'] and
              evidence_by_ref[r['evidence']]['amount'] == r['amount']) for r in milestone_details),
              'milestone evidence reference does not resolve to its own matching record')
        income, future = [], dict.fromkeys(months, ZERO)
        confirmed, accepted, invoiced = ZERO, ZERO, ZERO
        for item in items:
            matches = sorted((r for r in recognitions[pid] if r['evidence_id'] == item['id']),
                             key=lambda r: (r['recognized_on'], r['amount'], r['id']))
            events = []
            for r in matches:
                reversals = sorted(({'date': c['corrected_on'], 'amount': c['amount']} for c in corrections[pid]
                                    if c['recognition_id'] == r['id']), key=lambda c: (c['date'], c['amount']))
                check(code, r['amount'] >= total(c['amount'] for c in reversals), 'corrections exceed recognition')
                events.append({'date': r['recognized_on'], 'amount': r['amount'], 'corrections': reversals})
            net = total(e['amount'] - total(c['amount'] for c in e['corrections']) for e in events)
            remaining = item['amount'] - net
            kind, due = item['kind'], item['expected_on']
            check(code, kind == p['revenue_method'] and remaining >= ZERO, 'revenue type or evidence balance mismatch')
            if kind == 'acceptance':
                accepted += net
            if kind == 'invoice':
                invoiced += net
            if kind == p['revenue_method']:
                confirmed += net
                if due >= today and month(due) in future:
                    future[month(due)] += remaining
                    if remaining:
                        forecast_rows.append({'code': code, 'month': month(due), 'expected_on': due, 'kind': kind,
                                              'reference': item['reference'], 'face': item['amount'], 'net': net,
                                              'forecast': remaining})
            income.append({'reference': item['reference'], 'expected_on': due, 'kind': kind, 'face': item['amount'],
                           'net': net, 'remaining': remaining, 'recognitions': events})

        row = {'code': code, 'project': p['name'], 'company': p['company__code'], 'department_code': p['owner_department__code'],
               'department': p['owner_department__name'], 'cost_center': p['cost_center__code'],
               'phase': p['phase'], 'type': p['project_type'], 'method': p['revenue_method'], 'starts_on': first,
               'ends_on': last, 'contract': p['contract_amount'], 'budgets': len(ordered_budgets),
               'financial_versions': len(versions[pid]), 'frozen_budgets': len(frozen), 'frozen_baseline': frozen_amount,
               'execution_months': len(project_months), 'inactive_plans': len(plans[pid]) - len(project_months),
               'posted_months': sum(r['posted'] for r in project_months), 'lifetime_plan': lifetime_plan,
               'entries': len(entry_details), 'allocations': len(allocation_ids - {None}),
               'cost_rows': len(cost_details), 'actual_cost': actual_total,
               'milestones': len(milestone_details), 'evidence': len(income), 'recognitions': len(recognitions[pid]),
               'corrections': len(corrections[pid]), 'confirmed_net': confirmed, 'acceptance_net': accepted,
               'invoice_net': invoiced, 'evidence_remaining': total(r['remaining'] for r in income),
               'finals': len(final_details), 'final_amount': total(r['amount'] for r in final_details),
               'drafts': len(draft_details), 'completion_forecasts': len(completions[pid]),
               'lead_assignments': roles['lead'], 'member_assignments': roles['member'],
               'delegate_assignments': roles['delegate']}
        for label, (start, end) in periods.items():
            selected = [r for r in project_months if start <= r['month'] <= end]
            selected_costs = [c for c in costs[pid] if c['occurred_on'] and start <= c['occurred_on'] <= end]
            plan = total(r['plan'] for r in selected)
            income_net = total(r['amount'] for r in recognitions[pid] if start <= r['recognized_on'] <= end) - total(
                r['amount'] for r in corrections[pid] if start <= r['corrected_on'] <= end)
            cost = total(r['amount'] for r in selected_costs)
            budget = money(frozen_amount * plan / lifetime_plan) if lifetime_plan else ZERO
            labor_plan = total(r['plan_labor'] for r in selected)
            period_rates = []
            for a in assigned:
                if a['legacy']:
                    continue
                possible = [r for r in rates[a['user_id']] if r['starts_on'] <= end and
                            (r['ends_on'] is None or r['ends_on'] >= start)]
                if possible:
                    period_rates.append(max(possible, key=lambda r: r['starts_on'])['hourly_rate'])
            planned_hours = (labor_plan / (total(period_rates) / len(period_rates))).quantize(
                Decimal('0.01')) if period_rates and total(period_rates) else ZERO
            actual_hours = Decimal(sum(r['minutes'] for r in entries[pid] if r['posted'] and start <= r['day'] <= end)) / 60
            row.update({label + '_plan': plan, label + '_budget': budget, label + '_cost': cost,
                        label + '_labor': total(c['amount'] for c in selected_costs if c['kind'] == 'labor'),
                        label + '_labor_plan': labor_plan, label + '_hours_plan': planned_hours,
                        label + '_hours_actual': actual_hours.quantize(Decimal('0.01')),
                        label + '_income': income_net, label + '_operating_difference': income_net - cost,
                        label + '_budget_variance': cost - budget})
        for day in months:
            suffix = day.isoformat()[:7]
            row['future_income_' + suffix] = future[day]
            row['future_cost_plan_' + suffix] = total(r['plan'] for r in project_months if r['month'] == day)
        row['future_income_total'] = total(future.values())
        row['future_cost_plan_total'] = total(row['future_cost_plan_' + d.isoformat()[:7]] for d in months)
        project_rows.append(row)
        details[code] = {'metrics': row, 'assignments': assignment_details, 'budgets': budget_details,
                         'monthly_plans': project_months, 'costs': sorted(cost_details,
                             key=lambda c: (c['date'] or date.min, c['kind'], c['amount'], c['person'] or '')),
                         'entries': sorted(entry_details, key=lambda r: (r['date'], r['person'], r['minutes'])),
                         'milestones': milestone_details, 'income': income, 'finals': final_details,
                         'drafts': draft_details, 'tasks': sorted(task_pairs)}

    summary = []
    for department in ['ALL'] + sorted({r['department_code'] or '' for r in project_rows}):
        selected = [r for r in project_rows if department == 'ALL' or r['department_code'] == department]
        rec = {'department_code': department, 'department': selected[0]['department'] if department != 'ALL' else '合计',
               'projects': len(selected)}
        for key, value in project_rows[0].items():
            if isinstance(value, Decimal):
                rec[key] = total(r[key] for r in selected)
            elif isinstance(value, int):
                rec[key] = sum(r[key] for r in selected)
        summary.append(rec)
    data.update({'issues': sorted(issues), 'unique_people': len({r['person'] for r in people_rows}),
                 'global_roles': dict(Counter(r['role'] for r in people.values())), 'departments': summary,
                 'forecast_months': months, 'projects': details})
    # Only aggregate counts are read outside the exact project set for filter collision checks.
    data['filter_evidence']['by_department'] = {
        str(p['owner_department__code']): {
            'admin': company_projects.filter(owner_department_id=p['owner_department_id']).filter(code_or_name).count(),
            'dashboard': company_projects.filter(owner_department_id=p['owner_department_id']).filter(dashboard).count(),
        } for p in {entry['owner_department_id']: entry for entry in projects}.values()
    }
    if connection.vendor == 'mysql' and not data['filter_evidence']['admin_dashboard_search_extra']:
        from types import SimpleNamespace
        from unittest.mock import patch

        all_projects = summary[0]
        dashboard_checks = {}
        for label, quarter in (('year', ''), ('q4', '4')):
            with patch('operations.revenue.timezone.localdate', return_value=today):
                payload = dashboard_summary(None, SimpleNamespace(role='admin'),
                                            {'q': lookup, 'year': str(year), 'quarter': quarter})
            expected = {'confirmedTotal': all_projects['confirmed_net'], 'annualBudget': all_projects['year_budget'],
                        'quarterBudget': all_projects[label + '_budget'], 'periodRevenue': all_projects[label + '_income'],
                        'totalCost': all_projects[label + '_cost'], 'laborCost': all_projects[label + '_labor'],
                        'operatingDifference': all_projects[label + '_operating_difference'],
                        'costVariance': all_projects[label + '_budget_variance'], 'forecastTotal': all_projects['future_income_total']}
            dashboard_checks[label] = {
                'project_count': len(payload['projects']),
                'project_codes_match': {r['code'] for r in payload['projects']} == set(CODES),
                'visible_people_rows': sum(len(r['people']) for r in payload['projects']),
                'amount_differences': [key for key, value in expected.items() if Decimal(payload[key]) != value],
                'future_months_match': all(Decimal(r['amount']) == all_projects['future_income_' + r['month']]
                                           for r in payload['forecast']),
            }
        data['admin_dashboard_readonly'] = dashboard_checks
    return data, project_rows, month_rows, people_rows, forecast_rows


def compare(expected, actual):
    found = actual.get('projects', {})
    changes = {code: [key for key, value in reference.items() if found[code].get(key) != value]
               for code, reference in expected['projects'].items() if code in found}
    return {'found_projects': actual['found_projects'], 'missing_codes': actual['missing_codes'],
            'operations_migration': actual['operations_migration'], 'qa13': actual.get('qa13', {}),
            'different_sections_by_project': {code: keys for code, keys in changes.items() if keys},
            'assigned_employee_accounts': actual.get('assigned_employee_accounts', {}),
            'issues': actual.get('issues', []), 'filter_evidence': actual.get('filter_evidence', {})}


def monetary_differences(reference, actual):
    differences = {}
    for code, contents in actual.get('projects', {}).items():
        expected = reference['projects'][code]['metrics']
        changed = [key for key, value in contents['metrics'].items() if isinstance(value, Decimal)
                   and str(value) != expected[key]]
        if changed:
            differences[code] = changed
    return differences


def preserved_projects(snapshot_hash):
    from django.db import connection
    from operations.models import ActionLog, Project

    archive = SNAPSHOT.parent
    before = json.loads((archive / 'backup-baseline.restricted.json').read_text(encoding='utf-8'))['rows']
    key = (archive / 'integrity.key').read_bytes()
    marker = ActionLog.objects.values_list('details', flat=True).get(action='wderp_demo_import')
    if marker['snapshot_sha256'] != snapshot_hash or marker['source_company'] != 'WD-DEMO':
        raise RuntimeError('The formal import marker does not match the source snapshot')
    imported = set(Project.objects.filter(code__in=CODES).values_list('pk', flat=True))
    if imported != set(marker['mapping']['project'].values()):
        raise RuntimeError('The import marker does not match the project whitelist')
    tables = ('project', 'project_members', 'projectassignment', 'projectstage', 'projecttask',
              'budget', 'entry', 'allocation', 'projectmilestone', 'projectmonthlyplan',
              'revenueevidence', 'revenuerecognition', 'revenuecorrection', 'cost',
              'finalaccountdraft', 'finalaccount', 'financialversion')
    results = {}
    with connection.cursor() as cursor:
        for name in tables:
            table = f'operations_{name}'
            added = sorted(marker['mapping'].get(name, {}).values())
            unique = len(added) == len(set(added))
            where = f' WHERE id NOT IN ({", ".join(["%s"] * len(added))})' if added else ''
            # Match the backup's serialized row fingerprint. Original row data stays in memory.
            cursor.execute(f'SELECT * FROM {table}{where} ORDER BY id', added)
            rows = cursor.fetchall()
            payload = json.dumps(rows, ensure_ascii=False, default=str, separators=(',', ':')).encode()
            digest = hmac.new(key, payload, 'sha256').hexdigest()
            original = before[table]
            cursor.execute(f'SELECT COUNT(*) FROM {table}')
            current_count = cursor.fetchone()[0]
            results[name] = {'before': original['count'], 'current': current_count, 'added': len(added),
                             'preserved': unique and current_count - len(rows) == len(added)
                             and len(rows) == original['count'] and hmac.compare_digest(digest, original['hmac_sha256'])}
    return results


def read_dataset(sqlite, as_of, year, clean_source=False, snapshot_hash=None):
    before = hashlib.sha256(sqlite.read_bytes()).hexdigest() if sqlite else None
    with reader(sqlite):
        result = collect(as_of, year, clean_source=clean_source)
        if snapshot_hash and isinstance(result, tuple):
            result[0]['preserved_original_project_tables'] = preserved_projects(snapshot_hash)
    if sqlite and before != hashlib.sha256(sqlite.read_bytes()).hexdigest():
        raise RuntimeError('SQLite hash changed during the audit')
    data, *rows = result if isinstance(result, tuple) else (result, [], [], [], [])
    if sqlite:
        if data['found_projects'] != len(CODES):
            raise RuntimeError('Incomplete SQLite source')
        data['sqlite_sha256'] = before
    return data, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', choices=('sqlite', 'formal'))
    parser.add_argument('--sqlite-path', type=Path)
    parser.add_argument('--demo-path', type=Path, default=DEMO)
    parser.add_argument('--as-of', type=date.fromisoformat, default=date(2026, 12, 17))
    parser.add_argument('--year', type=int, default=2026)
    args = parser.parse_args()
    try:
        if args.source == 'sqlite':
            snapshot = args.sqlite_path or SNAPSHOT
            data, (project_rows, month_rows, people_rows, forecast_rows) = read_dataset(
                snapshot, args.as_of, args.year, clean_source=True)
            demo, _ = read_dataset(args.demo_path, args.as_of, args.year, clean_source=True)
            comparison = compare(data, demo)
            comparison.update(snapshot_sha256=data['sqlite_sha256'], demo_sha256=demo['sqlite_sha256'])
            write_json('source-comparison.json', comparison)
            if (comparison['different_sections_by_project'] or comparison['issues'] or data['issues']
                    or data['qa13'] != demo['qa13'] or data['filter_evidence'] != demo['filter_evidence']):
                raise RuntimeError('Source reconciliation failed')
            raw, _ = read_dataset(snapshot, args.as_of, args.year)
            raw_demo, _ = read_dataset(args.demo_path, args.as_of, args.year)
            raw_comparison = compare(raw, raw_demo)
            if raw_comparison['different_sections_by_project'] or raw_comparison['issues']:
                raise RuntimeError('Unadjusted source reconciliation failed')
            write_json('source-as-observed.json', raw)
            write_json('baseline.json', data)
            for name, rows in (('projects.csv', project_rows), ('execution-months.csv', month_rows),
                               ('assignments.csv', people_rows), ('future-income.csv', forecast_rows),
                               ('departments.csv', data['departments'])):
                if rows:
                    write_csv(name, rows)
        else:
            expected = json.loads((OUT / 'baseline.json').read_text(encoding='utf-8'))
            raw = json.loads((OUT / 'source-as-observed.json').read_text(encoding='utf-8'))
            if raw['sqlite_sha256'] != expected['sqlite_sha256']:
                raise RuntimeError('The comparison snapshot differs from the baseline snapshot')
            data, _ = read_dataset(None, args.as_of, args.year, snapshot_hash=raw['sqlite_sha256'])
            write_json('formal.json', data)
            normalized = json.loads(json.dumps(data, default=encode, ensure_ascii=False))
            result = compare(expected, normalized)
            result['raw_source_different_sections_by_project'] = compare(raw, normalized)[
                'different_sections_by_project']
            result['raw_source_project_amount_differences'] = monetary_differences(raw, data)
            result['preserved_original_project_tables'] = data.get('preserved_original_project_tables', {})
            result['admin_dashboard_readonly'] = data.get('admin_dashboard_readonly', {})
            result['period_mismatch'] = (expected['as_of'], expected['year']) != (normalized['as_of'], normalized['year'])
            filters = result['filter_evidence']
            result['admin_isolation_pass'] = bool(filters and filters['admin_company_search_count'] == len(CODES)
                                                   and filters['admin_company_search_extra'] == 0)
            result['management_isolation_pass'] = bool(filters and
                {'target_projects': len(CODES), 'extra_projects': 0} in filters['management_scope_results'])
            result['original_projects_preserved'] = bool(result['preserved_original_project_tables'] and
                all(t['preserved'] for t in result['preserved_original_project_tables'].values()))
            result['raw_source_project_data_passed'] = not (result['missing_codes'] or result['issues']
                      or result['raw_source_different_sections_by_project'] or result['period_mismatch'])
            result['passed'] = (result['raw_source_project_data_passed']
                  and not result['different_sections_by_project'] and not any(result['qa13'].values())
                  and result['admin_isolation_pass'] and result['management_isolation_pass']
                  and result['original_projects_preserved'])
            write_json('formal-comparison.json', result)
        print(f'{args.source}: {data["found_projects"]}/{len(CODES)} projects, {len(data.get("issues", []))} relationship checks failed')
        if args.source == 'formal':
            print('Formal reconciliation passed' if result['passed'] else 'Formal reconciliation pending or different')
    except Exception as exc:
        # Database errors can include connection details or row values.
        code = next((value for value in exc.args if type(value) is int), None)
        print(f'{args.source} audit failed: {type(exc).__name__}; driver code {code}', file=sys.stderr)
        return 1
    return 0 if args.source == 'sqlite' or result['passed'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
