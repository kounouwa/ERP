import unittest
from datetime import date, timedelta
from decimal import Decimal

from werkzeug.datastructures import MultiDict

from src.erp import create_app, db
from src.erp.models import ApprovalEvent, Rate, TimeEntry, Week


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite://"})
        result = self.app.test_cli_runner().invoke(args=["init-demo"])
        self.assertEqual(result.exit_code, 0, result.output)

    def client(self, user):
        client = self.app.test_client()
        self.assertEqual(client.get("/login").status_code, 200)
        response = self.post(client, "/login", account=user, password=f"{user}-demo")
        self.assertEqual(response.status_code, 303)
        self.assertEqual(client.get("/").status_code, 200)
        return client

    def post(self, client, path, **data):
        with client.session_transaction() as session:
            data["csrf_token"] = session["csrf_token"]
        return client.post(path, data=MultiDict(data))

    def page(self, client):
        return client.get("/").get_data(as_text=True)

    def revision(self):
        with self.app.app_context():
            return db.session.get(Week, 1).revision

    def submit(self, client, hours=("6", "1", "1"), reason=""):
        return self.post(client, "/weeks", task=["1", "2", "training"],
                         work_date=["2026-06-30", "2026-07-01", "2026-07-01"],
                         hours=list(hours), note=["A 开发", "B 测试", "培训"],
                         overtime_reason=reason)

    def assert_totals(self, finance, a, b):
        page = self.page(finance)
        self.assertIn(f'data-actual="DEMO-A">{a} 元', page)
        self.assertIn(f'data-actual="DEMO-B">{b} 元', page)

    def test_approvals_return_and_rate_boundary(self):
        member = self.client("member")
        a, b = self.client("manager-a"), self.client("manager-b")
        admin, finance = self.client("department"), self.client("finance")
        self.submit(member)
        self.assert_totals(finance, "0.00", "0.00")
        self.assertNotIn("B 测试", self.page(a))
        self.assertNotIn("data-actual", self.page(member))
        self.post(admin, "/weeks/1/approve/admin", revision=self.revision())
        self.post(a, "/entries/1/review", action="approve", revision=self.revision())
        self.assert_totals(finance, "0.00", "0.00")
        self.post(b, "/entries/2/review", action="return", revision=self.revision(), reason="补验收依据")
        self.post(b, "/entries/2/review", action="approve", revision=self.revision())
        self.assertIn("只有待审工时可以审核", self.page(b))
        self.assertIn("补验收依据", self.page(member))
        self.post(member, "/entries/2/resubmit", revision=self.revision(),
                  task="2", work_date="2026-07-01", hours="2", note="已补依据")
        self.assertIn("补验收依据", member.get("/weeks/1/history").get_data(as_text=True))
        self.assertIn("已补依据", member.get("/weeks/1/history").get_data(as_text=True))
        with self.app.app_context():
            self.assertEqual(db.session.get(TimeEntry, 1).project_status, "approved")
        self.post(b, "/entries/2/review", action="approve", revision=self.revision())
        self.assert_totals(finance, "0.00", "0.00")
        self.post(admin, "/weeks/1/approve/admin", revision=self.revision())
        self.assert_totals(finance, "600.00", "240.00")
        with self.app.app_context():
            training = db.session.get(TimeEntry, 3)
            self.assertEqual(training.rate_version, "DEMO-2026-2")
            self.assertEqual(training.cost, Decimal("120.00"))

    def test_self_and_other_project_cannot_review(self):
        owner = self.client("manager-a")
        self.submit(owner)
        self.assertEqual(self.app.test_client().post("/entries/1/review").status_code, 400)
        revision = self.revision()
        for actor in (owner, self.client("manager-b")):
            self.post(actor, "/entries/1/review", revision=revision, action="approve", role="delegate")
            self.assertIn("没有分派给你", self.page(actor))
        with self.app.app_context():
            entry = db.session.get(TimeEntry, 1)
            self.assertEqual(entry.reviewer_id, "delegate")
            self.assertEqual(entry.project_status, "pending")
        delegate = self.client("delegate")
        self.post(delegate, "/entries/1/review", revision=revision, action="approve")
        self.assertIn("项目线已处理", self.page(delegate))
        self.post(delegate, "/entries/1/review", revision=revision, action="return", reason="过期操作")
        self.assertIn("周报已更新", self.page(delegate))

    def test_invalid_and_split_overtime_hours(self):
        member = self.client("member")
        for hours in (("NaN", "1", "1"), ("6", "8", "1")):
            with self.subTest(hours=hours):
                self.submit(member, hours)
                with self.app.app_context():
                    self.assertEqual(db.session.scalar(db.select(db.func.count(Week.id))), 0)
        self.submit(member, ("6", "8", "1"), "试运行支援")
        for account, path, data in (
            ("manager-a", "/entries/1/review", {"action": "approve"}),
            ("manager-b", "/entries/2/review", {"action": "approve"}),
            ("department", "/weeks/1/approve/admin", {}),
        ):
            self.post(self.client(account), path, revision=self.revision(), **data)
        finance = self.client("finance")
        self.assert_totals(finance, "0.00", "0.00")
        revision = self.revision()
        self.post(self.client("manager-b"), "/weeks/1/approve/overtime", revision=revision)
        self.assertEqual(self.revision(), revision)
        self.post(self.client("delegate"), "/weeks/1/approve/overtime", revision=self.revision())
        self.assert_totals(finance, "600.00", "960.00")

    def test_missing_or_overlapping_rate_preserves_draft(self):
        member = self.client("member")
        with self.app.app_context():
            db.session.add(Rate(version="overlap", starts=date(2026, 1, 1),
                                ends=date(2026, 1, 1), hourly=Decimal("100")))
            db.session.commit()
        for work_date in ("2025-12-29", "2026-01-01"):
            with self.subTest(work_date=work_date):
                response = self.post(member, "/weeks", task="training", work_date=work_date,
                                     hours="1", note="内部培训")
                self.assertEqual(response.status_code, 422)
                body = response.get_data(as_text=True)
                self.assertIn(f"{work_date} 的演示费率缺失或重叠", body)
                self.assertIn('value="内部培训"', body)
                with self.app.app_context():
                    self.assertIsNone(db.session.get(Week, 1))
        response = self.post(member, "/weeks", task="training", work_date="2026-01-02",
                             hours="1", note="内部培训")
        self.assertEqual(response.status_code, 303)
        self.assertIn("内部培训", self.page(member))

    def test_department_returns_training_week_and_only_owner_can_resubmit(self):
        member, admin = self.client("member"), self.client("department")
        outsider = self.client("manager-b")
        self.post(member, "/weeks", task="training", work_date="2026-07-01", hours="1", note="培训")
        revision = self.revision()
        self.post(outsider, "/weeks/1/approve/admin", revision=revision)
        self.assertEqual(outsider.get("/weeks/1/history").status_code, 403)
        self.assertEqual(member.get(f"/weeks/{2**63}/history").status_code, 404)
        self.assertEqual(self.revision(), revision)
        self.post(admin, "/weeks/1/return", revision=revision, reason="核对培训时长")
        revision = self.revision()
        self.post(outsider, "/weeks/1/resubmit", revision=revision,
                  task="training", work_date="2026-07-01", hours="2", note="更正")
        self.assertEqual(self.revision(), revision)
        with self.app.app_context():
            self.assertIsNone(db.session.get(TimeEntry, 1).cost)
            self.assertEqual(db.session.scalar(db.select(db.func.count(ApprovalEvent.id))), 2)
        history = member.get("/weeks/1/history").get_data(as_text=True)
        self.assertIn("核对培训时长", history)
        self.post(member, "/weeks/1/resubmit", revision=revision,
                  task="training", work_date="2026-07-01", hours="2", note="时长已核对")
        self.post(admin, "/weeks/1/approve/admin", revision=self.revision())
        with self.app.app_context():
            entry = db.session.get(TimeEntry, 1)
            self.assertEqual(entry.project_status, "exempt")
            self.assertEqual(entry.cost, Decimal("240.00"))

    def test_corrected_task_and_date_are_reassigned_before_costing(self):
        member, a, b = (self.client(account) for account in ("member", "manager-a", "manager-b"))
        admin, finance = self.client("department"), self.client("finance")
        self.post(member, "/weeks", task="1", work_date="2026-06-30", hours="2", note="开发")
        self.post(a, "/entries/1/review", action="return", revision=self.revision(), reason="项目选错")
        with self.app.app_context():
            monday = date(2026, 7, 6)
            db.session.add_all([
                Week(owner_id="member", admin_id="department", monday=monday + timedelta(weeks=index))
                for index in range(20)
            ])
            db.session.commit()
        self.assertNotIn('action="/entries/1/resubmit"', self.page(member))
        self.assertIn('action="/entries/1/resubmit"', member.get("/?offset=20").get_data(as_text=True))
        attempted = {"task": "2", "hours": "2", "note": "已更正项目"}
        response = self.post(member, "/entries/1/resubmit", **attempted,
                             revision=self.revision(), work_date="2026-07-06")
        self.assertEqual(response.status_code, 422)
        self.assertIn('value="已更正项目"', response.get_data(as_text=True))
        with self.app.app_context():
            self.assertEqual(db.session.get(TimeEntry, 1).task_id, 1)
        self.post(member, "/entries/1/resubmit", **attempted,
                  revision=self.revision(), work_date="2026-07-01")
        self.assertNotIn("已更正项目", self.page(a))
        self.post(b, "/entries/1/review", action="approve", revision=self.revision())
        self.assert_totals(finance, "0.00", "0.00")
        self.post(admin, "/weeks/1/approve/admin", revision=self.revision())
        self.assert_totals(finance, "0.00", "240.00")
        self.assertIn("DEMO-A", member.get("/weeks/1/history").get_data(as_text=True))
