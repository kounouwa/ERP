from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from html.parser import HTMLParser
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection
from django.test import Client, TransactionTestCase
from django.utils import timezone

from .models import (
    Allocation, Budget, BusinessNumberReservation, BusinessNumberSequence, BusinessSubmission, Company, Cost, Department, EmployeeAppointment, Entry,
    FinancialVersion, Project, ProjectAssignment, ProjectStage, ProjectTask, Role, StaffProfile,
)


class BusinessSubmissionTest(TransactionTestCase):
    def _post_teardown(self):
        if connection.vendor == 'sqlite':
            with connection.cursor() as cursor:
                cursor.execute('DROP TRIGGER IF EXISTS erp_financial_version_no_delete')
        try:
            super()._post_teardown()
        finally:
            if connection.vendor == 'sqlite':
                with connection.cursor() as cursor:
                    cursor.execute("CREATE TRIGGER erp_financial_version_no_delete BEFORE DELETE ON operations_financialversion "
                                   "BEGIN SELECT RAISE(ABORT, 'Financial version is read-only'); END")

    def setUp(self):
        self.today = timezone.localdate()
        users = get_user_model().objects
        self.admin = users.create_superuser('number-admin')
        self.lead = users.create_user('number-lead')
        self.finance = users.create_user('number-finance')
        self.company = Company.objects.create(code='T', name='Test company')
        self.department = Department.objects.create(code='D', name='Test department', company=self.company)
        for user, role in [(self.lead, Role.LEAD), (self.finance, Role.FINANCE)]:
            StaffProfile.objects.create(user=user, role=role, company=self.company, home_department=self.department)
            EmployeeAppointment.objects.create(user=user, company=self.company, department=self.department,
                                               starts_on=self.today - timedelta(days=30))
        self.project_fields = {'name': 'New project', 'company': self.company.pk, 'department': self.department.pk,
                               'lead': self.lead.pk, 'members': []}
        self.project = Project.objects.create(name='Existing project', code='KEEP-999', company=self.company,
                                              owner_department=self.department, department=self.department.name,
                                              lead=self.lead, ownership_confirmed=True)
        ProjectAssignment.objects.create(project=self.project, user=self.lead, role=ProjectAssignment.LEAD,
                                         starts_on=self.today - timedelta(days=30))
        self.clients = {}
        for user in (self.admin, self.lead, self.finance):
            client = Client()
            client.force_login(user)
            self.clients[user.id] = client.cookies

    def request(self, user, path, data=None, barrier=None):
        client = Client()
        client.cookies = self.clients[user.id].copy()
        if barrier:
            barrier.wait(timeout=10)
        if data is None:
            response = client.get('/api/erp/' + path)
        else:
            response = client.post('/api/erp/' + path, data, content_type='application/json')
        return response.status_code, response.json()

    def parallel(self, user, path, *payloads):
        barrier = Barrier(len(payloads))

        def send(payload):
            close_old_connections()
            try:
                return self.request(user, path, payload, barrier)
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=len(payloads)) as executor:
            return list(executor.map(send, payloads))

    def assert_replayed(self, user, path, data, expected):
        before = BusinessSubmission.objects.count()
        results = self.parallel(user, path, data, data)
        self.assertEqual([status for status, _ in results], [expected, expected], results)
        self.assertEqual({item['id'] for _, item in results}, {results[0][1]['id']})
        self.assertEqual(sum(bool(item.get('replayed')) for _, item in results), 1)
        self.assertEqual(BusinessSubmission.objects.count(), before + 1)
        return results[0][1]

    def test_project_allocation_and_task_numbers(self):
        project_url = 'organization/actions/project/'
        key = str(uuid4())
        fields = {**self.project_fields, 'submissionId': key}
        self.assertEqual(self.request(self.lead, project_url, fields)[0], 403)
        self.assertEqual(self.request(self.admin, project_url, {**fields, 'name': ''})[0], 422)
        self.request(self.admin, 'ledger/?page=projects')
        self.request(self.admin, 'usage-guide/', {'outcome': 'skipped'})
        self.assertEqual((Project.objects.count(), BusinessSubmission.objects.count()), (1, 0))
        result = self.assert_replayed(self.admin, project_url, fields, 201)
        self.assertEqual(Project.objects.get(pk=result['id']).code, result['code'])
        self.assertEqual(self.request(self.admin, project_url, {**fields, 'name': 'Changed'})[0], 409)
        self.assertEqual(self.request(self.admin, project_url, {**self.project_fields, 'code':'LEGACY-PROJECT'})[0], 201)
        distinct = self.parallel(self.admin, project_url, {**fields, 'submissionId': str(uuid4())},
                                 {**fields, 'submissionId': str(uuid4())})
        self.assertEqual([status for status, _ in distinct], [201, 201], distinct)
        self.assertEqual(len({detail['code'] for _, detail in distinct} | {result['code']}), 3)
        self.assertEqual(Project.objects.get(pk=self.project.pk).code, 'KEEP-999')

        stage = ProjectStage.objects.create(name='实施', project=self.project, company=self.company)
        task = self.assert_replayed(self.admin, 'organization/actions/task/',
                                    {'name': '核算', 'stage': stage.pk, 'submissionId': str(uuid4())}, 201)
        self.assertEqual(ProjectTask.objects.get(pk=task['id']).name, '核算')

        allocation_url = 'actions/allocate/'
        data = {'department_id': self.department.pk, 'start': self.today.isoformat(), 'end': self.today.isoformat(),
                'amount': '40.00', 'method': 'headcount', 'beneficiaries': [self.project.pk], 'submissionId': str(uuid4())}
        self.assertEqual(Allocation.objects.count(), 0)
        result = self.assert_replayed(self.finance, allocation_url, data, 200)
        self.assertEqual(result['status'], 'posted')
        self.assertEqual(Allocation.objects.get(pk=result['id']).reference, result['reference'])
        self.assertEqual(Cost.objects.filter(allocation_id=result['id']).count(), 1)
        distinct = self.parallel(self.finance, allocation_url, {**data, 'submissionId': str(uuid4())},
                                 {**data, 'submissionId': str(uuid4())})
        self.assertEqual([status for status, _ in distinct], [200, 200], distinct)
        self.assertEqual(len({detail['reference'] for _, detail in distinct} | {result['reference']}), 3)
        self.assertEqual(Allocation.objects.count(), 3)
        legacy = {key: value for key, value in data.items() if key != 'submissionId'}
        self.assertEqual(self.request(self.finance, allocation_url, {**legacy, 'reference': 'LEGACY-ALLOC'})[0], 200)
        self.assertTrue(Allocation.objects.filter(reference='LEGACY-ALLOC').exists())

    def test_ascending_starts_above_history_and_never_recycles(self):
        url = 'organization/actions/project/'
        self.project.code = 'KEEP-01'
        self.project.save(update_fields=('code',))
        for code in ('LEGACY-9', 'PRJ-103', 'PRJ-0102'):
            self.assertEqual(self.request(self.admin, url, {**self.project_fields, 'code': code})[0], 201)
        self.assertEqual(BusinessNumberSequence.objects.get(pk='PRJ').next_value, 103)
        deleted = Project.objects.get(code='PRJ-103')
        deleted.assignments.all().delete()
        deleted.delete()
        self.assertEqual(BusinessSubmission.objects.count(), 0)
        invalid = self.request(self.admin, url, {**self.project_fields, 'name': '', 'submissionId': str(uuid4())})
        self.assertEqual(invalid[0], 422)
        self.assertFalse(BusinessNumberSequence.objects.get(pk='PRJ').started)

        payload = {**self.project_fields, 'submissionId': str(uuid4())}
        top = self.assert_replayed(self.admin, url, payload, 201)
        self.assertEqual(top['code'], 'PRJ-104')
        saved = Project.objects.get(pk=top['id'])
        self.assertEqual(self.request(self.admin, url, {**self.project_fields, 'id': saved.pk, 'code': 'PRJ-999'})[0], 422)
        saved.assignments.all().delete()
        saved.delete()
        self.assertTrue(BusinessNumberReservation.objects.filter(prefix='PRJ', value=104).exists())
        self.assertEqual(self.request(self.admin, url, payload)[1]['code'], 'PRJ-104')
        self.assertEqual(self.request(self.admin, url, {**self.project_fields, 'code': 'PRJ-104'})[0], 409)
        independent = [{**self.project_fields, 'submissionId': str(uuid4())} for _ in range(2)]
        pair = self.parallel(self.admin, url, *independent)
        self.assertEqual({item['code'] for _, item in pair}, {'PRJ-105', 'PRJ-106'})
        self.assertTrue(Project.objects.filter(code='LEGACY-9').exists())
        self.assertTrue(Project.objects.filter(code='PRJ-0102').exists())

        from operations.business_numbers import MAX_VALUE
        BusinessNumberSequence.objects.filter(pk='PRJ').update(next_value=MAX_VALUE, started=True)
        self.assertEqual(self.request(self.admin, url, {**self.project_fields, 'submissionId': str(uuid4())})[0], 409)
        self.assertEqual(BusinessSubmission.objects.count(), 3)

    def test_ascending_allocation_and_explicit_prefixes(self):
        url = 'actions/allocate/'
        fields = {'department_id': self.department.pk, 'start': self.today.isoformat(), 'end': self.today.isoformat(),
                  'amount': '9.00', 'method': 'hours', 'beneficiaries': [self.project.pk]}
        for reference in ('OLD-9', 'ALLOC-104'):
            status, _ = self.request(self.finance, url, {**fields, 'reference': reference})
            self.assertEqual(status, 200)
        key = str(uuid4())
        payload = {**fields, 'submissionId': key}
        self.assertEqual(self.request(self.lead, url, payload)[0], 403)
        self.assertEqual(self.request(self.finance, url, {**payload, 'amount': '-1'})[0], 422)
        top = self.assert_replayed(self.finance, url, payload, 200)
        self.assertEqual(top['reference'], 'ALLOC-105')
        self.assertEqual(top['status'], 'pending')
        self.assertEqual(self.request(self.finance, url, {**fields, 'reference': 'ALLOC-106'})[0], 200)
        self.assertEqual(self.request(self.finance, url, {**fields, 'submissionId': str(uuid4())})[1]['reference'], 'ALLOC-107')
        self.assertTrue(Allocation.objects.filter(reference='OLD-9').exists())

    def test_legacy_reservation_watermark_is_preserved(self):
        state, _ = BusinessNumberSequence.objects.get_or_create(
            pk='PRJ', defaults={'next_value': 500, 'started': True})
        state.next_value = 500
        state.started = True
        state.save(update_fields=('next_value', 'started'))
        BusinessNumberReservation.objects.get_or_create(prefix='PRJ', value=500)
        result = self.request(self.admin, 'organization/actions/project/', {
            **self.project_fields, 'submissionId': str(uuid4()),
        })
        self.assertEqual(result[0], 201, result[1])
        self.assertEqual(result[1]['code'], 'PRJ-501')

    def test_unstarted_prepared_watermark_is_preserved(self):
        state, _ = BusinessNumberSequence.objects.get_or_create(
            pk='PRJ', defaults={'next_value': 700, 'started': False})
        state.next_value = 700
        state.started = False
        state.save(update_fields=('next_value', 'started'))
        result = self.request(self.admin, 'organization/actions/project/', {
            **self.project_fields, 'submissionId': str(uuid4()),
        })
        self.assertEqual(result[0], 201, result[1])
        self.assertEqual(result[1]['code'], 'PRJ-701')
        self.assertEqual(BusinessNumberSequence.objects.get(pk='PRJ').next_value, 701)

    def test_external_or_other_series_numbers_do_not_advance_series(self):
        url = 'organization/actions/project/'
        self.assertEqual(self.request(self.admin, url, {
            **self.project_fields, 'code': 'WD-2026-1000', 'submissionId': str(uuid4()),
        })[0], 201)
        result = self.request(self.admin, url, {
            **self.project_fields, 'submissionId': str(uuid4()),
        })
        self.assertEqual(result[0], 201, result[1])
        self.assertEqual(result[1]['code'], 'PRJ-1')

    def test_django_admin_creates_project_and_replays_same_form(self):
        class TokenParser(HTMLParser):
            token = None

            def handle_starttag(self, tag, attrs):
                attributes = dict(attrs)
                if tag == 'input' and attributes.get('name') == 'submissionId':
                    self.token = attributes['value']

        client = Client()
        client.cookies = self.clients[self.admin.id].copy()
        url = '/admin/operations/project/add/'
        form = client.get(url)
        self.assertContains(form, '系统自动生成')
        parser = TokenParser()
        parser.feed(form.content.decode())
        self.assertIsNotNone(parser.token)
        self.assertEqual(BusinessSubmission.objects.count(), 0)
        data = {'submissionId': parser.token, 'name': 'Admin project', 'lead': self.lead.pk,
                'company': self.company.pk, 'owner_department': self.department.pk, 'department': self.department.name,
                'project_type': 'delivery', 'revenue_method': 'acceptance', 'contract_amount': '100',
                'planned_cost': '10', '_save': '保存'}
        first, second = client.post(url, data), client.post(url, data)
        self.assertEqual((first.status_code, second.status_code), (302, 302))
        self.assertEqual(first['Location'], second['Location'])
        project = Project.objects.get(name='Admin project')
        self.assertTrue(project.code.startswith('PRJ-'))
        self.assertEqual(BusinessSubmission.objects.count(), 1)

    def test_existing_auto_budget_and_entry_ids_replay_without_duplicates(self):
        budget_url = 'actions/budget/'
        payload = {'project': self.project.pk, 'amount': '100.00', 'note': '预算', 'submissionId': str(uuid4())}
        budget = self.assert_replayed(self.lead, budget_url, payload, 200)
        self.assertEqual(Budget.objects.get().pk, budget['id'])
        self.assertEqual(FinancialVersion.objects.filter(kind='budget', source_id=budget['id']).count(), 1)
        payload = {'project': self.project.pk, 'day': self.today.isoformat(), 'stage': '开发', 'task': '实现',
                   'description': '记录实际工作', 'minutes': 60, 'expense': 0, 'submissionId': str(uuid4())}
        entry = self.assert_replayed(self.lead, 'actions/entry/', payload, 200)
        self.assertEqual(Entry.objects.get().pk, entry['id'])
        self.assertEqual(FinancialVersion.objects.filter(kind='entry', source_id=entry['id']).count(), 1)
