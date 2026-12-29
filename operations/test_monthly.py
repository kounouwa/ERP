from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.utils import timezone

from .models import (Budget, Company, Cost, Department, DepartmentAuthorization, ExpenseCategory,
                     FinalAccount, FinancialVersion, ManagementScope, MarginAlertReview, Project,
                     ProjectAssignment, Role, StaffProfile, StaffRate)
from .monthly import month_key, previous_month


def case_fixture(password=None):
    today = timezone.localdate()
    month = previous_month(today.replace(day=1))
    start = month - timedelta(days=180)
    company = Company.objects.create(code='M18', name='软件工程验收公司')
    external = Company.objects.create(code='M18-X', name='验收外部公司')
    department = Department.objects.create(company=company, code='DEV', name='定制开发部')
    other_department = Department.objects.create(company=external, code='DEV', name='外部开发部')
    accounts = {}
    names = {'lead': '项目负责人', 'finance': '财务审核', 'management': '总经理',
             'member': '开发人员', 'resource': '部门审核', 'outside': '外部管理'}
    for key in names:
        user = get_user_model().objects.create_user(username=f'm18-{key}', first_name=names[key], password=password)
        dept = other_department if key == 'outside' else department
        role = Role.MANAGEMENT if key == 'outside' else key
        profile = StaffProfile.objects.create(user=user, role=role, home_department=dept, company=dept.company,
            can_view_person_amounts=key in ('lead', 'finance'), can_view_rates=key == 'finance')
        if role == Role.MANAGEMENT:
            ManagementScope.objects.create(profile=profile, company=dept.company, department=dept)
        accounts[key] = user
    accounts['admin'] = get_user_model().objects.create_superuser('m18-admin', password=password)
    DepartmentAuthorization.objects.create(profile=accounts['resource'].erp_profile, department=department,
                                           can_view_people=True, can_review=True)
    project = Project.objects.create(code='M18-CUSTOM', name='客户运营系统定制开发', company=company,
        department=department.name, owner_department=department, lead=accounts['lead'],
        starts_on=month, ends_on=today.replace(day=1) + timedelta(days=59), contract_amount=150000)
    foreign_project = Project.objects.create(code='M18-PRIVATE', name='外部客户项目', company=external,
        department=other_department.name, owner_department=other_department, lead=accounts['outside'],
        starts_on=month, contract_amount=900000)
    for role in (ProjectAssignment.LEAD, ProjectAssignment.MEMBER):
        ProjectAssignment.objects.create(project=project, user=accounts[role], role=role, starts_on=start)
    StaffRate.objects.create(user=accounts['member'], company=company, starts_on=start, hourly_rate='500.0000',
                             created_by=accounts['finance'])
    ExpenseCategory.objects.create(company=company, code='PURCHASE', name='硬件采购')
    return accounts, project, foreign_project, month


class MonthlyWorkbenchTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.accounts, cls.project, cls.foreign_project, cls.month = case_fixture()

    def setUp(self):
        self.clients = {}
        for key, user in self.accounts.items():
            self.clients[key] = Client(HTTP_HOST='127.0.0.1')
            self.clients[key].force_login(user)
        self.period = month_key(self.month)
        self.detail_url = f'/api/erp/monthly/projects/{self.project.pk}/'
        self.line = {'month': self.period, 'software_revenue': '100000', 'hardware_revenue': '0',
            'labor_cost': '20000', 'procurement_cost': '10000', 'other_cost': '0', 'note': '按已批准工作量'}

    def get(self, role, path=None, expected=200):
        response = self.clients[role].get(path or self.detail_url + '?month=' + self.period)
        self.assertEqual(response.status_code, expected, response.content)
        return response.json()

    def post(self, role, path, expected, **body):
        response = self.clients[role].post(path, body, content_type='application/json')
        self.assertEqual(response.status_code, expected, response.content)
        return response.json()

    def monthly(self, role, action, expected, **body):
        return self.post(role, self.detail_url + action + '/', expected, **body)

    def existing(self, role, action, expected, **body):
        return self.post(role, '/api/erp/actions/' + action + '/', expected, project=self.project.pk, **body)

    def freeze(self):
        token = self.get('lead')['budgetToken']
        self.monthly('lead', 'save-budget', 201, token=token, lines=[self.line], note='月初编制')
        current = self.get('lead')
        self.assertFalse(self.get('finance')['canReviewBudget'])
        self.existing('finance', 'freeze', 409, id=current['draft']['id'], version=current['draft']['version'])
        self.monthly('lead', 'save-budget', 409, token=token, lines=[self.line], note='旧页面重复保存')
        self.monthly('lead', 'submit-budget', 200, token=current['budgetToken'])
        draft = self.get('finance')['draft']
        self.existing('finance', 'freeze', 200, id=draft['id'], version=draft['version'])
        self.existing('finance', 'freeze', 409, id=draft['id'], version=draft['version'])
        self.assertEqual(Budget.objects.get(pk=draft['id']).amount, Decimal('30000.00'))
        return draft['id']

    def rule(self, value):
        self.post('admin', '/api/erp/organization/actions/parameter/', 201,
                  key='monthly_margin_warning_percent', value=value)

    def input(self, day):
        return self.existing('member', 'entry', 200, day=day.isoformat(), stage='开发', task='接口开发',
            description='完成定制功能', minutes=480, expense='2000', expense_category='PURCHASE')['id']

    def revenue(self, reference, value, day):
        path = '/api/erp/revenue/actions/'
        evidence = self.post('finance', path + 'evidence/', 201, project=self.project.pk, kind='acceptance',
                             reference=reference, amount=value, expectedOn=day.isoformat())['id']
        self.post('finance', path + 'recognize/', 201, project=self.project.pk, evidence=evidence,
                  requestKey=reference, amount=value, recognizedOn=day.isoformat())

    def test_project_path_budget_approved_income_unchanged_labor_and_final_review(self):
        budget = self.freeze()
        day = self.month + timedelta(days=5)
        submitted = []
        for offset in range(5):
            item = self.input(day + timedelta(days=offset))
            submitted.append(item)
            self.existing('lead', 'review', 200, id=item, decision='approved')
            # Same-department work is single-line: the owning department's project
            # lead completes review, so the department queue must not add a second approval.
            self.existing('resource', 'review', 403, id=item, decision='approved')
        before = self.get('lead')['comparison']
        self.assertTrue(before['blocked'])
        self.assertEqual(before['counts']['readyToPost'], 5)
        self.monthly('lead', 'submit-final', 409, month=self.period, token=before['token'], note='提前提交')
        for item in submitted:
            self.existing('finance', 'post', 200, id=item)
        self.revenue('CUSTOM-BASE', 100000, self.month + timedelta(days=12))
        self.revenue('CUSTOM-CHANGE', 50000, self.month + timedelta(days=16))
        result = self.get('lead')['comparison']
        self.assertEqual(result['budget']['gross'], '70000.00')
        self.assertEqual(result['actual']['revenue'], '150000.00')
        self.assertEqual(result['actual']['labor'], '20000.00')
        self.assertEqual(result['actual']['gross'], '120000.00')
        self.assertEqual(result['actual']['margin'], '80.00')
        payload = {'month': self.period, 'token': result['token'], 'review': None}
        first = self.monthly('lead', 'submit-final', 201, note='增补五万元，人力未增加。', **payload)
        self.monthly('lead', 'submit-final', 409, note='增补五万元，人力未增加。', **payload)
        updated = self.monthly('lead', 'submit-final', 201, month=self.period, token=result['token'],
                               review=first['id'], note='客户验收增补五万元，人力未增加。')
        self.monthly('finance', 'confirm-final', 409, month=self.period, token=result['token'],
                     review=first['id'], note='财务旧页面确认')
        self.monthly('finance', 'confirm-final', 201, month=self.period, token=result['token'],
                     review=updated['id'], note='核对签收与入账。')
        self.assertEqual(self.get('finance')['comparison']['review']['status'], 'confirmed')
        self.assertFalse(FinalAccount.objects.exists())
        draft = self.post('finance', f'/api/erp/projects/{self.project.pk}/planning/final-draft/', 201,
                          budget=budget, note='办理项目结项')
        self.assertEqual(Decimal(draft['amount']), Decimal('30000.00'))
        self.existing('finance', 'close', 200)
        self.assertTrue(FinalAccount.objects.get(project=self.project).locked)
        self.assertEqual(FinancialVersion.objects.get(kind='budget', source_id=budget, action='freeze').payload[
            'monthly_lines'][0]['software_revenue'], '100000.00')

    def test_scope_alert_feedback_and_stale_rule(self):
        budget = self.freeze()
        tasks = '/api/erp/monthly/tasks/?month=' + self.period
        self.assertIsNone(self.get('management', tasks)['threshold'])
        self.get('management', self.detail_url + '?month=' + self.period, expected=403)
        self.rule(75)
        alert = self.get('management')['alert']
        projection = self.get('management')
        self.assertNotIn('actual', projection['comparison'])
        self.assertNotIn('frozen', projection)
        self.get('management', '/api/erp/ledger/?page=budgets', expected=403)
        self.get('management', '/api/erp/ledger/?page=costs', expected=403)
        self.get('outside', self.detail_url + '?month=' + self.period, expected=403)
        self.get('lead', f'/api/erp/monthly/projects/{self.foreign_project.pk}/', expected=403)
        self.get('member', tasks, expected=403)
        body = {'month': self.period, 'token': alert['basis'], 'note': '安排与客户核对交付。'}
        self.monthly('management', 'confirm-alert', 409, **body)
        self.monthly('management', 'feedback', 403, **body)
        self.monthly('outside', 'confirm-alert', 403, **body)
        feedback = self.monthly('lead', 'feedback', 201, **body)
        self.monthly('lead', 'feedback', 409, **body)
        self.monthly('management', 'confirm-alert', 201, feedback=feedback['id'], **body)
        self.monthly('management', 'confirm-alert', 409, feedback=feedback['id'], **body)
        self.assertEqual(MarginAlertReview.objects.count(), 2)
        self.assertEqual(self.get('management', tasks)['tasks'], [])
        self.rule(80)
        self.monthly('management', 'confirm-alert', 409, feedback=feedback['id'], **body)
        self.assertEqual(self.get('management')['alert']['history'][-1]['current'], False)
        self.assertEqual(self.get('management', tasks)['tasks'][0]['section'], 'alert')
        legacy = self.existing('lead', 'budget', 200, amount=33000, note='旧总额形式')
        self.existing('finance', 'freeze', 409, id=legacy['id'])
        self.assertTrue(Budget.objects.get(pk=budget).frozen)

    def test_pending_and_permission_protection(self):
        self.freeze()
        day = self.month + timedelta(days=7)
        item = self.input(day)
        self.existing('lead', 'review', 200, id=item, decision='approved')
        self.existing('resource', 'review', 403, id=item, decision='approved')
        self.existing('finance', 'post', 200, id=item)
        profile = self.accounts['lead'].erp_profile
        profile.can_view_person_amounts = False
        profile.save(update_fields=('can_view_person_amounts',))
        result = self.get('lead')['comparison']
        self.assertIsNone(result['actual']['labor'])
        self.assertIsNone(result['actual']['gross'])
        self.post('finance', '/api/erp/revenue/actions/evidence/', 201, project=self.project.pk, kind='acceptance',
                  reference='PENDING', amount=1200, expectedOn=day.isoformat())
        result = self.get('finance')['comparison']
        self.assertTrue(result['blocked'])
        self.assertEqual(result['counts']['pendingRevenue'], 1)
        self.assertEqual(result['actual']['revenue'], '0.00')
        self.assertFalse(result['canDecide'])
        self.monthly('finance', 'submit-final', 403, month=self.period, note='财务不能代负责人提交')

    def test_budget_validation_return_and_frozen_copy(self):
        initial = self.freeze()
        before = self.get('lead')
        self.monthly('lead', 'save-budget', 422, token=before['budgetToken'], lines=[self.line, self.line], note='重复月份')
        self.monthly('lead', 'save-budget', 422, token=before['budgetToken'],
                     lines=[{**self.line, 'labor_cost': 'NaN'}], note='无效金额')
        source = {**self.line, 'software_revenue': '150000'}
        self.monthly('lead', 'save-budget', 201, token=before['budgetToken'], lines=[source], note='客户已批准增补')
        self.monthly('lead', 'submit-budget', 200, token=self.get('lead')['budgetToken'])
        draft = self.get('finance')['draft']
        self.existing('finance', 'return-budget', 200, id=draft['id'], version=draft['version'], note='补充说明')
        returned = self.get('lead')
        self.assertEqual(returned['returned']['id'], draft['id'])
        self.assertEqual(returned['frozen']['id'], initial)
        self.assertEqual(returned['frozen']['lines'][0]['software_revenue'], '100000.00')
        self.assertEqual(returned['returned']['lines'][0]['software_revenue'], '150000.00')

    def test_multi_month_annual_draft_and_concurrent_basis(self):
        from datetime import date
        second_month = date(self.month.year + (self.month.month == 12), self.month.month % 12 + 1, 1)
        second = {**self.line, 'month': month_key(second_month), 'software_revenue': '80000.05',
                  'hardware_revenue': '20000.10', 'labor_cost': '12000.15',
                  'procurement_cost': '5000.20', 'other_cost': '1000.25'}
        token = self.get('lead')['budgetToken']
        lines = [self.line, second]
        self.monthly('lead', 'save-budget', 201, token=token, lines=lines, note='分月收入成本编制')
        detail = self.get('lead')
        self.assertEqual(len(detail['draft']['lines']), 2)
        budget = Budget.objects.get(pk=detail['draft']['id'])
        self.assertEqual(budget.amount, Decimal('48000.60'))
        self.monthly('lead', 'save-budget', 409, token=token, lines=lines, note='旧窗口保存')
        self.monthly('finance', 'save-budget', 403, token=detail['budgetToken'], lines=lines, note='财务尝试编制')
        self.monthly('lead', 'submit-budget', 200, token=detail['budgetToken'])
        self.monthly('lead', 'save-budget', 409, token=self.get('lead')['budgetToken'], lines=lines, note='审核中修改')
        draft = self.get('finance')['draft']
        self.existing('finance', 'return-budget', 200, id=draft['id'], version=draft['version'], note='补充采购依据')
        self.monthly('lead', 'save-budget', 201, token=self.get('lead')['budgetToken'], lines=lines, note='已补充依据')
        self.monthly('lead', 'submit-budget', 200, token=self.get('lead')['budgetToken'])
        draft = self.get('finance')['draft']
        self.existing('finance', 'freeze', 200, id=draft['id'], version=draft['version'])
        self.assertEqual(len(self.get('lead')['frozen']['lines']), 2)
        frozen = self.get('lead')['frozen']
        self.monthly('lead', 'save-budget', 422, token=self.get('lead')['budgetToken'], lines=[self.line], note='遗漏冻结月')
        self.assertEqual(self.get('lead')['frozen'], frozen)
