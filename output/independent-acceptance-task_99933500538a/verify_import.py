"""Independently compare the committed import with the observed source, read-only."""

import hashlib
import json
import re
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

OUT = Path(__file__).resolve().parent
PREVIOUS = OUT.parent / 'independent-acceptance-task_534e42479d0a'
sys.path.insert(0, str(PREVIOUS))
from reconcile import CODES, DEMO, SNAPSHOT, collect, encode, preserved_projects, reader

AS_OF = date(2026, 12, 17)
LINKS = {name: 'project_id' for name in ('ProjectAssignment', 'ProjectTask', 'Budget', 'Entry', 'Cost',
    'ProjectMilestone', 'ProjectMonthlyPlan', 'RevenueEvidence', 'FinalAccountDraft', 'FinalAccount', 'FinancialVersion')}
LINKS.update(RevenueRecognition='evidence__project_id', RevenueCorrection='recognition__evidence__project_id')
VERSION_TARGETS = {'budget': 'budget', 'final_draft': 'finalaccountdraft', 'final': 'finalaccount',
                   'milestone': 'projectmilestone', 'monthly_plan': 'projectmonthlyplan'}
SAFE_USER_FIELDS = {'id', 'first_name', 'last_name', 'is_active', 'is_staff', 'is_superuser'}


def fetch(cursor, table, columns, ids, placeholder):
    if not ids:
        return {}
    if not all(re.fullmatch('[a-z_][a-z_0-9]*', item) for item in (table, *columns)):
        raise RuntimeError('Unexpected SQL identifier')
    quoted = ', '.join(f'`{col}`' for col in columns)
    cursor.execute(f"SELECT {quoted} FROM {table} WHERE id IN ({', '.join([placeholder] * len(ids))})", list(ids))
    return {row[columns.index('id')]: dict(zip(columns, row, strict=True)) for row in cursor.fetchall()}


def normalize(value, kind):
    if value is None:
        return None
    if kind == 'decimal':
        return Decimal(str(value))
    if not isinstance(value, str):
        return value
    parser = {'json': json.loads, 'date': date.fromisoformat, 'datetime': datetime.fromisoformat}
    return parser[kind](value) if kind in parser else value


def remap_content(table, row, ids, usernames):
    def key(kind, value):
        return ids[kind][value] if value is not None else None

    def person(p):
        if p is not None:
            target = key('auth_user', p['id'])
            p.update(id=target, account=usernames[target], department_id=key('department', p['department_id']))

    if table == 'auth_user':
        row.update(is_active=0, is_staff=0, is_superuser=0)
    elif table == 'staffprofile':
        row.update(can_view_rates=0, can_view_person_amounts=0)
    elif table == 'allocation':
        row['beneficiary_ids'] = [key('project', pk) for pk in row['beneficiary_ids']]
        row['weights'] = {str(key('project', int(pk))): value for pk, value in row['weights'].items()}
    elif table == 'financialversion':
        kind, snapshot = row['kind'], row['payload']
        row['source_id'] = key(VERSION_TARGETS[kind], row['source_id'])
        person(row['actor'])
        if 'project' in snapshot:
            pr = snapshot['project']
            pr.update(id=key('project', pr['id']), company_id=key('company', pr['company_id']),
                      department_id=key('department', pr['department_id']))
            person(pr['lead'])
            person(pr['alternate'])
        if kind == 'budget':
            for field in ('adjusts_id', 'revises_id'):
                if field in snapshot:
                    snapshot[field] = key('budget', snapshot[field])
        elif kind == 'final_draft':
            snapshot['budget'] = key('budget', snapshot['budget'])
        elif kind == 'final':
            for field, target in (('budget_id', 'budget'), ('budget_version_id', 'financialversion'),
                                  ('draft_id', 'finalaccountdraft')):
                snapshot[field] = key(target, snapshot[field])
            for cost in snapshot['costs']:
                cost['id'] = key('cost', cost['id'])
                cost['version_id'] = key('financialversion', cost['version_id'])
    elif table == 'actionlog':
        action, pk = row['target'].split(':')
        target = {'revise-budget': 'budget', 'edit-budget': 'budget', 'freeze': 'budget',
                  'project': 'project', 'close': 'finalaccount'}[action]
        row['target'] = f'{action}:{key(target, int(pk))}'
        if row['action'] == 'final_draft':
            row['details']['draft'] = key('finalaccountdraft', row['details']['draft'])


def source_project_links(source, ids):
    clauses = {'project': 'WHERE code IN ({})', 'project_members': 'WHERE project_id IN ({})'}
    clauses.update({name.lower(): 'WHERE project_id IN ({})' for name, key in LINKS.items() if key == 'project_id'})
    clauses.update(revenuerecognition='WHERE evidence_id IN (SELECT id FROM operations_revenueevidence WHERE project_id IN ({}))',
                   revenuecorrection='WHERE recognition_id IN (SELECT r.id FROM operations_revenuerecognition r JOIN operations_revenueevidence e ON e.id = r.evidence_id WHERE e.project_id IN ({}))')
    result = {}
    for name, clause in clauses.items():
        params = CODES if name == 'project' else sorted(ids['project'])
        where = clause.format(', '.join('?' for _ in params))
        actual = {r[0] for r in source.execute(f'SELECT id FROM operations_{name} {where}', params)}
        result[name] = actual == ids[name].keys()
    return result


def compare_rows(connection, ids):
    if any(len(set(m.values())) != len(m) for m in ids.values()):
        raise RuntimeError('Non-unique import marker mapping')
    with connection.cursor() as cursor, closing(sqlite3.connect(SNAPSHOT.as_uri() + '?mode=ro', uri=True)) as source, \
            closing(sqlite3.connect(DEMO.as_uri() + '?mode=ro', uri=True)) as live:
        for db in (source, live):
            db.execute('PRAGMA query_only = ON')
            db.execute('BEGIN')
        ownership = {name: source_project_links(db, ids) for name, db in (('snapshot', source), ('demo', live))}
        cursor.execute('SELECT table_name, column_name, data_type FROM information_schema.columns '
                       'WHERE table_schema=DATABASE() ORDER BY ordinal_position')
        types = {(table, field): kind for table, field, kind in cursor.fetchall()}
        cursor.execute('SELECT table_name, column_name, referenced_table_name FROM information_schema.key_column_usage '
                       'WHERE table_schema=DATABASE() AND referenced_table_schema=DATABASE() AND referenced_column_name=%s', ['id'])
        fks = {(table, field): parent.removeprefix('operations_') for table, field, parent in cursor.fetchall()}
        # The history model stores project_id as an integer, independently of database FKs.
        fks[('operations_financialversion', 'project_id')] = 'project'
        users = fetch(cursor, 'auth_user', ['id', 'username'], ids['auth_user'].values(), '%s')
        usernames = {pk: row['username'] for pk, row in users.items()}
        reports = {}
        for short, mapping in ids.items():
            table = short if short == 'auth_user' else 'operations_' + short
            columns = [col for tab, col in types if tab == table and (short != 'auth_user' or col in SAFE_USER_FIELDS)]
            observed = fetch(source.cursor(), table, columns, mapping, '?')
            demo = fetch(live.cursor(), table, columns, mapping, '?')
            formal = fetch(cursor, table, columns, mapping.values(), '%s')
            differences, demo_differences = Counter(), Counter()
            for pk, row in observed.items():
                current = formal.get(mapping[pk], {})
                original = demo.get(pk, {})
                expected = {}
                for col, value in row.items():
                    if value != original.get(col):
                        demo_differences[col] += 1
                    parent = fks.get((table, col))
                    if value is not None and parent:
                        value = ids[parent][value]
                    expected[col] = normalize(value, types[(table, col)])
                expected['id'] = mapping[pk]
                remap_content(short, expected, ids, usernames)
                for col, value in expected.items():
                    if value != normalize(current.get(col), types[(table, col)]):
                        differences[col] += 1
            reports[short] = {'expected': len(mapping), 'snapshot': len(observed), 'demo': len(demo), 'formal': len(formal),
                              'formal_field_differences': dict(differences), 'demo_field_differences': dict(demo_differences)}
        return reports, ownership


def verify_permissions(project_ids):
    from django.contrib import admin
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import AnonymousUser
    from django.test import RequestFactory
    from django.urls import reverse
    from operations import models as m, views
    from operations.services import access_profile, projects_for

    users = get_user_model().objects.only('is_staff', 'is_superuser', 'is_active')
    administrator = users.filter(is_superuser=True, is_staff=True, is_active=True).first()
    if administrator is None:
        raise RuntimeError('No active formal superuser')
    company = m.Company.objects.get(code='WD-DEMO')
    factory = RequestFactory()

    def request(user, path='/', query=None):
        req = factory.get(path, query or {})
        req.user = user
        return req

    def admin_search(model, search, path, extra=None):
        registered = admin.site.get_model_admin(model)
        req = request(administrator, path, {'q': search, 'company__id__exact': company.pk, **(extra or {})})
        return set(registered.get_changelist_instance(req).queryset.values_list('pk', flat=True))

    staff = list(m.StaffProfile.objects.filter(company=company, employee_code__in=[f'WD{n:04d}' for n in range(1, 29)])
                 .values('id', 'employee_code', 'user__first_name', 'user__is_active', 'active'))
    staff_path = reverse('admin:operations_staffprofile_changelist')
    staff_checks = {}
    for field in ('employee_code', 'user__first_name'):
        hits, unique = 0, 0
        for row in staff:
            found = admin_search(m.StaffProfile, row[field], staff_path)
            hits += row['id'] in found
            unique += found == {row['id']}
        staff_checks[field] = {'found': hits, 'unique': unique}
    project_path = reverse('admin:operations_project_changelist')
    admin_ids = admin_search(m.Project, 'WD-', project_path)
    departments = {code: len(admin_search(m.Project, 'WD-', project_path, {'owner_department__id__exact': pk}))
                   for code, pk in m.Department.objects.filter(company=company).values_list('code', 'pk')}

    allocations = m.Allocation.objects.filter(company=company, reference='QA13-BATCH-EFFECTIVE')
    rules = m.AllocationRule.objects.filter(department__company=company, code='QA13-EFFECTIVE')
    excluded = {'rules': rules.count(), 'batches': allocations.count(),
                'version_fingerprints': m.FinancialVersion.objects.filter(project_id__isnull=True,
                    kind__in=('allocation', 'allocation_rule'), payload__icontains='QA13').count(),
                'batch_costs': m.Cost.objects.filter(allocation__in=allocations).count()}
    management = {'grants_for_company': m.ManagementScope.objects.filter(company=company).count(),
                  'active_management_profiles_for_company': m.StaffProfile.objects.filter(company=company,
                                   role=m.Role.MANAGEMENT, active=True, user__is_active=True).count()}
    endpoints = {'catalog': views.catalog, 'planning': views.project_planning, 'revenue': views.revenue_project}
    admin_details = Counter()
    for pk in project_ids:
        for name, view in endpoints.items():
            response = view(request(administrator), pk)
            admin_details[f'{name}:{response.status_code}'] += 1
    unauthorized, anomalies, statuses = Counter(), Counter(), Counter()
    visible_management = 0
    for user in users.filter(is_active=True, is_superuser=False):
        profile = access_profile(user)
        role = profile.role if profile else 'no_business_role'
        if profile and projects_for(user, profile).filter(pk__in=project_ids).exists():
            visible_management += role == m.Role.MANAGEMENT and profile.effective_company_id == company.pk
            anomalies['unexpected_live_non_admin_scope'] += 1
            continue
        unauthorized[role] += 1
        for pk in project_ids:
            for name, view in endpoints.items():
                response = view(request(user), pk)
                expected = 404 if name == 'revenue' and profile else 403
                statuses[f'{name}:{response.status_code}'] += 1
                if response.status_code != expected:
                    anomalies[f'{role}:{name}:{response.status_code}'] += 1
        for name, view, query in (('revenue_summary', views.revenue_summary, {'q': 'WD-', 'year': 2026, 'quarter': 4}),
                                  ('ledger', views.ledger, {'page': 'projects'})):
            response = view(request(user, query=query))
            statuses[f'{name}:{response.status_code}'] += 1
            if response.status_code == 200:
                if any(row['id'] in project_ids for row in json.loads(response.content)['projects']):
                    anomalies[f'{role}:{name}:project_leak'] += 1
            elif response.status_code != 403:
                anomalies[f'{role}:{name}:{response.status_code}'] += 1
    management['effective_management_accounts_with_targets'] = visible_management
    anonymous = {name: view(request(AnonymousUser()), min(project_ids)).status_code for name, view in endpoints.items()}
    return {'staff_path': staff_path, 'project_path': project_path, 'staff_queries': staff_checks,
            'staff_count': len(staff), 'staff_enabled_profiles': sum(r['active'] for r in staff),
            'staff_active_user_accounts': sum(r['user__is_active'] for r in staff),
            'admin_targets': len(admin_ids & project_ids), 'admin_extra': len(admin_ids - project_ids),
            'admin_departments': departments, 'admin_assignment_count': m.ProjectAssignment.objects.filter(project_id__in=admin_ids).count(),
            'admin_detail_statuses': dict(admin_details),
            'management': management, 'excluded_qa13': excluded, 'unauthorized_population': dict(unauthorized),
            'unauthorized_endpoint_statuses': dict(statuses), 'unauthorized_anomalies': dict(anomalies),
            'anonymous_status': anonymous}


def main():
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (SNAPSHOT, DEMO)}
    with reader(None):
        from django.db import connection
        from operations import models as m

        marker = m.ActionLog.objects.values_list('details', flat=True).get(action='wderp_demo_import')
        if marker['snapshot_sha256'] != hashes[SNAPSHOT.name] or marker['source_company'] != 'WD-DEMO':
            raise RuntimeError('Import marker does not match source')
        ids = {name: {int(k): v for k, v in rows.items()} for name, rows in marker['mapping'].items()}
        project_ids = set(m.Project.objects.filter(code__in=CODES).values_list('pk', flat=True))
        if len(project_ids) != 30 or project_ids != set(ids['project'].values()):
            raise RuntimeError('Formal project codes differ from import marker')
        reports, ownership = compare_rows(connection, ids)
        scopes = verify_permissions(project_ids)
        models = [(getattr(m, name), link) for name, link in LINKS.items()]
        models.append((m.Project.members.through, 'project_id'))
        for model, link in models:
            name = model._meta.db_table.removeprefix('operations_')
            found = set(model.objects.filter(**{f'{link}__in': project_ids}).values_list('id', flat=True))
            reports[name]['formal_project_links_complete'] = found == set(ids[name].values())
        data, *_ = collect(AS_OF, 2026)
        preserved = preserved_projects(marker['snapshot_sha256'])
    if any(hashlib.sha256(p.read_bytes()).hexdigest() != hashes[p.name] for p in (SNAPSHOT, DEMO)):
        raise RuntimeError('SQLite source changed during the audit')
    source = json.loads((PREVIOUS / 'source-as-observed.json').read_text(encoding='utf-8'))
    normalized_projects = json.loads(json.dumps(data['projects'], default=encode, ensure_ascii=False))
    project_differences = sorted(code for code in CODES if normalized_projects.get(code) != source['projects'].get(code))
    passed = (all(r['snapshot'] == r['demo'] == r['formal'] == r['expected'] and not r['formal_field_differences']
                  and not r['demo_field_differences'] and r.get('formal_project_links_complete', True) for r in reports.values())
              and all(all(links.values()) for links in ownership.values()) and all(r['preserved'] for r in preserved.values())
              and not (project_differences or data['issues'] or any(scopes['excluded_qa13'].values())
                       or scopes['unauthorized_anomalies'])
              and sum(scopes['unauthorized_population'].values()) > 0 and set(scopes['anonymous_status'].values()) == {401}
              and scopes['admin_targets'] == 30 and scopes['admin_extra'] == 0 and scopes['admin_assignment_count'] == 120
              and scopes['admin_departments'] == {'AI': 10, 'APP': 10, 'DATA': 10}
              and scopes['admin_detail_statuses'] == {f'{name}:200': 30 for name in ('catalog', 'planning', 'revenue')}
              and all(result['found'] == result['unique'] == 28 for result in scopes['staff_queries'].values()))
    report = {'checked_at_utc': datetime.now(timezone.utc), 'as_of': AS_OF, 'source_hashes': hashes,
              'source_project_links_complete': ownership, 'tables': reports, 'original_project_tables': preserved,
              'scope_checks': scopes, 'project_aggregate_differences': project_differences,
              'project_relationship_issues': data['issues'], 'dept_totals': data['departments'],
              'project_data': data['projects'], 'in_project_qa13': data['qa13'], 'passed': passed}
    (OUT / 'verification.json').write_text(json.dumps(report, default=encode, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'Import audit: {data["found_projects"]}/30 projects, {len(reports)} tables, passed={passed}')
    return 0 if passed else 2


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as exc:
        from traceback import extract_tb

        frame = extract_tb(exc.__traceback__)[-1]
        print(f'Import audit error: {type(exc).__name__} in {frame.name} at line {frame.lineno}', file=sys.stderr)
        raise SystemExit(1)
