from datetime import date, datetime, time
from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.utils import timezone
from unittest.mock import patch

from .allocation import rule_payload
from .models import (
    ActionLog, Allocation, AllocationRule, Budget, Company, CompletionForecast, Cost, Department, EmployeeAppointment,
    Entry, ExpenseCategory, FinalAccount, Project, ProjectAssignment, Review, Role, StaffProfile, StaffRate,
)
from .organization import record_rate
from .versions import latest, record


START = date(2025, 1, 1)
JAN = date(2025, 1, 20)
FEB = date(2025, 2, 12)
MAR = date(2025, 3, 12)


def at_noon(day):
    return patch("django.utils.timezone.now", return_value=timezone.make_aware(datetime.combine(day, time(12))))


class CompletionForecastTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(code="F-A", name="预测测试公司")
        cls.department = Department.objects.create(company=cls.company, code="F-D", name="预测业务部")
        cls.other_department = Department.objects.create(company=cls.company, code="F-D2", name="其他业务部")
        cls.external_company = Company.objects.create(code="F-X", name="外部隔离公司")
        cls.external_department = Department.objects.create(company=cls.external_company, code="F-D", name="外部业务部")
        cls.people = {}
        users = get_user_model().objects
        for role in Role:
            user = users.create_user(role.value)
            StaffProfile.objects.create(user=user, role=role, company=cls.company, home_department=cls.department,
                                        can_view_rates=role == Role.FINANCE, can_view_person_amounts=role == Role.FINANCE)
            EmployeeAppointment.objects.create(user=user, company=cls.company, department=cls.department,
                                               starts_on=START, is_primary=True)
            cls.people[role] = user
        cls.finance = cls.people[Role.FINANCE]
        cls.member = cls.people[Role.MEMBER]
        cls.admin = users.create_user("forecast-admin", is_superuser=True)
        cls.external_lead = users.create_user("external-lead")
        cls.external_worker = users.create_user("external-worker")
        StaffProfile.objects.create(user=cls.external_worker, role=Role.MEMBER, company=cls.external_company,
                                    home_department=cls.external_department)
        cls.first = cls.make_project("F-001", cls.department, cls.people[Role.LEAD])
        cls.second = cls.make_project("F-002", cls.department, cls.people[Role.LEAD])
        cls.empty = cls.make_project("F-003", cls.other_department, cls.people[Role.LEAD])
        cls.external = cls.make_project("F-999", cls.external_department, cls.external_lead)
        ProjectAssignment.objects.create(project=cls.first, user=cls.member, role=ProjectAssignment.MEMBER,
                                         starts_on=START)
        cls.category = ExpenseCategory.objects.create(company=cls.company, code="FEES", name="交付差旅")
        cls.external_category = ExpenseCategory.objects.create(company=cls.external_company, code="FEES", name="外部差旅")
        cls.rule = AllocationRule.objects.create(department=cls.department, code="POOL", name="成本池",
                                                method=Allocation.CUSTOM, weights={str(cls.first.pk): "1"})
        cls.rule_version = record("allocation_rule", cls.rule, "created", cls.finance, rule_payload(cls.rule))
        cls.old_rate = StaffRate.objects.create(user=cls.member, company=cls.company, starts_on=START,
                                               ends_on=date(2025, 1, 31), hourly_rate="80", created_by=cls.finance)
        cls.new_rate = StaffRate.objects.create(user=cls.member, company=cls.company, starts_on=date(2025, 2, 1),
                                               hourly_rate="125", created_by=cls.finance)
        record_rate(cls.new_rate, cls.member, cls.finance, "created")

    @classmethod
    def make_project(cls, code, department, lead):
        return Project.objects.create(code=code, name=code, department=department.name, company=department.company,
                                      owner_department=department, lead=lead)

    def setUp(self):
        self.client.force_login(self.finance)

    def summary(self, expected=200, **filters):
        response = self.client.get("/api/erp/forecasts/", filters)
        self.assertEqual(response.status_code, expected, response.content)
        return response.json()

    def history(self, project, version=None, expected=200):
        suffix = f"{version}/" if version is not None else ""
        response = self.client.get(f"/api/erp/forecasts/projects/{project.pk}/{suffix}")
        self.assertEqual(response.status_code, expected, response.content)
        return response.json()

    def capture(self, project, cutoff, estimates=None, *, recorded=None, request_id=None, expected=201):
        data = {"cutoff": cutoff.isoformat(), "estimates": estimates if estimates is not None else self.manual(),
                "requestId": str(request_id or uuid4())}
        with at_noon(recorded or cutoff):
            response = self.client.post(f"/api/erp/forecasts/projects/{project.pk}/capture/", data,
                                        content_type="application/json")
        self.assertEqual(response.status_code, expected, response.content)
        return response.json()

    @staticmethod
    def manual(kind_amounts=("0.00", "0.00", "0.00")):
        return [{"kind": kind, "sourceType": "manual_amount", "amount": amount,
                 "source": "测试工作计划", "assumption": "待做交付项已逐项确认。"}
                for kind, amount in zip(("labor", "expense", "allocated"), kind_amounts)]

    def make_entry(self, day, *, approved=True):
        review = Review.APPROVED if approved else Review.PENDING
        return Entry.objects.create(project=self.first, author=self.member, day=day, stage="交付", task="测试",
                                    description="验证实际成本", minutes=120, expense="30.00", expense_category="FEES",
                                    project_review=review, resource_review=review, department_at_occurrence=self.department)

    def post_actual(self, day, posting_day):
        entry = self.make_entry(day)
        with at_noon(posting_day):
            response = self.client.post("/api/erp/actions/post/", {"project": self.first.pk, "id": entry.pk},
                                        content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        return entry

    def test_posted_costs_and_remaining_sources_reconcile_and_stay_frozen(self):
        january = self.post_actual(JAN, JAN)
        self.post_actual(JAN, FEB)  # Occurred by January, posted after its cutoff.
        self.post_actual(FEB, JAN)  # Posted early, occurred after January cutoff.
        for entry in (self.make_entry(JAN), self.make_entry(JAN, approved=False)):
            with at_noon(JAN):
                Cost.objects.create(project=self.first, entry=entry, kind="labor", amount="999.00", occurred_on=JAN)
        for status, amount in (("posted", "40.00"), ("pending", "789.00")):
            batch = Allocation.objects.create(reference=status, department=self.department.name, start=JAN, end=JAN,
                                              amount=amount, status=status, company=self.company)
            with at_noon(JAN):
                Cost.objects.create(project=self.first, allocation=batch, kind="allocated", occurred_on=JAN,
                                    amount=amount, company=self.company)
        Budget.objects.create(project=self.first, amount="39000.00", frozen=True)
        lines = self.manual(("0", "55.25", "18.75"))
        lines[0].update(sourceType="scheduled_hours", person=self.member.pk, hours="3.25", workDate=FEB.isoformat())
        lines[1]["category"] = self.category.pk
        lines[2]["rule"] = self.rule.pk
        count = Cost.objects.count()
        january_snapshot = self.capture(self.first, JAN, lines)
        self.assertEqual((january_snapshot["actual"], january_snapshot["remaining"], january_snapshot["eac"]),
                         ("230.00", "480.25", "710.25"))
        detail = self.history(self.first, 1)
        self.assertEqual([Decimal(row["amount"]) for row in detail["actualSources"]], [160, 30, 40])
        self.assertEqual({row["id"] for row in detail["actualSources"][:2]},
                         set(Cost.objects.filter(entry=january).values_list("pk", flat=True)))
        rated, expense, allocated = detail["estimates"]
        self.assertEqual(Decimal(rated["amount"]), Decimal("406.25"))
        self.assertEqual(rated["rate"]["version"], latest("rate", self.new_rate.pk).pk)
        self.assertEqual(expense["category"]["id"], self.category.pk)
        self.assertEqual(allocated["rule"]["version"], self.rule_version.pk)
        self.assertEqual(detail["recordedBy"], self.finance.username)
        self.new_rate.hourly_rate = "175"
        self.new_rate.save(update_fields=("hourly_rate",))
        self.rule.name = "成本池新名称"
        self.rule.save(update_fields=("name",))
        record("allocation_rule", self.rule, "updated", self.finance, rule_payload(self.rule))
        later = self.capture(self.first, FEB)
        self.assertEqual((later["actual"], later["remaining"], later["eac"]), ("700.00", "0.00", "700.00"))
        self.assertEqual(self.history(self.first, 1), detail)
        self.assertEqual(Cost.objects.count(), count)
        self.assertFalse(FinalAccount.objects.exists())

    def test_period_project_revisions_zero_no_snapshot_and_idempotency(self):
        first = self.capture(self.first, JAN, self.manual((10, 0, 0)))
        self.capture(self.second, JAN)
        request_id = uuid4()
        second = self.capture(self.first, FEB, self.manual((20, 0, 0)), request_id=request_id)
        self.assertEqual(self.capture(self.first, FEB, self.manual((20, 0, 0)), request_id=request_id, expected=200), second)
        self.capture(self.first, FEB, request_id=request_id, expected=409)
        third = self.capture(self.first, FEB, self.manual((30, 0, 0)), recorded=MAR)
        self.capture(self.first, JAN, self.manual((100, 0, 0)), recorded=MAR)
        self.assertEqual(CompletionForecast.objects.count(), 5)
        self.assertEqual(ActionLog.objects.filter(action="capture-forecast").count(), 5)
        self.assertEqual([x["version"] for x in self.history(self.first)["versions"]], [3, 2, 4, 1])
        for query, version, amount, date_range in (
            ({"month": 1}, first["id"], "10.00", (JAN, JAN)),
            ({"month": 2}, second["id"], "20.00", (JAN, FEB)),
            ({}, third["id"], "30.00", (JAN, FEB)),
        ):
            with at_noon(MAR):
                result = self.summary(year=2025, **query)
                self.assertEqual(self.summary(year=2025, **query), result)
            self.assertEqual((result["projectCount"], result["forecastCount"]), (3, 2))
            self.assertEqual((result["firstForecastCutoff"], result["lastForecastCutoff"]),
                             tuple(value.isoformat() for value in date_range))
            self.assertEqual((result["rows"][0]["id"], result["totals"]["eac"]), (version, amount))
        result = self.summary(year=2025, month=1, project=self.second.pk)
        self.assertEqual((result["forecastCount"], result["totals"]["eac"]), (1, "0.00"))
        result = self.summary(year=2025, month=1, department=self.other_department.pk)
        self.assertEqual((result["projectCount"], result["forecastCount"], result["totals"]), (1, 0, None))

    def test_permissions_and_forecast_validation(self):
        self.client.force_login(self.admin)
        self.capture(self.external, JAN)
        self.client.force_login(self.finance)
        self.capture(self.external, JAN, expected=403)
        self.history(self.external, 1, expected=403)
        self.assertEqual(self.summary(project=self.external.pk)["rows"], [])
        self.assertEqual(self.summary(company=self.external_company.pk)["projectCount"], 0)
        self.assertEqual(self.summary(person=self.member.pk, expected=400), {"error": "预计完工成本按项目统计。"})
        self.capture(self.first, FEB, recorded=JAN, expected=422)
        self.capture(self.first, JAN, self.manual()[:2], expected=422)
        manual = self.manual((0, 100, 30))
        manual[1]["category"] = self.external_category.pk
        self.capture(self.first, JAN, manual, expected=422)
        manual[1]["category"] = self.category.pk
        manual[2]["rule"] = self.rule.pk
        self.capture(self.second, JAN, manual, expected=422)
        rated = self.manual()
        rated[0].update(sourceType="scheduled_hours", person=self.external_worker.pk, hours="2", workDate=FEB.isoformat())
        self.capture(self.first, JAN, rated, expected=422)
        rated[0].update(person=self.member.pk, workDate=JAN.isoformat())
        self.capture(self.first, JAN, rated, expected=422)
        rated[0].update(workDate=FEB.isoformat())
        self.capture(self.first, JAN, rated)
        StaffRate.objects.create(user=self.member, company=self.company, starts_on=FEB, hourly_rate="1", created_by=self.finance)
        self.capture(self.first, JAN, rated, expected=422)
        profile = self.finance.erp_profile
        profile.can_view_rates = False
        profile.can_view_person_amounts = False
        profile.save(update_fields=("can_view_rates", "can_view_person_amounts"))
        self.capture(self.first, JAN, rated, expected=403)
        self.assertEqual(self.history(self.first)["people"], [])
        detail = self.history(self.first, 1)
        self.assertTrue(detail["hasRestrictedEstimates"])
        self.assertIsNone(detail["actualSources"])
        self.assertEqual(detail["estimates"], [])
        self.capture(self.first, JAN)
        for role in (Role.MEMBER, Role.RESOURCE, Role.MANAGEMENT):
            self.client.force_login(self.people[role])
            self.summary(expected=403)
            self.history(self.first, expected=403)
            self.capture(self.first, JAN, expected=403)
        # Project leads can view their own projects, save draft forecasts, and see
        # them back in history; finance remains the reviewing/locking role.
        self.client.force_login(self.people[Role.LEAD])
        self.assertGreaterEqual(self.summary()["projectCount"], 2)
        lead_history = self.history(self.second)
        self.assertTrue(lead_history["canCapture"])
        self.assertFalse(lead_history["canReview"])
        draft = self.capture(self.second, JAN)
        self.assertEqual(draft["reviewStatus"], "draft")
        self.assertFalse(any(row["project"] == self.second.pk for row in self.summary()["rows"]))
        self.assertEqual(self.history(self.second, draft["version"])["reviewStatus"], "draft")
        self.client.force_login(self.finance)
        draft_history = self.history(self.second)
        self.assertTrue(next(row for row in draft_history["versions"]
                             if row["version"] == draft["version"])["canReview"])
        response = self.client.post(
            f"/api/erp/forecasts/projects/{self.second.pk}/{draft['version']}/review/",
            {"decision": "approved", "note": "财务复核通过"}, content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["reviewStatus"], "approved")
        self.assertTrue(any(row["project"] == self.second.pk for row in self.summary()["rows"]))
        self.client.logout()
        self.summary(expected=401)

    def test_restricted_finance_receives_no_forecast_amounts_or_differentials(self):
        def rated(amount):
            lines = self.manual((0, 0, 0))
            lines[0].update(sourceType="scheduled_hours", person=self.member.pk, workDate=FEB.isoformat(),
                            hours=str(Decimal(amount) / Decimal(self.new_rate.hourly_rate)))
            return lines

        first = self.capture(self.first, JAN, rated(Decimal("120.00")))
        self.assertEqual(first["eac"], "120.00")
        second = self.capture(self.first, JAN, rated(Decimal("240.00")))
        self.assertEqual(second["eac"], "240.00")
        zero = self.capture(self.second, JAN)
        self.assertEqual(zero["eac"], "0.00")

        profile = self.finance.erp_profile
        profile.can_view_rates = False
        profile.can_view_person_amounts = False
        profile.save(update_fields=("can_view_rates", "can_view_person_amounts"))

        summary = self.summary()
        self.assertEqual(summary["forecastCount"], 2)
        self.assertEqual(summary["totals"], None)
        self.assertTrue(summary["amountsRestricted"])
        self.assertNotIn("totals", summary["rows"][0])
        self.assertTrue(all(row["amountsRestricted"] for row in summary["rows"]))
        for restricted_payload in (summary, self.history(self.first), self.history(self.first, 1),
                                   self.history(self.first, 2), self.history(self.second, 1)):
            rendered = str(restricted_payload)
            self.assertNotIn("120.00", rendered)
            self.assertNotIn("240.00", rendered)
        self.assertEqual(self.history(self.first)["people"], [])
        for snapshot in (first, second):
            version = snapshot["version"]
            item = self.history(self.first, version)
            self.assertTrue(item["amountsRestricted"])
            self.assertNotIn("actual", item)
            self.assertNotIn("remaining", item)
            self.assertNotIn("eac", item)
            self.assertIsNone(item["actualSources"])
            self.assertEqual(item["estimates"], [])

        replay_lines = self.manual((1, 0, 0))
        response = self.client.post(f"/api/erp/forecasts/projects/{self.first.pk}/capture/", {
            "cutoff": JAN.isoformat(), "estimates": replay_lines, "requestId": str(uuid4()),
        }, content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertNotIn("actual", response.json())
        self.assertNotIn("remaining", response.json())
        self.assertNotIn("eac", response.json())
        self.assertNotIn("estimates", response.json())

        replay_zero = self.client.post(f"/api/erp/forecasts/projects/{self.second.pk}/capture/", {
            "cutoff": JAN.isoformat(), "estimates": self.manual(), "requestId": str(uuid4()),
        }, content_type="application/json")
        self.assertEqual(replay_zero.status_code, 201, replay_zero.content)
        self.assertNotIn("actual", replay_zero.json())
        self.assertNotIn("remaining", replay_zero.json())
        self.assertNotIn("eac", replay_zero.json())
        for kind in ("company", "department", "project", "budget", "person", "expense", "allocation", "final"):
            self.assertEqual(self.client.get(f"/api/erp/reports/{kind}/").status_code, 200, kind)

    def test_forecast_rate_and_person_amount_permissions_are_independent(self):
        lines = self.manual()
        lines[0].update(sourceType="scheduled_hours", person=self.member.pk, hours="3.25", workDate=FEB.isoformat())
        saved = self.capture(self.first, JAN, lines)
        url = f"/api/erp/forecasts/projects/{self.first.pk}/{saved['version']}/"
        profile = self.finance.erp_profile

        for can_view_rates, can_view_person_amounts in ((False, False), (True, False)):
            profile.can_view_rates = can_view_rates
            profile.can_view_person_amounts = can_view_person_amounts
            profile.save(update_fields=("can_view_rates", "can_view_person_amounts"))
            payload = self.client.get(url).json()
            self.assertTrue(payload["amountsRestricted"])
            self.assertEqual(payload["estimates"], [])
            self.assertNotIn("hourlyRate", str(payload))

        profile.can_view_rates = False
        profile.can_view_person_amounts = True
        profile.save(update_fields=("can_view_rates", "can_view_person_amounts"))
        without_rate = self.client.get(url).json()
        labor = without_rate["estimates"][0]
        self.assertEqual(without_rate["eac"], "406.25")
        self.assertTrue(without_rate["hasRestrictedRate"])
        self.assertEqual(labor["amount"], "406.25")
        self.assertNotIn("hours", labor)
        self.assertNotIn("rate", labor)
        self.assertNotIn("hourlyRate", str(without_rate))
        self.assertNotIn("3.25", str(without_rate))

        profile.can_view_rates = True
        profile.can_view_person_amounts = True
        profile.save(update_fields=("can_view_rates", "can_view_person_amounts"))
        with_rate = self.client.get(url).json()
        self.assertFalse(with_rate["hasRestrictedRate"])
        self.assertEqual(with_rate["estimates"][0]["hours"], "3.25")
        self.assertEqual(with_rate["estimates"][0]["rate"]["hourlyRate"], "125.0000")

    def test_finance_forecasts_are_controlled_until_0013_storage_exists(self):
        introspection = connection.introspection
        tables = [table for table in introspection.table_names() if table != CompletionForecast._meta.db_table]
        with patch.object(introspection, "table_names", return_value=tables):
            summary = self.client.get("/api/erp/forecasts/")
            history = self.client.get(f"/api/erp/forecasts/projects/{self.first.pk}/")
            detail = self.client.get(f"/api/erp/forecasts/projects/{self.first.pk}/1/")
            capture = self.client.post(f"/api/erp/forecasts/projects/{self.first.pk}/capture/", {},
                                       content_type="application/json")
            report = self.client.get("/api/erp/reports/project/")
        for response in (summary, history, detail, capture):
            self.assertEqual(response.status_code, 503, response.content)
            self.assertEqual(response.json(), {"error": "预计完工成本数据库结构尚未就绪，请联系管理员完成已批准的数据库升级。",
                                               "code": "forecast_storage_unavailable"})
        self.assertEqual(report.status_code, 200)

    def test_closed_projects_and_immutable_snapshots(self):
        saved = self.capture(self.first, JAN)
        snapshot = CompletionForecast.objects.get(pk=saved["id"])
        with self.assertRaises(ValueError):
            snapshot.save()
        with self.assertRaises(ValueError):
            CompletionForecast.objects.filter(pk=snapshot.pk).update(actual_amount=990)
        with self.assertRaises(ValueError):
            snapshot.delete()
        if connection.vendor == "sqlite":
            for statement in ("UPDATE operations_completionforecast SET version = 42 WHERE id = %s",
                              "DELETE FROM operations_completionforecast WHERE id = %s"):
                with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
                    cursor.execute(statement, [snapshot.pk])
        budget = Budget.objects.create(project=self.first, amount="100.00", frozen=True)
        FinalAccount.objects.create(project=self.first, budget=budget, amount="75.00")
        self.capture(self.first, FEB, expected=409)
        self.assertFalse(self.history(self.first)["canCapture"])
        self.assertEqual(self.history(self.first, 1)["eac"], "0.00")
