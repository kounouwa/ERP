import csv
import io
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.utils import timezone

from .models import (
    ActionLog, AllocationRule, Budget, BudgetLine, Company, Cost, Department, DepartmentAuthorization,
    EmployeeAppointment, Entry,
    ExpenseCategory, FinalAccount, FinancialVersion, Project, ProjectAssignment, ProjectMonthlyPlan, ProjectStage,
    ProjectTask, Role, StaffProfile, StaffRate, SystemParameter,
)
from .remediation import archive_test_project, seed_master_data, suspicious_test_projects
from .services import ADMIN_ROLE


class DefectRemediationTest(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.company = Company.objects.create(code="R-CO", name="整改测试公司")
        self.department = Department.objects.create(company=self.company, code="R-D", name="交付部")
        self.users = {}
        self.clients = {}
        start = self.today - timedelta(days=180)
        for role in Role:
            account = get_user_model().objects.create_user(f"r-{role.value}", password="RepairPass-2026!")
            StaffProfile.objects.create(
                user=account, role=role, company=self.company, home_department=self.department,
                department=self.department.name, can_view_rates=role == Role.FINANCE,
                can_view_person_amounts=role == Role.FINANCE,
            )
            EmployeeAppointment.objects.create(
                user=account, company=self.company, department=self.department, starts_on=start, is_primary=True,
            )
            self.users[role] = account
            client = Client()
            client.force_login(account)
            self.clients[role] = client
        self.lead = self.users[Role.LEAD]
        self.member = self.users[Role.MEMBER]
        self.finance = self.users[Role.FINANCE]
        self.project = self.make_project("R-001", "跨项目交付")
        self.second = self.make_project("R-002", "同日第二项目")
        for project in (self.project, self.second):
            ProjectAssignment.objects.create(project=project, user=self.lead, role="lead", starts_on=start)
            ProjectAssignment.objects.create(project=project, user=self.member, role="member", starts_on=start)
            project.members.add(self.member)
        self.rate = StaffRate.objects.create(
            user=self.member, company=self.company, starts_on=start, hourly_rate="100", created_by=self.finance)

    def make_project(self, code, name, **extra):
        return Project.objects.create(
            code=code, name=name, department=self.department.name, company=self.company,
            owner_department=self.department, ownership_confirmed=True, lead=self.lead,
            starts_on=extra.pop("starts_on", self.today - timedelta(days=180)),
            ends_on=extra.pop("ends_on", self.today + timedelta(days=180)), **extra)

    def make_admin(self, username, superuser=True):
        account = get_user_model().objects.create_user(username, password="RepairPass-2026!")
        StaffProfile.objects.create(
            user=account, role=ADMIN_ROLE, company=self.company, home_department=self.department,
            department=self.department.name, can_view_rates=True, can_view_person_amounts=True)
        EmployeeAppointment.objects.create(
            user=account, company=self.company, department=self.department,
            starts_on=self.today - timedelta(days=180), is_primary=True)
        if superuser:
            account.is_superuser = True
            account.is_staff = True
            account.save(update_fields=("is_superuser", "is_staff"))
        client = Client()
        client.force_login(account)
        return account, client

    def action(self, role, action, expected=200, project=None, **data):
        response = self.clients[role].post(
            f"/api/erp/actions/{action}/", {"project": (project or self.project).pk, **data},
            content_type="application/json")
        self.assertEqual(response.status_code, expected, response.content)
        return response.json() if response.content else None

    def entry(self, role=Role.MEMBER, project=None, day=None, minutes=60, expense="0", **extra):
        return self.action(role, "entry", project=project or self.project, day=(day or self.today).isoformat(),
                           stage="开发", task="编码", description="整改验证", minutes=minutes, expense=expense,
                           **extra)

    def post_entry(self, entry, project=None, expected=200):
        return self.action(Role.FINANCE, "post", expected=expected, project=project or self.project, id=entry.pk)

    def forecast_lines(self, amounts=("300", "100", "50"), month=None, zero_allocated=False):
        label = month or self.today.isoformat()[:7]
        return [
            {"kind": "labor", "sourceType": "manual_amount", "amount": amounts[0], "source": "剩余任务清单",
             "assumption": "按剩余任务估算", "month": label},
            {"kind": "expense", "sourceType": "manual_amount", "amount": amounts[1], "source": "采购询价",
             "assumption": "按已询价采购估算", "month": label},
            {"kind": "allocated", "sourceType": "manual_amount", "amount": amounts[2], "source": "间接分摊测算",
             "assumption": "按年度成本池测算", "month": label},
        ] if not zero_allocated else [
            {"kind": "labor", "sourceType": "manual_amount", "amount": amounts[0], "source": "剩余任务清单",
             "assumption": "按剩余任务估算", "month": label},
            {"kind": "expense", "sourceType": "manual_amount", "amount": amounts[1], "source": "采购询价",
             "assumption": "按已询价采购估算", "month": label},
            {"kind": "allocated", "sourceType": "manual_amount", "amount": "0", "noRemaining": True},
        ]

    def capture(self, project=None, cutoff=None, lines=None, role=Role.LEAD, expected=201):
        project = project or self.project
        cutoff = cutoff or (self.today - timedelta(days=1))
        body = {"cutoff": cutoff.isoformat(), "estimates": lines or self.forecast_lines(),
                "requestId": "11111111-1111-4111-8111-111111111111"}
        response = self.clients[role].post(
            f"/api/erp/forecasts/projects/{project.pk}/capture/", body, content_type="application/json")
        self.assertEqual(response.status_code, expected, response.content)
        return response.json()

    def test_daily_limit_is_checked_across_projects_and_quota_is_shared(self):
        self.clients[Role.MEMBER].post("/api/erp/actions/entry/", {
            "project": self.project.pk, "day": self.today.isoformat(), "stage": "开发", "task": "编码",
            "description": "A 项目", "minutes": 900, "expense": "0", "expense_category": "",
        }, content_type="application/json")
        self.assertEqual(Entry.objects.filter(author=self.member, day=self.today).count(), 1)
        response = self.clients[Role.MEMBER].get(
            f"/api/erp/entry-quota/?day={self.today.isoformat()}&project={self.project.pk}")
        self.assertEqual(response.status_code, 200, response.content)
        quota = response.json()
        self.assertEqual((quota["usedMinutes"], quota["remainingMinutes"], quota["limitMinutes"]), (900, 540, 1440))
        self.assertEqual(quota["rate"]["hourlyRate"], "100.0000")
        self.assertEqual(quota["entries"][0]["projectCode"], "R-001")
        self.action(Role.MEMBER, "entry", expected=422, project=self.second,
                    day=self.today.isoformat(), stage="开发", task="编码", description="B 项目",
                    minutes=600, expense="0", expense_category="")
        self.action(Role.MEMBER, "entry", project=self.second, day=self.today.isoformat(),
                    stage="开发", task="编码", description="B 项目", minutes=540, expense="0",
                    expense_category="")
        self.assertEqual(
            sum(entry.minutes for entry in Entry.objects.filter(author=self.member, day=self.today)), 1440)

    def test_same_department_single_review_and_role_workbench_counts(self):
        created = self.entry(project=self.project, minutes=60)
        ledger = self.clients[Role.FINANCE].get("/api/erp/ledger/?page=timesheets").json()
        row = next(item for item in ledger["entries"] if item["id"] == created["id"])
        self.assertFalse(row["resourceReviewRequired"])
        self.assertTrue(row["singleDepartmentReview"])
        member_board = self.clients[Role.MEMBER].get("/api/erp/workbench/").json()
        self.assertEqual(member_board["daily"]["usedMinutes"], 60)
        self.assertGreaterEqual(member_board["counts"]["myOpenEntries"], 1)
        lead_board = self.clients[Role.LEAD].get("/api/erp/workbench/").json()
        self.assertGreaterEqual(lead_board["counts"]["pendingProjectReviews"], 1)
        self.assertEqual(lead_board["counts"]["pendingResourceReviews"], 0)
        self.assertTrue(any(task["id"] == created["id"] and task["kind"] == "review"
                            for task in lead_board["tasks"]))
        self.action(Role.LEAD, "review", project=self.project, id=created["id"], decision="approved")
        finance_board = self.clients[Role.FINANCE].get("/api/erp/workbench/").json()
        self.assertGreaterEqual(finance_board["counts"]["toPost"], 1)
        self.assertTrue(any(task["id"] == created["id"] and task["kind"] == "post"
                            for task in finance_board["tasks"]))
        self.action(Role.FINANCE, "post", id=created["id"], project=self.project)
        self.assertTrue(Cost.objects.filter(entry_id=created["id"], kind="labor").exists())
        posted_board = self.clients[Role.FINANCE].get("/api/erp/workbench/").json()
        self.assertLess(posted_board["counts"]["toPost"], finance_board["counts"]["toPost"])
        self.assertFalse(any(task["id"] == created["id"] for task in posted_board["tasks"]))
        for role in Role:
            board = self.clients[role].get("/api/erp/workbench/")
            self.assertEqual(board.status_code, 200, role)
            self.assertIn("counts", board.json())
            self.assertIn("tasks", board.json())

    def test_role_home_panels_show_only_personal_data(self):
        member_entry = self.entry(project=self.project, minutes=60)
        ProjectAssignment.objects.create(
            project=self.project, user=self.users[Role.RESOURCE], role="member",
            starts_on=self.today - timedelta(days=180))
        resource_entry = self.entry(role=Role.RESOURCE, project=self.project, minutes=30)
        member_home = self.clients[Role.MEMBER].get("/api/erp/workbench/").json()["home"]
        self.assertEqual([row["id"] for row in member_home["recentEntries"]], [member_entry["id"]])
        self.assertEqual(member_home["recentEntries"][0]["hours"], "1.00")
        self.assertEqual(member_home["entryStatus"]["pending"], 1)
        self.assertEqual(member_home["monthDaily"][0]["minutes"], 60)
        self.assertNotIn("reviewQueue", member_home)
        self.assertNotIn("orgSummary", member_home)
        resource_home = self.clients[Role.RESOURCE].get("/api/erp/workbench/").json()["home"]
        self.assertEqual([row["id"] for row in resource_home["recentEntries"]], [resource_entry["id"]])
        self.assertEqual(resource_home["entryStatus"]["pending"], 1)
        self.assertEqual(resource_home["reviewQueue"], [])
        self.assertEqual(resource_home["orgSummary"]["departments"], 0)
        self.assertIsNone(self.clients[Role.LEAD].get("/api/erp/workbench/").json()["home"])

    def test_role_home_review_queue_and_returned_reason(self):
        other_department = Department.objects.create(company=self.company, code="R-D2", name="协作部")
        self.project.owner_department = other_department
        self.project.save(update_fields=["owner_department"])
        resource_profile = StaffProfile.objects.get(user=self.users[Role.RESOURCE])
        DepartmentAuthorization.objects.create(
            profile=resource_profile, department=self.department, can_review=True, can_view_people=True)
        created = self.entry(project=self.project, minutes=45)
        resource_home = self.clients[Role.RESOURCE].get("/api/erp/workbench/").json()["home"]
        self.assertEqual(len(resource_home["reviewQueue"]), 1)
        item = resource_home["reviewQueue"][0]
        self.assertEqual(item["id"], created["id"])
        self.assertEqual(item["lines"], ["resource_review"])
        self.assertEqual(item["hours"], "0.75")
        self.assertGreaterEqual(resource_home["orgSummary"]["departments"], 1)
        self.assertGreaterEqual(resource_home["orgSummary"]["staff"], 1)
        self.action(Role.LEAD, "review", project=self.project, id=created["id"],
                    decision="returned", note="请补充工作内容")
        member_home = self.clients[Role.MEMBER].get("/api/erp/workbench/").json()["home"]
        self.assertEqual(member_home["entryStatus"]["returned"], 1)
        self.assertEqual(member_home["recentEntries"][0]["status"], "returned")
        self.assertEqual(member_home["recentEntries"][0]["statusLabel"], "被退回")
        self.assertEqual(member_home["recentEntries"][0]["returnNote"], "请补充工作内容")

    def test_proxy_entry_is_superuser_only_and_uses_target_scope(self):
        admin_account, admin_client = self.make_admin("r-superuser", True)
        _, regular_admin_client = self.make_admin("r-admin-plain", False)
        catalog = admin_client.get(f"/api/erp/catalog/{self.project.pk}/").json()
        self.assertEqual(catalog["me"]["id"], admin_account.pk)
        self.assertTrue(any(person["id"] == self.member.pk for person in catalog["people"]))
        self.assertTrue(any(person["id"] == admin_account.pk for person in catalog["people"]))
        member_catalog = self.clients[Role.MEMBER].get(f"/api/erp/catalog/{self.project.pk}/").json()
        self.assertNotIn("people", member_catalog)
        self.assertNotIn("me", member_catalog)
        forbidden = regular_admin_client.post("/api/erp/actions/entry/", {
            "project": self.project.pk, "author": self.member.pk, "day": self.today.isoformat(),
            "stage": "开发", "task": "编码", "description": "代填越权测试", "minutes": 30,
            "expense": "0", "expense_category": "",
        }, content_type="application/json")
        self.assertEqual(forbidden.status_code, 403, forbidden.content)
        self.assertFalse(Entry.objects.exists())
        created = admin_client.post("/api/erp/actions/entry/", {
            "project": self.project.pk, "author": self.member.pk, "day": self.today.isoformat(),
            "stage": "开发", "task": "编码", "description": "代填测试", "minutes": 30,
            "expense": "0", "expense_category": "",
        }, content_type="application/json")
        self.assertEqual(created.status_code, 200, created.content)
        entry = Entry.objects.get(pk=created.json()["id"])
        self.assertEqual(entry.author_id, self.member.pk)
        log = ActionLog.objects.filter(target=f"entry:{entry.pk}").latest("pk")
        self.assertEqual(log.actor_id, admin_account.pk)
        self.assertEqual(log.details.get("onBehalfOf"), self.member.pk)
        quota = admin_client.get(
            f"/api/erp/entry-quota/?day={self.today.isoformat()}&project={self.project.pk}&author={self.member.pk}").json()
        self.assertEqual(quota["authorId"], self.member.pk)
        self.assertEqual(quota["usedMinutes"], 30)
        member_board = self.clients[Role.MEMBER].get("/api/erp/workbench/").json()
        self.assertEqual(member_board["daily"]["usedMinutes"], 30)
        self.assertEqual(member_board["home"]["recentEntries"][0]["id"], entry.pk)

    def test_proxy_entry_checks_target_daily_limit_and_active_status(self):
        _, admin_client = self.make_admin("r-superuser-limit", True)
        self.entry(project=self.project, minutes=1440)
        def post_proxy(description):
            return admin_client.post("/api/erp/actions/entry/", {
                "project": self.project.pk, "author": self.member.pk, "day": self.today.isoformat(),
                "stage": "开发", "task": "编码", "description": description, "minutes": 1,
                "expense": "0", "expense_category": "",
            }, content_type="application/json")
        exceeded = post_proxy("超额代填")
        self.assertEqual(exceeded.status_code, 422, exceeded.content)
        self.assertEqual(Entry.objects.count(), 1)
        self.member.is_active = False
        self.member.save(update_fields=["is_active"])
        inactive = post_proxy("停用人员代填")
        self.assertEqual(inactive.status_code, 422, inactive.content)

    def test_daily_limit_is_configurable_and_review_and_post_are_blocked(self):
        SystemParameter.objects.create(key="entry_daily_minutes_limit", label="日上限", value=600)
        self.action(Role.MEMBER, "entry", project=self.project, day=self.today.isoformat(), stage="开发",
                    task="编码", description="配置上限一", minutes=300, expense="0", expense_category="")
        self.action(Role.MEMBER, "entry", expected=422, project=self.second, day=self.today.isoformat(),
                    stage="开发", task="编码", description="配置上限二", minutes=400, expense="0",
                    expense_category="")
        self.assertEqual(self.clients[Role.MEMBER].get(
            f"/api/erp/entry-quota/?day={self.today.isoformat()}&project={self.project.pk}").json()["limitMinutes"],
            600)

        another = Entry.objects.create(
            project=self.second, author=self.member, day=self.today, stage="开发", task="编码",
            description="历史待审", minutes=500, expense="0", department_at_occurrence=self.department)
        first = Entry.objects.get(project=self.project, day=self.today)
        # Explicit configured cap is applied at every approval/post gate, including old rows.
        SystemParameter.objects.filter(key="entry_daily_minutes_limit").update(value=600)
        self.action(Role.LEAD, "review", expected=422, project=self.project, id=first.pk, decision="approved")
        another.minutes = 0
        another.expense = "1.00"
        another.save(update_fields=("minutes", "expense"))
        self.action(Role.LEAD, "review", project=self.project, id=first.pk, decision="approved")
        Entry.objects.filter(pk=first.pk).update(project_review="approved", resource_review="approved")
        another.minutes = 500
        another.expense = "0.00"
        another.project_review = "approved"
        another.resource_review = "approved"
        another.save(update_fields=("minutes", "expense", "project_review", "resource_review"))
        self.post_entry(first, expected=422)
        self.assertFalse(Cost.objects.filter(entry=first).exists())

    def test_lead_can_save_draft_with_unclassified_expense_and_finance_reviews(self):
        self.assertFalse(ExpenseCategory.objects.filter(company=self.company).exists())
        self.assertEqual(self.clients[Role.LEAD].get("/api/erp/forecasts/").status_code, 200)
        draft = self.capture(lines=self.forecast_lines(zero_allocated=True))
        self.assertEqual(draft["reviewStatus"], "draft")
        self.assertNotIn("eac", draft)
        history = self.clients[Role.FINANCE].get(f"/api/erp/forecasts/projects/{self.project.pk}/").json()
        self.assertTrue(history["versions"][0]["canReview"])
        detail = self.clients[Role.FINANCE].get(
            f"/api/erp/forecasts/projects/{self.project.pk}/{draft['version']}/").json()
        self.assertEqual(detail["estimates"][1]["category"]["code"], "UNCLASSIFIED")
        self.assertEqual(detail["estimates"][2]["amount"], "0.00")
        self.assertTrue(detail["estimates"][2]["assumption"])
        self.assertEqual(self.clients[Role.LEAD].post(
            f"/api/erp/forecasts/projects/{self.project.pk}/{draft['version']}/review/",
            {"decision": "approved"}, content_type="application/json").status_code, 403)
        response = self.clients[Role.FINANCE].post(
            f"/api/erp/forecasts/projects/{self.project.pk}/{draft['version']}/review/",
            {"decision": "approved", "note": "金额和依据已复核"}, content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["reviewStatus"], "approved")
        self.assertFalse(response.json()["canReview"])
        self.assertEqual(self.clients[Role.FINANCE].post(
            f"/api/erp/forecasts/projects/{self.project.pk}/{draft['version']}/review/",
            {"decision": "returned", "note": "重复"}, content_type="application/json").status_code, 409)
        summary = self.clients[Role.FINANCE].get(
            "/api/erp/forecasts/?" + f"year={self.today.year}").json()
        self.assertEqual(summary["forecastCount"], 1)
        self.assertEqual(summary["totals"]["remaining"], "400.00")
        lead_summary = self.clients[Role.LEAD].get("/api/erp/forecasts/").json()
        self.assertTrue(lead_summary["amountsRestricted"])

    def test_comparison_and_csv_include_month_category_pending_and_variance(self):
        cutoff = self.today - timedelta(days=2)
        month = self.today.isoformat()[:7]
        draft = self.capture(cutoff=cutoff, lines=self.forecast_lines(month=month))
        self.assertEqual(self.clients[Role.FINANCE].post(
            f"/api/erp/forecasts/projects/{self.project.pk}/{draft['version']}/review/",
            {"decision": "approved"}, content_type="application/json").status_code, 201)
        Cost.objects.create(project=self.project, kind="labor", amount="100.00", person=self.member,
                            department=self.department, company=self.company, occurred_on=self.today)
        Cost.objects.create(project=self.project, kind="expense", amount="20.00", person=self.member,
                            department=self.department, company=self.company, occurred_on=self.today)
        Entry.objects.create(project=self.project, author=self.member, day=self.today, stage="开发", task="编码",
                             description="待入账", minutes=60, expense="10.00",
                             department_at_occurrence=self.department)
        response = self.clients[Role.FINANCE].get(
            f"/api/erp/forecasts/projects/{self.project.pk}/comparison/?version={draft['version']}")
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        self.assertEqual(data["summary"]["forecastRemaining"], "450.00")
        self.assertEqual(data["summary"]["actualAfterCutoff"], "120.00")
        self.assertEqual(data["summary"]["pending"], "110.00")
        self.assertEqual(data["summary"]["variance"], "220.00")
        self.assertEqual(data["summary"]["execution"], "51.11")
        self.assertEqual({row["kind"] for row in data["rows"]}, {"labor", "expense", "allocated"})
        self.assertIn(month, data["months"])
        lead_note = self.clients[Role.LEAD].post(
            f"/api/erp/forecasts/projects/{self.project.pk}/comparison/notes/",
            {"version": draft["version"], "month": month, "kind": "labor", "reason": "负责人说明"},
            content_type="application/json")
        self.assertEqual(lead_note.status_code, 403)
        saved_note = self.clients[Role.FINANCE].post(
            f"/api/erp/forecasts/projects/{self.project.pk}/comparison/notes/",
            {"version": draft["version"], "month": month, "kind": "labor", "reason": "采购延后导致人工节余"},
            content_type="application/json")
        self.assertEqual(saved_note.status_code, 201, saved_note.content)
        reloaded = self.clients[Role.FINANCE].get(
            f"/api/erp/forecasts/projects/{self.project.pk}/comparison/?version={draft['version']}").json()
        self.assertEqual(next(row for row in reloaded["rows"] if row["kind"] == "labor")["reason"],
                         "采购延后导致人工节余")
        exported = self.clients[Role.FINANCE].get(
            f"/api/erp/forecasts/projects/{self.project.pk}/comparison/csv/?version={draft['version']}")
        self.assertEqual(exported.status_code, 200)
        text = exported.content.decode("utf-8-sig")
        self.assertIn("剩余估算", text)
        self.assertIn("版本汇总", text)
        self.assertIn("直接人工", text)
        # The baseline endpoint uses the same cutoff and reports remaining annual budget.
        Budget.objects.create(project=self.project, amount="1000.00", frozen=True)
        baseline = self.clients[Role.FINANCE].get(
            f"/api/erp/forecasts/projects/{self.project.pk}/baseline/?cutoff={cutoff.isoformat()}").json()
        self.assertEqual(baseline["remainingBudget"], "1000.00")

    def test_annual_frozen_budget_gets_monthly_comparison_and_one_click_baseline(self):
        year = self.today.year - 1
        self.project.starts_on = date(year, 1, 1)
        self.project.ends_on = date(year, 3, 31)
        self.project.save(update_fields=("starts_on", "ends_on"))
        budget = Budget.objects.create(project=self.project, amount="1200.00", note="年度预算", frozen=True)
        url = f"/api/erp/monthly/projects/{self.project.pk}/?month={year}-01"
        before = self.clients[Role.FINANCE].get(url)
        self.assertEqual(before.status_code, 200, before.content)
        payload = before.json()
        self.assertEqual(payload["comparison"]["budget"]["cost"], "400.00")
        self.assertEqual(payload["comparison"]["budget"]["unclassified"], "400.00")
        self.assertEqual(payload["comparison"]["budget"]["other"], "0.00")
        self.assertFalse(payload["comparison"]["blocked"])
        self.assertTrue(payload["canGenerateBaseline"])
        generated = self.clients[Role.FINANCE].post(
            f"/api/erp/monthly/projects/{self.project.pk}/generate-baseline/", {},
            content_type="application/json")
        self.assertEqual(generated.status_code, 201, generated.content)
        self.assertEqual(generated.json()["months"], 3)
        self.assertEqual(BudgetLine.objects.filter(budget=budget).count(), 3)
        self.assertEqual(sum(BudgetLine.objects.filter(budget=budget).values_list("unclassified_cost", flat=True)),
                         Decimal("1200.00"))
        self.assertEqual(sum(BudgetLine.objects.filter(budget=budget).values_list("other_cost", flat=True)),
                         Decimal("0.00"))
        after = self.clients[Role.FINANCE].get(url).json()
        self.assertEqual(len(after["frozen"]["lines"]), 3)
        self.assertFalse(after["canGenerateBaseline"])
        self.assertEqual(self.clients[Role.FINANCE].post(
            f"/api/erp/monthly/projects/{self.project.pk}/generate-baseline/", {},
            content_type="application/json").status_code, 409)
        # Low-value monthly cost plans are saved and only receive a soft warning.
        plan = self.clients[Role.FINANCE].post(
            f"/api/erp/projects/{self.project.pk}/planning/monthly-plans/",
            {"items": [{"month": f"{year}-01-01", "laborCost": "100", "directCost": "0",
                        "allocatedCost": "0"}]}, content_type="application/json")
        self.assertEqual(plan.status_code, 200, plan.content)
        self.assertEqual(plan.json()["saved"], 1)
        self.assertTrue(plan.json()["warnings"])
        item = ProjectMonthlyPlan.objects.get(project=self.project, month=date(year, 1, 1))
        self.assertEqual(item.labor_cost, Decimal("100.00"))

    def test_report_totals_separate_full_and_closed_scopes_and_csv_matches(self):
        Budget.objects.create(project=self.project, amount="500.00", frozen=True)
        Cost.objects.create(project=self.project, kind="labor", amount="100.00", company=self.company,
                            department=self.department, occurred_on=self.today)
        Cost.objects.create(project=self.project, kind="expense", amount="50.00", company=self.company,
                            department=self.department, occurred_on=self.today)
        budget = Budget.objects.get(project=self.project)
        FinalAccount.objects.create(project=self.project, budget=budget, amount="200.00")
        payload = self.clients[Role.FINANCE].get("/api/erp/reports/project/").json()
        self.assertEqual(payload["totals"]["cost"], "150.00")
        self.assertEqual(payload["totals"]["budget"], "500.00")
        self.assertNotIn("final", payload["totals"])
        self.assertNotIn("variance", payload["totals"])
        self.assertEqual(payload["finalTotals"], {"final": "200.00", "variance": "-300.00"})
        self.assertEqual(payload["finalProjectCount"], 1)
        self.assertEqual([group["id"] for group in payload["totalGroups"]], ["all", "closed"])
        exported = self.clients[Role.FINANCE].get("/api/erp/reports/project/csv/")
        self.assertEqual(exported.status_code, 200)
        rows = list(csv.DictReader(io.StringIO(exported.content.decode("utf-8-sig"))))
        details = [row for row in rows if row["记录类型"] == "明细"]
        totals = [row for row in rows if row["记录类型"] == "合计"]
        self.assertEqual(len(details), 2)
        self.assertEqual({row["合计分组"] for row in totals}, {"全量成本/预算合计", "已决算项目决算/差异合计"})
        self.assertTrue(all("统计范围" in row for row in totals))

    def test_remediation_seeds_master_data_and_archives_empty_numeric_test_project(self):
        before = ExpenseCategory.objects.filter(company=self.company).count()
        summary = seed_master_data(self.finance, apply=True)
        self.assertEqual(before, 0)
        self.assertGreaterEqual(ExpenseCategory.objects.filter(company=self.company).count(), 6)
        self.assertGreaterEqual(ProjectStage.objects.filter(company=self.company, project__isnull=True).count(), 14)
        self.assertGreater(ProjectTask.objects.filter(project__isnull=True, stage__company=self.company).count(), 0)
        rules = AllocationRule.objects.filter(department=self.department)
        self.assertGreaterEqual(rules.count(), 3)
        self.assertEqual({rule.method for rule in rules}, {"hours", "department", "custom"})
        self.assertTrue(all(FinancialVersion.objects.filter(kind="allocation_rule", source_id=rule.pk).exists()
                            for rule in rules))
        test_project = self.make_project("TEST-001", "123", contract_amount=Decimal("0.00"))
        draft = Budget.objects.create(project=test_project, amount="300.00", note="测试预算")
        self.assertIn(test_project, suspicious_test_projects())
        archived = archive_test_project(test_project, self.finance)
        self.assertEqual(archived["withdrawnBudgets"], 1)
        test_project.refresh_from_db()
        draft.refresh_from_db()
        self.assertTrue(test_project.archived)
        self.assertTrue(draft.withdrawn)
        self.assertNotIn(test_project, suspicious_test_projects())
        ledger = self.clients[Role.FINANCE].get("/api/erp/ledger/?page=projects").json()
        self.assertNotIn("TEST-001", [row["code"] for row in ledger["projects"]])
