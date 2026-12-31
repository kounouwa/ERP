import csv
import io
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.test import Client, TestCase
from django.utils import timezone

from .models import (
    ActionLog, Allocation, Budget, Company, Cost, CostCenter, Department,
    DepartmentAuthorization, EmployeeAppointment, Entry, ExpenseCategory,
    FinalAccount, FinalAccountDraft, FinancialVersion, ManagementScope, Project, ProjectAssignment,
    Review, Role, StaffProfile, StaffRate,
)
from .services import effective_department


class FinanceWorkspaceTest(TestCase):
    def setUp(self):
        self.company = Company.objects.create(code="CO-01", name="测试公司")
        self.other_company = Company.objects.create(code="CO-02", name="隔离公司")
        self.department = Department.objects.create(company=self.company, code="D-01", name="项目部")
        self.member_department = Department.objects.create(company=self.company, code="D-02", name="交付部")
        self.other_department = Department.objects.create(company=self.other_company, code="D-03", name="研发部")
        self.users = {}
        self.clients = {}
        department_for_role = {
            Role.LEAD: self.department,
            Role.MEMBER: self.member_department,
            Role.FINANCE: self.department,
            Role.RESOURCE: self.member_department,
            Role.MANAGEMENT: self.department,
        }
        for role in Role:
            account = get_user_model().objects.create_user(role.value, password=f"SafePass@{role.value}124")
            department = department_for_role[role]
            profile = StaffProfile.objects.create(user=account, role=role, company=self.company,
                home_department=department, department=department.name)
            EmployeeAppointment.objects.create(user=account, company=self.company, department=department,
                starts_on=timezone.localdate() - timedelta(days=120), is_primary=True)
            self.users[role] = account
            client = Client()
            client.force_login(account)
            self.clients[role] = client
        DepartmentAuthorization.objects.create(
            profile=self.users[Role.RESOURCE].erp_profile, department=self.member_department,
        )
        ManagementScope.objects.create(
            profile=self.users[Role.MANAGEMENT].erp_profile, company=self.company,
        )
        self.lead = self.users[Role.LEAD]
        self.member = self.users[Role.MEMBER]
        self.project = Project.objects.create(code="T-01", name="跨部门交付", department=self.department.name,
            company=self.company, owner_department=self.department, ownership_confirmed=True, lead=self.lead)
        self.project.members.add(self.member)
        start = timezone.localdate() - timedelta(days=120)
        ProjectAssignment.objects.create(project=self.project, user=self.lead, role="lead", starts_on=start)
        ProjectAssignment.objects.create(project=self.project, user=self.member, role="member", starts_on=start)
        self.other_project = Project.objects.create(code="T-02", name="隔离项目", department=self.other_department.name,
            company=self.other_company, owner_department=self.other_department, ownership_confirmed=True,
            lead=get_user_model().objects.create_user("other-lead"))
        other_lead = self.other_project.lead
        StaffProfile.objects.create(user=other_lead, role=Role.LEAD, company=self.other_company,
            home_department=self.other_department, department=self.other_department.name)
        ExpenseCategory.objects.create(company=self.company, code="TRAVEL", name="差旅费")

    def action(self, role, action, expected=200, project=None, **data):
        body = {"project": project or self.project.pk, **data}
        response = self.clients[role].post(f"/api/erp/actions/{action}/", body, content_type="application/json")
        self.assertEqual(response.status_code, expected, response.content)
        return response.json() if response.content else None

    def test_login_role_and_data_scope(self):
        self.assertEqual(self.clients[Role.FINANCE].get("/api/erp/ledger/").json()["projects"][0]["code"], "T-01")
        self.assertEqual(self.clients[Role.FINANCE].get("/api/erp/ledger/").json()["projects"]
                         .__len__(), 1)
        self.assertEqual(self.clients[Role.MEMBER].get("/api/erp/ledger/").json()["projects"][0]["code"], "T-01")
        self.assertEqual(self.clients[Role.RESOURCE].get("/api/erp/organization/").status_code, 200)
        self.assertEqual(self.clients[Role.MANAGEMENT].get("/api/erp/system/").status_code, 403)
        self.assertEqual(self.clients[Role.MEMBER].get("/api/erp/system/").status_code, 403)
        self.assertEqual(self.clients[Role.FINANCE].get("/api/erp/actions/allocate/").status_code, 405)

    def test_ledger_server_pagination_filters_and_supporting_options(self):
        day = timezone.localdate() - timedelta(days=1)
        created = []
        for index in range(5):
            created.append(Entry.objects.create(
                project=self.project, author=self.member, day=day, stage="开发", task=f"分页任务 {index}",
                description="服务端分页验证", minutes=30, expense="0.00", expense_category="",
                project_review=Review.PENDING, resource_review=Review.PENDING, posted=index < 3,
                department_at_occurrence=self.member_department))
        entry_client = self.clients[Role.MEMBER]
        legacy = entry_client.get("/api/erp/ledger/", {"page": "timesheets"}).json()
        self.assertEqual(len(legacy["entries"]), 5)
        self.assertEqual(legacy["pagination"], {})
        first = entry_client.get("/api/erp/ledger/", {
            "page": "timesheets", "entries_page": "1", "entries_size": "2",
        }).json()
        self.assertEqual(first["pagination"]["entries"], {"page": 1, "pageSize": 2, "total": 5, "hasMore": True})
        self.assertEqual(len(first["entries"]), 2)
        self.assertEqual(len(first["recentEntries"]), 5)
        self.assertEqual(first["entryProjectOptions"], [[self.project.pk, "T-01"]])
        second = entry_client.get("/api/erp/ledger/", {
            "page": "timesheets", "entries_page": "2", "entries_size": "2",
        }).json()
        self.assertEqual(len(second["entries"]), 2)
        self.assertTrue(set(row["id"] for row in first["entries"]).isdisjoint(
            row["id"] for row in second["entries"]))
        posted = entry_client.get("/api/erp/ledger/", {
            "page": "timesheets", "entries_page": "1", "entries_size": "20", "queue": "posted",
        }).json()
        self.assertEqual(posted["pagination"]["entries"]["total"], 3)
        self.assertTrue(all(row["posted"] for row in posted["entries"]))
        searched = entry_client.get("/api/erp/ledger/", {
            "page": "timesheets", "entries_page": "1", "entries_size": "20", "search": "分页任务 4",
        }).json()
        self.assertEqual([row["task"] for row in searched["entries"]], ["分页任务 4"])

        for index in range(4):
            Cost.objects.create(project=self.project, kind="expense", amount="10.00", company=self.company,
                                department=self.department, occurred_on=day)
        costs = self.clients[Role.FINANCE].get("/api/erp/ledger/", {
            "page": "costs", "costs_page": "1", "costs_size": "2", "cost": "expense",
        }).json()
        self.assertEqual(costs["pagination"]["costs"], {"page": 1, "pageSize": 2, "total": 4, "hasMore": True})
        self.assertEqual(len(costs["costDetails"]), 2)
        next_costs = self.clients[Role.FINANCE].get("/api/erp/ledger/", {
            "page": "costs", "costs_page": "2", "costs_size": "2", "cost": "expense",
        }).json()
        self.assertEqual(len(next_costs["costDetails"]), 2)
        self.assertTrue(set(row["id"] for row in costs["costDetails"]).isdisjoint(
            row["id"] for row in next_costs["costDetails"]))

        for index in range(5):
            Budget.objects.create(project=self.project, amount=Decimal("100.00"), note=f"分页预算 {index}")
        budgets = self.clients[Role.FINANCE].get("/api/erp/ledger/", {
            "page": "budgets", "budgets_page": "1", "budgets_size": "2",
        }).json()
        self.assertEqual(budgets["pagination"]["budgets"]["total"], 5)
        self.assertEqual(len(budgets["budgets"]), 2)
        budget_search = self.clients[Role.FINANCE].get("/api/erp/ledger/", {
            "page": "budgets", "budgets_page": "1", "budgets_size": "20", "search": f"B-{budgets['budgets'][0]['id']}",
        }).json()
        self.assertEqual([row["id"] for row in budget_search["budgets"]], [budgets["budgets"][0]["id"]])

        second_project = Project.objects.create(
            code="T-03", name="分页项目二", department=self.department.name, company=self.company,
            owner_department=self.department, ownership_confirmed=True, lead=self.lead)
        second_project.members.add(self.member)
        ProjectAssignment.objects.create(project=second_project, user=self.lead, role="lead",
                                         starts_on=timezone.localdate() - timedelta(days=120))
        projects = self.clients[Role.FINANCE].get("/api/erp/ledger/", {
            "page": "projects", "projects_page": "1", "projects_size": "1",
        }).json()
        self.assertEqual(projects["pagination"]["projects"],
                         {"page": 1, "pageSize": 1, "total": 2, "hasMore": True})
        self.assertEqual(len(projects["projects"]), 1)
        self.assertEqual(len(projects["allProjects"]), 2)
        project_search = self.clients[Role.FINANCE].get("/api/erp/ledger/", {
            "page": "projects", "projects_page": "1", "projects_size": "20", "search": "T-03",
        }).json()
        self.assertEqual([row["code"] for row in project_search["projects"]], ["T-03"])
        self.assertEqual(len(project_search["allProjects"]), 2)

    def test_archived_project_budgets_are_hidden_from_ledger(self):
        archived = Project.objects.create(
            code="T-99", name="归档测试项目", department=self.department.name, company=self.company,
            owner_department=self.department, ownership_confirmed=True, lead=self.lead, archived=True)
        active_budget = Budget.objects.create(project=self.project, amount=Decimal("100.00"), note="有效预算")
        hidden_budget = Budget.objects.create(project=archived, amount=Decimal("300.00"), note="测试数据清理",
                                              withdrawn=True, withdraw_reason="测试数据清理")
        for role in (Role.FINANCE, Role.LEAD):
            rows = self.clients[role].get("/api/erp/ledger/?page=budgets").json()["budgets"]
            ids = {row["id"] for row in rows}
            self.assertIn(active_budget.pk, ids)
            self.assertNotIn(hidden_budget.pk, ids)
        filtered = self.clients[Role.FINANCE].get("/api/erp/ledger/", {
            "page": "budgets", "budgets_page": "1", "budgets_size": "20",
        }).json()
        self.assertEqual(filtered["pagination"]["budgets"]["total"], 1)

    def test_budget_draft_edit_and_revision_keep_the_frozen_baseline(self):
        draft_id = self.action(Role.LEAD, "budget", amount="100.00", note="初稿")["id"]
        edited = self.action(Role.LEAD, "edit-budget", id=draft_id, amount="120.00", note="修改初稿")
        self.assertEqual(Budget.objects.get(pk=draft_id).amount, Decimal("120.00"))
        self.assertEqual(FinancialVersion.objects.filter(kind="budget", source_id=draft_id).count(), 2)
        self.action(Role.FINANCE, "freeze", id=draft_id)
        revision_id = self.action(Role.LEAD, "revise-budget", id=draft_id,
            amount="135.00", note="从历史版本修订")["id"]
        revision = Budget.objects.get(pk=revision_id)
        self.assertEqual(revision.revises_id, draft_id)
        self.assertEqual(revision.adjusts_id, draft_id)
        self.action(Role.FINANCE, "freeze", id=revision_id)
        revision.refresh_from_db()
        self.assertTrue(revision.frozen)
        self.assertEqual(revision.revises_id, draft_id)
        self.assertEqual(revision.adjusts_id, draft_id)
        self.action(Role.LEAD, "edit-budget", 409, id=revision_id, amount="130.00", note="已冻结不能改")

    def test_superseded_budget_is_read_only(self):
        old_id = self.action(Role.LEAD, "budget", amount="100.00", note="旧草稿")["id"]
        new_id = self.action(Role.LEAD, "budget", amount="200.00", note="新版本")["id"]
        self.action(Role.FINANCE, "freeze", id=new_id)
        ledger = self.clients[Role.LEAD].get("/api/erp/ledger/?page=budgets").json()["budgets"]
        old = next(row for row in ledger if row["id"] == old_id)
        self.assertFalse(old["canEdit"])
        self.assertFalse(old["canDelete"])
        self.assertFalse(old["canReview"])
        self.assertFalse(old["canRevise"])
        current = next(row for row in ledger if row["id"] == new_id)
        self.assertTrue(current["canRevise"])
        self.action(Role.LEAD, "edit-budget", 409, id=old_id, amount="110.00", note="试图编辑旧草稿")
        self.action(Role.LEAD, "revise-budget", 409, id=old_id, amount="110.00", note="试图从旧草稿修订")

    def test_allocation_rule_validity_covers_all_requested_dates(self):
        today = timezone.localdate()
        rule_response = self.clients[Role.FINANCE].post("/api/erp/organization/actions/allocation-rule/", {
            "department": self.department.pk, "code": "DATED-01", "name": "当期部门成本分摊",
            "method": "headcount", "beneficiaries": [], "startsOn": today.isoformat(),
            "endsOn": today.isoformat(), "active": True,
        }, content_type="application/json")
        self.assertEqual(rule_response.status_code, 201, rule_response.content)
        rule_id = rule_response.json()["id"]
        self.action(Role.FINANCE, "allocate", 422, reference="DATED-OLD", department=self.department.name,
            start=(today - timedelta(days=1)).isoformat(), end=today.isoformat(), amount="1.00", rule_id=rule_id)
        result = self.action(Role.FINANCE, "allocate", reference="DATED-OK", department=self.department.name,
            start=today.isoformat(), end=today.isoformat(), amount="1.00", rule_id=rule_id)
        self.assertEqual(result["status"], "posted")

    def test_budget_two_line_approval_posting_reporting_and_final_lock(self):
        budget = self.action(Role.LEAD, "budget", amount="1000.00", note="项目预算") ["id"]
        self.action(Role.FINANCE, "freeze", id=budget)
        day = timezone.localdate() - timedelta(days=2)
        entry = self.action(Role.MEMBER, "entry", day=day.isoformat(), stage="开发", task="接口开发",
            description="完成接口", minutes=120, expense="10.00", expense_category="TRAVEL")["id"]
        created = Entry.objects.get(pk=entry)
        self.assertEqual(created.department_at_occurrence_id, self.member_department.pk)
        self.action(Role.MEMBER, "review", 403, id=entry, decision="approved")
        self.action(Role.LEAD, "review", id=entry, decision="approved")
        self.action(Role.FINANCE, "post", 409, id=entry)
        self.action(Role.RESOURCE, "review", id=entry, decision="returned", note="请补充工作说明")
        self.action(Role.MEMBER, "revise", id=entry, day=day.isoformat(), stage="开发", task="接口开发",
            description="补充说明", minutes=120, expense="10.00", expense_category="TRAVEL")
        self.action(Role.RESOURCE, "review", id=entry, decision="approved")
        self.action(Role.LEAD, "review", id=entry, decision="approved")
        StaffRate.objects.create(user=self.member, starts_on=day - timedelta(days=10), hourly_rate="100.0000",
                                 created_by=self.users[Role.FINANCE])
        self.action(Role.FINANCE, "post", id=entry)
        self.assertEqual(Cost.objects.filter(entry_id=entry).count(), 2)
        self.assertEqual(Cost.objects.filter(entry_id=entry).aggregate(total=__import__("django.db.models", fromlist=["Sum"]).Sum("amount"))["total"], Decimal("210.00"))
        rate_version = FinancialVersion.objects.get(kind="entry", source_id=entry, action="post")
        self.assertEqual(Decimal(rate_version.payload["rate"]), Decimal("100.0000"))
        member_history = self.clients[Role.MEMBER].get(f"/api/erp/history/entry/{entry}/").json()["versions"]
        self.assertNotIn("rate", member_history[-1]["payload"])

        allocation = self.action(Role.FINANCE, "allocate", reference="ALLOC-01",
            department=self.department.name, start=day.isoformat(), end=day.isoformat(), amount="33.33")
        self.assertEqual(allocation["status"], "posted")
        second_budget = self.action(Role.LEAD, "budget", amount="1100.00", note="第二个冻结基线")["id"]
        self.action(Role.FINANCE, "freeze", id=second_budget)
        planning_url = f"/api/erp/projects/{self.project.pk}/planning/"
        draft_url = planning_url + "final-draft/"
        other_budget = Budget.objects.create(project=self.other_project, amount="1050.00", frozen=True)
        unfrozen = Budget.objects.create(project=self.project, amount="900.00")
        for invalid_budget in (other_budget.pk, unfrozen.pk, {}, True):
            self.assertEqual(self.clients[Role.FINANCE].post(draft_url, {"budget": invalid_budget},
                content_type="application/json").status_code, 422)
        self.assertFalse(FinalAccountDraft.objects.filter(project=self.project).exists())
        options = self.clients[Role.FINANCE].get(planning_url).json()["frozenBudgets"]
        self.assertEqual([(row["id"], row["current"]) for row in options], [(second_budget, True), (budget, False)])
        draft = self.clients[Role.FINANCE].post(draft_url,
            {"budget": budget, "note": "预填写基准"}, content_type="application/json")
        self.assertEqual(draft.status_code, 201, draft.content)
        self.assertEqual(self.clients[Role.FINANCE].get(planning_url).json()["finalDraft"]["budget"], budget)
        self.action(Role.FINANCE, "close", 409)
        current_draft = self.clients[Role.FINANCE].post(f"/api/erp/projects/{self.project.pk}/planning/final-draft/",
            {"budget": second_budget, "note": "使用当前基线"}, content_type="application/json")
        self.assertEqual(current_draft.status_code, 200, current_draft.content)
        self.assertEqual(self.clients[Role.FINANCE].get(planning_url).json()["finalDraft"]["budget"], second_budget)
        repeated_draft = self.clients[Role.FINANCE].post(f"/api/erp/projects/{self.project.pk}/planning/final-draft/",
            {"budget": budget, "note": "复核后保存"}, content_type="application/json")
        self.assertEqual(repeated_draft.status_code, 200, repeated_draft.content)
        self.assertEqual(FinalAccountDraft.objects.get(project=self.project).note, "复核后保存")
        Cost.objects.create(project=self.project, kind="expense", amount=Decimal("1.00"),
            department=self.department, company=self.company, occurred_on=day)
        self.action(Role.FINANCE, "close", 409)
        refreshed_draft = self.clients[Role.FINANCE].post(f"/api/erp/projects/{self.project.pk}/planning/final-draft/",
            {"budget": second_budget, "note": "复核成本变化后重算"}, content_type="application/json")
        self.assertEqual(refreshed_draft.status_code, 200, refreshed_draft.content)
        self.action(Role.FINANCE, "close")
        final = FinalAccount.objects.get(project=self.project)
        self.assertTrue(final.locked)
        self.assertEqual(final.budget_id, second_budget)
        self.assertEqual(final.amount, Decimal("244.33"))
        with self.assertRaises(ValueError):
            final.delete()
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                FinalAccount.objects.filter(pk=final.pk).update(amount=Decimal("1.00"))
        self.action(Role.LEAD, "budget", 409, amount="1500.00", note="决算后不得调整")
        self.action(Role.FINANCE, "close", 409)
        self.action(Role.MEMBER, "entry", 409, day=day.isoformat(), stage="开发", task="追加",
            description="追加投入", minutes=30, expense="0", expense_category="")

        project_report = self.clients[Role.FINANCE].get("/api/erp/reports/project/").json()
        self.assertIsNone(project_report["rows"][0]["cost"])
        self.assertNotIn("cost", project_report["totals"])
        allocation_report = self.clients[Role.FINANCE].get("/api/erp/reports/allocation/").json()
        self.assertEqual(allocation_report["totals"]["postedAmount"], "33.33")
        report_responses = {
            kind: self.clients[Role.FINANCE].get(f"/api/erp/reports/{kind}/")
            for kind in ("company", "department", "project", "budget", "person", "expense", "allocation", "final")
        }
        self.assertTrue(all(response.status_code == 200 for response in report_responses.values()))
        self.assertEqual(report_responses["expense"].json()["totals"]["amount"], "11.00")
        self.assertNotIn("final", report_responses["final"].json()["totals"])
        self.assertIsNone(report_responses["person"].json()["rows"][0]["cost"])
        member_report = self.clients[Role.MEMBER].get("/api/erp/reports/person/").json()
        self.assertIsNone(member_report["rows"][0]["cost"])
        self.assertNotIn("amount", member_report["rows"][0]["sources"][0])
        self.assertIsNone(self.clients[Role.LEAD].get("/api/erp/reports/project/").json()["rows"][0]["cost"])
        self.assertEqual(self.clients[Role.LEAD].get("/api/erp/reports/project/", {"person": self.member.pk}).status_code, 403)
        self.assertNotIn("rate", self.clients[Role.FINANCE].get(f"/api/erp/history/entry/{entry}/").json()["versions"][0]["payload"])
        csv_response = self.clients[Role.FINANCE].get("/api/erp/reports/project/csv/")
        self.assertEqual(csv_response.status_code, 200)
        csv_rows = list(csv.DictReader(io.StringIO(csv_response.content.decode("utf-8-sig"))))
        self.assertEqual(csv_rows[0]["cost"], "")
        for kind, report_response in report_responses.items():
            payload = report_response.json()
            exported = self.clients[Role.FINANCE].get(f"/api/erp/reports/{kind}/csv/")
            rows = list(csv.DictReader(io.StringIO(exported.content.decode("utf-8-sig"))))
            details = [row for row in rows if row.get("记录类型") == "明细"]
            totals = [row for row in rows if row.get("记录类型") == "合计"]
            self.assertEqual(len(details), len(payload["rows"]), kind)
            self.assertEqual(len(totals), sum(1 for group in payload["totalGroups"] if group["values"]), kind)
            for field, total in payload["totals"].items():
                self.assertEqual(sum(Decimal(row[field]) for row in details if row.get(field)), Decimal(total), kind)
        self.assertTrue(ActionLog.objects.filter(action="export", target="report:project", details__status=200).exists())
        self.assertEqual(self.clients[Role.MANAGEMENT].get("/api/erp/reports/company/").status_code, 200)

    def test_effective_transfer_preserves_historical_department(self):
        transfer_day = timezone.localdate() - timedelta(days=5)
        original = EmployeeAppointment.objects.get(user=self.member, is_primary=True)
        original.ends_on = transfer_day - timedelta(days=1)
        original.save(update_fields=("ends_on",))
        EmployeeAppointment.objects.create(user=self.member, company=self.company, department=self.department,
            starts_on=transfer_day, is_primary=True)
        self.assertEqual(effective_department(self.member, transfer_day - timedelta(days=1)).pk,
                         self.member_department.pk)
        self.assertEqual(effective_department(self.member, transfer_day).pk, self.department.pk)

    def test_transfer_routes_existing_and_new_entries_to_the_occurrence_department(self):
        change_day = timezone.localdate() - timedelta(days=3)
        before = change_day - timedelta(days=1)
        form = {"day": before.isoformat(), "stage": "开发", "task": "跨部门交付",
                "description": "交付投入", "minutes": 60, "expense": "0"}
        old_id = self.action(Role.MEMBER, "entry", **form)["id"]
        admin = get_user_model().objects.create_superuser("transfer-admin")
        admin_client = Client()
        admin_client.force_login(admin)
        transfer = admin_client.post("/api/erp/organization/actions/appointment/", {
            "user": self.member.pk, "department": self.department.pk, "startsOn": change_day.isoformat(),
        }, content_type="application/json")
        self.assertEqual(transfer.status_code, 201, transfer.content)
        new_id = self.action(Role.MEMBER, "entry", **{**form, "day": change_day.isoformat(), "minutes": 120})["id"]

        another = get_user_model().objects.create_user("second-department-reviewer")
        grant = StaffProfile.objects.create(user=another, role=Role.RESOURCE, company=self.company,
                                           home_department=self.department)
        DepartmentAuthorization.objects.create(profile=grant, department=self.department)
        new_department_client = Client()
        new_department_client.force_login(another)
        self.clients["new_department"] = new_department_client
        self.action(Role.RESOURCE, "review", id=old_id, decision="approved")
        self.action(Role.RESOURCE, "review", 403, id=new_id, decision="approved")
        self.action("new_department", "review", 403, id=old_id, decision="approved")
        # The transferred employee now shares the project's owning department, so
        # the project-line approval is the single department review; the old
        # cross-department entry still requires both lines.
        self.action("new_department", "review", 403, id=new_id, decision="approved")
        StaffRate.objects.create(user=self.member, company=self.company, starts_on=before,
                                  hourly_rate="80.0000", created_by=self.users[Role.FINANCE])
        for entry in (old_id, new_id):
            self.action(Role.LEAD, "review", id=entry, decision="approved")
            self.action(Role.FINANCE, "post", id=entry)

        finance = self.clients[Role.FINANCE]
        departments = finance.get("/api/erp/reports/department/", {"project": self.project.pk}).json()
        self.assertEqual({row["id"]: row["cost"] for row in departments["rows"]}, {
            self.member_department.pk: None, self.department.pk: None,
        })
        self.assertNotIn("cost", departments["totals"])
        self.assertNotIn("cost", finance.get("/api/erp/reports/project/").json()["totals"])
        only_before = finance.get("/api/erp/reports/project/", {"to": before.isoformat()}).json()
        self.assertIsNone(only_before["rows"][0]["cost"])
        self.assertEqual(len(only_before["rows"][0]["sources"][0]["approvals"]), 2)

    def test_project_membership_does_not_grant_finance_and_delegate_expiry_blocks_self_review(self):
        today = timezone.localdate()
        delegate = get_user_model().objects.create_user("historical-delegate")
        StaffProfile.objects.create(user=delegate, role=Role.LEAD, company=self.company, home_department=self.department)
        ProjectAssignment.objects.create(user=delegate, project=self.project, role="delegate",
            starts_on=today - timedelta(days=10), ends_on=today - timedelta(days=1))
        self.clients["delegate"] = Client()
        self.clients["delegate"].force_login(delegate)
        another_project = Project.objects.create(code="MEMBERSHIP", name="仅担任成员的项目", lead=delegate,
            company=self.company, owner_department=self.department, department=self.department.name)
        ProjectAssignment.objects.create(user=self.lead, project=another_project, role="member", starts_on=today)
        budget = Budget.objects.create(project=another_project, amount="99.99", frozen=True, note="他人负责的项目")
        lead = self.clients[Role.LEAD]
        ledger = lead.get("/api/erp/ledger/").json()
        member_row = next(row for row in ledger["projects"] if row["id"] == another_project.pk)
        self.assertNotIn("baseline", member_row)
        self.assertFalse(any(row["id"] == budget.pk for row in ledger["budgets"]))
        self.assertFalse(lead.get("/api/erp/reports/project/", {"project": another_project.pk}).json()["rows"])

        form = {"stage": "开发", "task": "项目投入", "description": "负责人投入", "minutes": 60, "expense": "0"}
        old_entry = self.action(Role.LEAD, "entry", day=(today - timedelta(days=1)).isoformat(), **form)["id"]
        new_entry = self.action(Role.LEAD, "entry", day=today.isoformat(), **form)["id"]
        self.action(Role.LEAD, "review", 403, id=old_entry, decision="approved")
        self.action("delegate", "review", id=old_entry, decision="approved")
        self.action("delegate", "review", 403, id=new_entry, decision="approved")

    def test_budget_adjustments_returns_and_permissions(self):
        first = self.action(Role.LEAD, "budget", amount="100", note="首版")["id"]
        self.action(Role.FINANCE, "freeze", id=first)
        returned = self.action(Role.LEAD, "budget", amount="120", note="申请调整")["id"]
        self.action(Role.FINANCE, "return-budget", id=returned, note="补充依据")
        self.action(Role.FINANCE, "freeze", 409, id=returned)
        next_id = self.action(Role.LEAD, "budget", amount="130", note="修订调增")["id"]
        self.action(Role.FINANCE, "freeze", id=next_id)
        self.assertEqual(Budget.objects.get(pk=next_id).adjusts_id, first)
        self.assertEqual(Budget.objects.get(pk=returned).returned_reason, "补充依据")
        self.assertEqual(FinancialVersion.objects.get(kind="budget", source_id=next_id, action="freeze").payload[
            "adjusts_id"], first)

    def test_role_rate_and_person_amount_permissions_are_independent(self):
        finance = self.users[Role.FINANCE].erp_profile
        self.assertFalse(finance.can_view_rates)
        self.assertFalse(finance.can_view_person_amounts)
        finance.can_view_rates = True
        finance.save(update_fields=("can_view_rates",))
        self.assertEqual(self.clients[Role.FINANCE].get("/api/erp/organization/").status_code, 200)
        self.assertEqual(self.clients[Role.RESOURCE].get("/api/erp/reports/company/").status_code, 403)
        self.assertEqual(self.clients[Role.MEMBER].get("/api/erp/reports/company/").status_code, 403)
        self.assertEqual(self.clients[Role.MEMBER].get("/api/erp/reports/person/").status_code, 200)

    def test_project_actual_visibility_matches_between_ledger_and_report(self):
        day = timezone.localdate()
        lead = self.clients[Role.LEAD]
        project_filter = {"project": self.project.pk}

        def actuals():
            ledger = lead.get("/api/erp/ledger/", {"page": "projects"})
            report = lead.get("/api/erp/reports/project/", project_filter)
            project_row = next(row for row in ledger.json()["projects"] if row["id"] == self.project.pk)
            return project_row["total"], report.json()["rows"][0]["cost"]

        Cost.objects.create(project=self.project, kind="labor", amount="60.00", person=self.member, occurred_on=day)
        self.assertEqual(actuals(), (None, None))
        Cost.objects.create(project=self.project, kind="labor", amount="40.00", person=self.lead, occurred_on=day)
        self.assertEqual(tuple(map(Decimal, actuals())), (Decimal("100.00"), Decimal("100.00")))
        filtered = lead.get("/api/erp/reports/project/", {**project_filter, "from": day.isoformat()})
        self.assertIsNone(filtered.json()["rows"][0]["cost"])

    def test_finance_reports_suppress_reconstructable_single_person_labor(self):
        day = timezone.localdate()
        entry = Entry.objects.create(project=self.project, author=self.member, day=day, stage="开发", task="单人任务",
            description="隔离人工拆分测试", minutes=120, expense="20.00", expense_category="TRAVEL",
            project_review=Review.APPROVED, resource_review=Review.APPROVED, posted=True,
            department_at_occurrence=self.member_department)
        Cost.objects.create(project=self.project, entry=entry, kind="labor", amount="240.00", person=self.member,
                            department=self.member_department, company=self.company, occurred_on=day)
        Cost.objects.create(project=self.project, entry=entry, kind="expense", amount="20.00", person=self.member,
                            department=self.member_department, company=self.company, occurred_on=day)
        pool = Allocation.objects.create(reference="SINGLE-LABOR-POOL", department=self.department.name,
            department_ref=self.department, company=self.company, start=day, end=day, amount="10.00", status="posted",
            created_by=self.users[Role.FINANCE])
        Cost.objects.create(project=self.project, allocation=pool, kind="allocated", amount="10.00",
                            company=self.company, department=self.department, occurred_on=day)
        other = Project.objects.create(code="T-03", name="多人员项目", department=self.department.name,
            company=self.company, owner_department=self.department, lead=self.lead)
        Cost.objects.create(project=other, kind="labor", amount="100.00", person=self.member,
                            company=self.company, department=self.department, occurred_on=day)
        Cost.objects.create(project=other, kind="labor", amount="200.00", person=self.lead,
                            company=self.company, department=self.department, occurred_on=day)

        finance = self.users[Role.FINANCE].erp_profile
        finance.can_view_rates = False
        finance.can_view_person_amounts = False
        finance.save(update_fields=("can_view_rates", "can_view_person_amounts"))
        project_query = {"project": self.project.pk}

        def report(kind, query=None):
            response = self.clients[Role.FINANCE].get(f"/api/erp/reports/{kind}/", query or {})
            self.assertEqual(response.status_code, 200, response.content)
            return response.json()

        project_payload = report("project", project_query)
        single = project_payload["rows"][0]
        self.assertIsNone(single["cost"])
        self.assertTrue(single["laborBreakdownRestricted"])
        for category in ("labor", "expense", "allocated"):
            self.assertIsNone(single[category])
            self.assertNotIn(category, project_payload["totals"])
        self.assertTrue(all("amount" not in source for source in single["sources"] if source["kind"] != "allocated"))
        self.assertNotIn("cost", project_payload["totals"])
        ledger = self.clients[Role.FINANCE].get("/api/erp/ledger/", {"page": "home"}).json()
        dashboard_row = next(row for row in ledger["projects"] if row["id"] == self.project.pk)
        self.assertIsNone(dashboard_row["total"])
        self.assertIsNone(dashboard_row["costs"])

        filtered_person = report("person", project_query)
        self.assertEqual([(row["hours"], row["cost"]) for row in filtered_person["rows"]], [("2.00", None)])
        expense_payload = report("expense", project_query)
        self.assertEqual(expense_payload["totals"]["amount"], "20.00")
        allocation_payload = report("allocation", project_query)
        allocation_row = allocation_payload["rows"][0]
        self.assertEqual(allocation_row["postedAmount"], "10.00")
        self.assertTrue(all("amount" in source for source in allocation_row["sources"]))
        for kind in ("company", "department"):
            payload = report(kind)
            sensitive_rows = [row for row in payload["rows"] if row.get("laborBreakdownRestricted")]
            self.assertTrue(sensitive_rows)
            self.assertTrue(all(row[field] is None for row in sensitive_rows
                                for field in ("labor", "expense", "allocated")))

        project_csv = self.clients[Role.FINANCE].get("/api/erp/reports/project/csv/", project_query)
        self.assertEqual(project_csv.status_code, 200)
        csv_row = next(csv.DictReader(io.StringIO(project_csv.content.decode("utf-8-sig"))))
        self.assertTrue(all(csv_row[key] == "" for key in ("cost", "labor", "expense", "allocated", "execution")))
        expense_csv = self.clients[Role.FINANCE].get("/api/erp/reports/expense/csv/", project_query)
        self.assertEqual(expense_csv.status_code, 200)
        self.assertIn("20.00", expense_csv.content.decode("utf-8-sig"))
        multi = report("project", {"project": other.pk})
        self.assertFalse(multi["rows"][0]["laborBreakdownRestricted"])
        self.assertEqual((multi["rows"][0]["labor"], multi["rows"][0]["cost"]), ("300.00", "300.00"))
        previous_day = day - timedelta(days=1)
        Cost.objects.create(project=other, kind="labor", amount="75.00", person=self.member,
                            company=self.company, department=self.department, occurred_on=previous_day)
        for cutoff in (previous_day, day):
            historical = report("project", {"project": other.pk, "to": cutoff.isoformat()})
            self.assertTrue(historical["rows"][0]["laborBreakdownRestricted"])
            self.assertIsNone(historical["rows"][0]["labor"])
            self.assertNotIn("cost", historical["totals"])

        finance.can_view_rates = True
        finance.save(update_fields=("can_view_rates",))
        self.assertIsNone(report("project", project_query)["rows"][0]["cost"])
        self.assertIsNone(report("person", project_query)["rows"][0]["hours"])
        finance.can_view_rates = False
        finance.can_view_person_amounts = True
        finance.save(update_fields=("can_view_rates", "can_view_person_amounts"))
        amount_only = report("project", project_query)["rows"][0]
        self.assertFalse(amount_only["laborBreakdownRestricted"])
        self.assertEqual((amount_only["labor"], amount_only["expense"], amount_only["allocated"]),
                         ("240.00", "20.00", "10.00"))
        self.assertEqual([(row["hours"], row["cost"]) for row in report("person", project_query)["rows"]],
                         [(None, "240.00")])
        ledger = self.clients[Role.FINANCE].get("/api/erp/ledger/", {"page": "home"}).json()
        self.assertIsNone(next(row for row in ledger["entries"] if row["id"] == entry.pk)["minutes"])
        person_csv = self.clients[Role.FINANCE].get("/api/erp/reports/person/csv/", project_query)
        csv_row = next(csv.DictReader(io.StringIO(person_csv.content.decode("utf-8-sig"))))
        self.assertEqual((csv_row["hours"], csv_row["cost"]), ("", "240.00"))
        finance.can_view_rates = True
        finance.save(update_fields=("can_view_rates",))
        finance.can_view_person_amounts = True
        finance.save(update_fields=("can_view_person_amounts",))
        restored = report("project", project_query)["rows"][0]
        self.assertFalse(restored["laborBreakdownRestricted"])
        self.assertEqual((restored["labor"], restored["expense"], restored["allocated"]),
                         ("240.00", "20.00", "10.00"))
        self.assertEqual([(row["hours"], row["cost"]) for row in report("person", project_query)["rows"]],
                         [("2.00", "240.00")])

    def test_admin_organization_management_and_append_only_financial_versions(self):
        admin = get_user_model().objects.create_superuser("erp-admin", password="AdminPass@12345")
        self.clients["admin"] = Client()
        self.clients["admin"].force_login(admin)
        response = self.clients["admin"].post("/api/erp/organization/actions/department/",
            {"company": self.company.pk, "code": "D-04", "name": "新部门"}, content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.clients["admin"].get("/api/erp/system/").status_code, 200)
        version = FinancialVersion.objects.create(kind="project", source_id=999, number=1,
            action="test", payload={"project": 999})
        with self.assertRaises(ValueError):
            FinancialVersion.objects.filter(pk=version.pk).update(number=2)
        if connection.vendor == "sqlite":
            with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("DELETE FROM operations_financialversion WHERE id = %s", [version.pk])


class AllocationRulesTest(TestCase):
    def setUp(self):
        self.company = Company.objects.create(code="A-01", name="分摊测试公司")
        self.department = Department.objects.create(company=self.company, code="D-01", name="成本部门")
        self.finance = get_user_model().objects.create_user("finance", password="FinancePass@123")
        StaffProfile.objects.create(user=self.finance, role=Role.FINANCE, company=self.company,
                                     home_department=self.department, department=self.department.name)
        self.client = Client()
        self.client.force_login(self.finance)
        self.projects = []
        for index in range(2):
            lead = get_user_model().objects.create_user(f"lead-{index}")
            StaffProfile.objects.create(user=lead, role=Role.LEAD, company=self.company)
            project = Project.objects.create(code=f"P-{index}", name=f"项目{index}", company=self.company,
                owner_department=self.department, department=self.department.name, ownership_confirmed=True, lead=lead)
            self.projects.append(project)
        self.projects[0].members.add(self.finance)

    def allocate(self, reference, method, amount, weights=None):
        return self.client.post("/api/erp/actions/allocate/", {
            "reference": reference, "department_id": self.department.pk,
            "start": "2026-01-01", "end": "2026-12-31", "amount": str(amount),
            "method": method, "weights": weights or {},
        }, content_type="application/json")

    def test_zero_weights_remain_pending_and_custom_tail_cents_reconcile(self):
        pending = self.allocate("ZERO", "hours", "5.00")
        self.assertEqual(pending.status_code, 200, pending.content)
        self.assertEqual(pending.json()["status"], "pending")
        self.assertFalse(Cost.objects.exists())
        result = self.allocate("CUSTOM", "custom", "10.01", {
            str(self.projects[0].pk): 1, str(self.projects[1].pk): 1,
        })
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(Cost.objects.filter(allocation__reference="CUSTOM").aggregate(
            total=__import__("django.db.models", fromlist=["Sum"]).Sum("amount"))["total"], Decimal("10.01"))
        first_share = Cost.objects.get(allocation__reference="CUSTOM", project=self.projects[0]).amount
        self.assertEqual(first_share, Decimal("5.01"))

    def test_allocation_rule_versions_are_applied_as_immutable_batch_inputs(self):
        response = self.client.post("/api/erp/organization/actions/allocation-rule/", {
            "department": self.department.pk,
            "code": "CUSTOM-2-1",
            "name": "项目成本比例",
            "method": "custom",
            "beneficiaries": [project.pk for project in self.projects],
            "weights": {str(self.projects[0].pk): "2", str(self.projects[1].pk): "1"},
            "active": True,
        }, content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        rule_id = response.json()["id"]
        version = FinancialVersion.objects.get(kind="allocation_rule", source_id=rule_id)

        result = self.client.post("/api/erp/actions/allocate/", {
            "reference": "RULE-01", "department_id": self.department.pk, "rule_id": rule_id,
            "start": "2026-01-01", "end": "2026-12-31", "amount": "10.01",
        }, content_type="application/json")
        self.assertEqual(result.status_code, 200, result.content)
        allocation = Allocation.objects.get(reference="RULE-01")
        self.assertEqual(allocation.rule_version_id, version.pk)
        self.assertEqual(allocation.status, "posted")
        self.assertEqual(Cost.objects.filter(allocation=allocation).aggregate(
            total=__import__("django.db.models", fromlist=["Sum"]).Sum("amount"))["total"], Decimal("10.01"))
