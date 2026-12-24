from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import Client

from .models import BusinessNumberSequence, Company, StaffProfile
from .test_submissions import BusinessSubmissionTest


class OrganizationNumberTest(BusinessSubmissionTest):
    def test_all_organization_series_and_scoped_default(self):
        company = Company.objects.create(code='LEGACY-9', name='WDERP 本机演示公司')
        status, organization = self.request(self.admin, 'organization/')
        self.assertEqual(status, 200)
        self.assertEqual(organization['defaultCompanyId'], company.pk)
        cases = [
            ('company', 'COM', {'name': 'New company'}),
            ('department', 'DEP', {'name': 'New department', 'company': self.company.pk}),
            ('position', 'POS', {'name': 'New position'}),
            ('cost-center', 'CC', {'name': 'New center', 'company': self.company.pk}),
            ('expense-category', 'EXP', {'name': 'New expense', 'company': self.company.pk}),
            ('allocation-rule', 'RULE', {'name': 'New rule', 'department': self.department.pk,
                'method': 'headcount', 'beneficiaries': [self.project.pk]}),
        ]
        for action, prefix, fields in cases:
            with self.subTest(action=action):
                path = f'organization/actions/{action}/'
                state, _ = BusinessNumberSequence.objects.get_or_create(prefix=prefix, defaults={'next_value': 101})
                state.next_value, state.started = 101, True
                state.save()
                payload = {**fields, 'submissionId': str(uuid4())}
                self.assertEqual(self.request(self.lead, path, payload)[0], 403)
                first = self.assert_replayed(self.admin, path, payload, 201)
                self.assertEqual(first['code'], prefix + '-102')
                results = self.parallel(self.admin, path,
                    {**payload, 'name': fields['name'] + ' A', 'submissionId': str(uuid4())},
                    {**payload, 'name': fields['name'] + ' B', 'submissionId': str(uuid4())})
                self.assertEqual([status for status, _ in results], [201, 201], results)
                self.assertEqual({row['code'] for _, row in results}, {prefix + '-103', prefix + '-104'})
                # The durable state does not rewind after a record is deleted.
                from django.apps import apps
                from .business_numbers import ORG_SERIES
                model = apps.get_model('operations', ORG_SERIES[prefix][0])
                model.objects.get(pk=first['id']).delete()
                status, row = self.request(self.admin, path, {**payload, 'submissionId': str(uuid4())})
                self.assertEqual(status, 201, row)
                self.assertEqual(row['code'], prefix + '-105')

    def test_employee_issuance_preserves_existing_and_replays(self):
        user = get_user_model().objects.create_user('new-employee')
        path = 'organization/actions/staff/'
        payload = {'user': user.pk, 'role': 'member', 'company': self.company.pk,
                   'department': self.department.pk, 'submissionId': str(uuid4())}
        result = self.assert_replayed(self.admin, path, payload, 201)
        saved = StaffProfile.objects.get(user=user)
        self.assertEqual(result['employeeCode'], saved.employee_code)
        self.assertTrue(saved.employee_code.startswith('EMP-'))
        # A separately opened new form for this user reuses the persisted number.
        status, second = self.request(self.admin, path, {**payload, 'submissionId': str(uuid4())})
        self.assertEqual(status, 201, second)
        self.assertEqual(second['employeeCode'], saved.employee_code)
        self.assertEqual(self.request(self.admin, path, {**payload, 'id': saved.pk,
            'employeeCode': 'CHANGED', 'submissionId': str(uuid4())})[0], 422)

    def test_all_admin_number_fields_are_readonly_and_default_is_real(self):
        default = Company.objects.create(code='REAL', name='WDERP 本机演示公司')
        client = Client()
        client.cookies = self.clients[self.admin.id].copy()
        for model in ('company', 'department', 'position', 'costcenter', 'expensecategory', 'staffprofile', 'project'):
            response = client.get(f'/admin/operations/{model}/add/')
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, '系统自动生成')
            field = 'employee_code' if model == 'staffprofile' else 'code'
            self.assertNotContains(response, f'name="{field}"')
            if model in ('department', 'costcenter', 'expensecategory', 'staffprofile', 'project'):
                self.assertEqual(int(response.context['adminform'].form.initial['company']), default.pk)
