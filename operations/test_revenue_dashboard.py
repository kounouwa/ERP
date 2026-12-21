from datetime import date
from decimal import Decimal
from threading import Barrier
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module

from django.contrib.auth import get_user_model
from django.apps import apps
from django.conf import settings
from django.db import close_old_connections, connection
from django.test import TestCase, TransactionTestCase, Client
from django.utils import timezone

from .models import (Budget, Company, Cost, Department, FinalAccount, FinalAccountDraft, ManagementScope,
    Project, ProjectAssignment, ProjectMonthlyPlan, RevenueCorrection, RevenueEvidence, RevenueRecognition,
    Role, StaffProfile)


class ManagementRevenueDashboardTest(TestCase):
    def setUp(self):
        users = get_user_model()
        self.company = Company.objects.create(code="DASH", name="看板测试公司")
        self.department = Department.objects.create(company=self.company, code="APP", name="应用系统开发部")
        self.manager = users.objects.create_user("dashboard-manager", password="unused")
        self.profile = StaffProfile.objects.create(user=self.manager, role=Role.MANAGEMENT, company=self.company)
        ManagementScope.objects.create(profile=self.profile, company=self.company)
        self.staff = users.objects.create_user("dashboard-person", first_name="林测试", password="unused")
        StaffProfile.objects.create(user=self.staff, role=Role.MEMBER, company=self.company,
            home_department=self.department, employee_code="TEST001")
        self.project = Project.objects.create(code="DASH-001", name="经营分析项目", department=self.department.name,
            lead=self.manager, company=self.company, owner_department=self.department, project_type="data",
            contract_amount=Decimal("3000.00"), planned_cost=Decimal("1000.00"), revenue_method="acceptance")
        ProjectAssignment.objects.create(project=self.project, user=self.staff,
            role=ProjectAssignment.MEMBER, starts_on=date(2020, 1, 1))
        ProjectAssignment.objects.create(project=self.project, user=self.manager,
            role=ProjectAssignment.LEAD, starts_on=date(2020, 1, 1))
        month = timezone.localdate().replace(day=1)
        self.plan = ProjectMonthlyPlan.objects.create(project=self.project, month=month,
            labor_cost=Decimal("400.00"), direct_cost=Decimal("100.00"), allocated_cost=Decimal("50.00"), actual=False)
        self.evidence = RevenueEvidence.objects.create(project=self.project, kind="acceptance", reference="YS-001",
            amount=Decimal("1200.00"), expected_on=timezone.localdate(), created_by=self.manager)
        RevenueRecognition.objects.create(evidence=self.evidence, request_key="confirm-1", amount=Decimal("300.00"),
            recognized_on=timezone.localdate(), created_by=self.manager)
        Cost.objects.create(project=self.project, kind="expense", amount=Decimal("100.00"),
            department=self.department, company=self.company, occurred_on=timezone.localdate())
        first_half = date(timezone.localdate().year, 6, 15)
        earlier_evidence = RevenueEvidence.objects.create(project=self.project, kind="acceptance",
            reference="YS-H1", amount=Decimal("200.00"), expected_on=first_half, created_by=self.manager)
        RevenueRecognition.objects.create(evidence=earlier_evidence, request_key="confirm-h1",
            amount=Decimal("200.00"), recognized_on=first_half, created_by=self.manager)
        Cost.objects.create(project=self.project, kind="expense", amount=Decimal("70.00"),
            department=self.department, company=self.company, occurred_on=first_half)
        self.client.force_login(self.manager)
        self.finance = users.objects.create_user("dashboard-finance", password="unused")
        StaffProfile.objects.create(user=self.finance, role=Role.FINANCE, company=self.company,
            can_view_rates=True, can_view_person_amounts=True)
        self.finance_client = self.client_class(HTTP_HOST="127.0.0.1")
        self.finance_client.force_login(self.finance)
        self.budget = Budget.objects.create(project=self.project, amount=Decimal("1000.00"),
            note="冻结基线", frozen=True, frozen_at=timezone.now())
        self.draft = FinalAccountDraft.objects.create(project=self.project, budget=self.budget,
            amount=Decimal("100.00"), note="仅供财务和负责人的预填写", created_by=self.finance, updated_by=self.finance)

    def test_dashboard_search_and_period_totals_follow_scope(self):
        response = self.client.get("/api/erp/revenue/", {"year": timezone.localdate().year,
            "quarter": (timezone.localdate().month - 1) // 3 + 1, "q": "TEST001"}, HTTP_HOST="127.0.0.1")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["confirmedTotal"], "500.00")
        self.assertEqual(data["periodRevenue"], "300.00")
        self.assertEqual(data["totalCost"], "100.00")
        self.assertEqual(data["operatingDifference"], "200.00")
        self.assertEqual(data["quarterBudget"], "1000.00")
        self.assertEqual([row["code"] for row in data["projects"]], ["DASH-001"])
        self.assertIn("TEST001", {person["employeeCode"] for person in data["projects"][0]["people"]})
        self.assertEqual(data["forecastTotal"], "900.00")

        year_response = self.client.get("/api/erp/revenue/", {"year": timezone.localdate().year,
            "q": "DASH-001"}, HTTP_HOST="127.0.0.1")
        year_data = year_response.json()
        self.assertEqual(year_data["periodRevenue"], "500.00")
        self.assertEqual(year_data["totalCost"], "170.00")
        self.assertEqual(year_data["operatingDifference"], "330.00")

    def test_non_management_roles_cannot_open_company_revenue_view(self):
        member = get_user_model().objects.create_user("dashboard-member", password="unused")
        StaffProfile.objects.create(user=member, role=Role.MEMBER, company=self.company)
        self.client.force_login(member)
        response = self.client.get("/api/erp/revenue/", HTTP_HOST="127.0.0.1")
        self.assertEqual(response.status_code, 403)

    def test_final_draft_is_visible_only_to_existing_final_read_roles(self):
        finance = self.finance_client.get(f"/api/erp/projects/{self.project.pk}/planning/").json()
        self.assertEqual(finance["finalDraft"]["id"], self.draft.pk)
        self.assertEqual(finance["finalDraft"]["budget"], self.budget.pk)
        self.assertEqual(len(finance["frozenBudgets"]), 1)
        management = self.client.get(f"/api/erp/projects/{self.project.pk}/planning/").json()
        self.assertIsNone(management["finalDraft"])
        self.assertNotIn("frozenBudgets", management)
        outside_company = Company.objects.create(code="DRAFT-MGMT", name="外部管理公司")
        outside_manager = get_user_model().objects.create_user("dashboard-outside-management", password="unused")
        outside_profile = StaffProfile.objects.create(user=outside_manager, role=Role.MANAGEMENT,
            company=outside_company)
        ManagementScope.objects.create(profile=outside_profile, company=outside_company)
        outside_manager_client = Client(HTTP_HOST="127.0.0.1")
        outside_manager_client.force_login(outside_manager)
        self.assertEqual(outside_manager_client.get(f"/api/erp/projects/{self.project.pk}/planning/").status_code, 403)
        lead = get_user_model().objects.create_user("dashboard-lead", password="unused")
        StaffProfile.objects.create(user=lead, role=Role.LEAD, company=self.company, home_department=self.department)
        ProjectAssignment.objects.create(project=self.project, user=lead, role=ProjectAssignment.LEAD,
            starts_on=date(2020, 1, 1))
        lead_client = Client(HTTP_HOST="127.0.0.1")
        lead_client.force_login(lead)
        lead_data = lead_client.get(f"/api/erp/projects/{self.project.pk}/planning/").json()
        self.assertIsNone(lead_data["finalDraft"])
        self.assertNotIn("frozenBudgets", lead_data)
        ProjectAssignment.objects.filter(user=lead, project=self.project).update(role=ProjectAssignment.MEMBER)
        self.assertIsNone(lead_client.get(f"/api/erp/projects/{self.project.pk}/planning/").json()["finalDraft"])

        member_client = Client(HTTP_HOST="127.0.0.1")
        member_client.force_login(self.staff)
        member_data = member_client.get(f"/api/erp/projects/{self.project.pk}/planning/").json()
        self.assertIsNone(member_data["finalDraft"])
        self.assertNotIn("frozenBudgets", member_data, "plan member access must not expose budget versions")
        self.assertNotIn("currentBaseline", member_data, "plan member access must not expose baseline amounts")
        self.assertEqual(member_data["monthlyPlans"][0]["id"], self.plan.pk)
        self.assertEqual(member_client.get(f"/api/erp/history/final_draft/{self.draft.pk}/").status_code, 403)

        outside = get_user_model().objects.create_user("dashboard-unassigned", password="unused")
        StaffProfile.objects.create(user=outside, role=Role.MEMBER, company=self.company)
        outside_client = Client(HTTP_HOST="127.0.0.1")
        outside_client.force_login(outside)
        self.assertEqual(outside_client.get(f"/api/erp/projects/{self.project.pk}/planning/").status_code, 403)
        outside_company = Company.objects.create(code="DRAFT-OUT", name="外部预填公司")
        profile = outside.erp_profile
        profile.role, profile.company = Role.FINANCE, outside_company
        profile.save(update_fields=("role", "company"))
        self.assertEqual(outside_client.get(f"/api/erp/projects/{self.project.pk}/planning/").status_code, 403)

    def test_finalized_project_rejects_all_revenue_writes_without_changing_rows(self):
        final_budget = Budget.objects.create(project=self.project, amount=Decimal("1000.00"),
            note="最终冻结基线", frozen=True, frozen_at=timezone.now())
        FinalAccount.objects.create(project=self.project, budget=final_budget,
            amount=Decimal("100.00"), locked=True)
        original = RevenueRecognition.objects.get(evidence=self.evidence)
        existing_correction = RevenueCorrection.objects.create(recognition=original, request_key="before-close-correction",
            amount=Decimal("1.00"), corrected_on=timezone.localdate(), reason="决算前更正", created_by=self.finance)
        readonly = self.finance_client.get(f"/api/erp/revenue/projects/{self.project.pk}/")
        self.assertEqual(readonly.status_code, 200)
        self.assertTrue(all(not row["canWrite"] for row in readonly.json()["evidence"]))
        self.assertEqual(self.client.get(f"/api/erp/revenue/projects/{self.project.pk}/").status_code, 200)
        evidence_count = RevenueEvidence.objects.filter(project=self.project).count()
        recognition_count = RevenueRecognition.objects.filter(evidence__project=self.project).count()
        correction_count = RevenueCorrection.objects.filter(recognition__evidence__project=self.project).count()
        evidence = self.finance_client.post("/api/erp/revenue/actions/evidence/", {
            "project": self.project.pk, "kind": "acceptance", "reference": "AFTER-CLOSE",
            "amount": "10.00", "expectedOn": timezone.localdate().isoformat()}, content_type="application/json")
        self.assertEqual(evidence.status_code, 409)
        recognition = self.finance_client.post("/api/erp/revenue/actions/recognize/", {
            "project": self.project.pk, "evidence": self.evidence.pk, "amount": "1.00",
            "recognizedOn": timezone.localdate().isoformat(), "requestKey": "after-close"}, content_type="application/json")
        self.assertEqual(recognition.status_code, 409)
        original = RevenueRecognition.objects.get(evidence=self.evidence)
        correction = self.finance_client.post("/api/erp/revenue/actions/correction/", {
            "project": self.project.pk, "recognition": original.pk, "amount": "1.00",
            "correctedOn": timezone.localdate().isoformat(), "requestKey": "after-close-correction",
            "reason": "决算后冲销试验"}, content_type="application/json")
        self.assertEqual(correction.status_code, 409)
        self.assertEqual(RevenueEvidence.objects.filter(project=self.project).count(), evidence_count)
        self.assertEqual(RevenueRecognition.objects.filter(evidence__project=self.project).count(), recognition_count)
        self.assertEqual(RevenueCorrection.objects.filter(recognition__evidence__project=self.project).count(), correction_count)
        self.assertEqual(self.finance_client.get(f"/api/erp/revenue/projects/{self.project.pk}/").json(), readonly.json())
        replay_evidence = self.finance_client.post("/api/erp/revenue/actions/evidence/", {
            "project": self.project.pk, "kind": "acceptance", "reference": self.evidence.reference,
            "amount": str(self.evidence.amount), "expectedOn": self.evidence.expected_on.isoformat()}, content_type="application/json")
        self.assertEqual(replay_evidence.status_code, 200)
        replay = self.finance_client.post("/api/erp/revenue/actions/recognize/", {
            "project": self.project.pk, "evidence": self.evidence.pk, "amount": str(original.amount),
            "recognizedOn": original.recognized_on.isoformat(), "requestKey": "confirm-1"}, content_type="application/json")
        self.assertEqual(replay.json(), {"id": original.pk, "replayed": True})
        replay_correction = self.finance_client.post("/api/erp/revenue/actions/correction/", {
            "project": self.project.pk, "recognition": original.pk, "amount": "1.00",
            "correctedOn": timezone.localdate().isoformat(), "requestKey": existing_correction.request_key,
            "reason": existing_correction.reason}, content_type="application/json")
        self.assertEqual(replay_correction.json(), {"id": existing_correction.pk, "replayed": True})

    def test_revenue_evidence_recognition_correction_are_idempotent_and_capped(self):
        base = {"project": self.project.pk, "kind": "acceptance", "reference": "YS-002",
                "amount": "1200.00", "expectedOn": timezone.localdate().isoformat()}
        first = self.finance_client.post("/api/erp/revenue/actions/evidence/", base, content_type="application/json")
        self.assertEqual(first.status_code, 201, first.content)
        replay = self.finance_client.post("/api/erp/revenue/actions/evidence/", base, content_type="application/json")
        self.assertEqual(replay.status_code, 200)
        self.assertTrue(replay.json()["replayed"])
        over_contract = {**base, "reference": "YS-003", "amount": "500.01"}
        response = self.finance_client.post("/api/erp/revenue/actions/evidence/", over_contract, content_type="application/json")
        self.assertEqual(response.status_code, 422)

        evidence_id = first.json()["id"]
        confirmation = {"project": self.project.pk, "evidence": evidence_id, "amount": "400.00",
            "recognizedOn": timezone.localdate().isoformat(), "requestKey": "confirm-ys002"}
        posted = self.finance_client.post("/api/erp/revenue/actions/recognize/", confirmation,
            content_type="application/json")
        self.assertEqual(posted.status_code, 201, posted.content)
        replay = self.finance_client.post("/api/erp/revenue/actions/recognize/", confirmation,
            content_type="application/json")
        self.assertEqual(replay.status_code, 200)
        self.assertTrue(replay.json()["replayed"])
        over_balance = {**confirmation, "amount": "800.01", "requestKey": "over-balance"}
        response = self.finance_client.post("/api/erp/revenue/actions/recognize/", over_balance,
            content_type="application/json")
        self.assertEqual(response.status_code, 422)

        correction = {"project": self.project.pk, "recognition": posted.json()["id"], "amount": "100.00",
            "correctedOn": timezone.localdate().isoformat(), "requestKey": "correct-ys002", "reason": "开票金额核对冲销"}
        fixed = self.finance_client.post("/api/erp/revenue/actions/correction/", correction,
            content_type="application/json")
        self.assertEqual(fixed.status_code, 201, fixed.content)
        replay = self.finance_client.post("/api/erp/revenue/actions/correction/", correction,
            content_type="application/json")
        self.assertEqual(replay.status_code, 200)
        over_correction = {**correction, "amount": "300.01", "requestKey": "over-correction"}
        response = self.finance_client.post("/api/erp/revenue/actions/correction/", over_correction,
            content_type="application/json")
        self.assertEqual(response.status_code, 422)
        summary = self.finance_client.get("/api/erp/revenue/", {"year": timezone.localdate().year},
            HTTP_HOST="127.0.0.1").json()
        self.assertEqual(summary["acceptedTotal"], "800.00")
        self.assertEqual(summary["periodRevenue"], "800.00")

    def test_planning_batches_validate_before_writing_and_preserve_contract_totals(self):
        url = f"/api/erp/projects/{self.project.pk}/planning/milestones/"
        invalid = {"items": [
            {"name": "阶段一", "dueOn": timezone.localdate().isoformat(), "amount": "1500.00", "weight": "50", "progress": "0"},
            {"name": "阶段二", "dueOn": timezone.localdate().isoformat(), "amount": "1499.99", "weight": "50", "progress": "0"},
        ]}
        response = self.finance_client.post(url, invalid, content_type="application/json")
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.project.milestones.count(), 0)
        valid = {"items": [
            {"name": "阶段一", "dueOn": timezone.localdate().isoformat(), "amount": "1500.00", "weight": "50", "progress": "25"},
            {"name": "阶段二", "dueOn": timezone.localdate().isoformat(), "amount": "1500.00", "weight": "50", "progress": "0"},
        ]}
        response = self.finance_client.post(url, valid, content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        milestones = list(self.project.milestones.filter(active=True).order_by("id"))
        self.assertEqual(len(milestones), 2)
        history = self.finance_client.get(f"/api/erp/history/milestone/{milestones[0].pk}/")
        self.assertEqual(history.status_code, 200, history.content)
        self.assertEqual(history.json()["versions"][-1]["payload"]["name"], "阶段一")

    def test_finance_roles_are_company_scoped_for_revenue_writes(self):
        outside_company = Company.objects.create(code="OUT", name="外部公司")
        outside_department = Department.objects.create(company=outside_company, code="OUT", name="外部部门")
        outside_user = get_user_model().objects.create_user("outside-finance", password="unused")
        StaffProfile.objects.create(user=outside_user, role=Role.FINANCE, company=outside_company)
        client = self.client_class(HTTP_HOST="127.0.0.1")
        client.force_login(outside_user)
        response = client.post("/api/erp/revenue/actions/evidence/", {"project": self.project.pk,
            "kind": "acceptance", "reference": "OUT-1", "amount": "1.00",
            "expectedOn": timezone.localdate().isoformat()}, content_type="application/json")
        self.assertEqual(response.status_code, 404)


class ConcurrentRevenueSubmissionTest(TransactionTestCase):
    reset_sequences = True

    @staticmethod
    def _remove_guards():
        if connection.vendor == "sqlite":
            with connection.cursor() as cursor:
                cursor.execute("DROP TRIGGER IF EXISTS erp_financial_version_no_delete")
        names = ("erp_revenueevidence_no_update", "erp_revenueevidence_no_delete",
            "erp_revenuerecognition_no_update", "erp_revenuerecognition_no_delete",
            "erp_revenuecorrection_no_update", "erp_revenuecorrection_no_delete",
            "erp_finalaccount_no_update", "erp_finalaccount_no_delete",
            "erp_finaldraft_lock_insert", "erp_finaldraft_lock_update", "erp_finaldraft_lock_delete")
        with connection.cursor() as cursor:
            for name in names:
                cursor.execute(f"DROP TRIGGER IF EXISTS {connection.ops.quote_name(name)}")

    @staticmethod
    def _install_guards():
        migration = import_module("operations.migrations.0017_immutable_revenue_and_final_guards")
        with connection.schema_editor() as schema_editor:
            migration.install_guards(apps, schema_editor)
            if connection.vendor == "sqlite":
                schema_editor.execute("CREATE TRIGGER IF NOT EXISTS erp_financial_version_no_delete "
                    "BEFORE DELETE ON operations_financialversion "
                    "BEGIN SELECT RAISE(ABORT, 'Financial version is read-only'); END")

    @classmethod
    def _pre_setup(cls):
        cls._remove_guards()
        super()._pre_setup()
        cls._install_guards()

    def _post_teardown(self):
        self._remove_guards()
        super()._post_teardown()
        self._install_guards()

    def test_concurrent_same_recognition_request_is_committed_once(self):
        users = get_user_model()
        company = Company.objects.create(code="RACE", name="并发测试公司")
        department = Department.objects.create(company=company, code="FIN", name="财务部")
        finance = users.objects.create_user("race-finance", password="unused")
        StaffProfile.objects.create(user=finance, role=Role.FINANCE, company=company)
        project = Project.objects.create(code="RACE-01", name="并发确认项目", department=department.name,
            lead=finance, company=company, owner_department=department, contract_amount=Decimal("1000.00"),
            revenue_method="invoice")
        evidence = RevenueEvidence.objects.create(project=project, kind="invoice", reference="INV-RACE-01",
            amount=Decimal("1000.00"), expected_on=timezone.localdate(), created_by=finance)
        payload = {"project": project.pk, "evidence": evidence.pk, "amount": "600.00",
            "recognizedOn": timezone.localdate().isoformat(), "requestKey": "same-request"}
        gate = Barrier(2)
        auth_client = Client(HTTP_HOST="127.0.0.1")
        auth_client.force_login(finance)
        session_key = auth_client.cookies[settings.SESSION_COOKIE_NAME].value

        def submit():
            close_old_connections()
            try:
                gate.wait(timeout=5)
                client = Client(HTTP_HOST="127.0.0.1")
                client.cookies[settings.SESSION_COOKIE_NAME] = session_key
                return client.post("/api/erp/revenue/actions/recognize/", payload,
                    content_type="application/json").status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = sorted(pool.map(lambda _: submit(), range(2)))
        self.assertEqual(statuses, [200, 201])
        self.assertEqual(RevenueRecognition.objects.filter(evidence=evidence).count(), 1)

    def test_concurrent_close_and_recognition_serialize_on_project(self):
        company = Company.objects.create(code="CLOSE-RACE", name="并发决算公司")
        department = Department.objects.create(company=company, code="FIN", name="财务部")
        user = get_user_model().objects.create_user("close-race-finance")
        StaffProfile.objects.create(user=user, role=Role.FINANCE, company=company)
        project = Project.objects.create(code="CLOSE-RACE-01", name="并发决算项目", lead=user, company=company,
            owner_department=department, department=department.name, contract_amount=100)
        budget = Budget.objects.create(project=project, amount=100, frozen=True)
        FinalAccountDraft.objects.create(project=project, budget=budget, amount=0, created_by=user, updated_by=user)
        evidence = RevenueEvidence.objects.create(project=project, kind="acceptance", reference="CLOSE-RACE",
            amount=100, expected_on=timezone.localdate(), created_by=user)
        auth = Client(HTTP_HOST="127.0.0.1")
        auth.force_login(user)
        session_key = auth.cookies[settings.SESSION_COOKIE_NAME].value
        gate = Barrier(2)

        def submit(path, payload):
            close_old_connections()
            try:
                client = Client(HTTP_HOST="127.0.0.1")
                client.cookies[settings.SESSION_COOKIE_NAME] = session_key
                gate.wait(timeout=5)
                return client.post(path, {"project": project.pk, **payload}, content_type="application/json").status_code
            finally:
                close_old_connections()

        recognition_url = "/api/erp/revenue/actions/recognize/"
        payload = {"evidence": evidence.pk, "amount": "1.00", "recognizedOn": timezone.localdate().isoformat(),
                   "requestKey": "during-close"}
        with ThreadPoolExecutor(max_workers=2) as pool:
            close = pool.submit(submit, "/api/erp/actions/close/", {})
            recognition = pool.submit(submit, recognition_url, payload)
            self.assertEqual(close.result(), 200)
            status = recognition.result()
            self.assertIn(status, (201, 409))
        final = FinalAccount.objects.get(project=project)
        records = RevenueRecognition.objects.filter(evidence=evidence)
        self.assertEqual(records.count(), int(status == 201))
        self.assertFalse(records.filter(created_at__gt=final.confirmed_at).exists())
        self.assertEqual(auth.post(recognition_url, {"project": project.pk, **payload, "requestKey": "after-close"},
            content_type="application/json").status_code, 409)
