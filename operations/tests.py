from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.db import DatabaseError, connection, transaction
from django.urls import reverse
from django.utils import timezone

from .models import ActionLog, Cost, Entry, FinalAccount, FinancialVersion, Project, Role, StaffProfile


class ChineseAdminTest(TestCase):
    def test_admin_navigation_forms_and_permissions_are_localized(self):
        self.client.force_login(get_user_model().objects.create_superuser("locale-admin"))
        index = self.client.get(reverse("admin:index"), HTTP_ACCEPT_LANGUAGE="en-US")
        for label in ("项目财务管理后台", "项目分派", "人员角色", "联系表单"):
            self.assertContains(index, label)
        project = self.client.get(reverse("admin:operations_project_add"))
        for label in ("项目编号", "归属部门", "项目负责人", "项目线代理审核人", "项目成员"):
            self.assertContains(project, label)
        permissions = self.client.get(reverse("admin:auth_group_add"))
        self.assertContains(permissions, "查看项目分派")
        self.assertContains(permissions, "修改联系表单")
        self.assertNotContains(permissions, "Can view")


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
        token = client.get("/api/csrf/").json()["csrfToken"]
        payload["role"] = "admin"
        result = client.post("/api/erp/session/", payload, content_type="application/json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(result.status_code, 403)
        get_user_model().objects.create_superuser("system-admin", password="Separate@09812")
        payload.update(username="system-admin", password="Separate@09812")
        with override_settings(ERP_LAN_MODE=True):
            result = client.post("/api/erp/session/", payload, content_type="application/json", HTTP_X_CSRFTOKEN=token)
            self.assertEqual(result.status_code, 400)
        result = client.post("/api/erp/session/", payload, content_type="application/json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(result.json()["account"]["role"], "admin")
        self.assertEqual(client.get(reverse("admin:index")).status_code, 200)
        self.assertEqual(len(client.get("/api/erp/ledger/").json()["projects"]), 2)
        with override_settings(ERP_LAN_MODE=True):
            self.assertEqual(client.get("/api/erp/ledger/").status_code, 403)
        token = client.get("/api/csrf/").json()["csrfToken"]
        client.post("/api/erp/logout/", {}, content_type="application/json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(client.get("/api/erp/ledger/").status_code, 401)

    def test_superuser_can_operate_across_roles_with_independent_reviews(self):
        admin = get_user_model().objects.create_superuser("workflow-admin")
        self.clients["admin"] = Client()
        self.clients["admin"].force_login(admin)
        budget = self.action("admin", "budget", amount="1000", note="试点")["id"]
        self.action("admin", "freeze", id=budget)
        entry = self.entry()
        self.action("admin", "coordinate", id=entry, note="跨部门协调")
        self.action("admin", "review", id=entry, line="project_review", decision="approved")
        self.action("admin", "review", 403, id=entry, line="resource_review", decision="approved")
        self.action(Role.RESOURCE, "review", id=entry, decision="approved")
        self.action("admin", "post", id=entry, rate="100")
        self.action("admin", "close")
        self.assertEqual(self.ledger("admin")["summary"][0]["cost"], "210")
        self.assertEqual(ActionLog.objects.get(action="post").actor, admin)
        self.action("admin", "budget", 409, amount="1000", note="已关闭")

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
        versions = list(FinancialVersion.objects.filter(kind="entry", source_id=item).order_by("number"))
        self.assertEqual(versions[0].payload["task"], "交付任务")
        self.assertEqual(versions[-1].payload["task"], "报表")
        self.assertEqual(versions[-1].payload["approved_version_id"], versions[-2].pk)
        self.assertEqual(Decimal(versions[-1].payload["rate"]), Decimal("100"))
        allocation = FinancialVersion.objects.get(kind="allocation")
        self.assertEqual(allocation.payload["inputs"][0]["version_id"], versions[-1].pk)
        self.assertEqual(Decimal(allocation.payload["beneficiaries"][0]["amount"]), Decimal("33.33"))
        final = FinancialVersion.objects.get(kind="final")
        self.assertTrue(FinancialVersion.objects.get(pk=final.payload["budget_version_id"]).payload["frozen"])
        self.assertEqual(len(final.payload["costs"]), 3)
        self.assertTrue(all(row["version_id"] for row in final.payload["costs"]))
        self.project.name = "后来改名"
        self.project.save(update_fields=["name"])
        self.assertEqual(FinancialVersion.objects.get(pk=final.pk).payload["project"]["name"], "测试项目")
        member = self.clients[Role.MEMBER].get(f"/api/erp/history/entry/{item}/").json()["versions"]
        self.assertNotIn("rate", member[0]["payload"])
        self.assertEqual(self.clients[Role.MANAGEMENT].get(f"/api/erp/history/entry/{item}/").status_code, 403)
        with self.assertRaises(ValueError):
            FinancialVersion.objects.filter(pk=final.pk).update(number=99)
        if connection.vendor == "sqlite":
            with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("DELETE FROM operations_financialversion WHERE id = %s", [final.pk])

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
