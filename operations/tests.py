from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from .models import ActionLog, Cost, Entry, FinalAccount, Project, Role, StaffProfile


class RoleFlowTest(TestCase):
    def setUp(self):
        self.users = {}
        self.clients = {}
        for role in Role:
            user = get_user_model().objects.create_user(role.value, password=f"Pilot@{role.value}-041215")
            StaffProfile.objects.create(user=user, role=role, department="交付")
            self.users[role] = user
            self.clients[role] = Client()
            self.clients[role].force_login(user)
        self.project = Project.objects.create(code="T-01", name="测试项目", department="交付",
                                              lead=self.users[Role.LEAD])
        self.project.members.add(self.users[Role.MEMBER])
        self.other = Project.objects.create(code="T-02", name="其他项目", department="另一个部门",
                                            lead=self.users[Role.FINANCE])

    def action(self, role, action, code=200, project=None, **data):
        result = self.clients[role].post(f"/api/erp/actions/{action}/",
            {"project": project if project is not None else self.project.pk, **data}, content_type="application/json")
        self.assertEqual(result.status_code, code, result.content)
        return result.json()

    def ledger(self, role):
        return self.clients[role].get("/api/erp/ledger/").json()

    def entry(self, role=Role.MEMBER, **overrides):
        return self.action(role, "entry", **({"day": timezone.localdate().isoformat(), "stage": "开发",
            "task": "交付任务", "description": "单位测试", "minutes": 120, "expense": "10.00"} | overrides))["id"]

    def test_session_checks_csrf_and_role_and_protects_existing_superuser(self):
        client = Client(enforce_csrf_checks=True)
        payload = {"username": "member", "password": "Pilot@member-041215", "role": "lead"}
        self.assertEqual(client.get("/api/erp/ledger/").status_code, 401)
        self.assertEqual(client.post("/api/erp/session/", payload, content_type="application/json").status_code, 403)
        token = client.get("/api/csrf/").json()["csrfToken"]
        result = client.post("/api/erp/session/", payload, content_type="application/json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(result.status_code, 403)
        payload["role"] = "member"
        result = client.post("/api/erp/session/", payload, content_type="application/json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(result.json()["account"]["role"], "member")
        root = get_user_model().objects.create_superuser("system-admin", password="Separate@09812")
        client.force_login(root)
        self.assertTrue(client.get(reverse("admin:index")).status_code == 200)
        self.assertEqual(client.get("/api/erp/ledger/").status_code, 403)

    def test_budget_to_final_account_and_role_data_isolation(self):
        self.action(Role.MEMBER, "budget", 403, amount="1000", note="越权")
        self.action(Role.LEAD, "budget", 403, project=self.other.pk, amount="1000", note="越权")
        budget = self.action(Role.LEAD, "budget", amount="1000", note="试点冻结预算")["id"]
        self.action(Role.FINANCE, "freeze", id=budget)
        item = self.entry()
        self.action(Role.FINANCE, "post", 409, id=item, rate="100")
        self.action(Role.LEAD, "review", id=item, decision="approved")
        self.action(Role.RESOURCE, "review", id=item, decision="returned", note="请补充工作内容")
        self.action(Role.FINANCE, "close", 409)
        self.action(Role.MEMBER, "revise", id=item, day=timezone.localdate().isoformat(),
                    stage="开发", task="报表", description="已补充说明", minutes=120, expense="10.00")
        self.assertEqual(Entry.objects.get(pk=item).project_review, "pending")
        self.action(Role.RESOURCE, "coordinate", id=item, note="下周安排交接")
        self.action(Role.RESOURCE, "review", id=item, decision="approved")
        self.action(Role.LEAD, "review", id=item, decision="approved")
        self.action(Role.FINANCE, "post", id=item, rate="100")
        self.action(Role.FINANCE, "post", 409, id=item, rate="100")
        params = {"reference": "A-01", "department": "交付", "start": "2020-01-01",
                  "end": timezone.localdate().isoformat(), "amount": "33.33"}
        self.assertEqual(self.action(Role.FINANCE, "allocate", **params)["status"], "posted")
        self.action(Role.FINANCE, "allocate", 409, **params)
        self.action(Role.FINANCE, "close")
        account = FinalAccount.objects.get(project=self.project)
        self.assertEqual(account.amount, Decimal("243.33"))
        self.action(Role.MEMBER, "entry", 409)
        self.assertNotIn("costs", self.ledger(Role.MEMBER)["projects"][0])
        self.assertEqual(len(self.ledger(Role.MEMBER)["projects"]), 1)
        self.assertEqual(len(self.ledger(Role.RESOURCE)["projects"]), 1)
        result = self.ledger(Role.MANAGEMENT)
        self.assertEqual(set(result), {"summary"})
        self.assertEqual(result["summary"][0]["variance"], "-756.67")
        self.assertEqual(Cost.objects.count(), 3)
        self.assertEqual(ActionLog.objects.filter(action="post").count(), 1)

    def test_leads_cannot_self_review_and_zero_weights_remain_pending(self):
        second = get_user_model().objects.create_user("alternate")
        StaffProfile.objects.create(user=second, role=Role.LEAD, department="交付")
        self.project.alternate = second
        self.project.save(update_fields=["alternate"])
        item = self.entry(Role.LEAD)
        self.action(Role.LEAD, "review", 403, id=item, decision="approved")
        client = Client()
        client.force_login(second)
        response = client.post("/api/erp/actions/review/", {"project": self.project.pk, "id": item,
                               "decision": "approved"}, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        response = self.action(Role.FINANCE, "allocate", reference="A-pending", department="交付",
                               start="2020-01-01", end=date.today().isoformat(), amount="33.33")
        self.assertEqual(response["status"], "pending")
        self.assertFalse(Cost.objects.exists())
