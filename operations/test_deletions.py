from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.utils import timezone

from .models import (
    ActionLog, Allocation, AllocationRule, Budget, BusinessDeletion, BusinessNumberSequence,
    Company, Cost, CostCenter, Department, DepartmentAuthorization,
    EmployeeAppointment, Entry, FinalAccountDraft, FinancialVersion, ManagementScope, Position, Project,
    ProjectAssignment, ProjectMilestone,
    ProjectMonthlyPlan, ProjectStage, ProjectTask, RevenueEvidence,
    RevenueEvidenceWithdrawal, Role, StaffProfile, StaffRate,
)
from .services import ADMIN_ROLE


class DraftDeletionTest(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        users = get_user_model().objects
        self.admin = users.create_superuser('delete-admin')
        self.lead = users.create_user('delete-lead')
        self.finance = users.create_user('delete-finance')
        self.member = users.create_user('delete-member')
        self.company = Company.objects.create(code='T', name='Test company')
        self.department = Department.objects.create(code='D', name='Test department', company=self.company)
        for user, role in [(self.lead, Role.LEAD), (self.finance, Role.FINANCE),
                           (self.member, Role.MEMBER)]:
            StaffProfile.objects.create(user=user, role=role, company=self.company,
                                        home_department=self.department)
        self.project = Project.objects.create(
            name='Existing project', code='KEEP-999', company=self.company,
            owner_department=self.department, department=self.department.name,
            lead=self.lead, ownership_confirmed=True,
        )
        ProjectAssignment.objects.create(
            project=self.project, user=self.lead, role=ProjectAssignment.LEAD,
            starts_on=self.today - timedelta(days=30),
        )
        self.clients = {}
        for user in (self.admin, self.lead, self.finance, self.member):
            client = Client()
            client.force_login(user)
            self.clients[user.id] = client.cookies

    def request(self, user, path, data=None):
        client = Client(HTTP_HOST='localhost')
        client.cookies = self.clients[user.id].copy()
        if data is None:
            response = client.get('/api/erp/' + path)
        else:
            response = client.post('/api/erp/' + path, data, content_type='application/json')
        return response.status_code, response.json()

    def post_delete(self, user, entity, object_id, reason='清理未生效草稿'):
        return self.request(user, f'delete/{entity}/{object_id}/', {'reason': reason})

    def test_organization_draft_withdrawal_is_audited_and_number_is_not_reused(self):
        status, company = self.request(self.admin, 'organization/actions/company/',
                                      {'name': '临时公司', 'submissionId': str(uuid4())})
        self.assertEqual(status, 201, company)
        status, result = self.post_delete(self.admin, 'company', company['id'])
        self.assertEqual(status, 200, result)
        self.assertFalse(Company.objects.filter(pk=company['id']).exists())
        self.assertTrue(BusinessDeletion.objects.filter(entity='company', object_id=company['id']).exists())
        self.assertTrue(ActionLog.objects.filter(action='delete', target=f"company:{company['id']}").exists())
        self.assertFalse(Company.objects.filter(code=company['code']).exists())
        # The reserved number must not be reissued.
        status, next_company = self.request(self.admin, 'organization/actions/company/',
                                            {'name': '下一公司', 'submissionId': str(uuid4())})
        self.assertEqual(status, 201, next_company)
        self.assertNotEqual(next_company['code'], company['code'])

    def test_referenced_company_department_and_project_are_protected(self):
        status, result = self.post_delete(self.admin, 'company', self.company.pk)
        self.assertEqual(status, 409, result)
        self.assertTrue(Company.objects.filter(pk=self.company.pk).exists())
        status, result = self.post_delete(self.admin, 'department', self.department.pk)
        self.assertEqual(status, 409, result)
        self.assertTrue(Department.objects.filter(pk=self.department.pk).exists())
        status, result = self.post_delete(self.admin, 'project', self.project.pk)
        self.assertEqual(status, 409, result)
        self.assertTrue(Project.objects.filter(pk=self.project.pk).exists())

    def test_repeated_or_unauthorized_deletion_is_rejected(self):
        status, stage = self.request(self.admin, 'organization/actions/stage/',
                                      {'name': '临时阶段', 'company': self.company.pk,
                                       'submissionId': str(uuid4())})
        self.assertEqual(status, 201, stage)
        self.assertEqual(self.post_delete(self.lead, 'stage', stage['id'])[0], 403)
        first = self.post_delete(self.admin, 'stage', stage['id'])
        self.assertEqual(first[0], 200, first[1])
        second = self.post_delete(self.admin, 'stage', stage['id'])
        self.assertEqual(second[0], 404, second[1])

    def test_frozen_budget_and_posted_entry_are_not_deletable(self):
        budget = Budget.objects.create(project=self.project, amount='100.00', note='冻结预算', frozen=True,
                                       frozen_at=timezone.now())
        self.assertEqual(self.post_delete(self.admin, 'budget', budget.pk)[0], 409)
        self.assertTrue(Budget.objects.filter(pk=budget.pk).exists())
        entry = Entry.objects.create(project=self.project, author=self.lead, day=self.today,
            stage='开发', task='实现', description='入账投入', minutes=60, expense=0,
            department_at_occurrence=self.department, department_snapshot=self.department.name,
            ownership_confirmed=True, project_review='approved', resource_review='approved', posted=True)
        self.assertEqual(self.post_delete(self.admin, 'entry', entry.pk)[0], 409)
        self.assertTrue(Entry.objects.filter(pk=entry.pk).exists())

    def test_pending_entry_and_budget_draft_are_soft_withdrawn(self):
        budget = Budget.objects.create(project=self.project, amount='10.00', note='草稿')
        status, result = self.post_delete(self.admin, 'budget', budget.pk)
        self.assertEqual(status, 200, result)
        budget.refresh_from_db()
        self.assertTrue(budget.withdrawn)
        self.assertTrue(budget.withdraw_reason)
        entry = Entry.objects.create(project=self.project, author=self.lead, day=self.today,
            stage='开发', task='实现', description='未审投入', minutes=30, expense=0,
            department_at_occurrence=self.department, department_snapshot=self.department.name,
            ownership_confirmed=True)
        status, result = self.post_delete(self.admin, 'entry', entry.pk)
        self.assertEqual(status, 200, result)
        entry.refresh_from_db()
        self.assertTrue(entry.withdrawn)
        self.assertEqual(self.post_delete(self.admin, 'entry', entry.pk)[0], 409)

    def test_approved_entry_and_withdrawn_evidence_are_audited(self):
        entry = Entry.objects.create(project=self.project, author=self.lead, day=self.today,
            stage='开发', task='实现', description='待审投入', minutes=30, expense=0,
            department_at_occurrence=self.department, department_snapshot=self.department.name,
            ownership_confirmed=True, project_review='approved')
        self.assertEqual(self.post_delete(self.admin, 'entry', entry.pk)[0], 409)
        evidence = RevenueEvidence.objects.create(project=self.project, kind='acceptance', reference='EXT-1',
            amount='100.00', expected_on=self.today, created_by=self.finance)
        self.assertEqual(self.post_delete(self.admin, 'evidence', evidence.pk)[0], 200)
        self.assertTrue(RevenueEvidence.objects.filter(pk=evidence.pk).exists())
        self.assertTrue(RevenueEvidenceWithdrawal.objects.filter(evidence=evidence).exists())
        self.assertEqual(self.post_delete(self.admin, 'evidence', evidence.pk)[0], 409)
        status, rows = self.request(self.finance, f'revenue/projects/{self.project.pk}/')
        self.assertEqual(status, 200)
        self.assertFalse(any(row['id'] == evidence.pk for row in rows['evidence']))

    def test_member_can_withdraw_own_pending_entry_but_not_others(self):
        own = Entry.objects.create(project=self.project, author=self.member, day=self.today,
            stage='开发', task='实现', description='本人草稿', minutes=30, expense=0,
            department_at_occurrence=self.department, department_snapshot=self.department.name,
            ownership_confirmed=True)
        other = Entry.objects.create(project=self.project, author=self.lead, day=self.today,
            stage='开发', task='实现', description='他人草稿', minutes=30, expense=0,
            department_at_occurrence=self.department, department_snapshot=self.department.name,
            ownership_confirmed=True)
        self.assertEqual(self.post_delete(self.member, 'entry', other.pk)[0], 403)
        self.assertEqual(self.post_delete(self.member, 'entry', own.pk)[0], 200)
        own.refresh_from_db()
        self.assertTrue(own.withdrawn)

    def test_budget_with_lines_and_submitted_version_rules(self):
        from .models import BudgetLine
        draft = Budget.objects.create(project=self.project, amount='10.00', note='月度草稿')
        BudgetLine.objects.create(budget=draft, month=self.today.replace(day=1), labor_cost='10.00')
        self.assertEqual(self.post_delete(self.lead, 'budget', draft.pk)[0], 200)
        draft.refresh_from_db()
        self.assertTrue(draft.withdrawn)
        submitted = Budget.objects.create(project=self.project, amount='20.00', note='已提交')
        FinancialVersion.objects.create(kind='budget', source_id=submitted.pk, number=1,
            project_id=self.project.pk, action='monthly_submitted', actor={'id': self.lead.pk},
            payload={})
        self.assertEqual(self.post_delete(self.lead, 'budget', submitted.pk)[0], 403)

    def test_stage_and_task_with_children_are_protected(self):
        stage = ProjectStage.objects.create(name='阶段甲', project=self.project, company=self.company)
        task = ProjectTask.objects.create(name='任务甲', stage=stage, project=self.project)
        self.assertEqual(self.post_delete(self.admin, 'stage', stage.pk)[0], 409)
        status, body = self.post_delete(self.admin, 'task', task.pk)
        self.assertEqual(status, 200, body)
        self.assertFalse(ProjectTask.objects.filter(pk=task.pk).exists())

    def test_audit_snapshot_keeps_id_after_physical_delete(self):
        position = Position.objects.create(code='POS-TEST', name='临时岗位')
        status, result = self.post_delete(self.admin, 'position', position.pk, '临时岗位清理')
        self.assertEqual(status, 200, result)
        audit = BusinessDeletion.objects.get(entity='position', object_id=position.pk)
        self.assertEqual(audit.snapshot.get('id'), position.pk)
        self.assertEqual(audit.snapshot.get('code'), 'POS-TEST')

    def test_lead_scope_uses_assignment_and_member_cannot_delete_other_draft(self):
        other_lead = get_user_model().objects.create_user('other-lead')
        StaffProfile.objects.create(user=other_lead, role=Role.LEAD, company=self.company,
                                    home_department=self.department)
        self.project.lead = other_lead
        self.project.save(update_fields=('lead',))
        self.assertEqual(self.post_delete(self.lead, 'budget', Budget.objects.create(
            project=self.project, amount='1.00', note='分派负责人草稿').pk)[0], 200)
        ProjectAssignment.objects.filter(project=self.project, user=self.lead,
                                         role=ProjectAssignment.LEAD).delete()
        ProjectAssignment.objects.create(project=self.project, user=self.lead,
            role=ProjectAssignment.LEAD, starts_on=self.today - timedelta(days=2))
        draft = Budget.objects.create(project=self.project, amount='2.00', note='有效分派草稿')
        self.assertEqual(self.post_delete(self.lead, 'budget', draft.pk)[0], 200)

    def test_rule_and_final_draft_keep_audit_versions(self):
        rule = AllocationRule.objects.create(department=self.department, code='RULE-1',
            name='启用规则', method=Allocation.HEADCOUNT, active=True)
        FinancialVersion.objects.create(kind='allocation_rule', source_id=rule.pk, number=1,
            project_id=None, action='created', actor={'id': self.finance.pk}, payload={'code': 'RULE-1'})
        self.assertEqual(self.post_delete(self.finance, 'allocation-rule', rule.pk)[0], 409)
        self.assertEqual(self.post_delete(self.admin, 'allocation-rule', rule.pk)[0], 409)
        self.assertTrue(AllocationRule.objects.filter(pk=rule.pk).exists())
        draft = FinalAccountDraft.objects.create(project=self.project, budget=Budget.objects.create(
            project=self.project, amount='10.00', note='冻结', frozen=True),
            amount='10.00', created_by=self.finance, updated_by=self.finance)
        FinancialVersion.objects.create(kind='final_draft', source_id=draft.pk, number=1,
            project_id=self.project.pk, action='saved', actor={'id': self.finance.pk}, payload={})
        self.assertEqual(self.post_delete(self.finance, 'final-draft', draft.pk)[0], 200)
        draft.refresh_from_db()
        self.assertTrue(draft.withdrawn)
        self.assertEqual(self.post_delete(self.finance, 'final-draft', draft.pk)[0], 409)
        self.assertTrue(FinancialVersion.objects.filter(kind='final_draft', source_id=draft.pk).exists())

    def test_staff_profile_id_and_appointment_protection(self):
        user = get_user_model().objects.create_user('deletable-staff')
        profile = StaffProfile.objects.create(user=user, role=Role.MEMBER, company=self.company)
        self.assertEqual(self.post_delete(self.admin, 'staff', user.pk)[0], 404)
        status, result = self.post_delete(self.admin, 'staff', profile.pk, '清理员工档案')
        self.assertEqual(status, 200, result)
        self.assertFalse(StaffProfile.objects.filter(pk=profile.pk).exists())
        legacy_user = get_user_model().objects.create_user('legacy-appointment')
        legacy = EmployeeAppointment.objects.create(user=legacy_user, company=self.company,
            department=self.department, starts_on=self.today - timedelta(days=30), legacy=True)
        self.assertEqual(self.post_delete(self.admin, 'appointment', legacy.pk)[0], 409)
        self.assertTrue(EmployeeAppointment.objects.filter(pk=legacy.pk).exists())
        ended = EmployeeAppointment.objects.create(user=legacy_user, company=self.company,
            department=self.department, starts_on=self.today - timedelta(days=60),
            ends_on=self.today - timedelta(days=1), legacy=False)
        self.assertEqual(self.post_delete(self.admin, 'appointment', ended.pk)[0], 200)

    def test_admin_delete_uses_audited_service(self):
        position = Position.objects.create(code='POS-ADMIN', name='后台岗位')
        client = Client(HTTP_HOST='localhost')
        client.cookies = self.clients[self.admin.id].copy()
        self.assertEqual(client.get(f'/admin/operations/position/{position.pk}/delete/').status_code, 200)
        response = client.post(f'/admin/operations/position/{position.pk}/delete/', {'delete_reason': '后台清理'})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Position.objects.filter(pk=position.pk).exists())
        self.assertTrue(BusinessDeletion.objects.filter(entity='position', object_id=position.pk).exists())
        ProjectStage.objects.create(name='保留阶段', project=self.project, company=self.company)
        stage = ProjectStage.objects.create(name='后台阶段', project=self.project, company=self.company)
        task = ProjectTask.objects.create(name='后台任务', stage=stage, project=self.project)
        response = client.post(f'/admin/operations/projecttask/{task.pk}/delete/', {'delete_reason': '后台清理'})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(ProjectTask.objects.filter(pk=task.pk).exists())
        response = client.post(f'/admin/operations/projectstage/{stage.pk}/delete/', {'delete_reason': '后台清理'})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(ProjectStage.objects.filter(pk=stage.pk).exists())
        response = client.post(f'/admin/operations/projectstage/{stage.pk}/delete/', {'delete_reason': ''})
        self.assertEqual(response.status_code, 422)

    def test_admin_stage_and_task_add_remain_usable_without_numbering(self):
        client = Client(HTTP_HOST='localhost')
        client.cookies = self.clients[self.admin.id].copy()
        stage_form = client.get('/admin/operations/projectstage/add/')
        self.assertEqual(stage_form.status_code, 200)
        response = client.post('/admin/operations/projectstage/add/', {
            'name': '后台新增阶段', 'project': self.project.pk, 'company': self.company.pk,
            'sort_order': 0, 'active': 'on', '_save': '保存',
        })
        self.assertEqual(response.status_code, 302)
        stage = ProjectStage.objects.get(name='后台新增阶段')
        task_form = client.get('/admin/operations/projecttask/add/')
        self.assertEqual(task_form.status_code, 200)
        response = client.post('/admin/operations/projecttask/add/', {
            'name': '后台新增任务', 'stage': stage.pk, 'project': self.project.pk,
            'active': 'on', '_save': '保存',
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(ProjectTask.objects.filter(name='后台新增任务', stage=stage).exists())

    def test_monthly_draft_budget_is_listed_as_withdrawable(self):
        from .models import BudgetLine
        budget = Budget.objects.create(project=self.project, amount='10.00', note='月度草稿')
        BudgetLine.objects.create(budget=budget, month=self.today.replace(day=1), labor_cost='10.00')
        status, ledger = self.request(self.admin, 'ledger/?page=budgets')
        self.assertEqual(status, 200)
        row = next(item for item in ledger['budgets'] if item['id'] == budget.pk)
        self.assertTrue(row['canDelete'])
        status, result = self.post_delete(self.lead, 'budget', budget.pk, '月度草稿撤回')
        self.assertEqual(status, 200, result)
        budget.refresh_from_db()
        self.assertTrue(budget.withdrawn)

    def test_legacy_scope_revoke_api_is_audited(self):
        resource_user = get_user_model().objects.create_user('scope-resource')
        profile = StaffProfile.objects.create(user=resource_user, role=Role.RESOURCE, company=self.company)
        scope = DepartmentAuthorization.objects.create(profile=profile, department=self.department)
        status, result = self.request(self.admin, 'organization/actions/revoke-department-scope/',
                                      {'id': scope.pk})
        self.assertEqual(status, 200, result)
        self.assertFalse(DepartmentAuthorization.objects.filter(pk=scope.pk).exists())
        self.assertTrue(BusinessDeletion.objects.filter(entity='department-scope', object_id=scope.pk).exists())

    def test_role_scope_and_referenced_staff_are_protected(self):
        resource_user = get_user_model().objects.create_user('delete-resource')
        resource_profile = StaffProfile.objects.create(user=resource_user, role=Role.RESOURCE,
                                                       company=self.company)
        DepartmentAuthorization.objects.create(profile=resource_profile, department=self.department)
        self.assertEqual(self.post_delete(self.admin, 'staff', resource_profile.pk)[0], 409)
        self.assertEqual(self.post_delete(self.finance, 'company', self.company.pk)[0], 403)
        self.assertEqual(self.post_delete(self.member, 'budget', Budget.objects.create(
            project=self.project, amount='3.00', note='成员越权').pk)[0], 403)

    def test_next_number_checks_upper_bound_after_conflicts(self):
        from .business_numbers import MAX_VALUE
        BusinessNumberSequence.objects.update_or_create(pk='PRJ', defaults={'next_value': MAX_VALUE - 1, 'started': True})
        Project.objects.create(code=f'PRJ-{MAX_VALUE}', name='占位', company=self.company,
                               owner_department=self.department, department=self.department.name,
                               lead=self.lead, ownership_confirmed=True)
        from .submissions import NumberUnavailable, next_number
        with self.assertRaises(NumberUnavailable):
            next_number(Project, 'code', 'PRJ')
