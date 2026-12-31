from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.utils import timezone

from operations.models import ActionLog, Project, ProjectMilestone, Role, StaffProfile

from .models import (
    DeliveryTask, FlowNode, Iteration, Notification, ProjectProfile, Requirement, Story, SystemVersion,
    Topic, WorkSystem, WorkflowTemplate,
)


class DeliveryApiTest(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser("delivery-admin", "a@example.com", "x")
        self.lead = User.objects.create_user("pms-lead", first_name="项目负责人")
        self.member = User.objects.create_user("pms-member", first_name="项目成员")
        self.other = User.objects.create_user("pms-other", first_name="其他成员")
        for user, role in ((self.lead, Role.LEAD), (self.member, Role.MEMBER), (self.other, Role.MEMBER)):
            StaffProfile.objects.create(user=user, role=role)
        self.project = Project.objects.create(code="PRJ-9001", name="研发交付试点", project_type="delivery",
                                              department="研发中心", lead=self.lead)
        self.project.members.add(self.member)
        self.other_project = Project.objects.create(code="PRJ-9002", name="未参与项目", project_type="platform",
                                                    department="其他部门", lead=self.other)
        self.client = Client()

    def login(self, user):
        self.client.force_login(user)

    def post(self, path, data, **extra):
        return self.client.post("/api/erp/delivery/" + path, data, content_type="application/json", **extra)

    def test_seeded_templates(self):
        self.assertEqual(WorkflowTemplate.objects.count(), 4)
        expected = {"requirement": 8, "project": 9, "topic": 3, "story": 7}
        for kind, count in expected.items():
            template = WorkflowTemplate.objects.get(kind=kind, is_default=True)
            self.assertEqual(template.status, "published")
            self.assertEqual(template.stages.count(), count)
        self.assertEqual(self.client.get("/api/erp/delivery/requirements/").status_code, 401)

    def test_delivery_module_and_menus_are_superuser_only(self):
        menus = ("workbench", "portfolio", "requirements", "topics", "stories", "iterations",
                 "system-versions", "workflow-templates", "delivery-audit")
        endpoints = ("overview/", "options/", "portfolio/", "requirements/", "topics/",
                     "stories/", "iterations/", "systems/", "tasks/", "notifications/",
                     "activity/", "templates/")
        for user in (self.lead, self.member, self.other):
            self.login(user)
            account = self.client.get("/api/erp/session/").json()["account"]
            self.assertIsNotNone(account)
            for menu in menus:
                self.assertNotIn(menu, account["menus"])
            for path in endpoints:
                self.assertEqual(self.client.get("/api/erp/delivery/" + path).status_code, 403, path)
            self.assertEqual(self.post("requirements/", {"title": "越权"}).status_code, 403)
        self.login(self.admin)
        account = self.client.get("/api/erp/session/").json()["account"]
        for menu in menus:
            self.assertIn(menu, account["menus"])
        for path in endpoints:
            self.assertEqual(self.client.get("/api/erp/delivery/" + path).status_code, 200, path)

    def test_requirement_flow_and_permissions(self):
        self.login(self.lead)
        self.assertEqual(self.post("requirements/", {"title": "非管理员"}).status_code, 403)
        self.login(self.admin)
        response = self.post("requirements/", {"title": "统一需求入口", "description": "从需求到交付闭环",
                                               "priority": "high", "background": "现状分散",
                                               "acceptance": "可追踪", "ownerId": self.member.pk,
                                               "projectId": self.project.pk})
        self.assertEqual(response.status_code, 201, response.content)
        item = response.json()["item"]
        self.assertEqual(item["kind"], "requirement")
        self.assertEqual(len(item["nodes"]), 8)
        self.assertEqual(item["progress"]["percent"], 0)
        self.assertEqual(item["nodes"][0]["status"], "in_progress")
        self.assertEqual(item["owner"]["id"], self.member.pk)
        self.assertEqual(item["project"]["id"], self.project.pk)
        rid = item["id"]
        node = item["nodes"][2]
        # Non-superusers cannot use the R&D management endpoints, even for their own items.
        self.login(self.member)
        self.assertEqual(self.client.get(f"/api/erp/delivery/requirements/{rid}/").status_code, 403)
        response = self.post(f"requirements/{rid}/", {"title": "被越权修改"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.post(f"nodes/{node['id']}/complete/", {}).status_code, 403)
        self.login(self.admin)
        response = self.post(f"requirements/{rid}/", {"title": "统一需求与迭代交付", "priority": "urgent"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["item"]["title"], "统一需求与迭代交付")
        # The nodes are real persisted records and follow the template order.
        self.assertEqual(FlowNode.objects.filter(target_type="requirement", target_id=rid).count(), 8)
        node = item["nodes"][0]
        response = self.post(f"nodes/{node['id']}/complete/", {})
        self.assertEqual(response.status_code, 200, response.content)
        detail = response.json()["item"]
        self.assertEqual(detail["nodes"][0]["status"], "completed")
        self.assertEqual(detail["nodes"][1]["status"], "in_progress")
        self.assertEqual(detail["progress"]["currentNode"]["position"], 2)
        # require_output blocks completion until evidence exists
        third = detail["nodes"][2]
        self.post(f"nodes/{detail['nodes'][1]['id']}/complete/", {})
        response = self.post(f"nodes/{third['id']}/complete/", {})
        self.assertEqual(response.status_code, 422)
        response = self.post(f"nodes/{third['id']}/update/", {"notes": "已和提出方确认验收标准", "ownerId": self.member.pk,
                                                               "startDate": "2026-12-25", "endDate": "2026-12-30"})
        self.assertEqual(response.status_code, 200, response.content)
        third = next(n for n in response.json()["item"]["nodes"] if n["id"] == third["id"])
        self.assertEqual(third["owner"]["id"], self.member.pk)
        self.assertEqual(third["notes"], "已和提出方确认验收标准")
        response = self.post(f"nodes/{third['id']}/complete/", {})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["item"]["nodes"][3]["status"], "in_progress")
        # Returning records a reason and resets later nodes.
        fourth = response.json()["item"]["nodes"][3]
        response = self.post(f"nodes/{fourth['id']}/return/", {"notes": "缺少影响范围分析"})
        self.assertEqual(response.status_code, 200, response.content)
        detail = response.json()["item"]
        self.assertEqual(detail["nodes"][3]["status"], "returned")
        self.assertTrue(detail["nodes"][3]["notes"])
        self.assertTrue(all(n["status"] == "pending" for n in detail["nodes"][4:]))
        # Comments are stored and notify the owner; @username mentions work as well.
        response = self.post("comments/", {"targetType": "requirement", "targetId": rid,
                                           "body": "请 @pms-member 补充上线验证方案"})
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(Notification.objects.filter(recipient=self.member, kind="comment").exists())
        detail = self.client.get(f"/api/erp/delivery/requirements/{rid}/").json()["item"]
        self.assertEqual(len(detail["comments"]), 1)
        self.assertGreaterEqual(len(detail["activity"]), 3)

    def test_project_portfolio_progress_and_scope(self):
        self.login(self.admin)
        response = self.client.get("/api/erp/delivery/portfolio/")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["summary"]["total"], 2)
        projects = {row["id"]: row for row in payload["projects"]}
        self.assertEqual(set(projects), {self.project.pk, self.other_project.pk})
        self.assertEqual(projects[self.project.pk]["progress"]["total"], 9)
        self.assertEqual(payload["summary"]["byHealth"]["unknown"], 2)
        self.assertTrue(all(row["health"] == "unknown" for row in payload["projects"]))
        self.assertTrue(ProjectProfile.objects.filter(project=self.project).exists())
        # The superuser can maintain every visible delivery profile.
        pid = self.project.pk
        response = self.post(f"portfolio/{pid}/", {"grade": "A", "health": "amber", "priority": "high",
                                                   "businessLine": "研发平台", "deliveryStatus": "in_progress"})
        self.assertEqual(response.status_code, 200, response.content)
        project = response.json()["project"]
        self.assertEqual(project["grade"], "A")
        self.assertEqual(project["health"], "amber")
        self.assertEqual(project["businessLine"], "研发平台")
        self.assertNotIn("contractAmount", project)
        # Completing the entire project flow marks the delivery profile complete.
        detail = response.json()["project"]
        for node in detail["nodes"]:
            payload = {"notes": "节点成果已提交"} if node["requireOutput"] else {}
            result = self.post(f"nodes/{node['id']}/complete/", payload)
            self.assertEqual(result.status_code, 200, result.content)
        profile = ProjectProfile.objects.get(project=self.project)
        self.assertEqual(profile.delivery_status, "completed")
        # Project milestones are exposed on the detail without financial fields.
        ProjectMilestone.objects.create(project=self.project, name="MVP 验收", due_on=timezone.localdate() + timedelta(days=5))
        detail = self.client.get(f"/api/erp/delivery/portfolio/{pid}/").json()["project"]
        self.assertEqual(detail["milestones"][0]["name"], "MVP 验收")
        self.assertFalse(any("amount" in row for row in detail["milestones"]))
        self.assertNotIn("contract_amount", detail)

    def test_story_topic_iteration_and_version_chain(self):
        self.login(self.lead)
        self.assertEqual(self.post("iterations/", {"name": "非管理员"}).status_code, 403)
        self.login(self.admin)
        system = WorkSystem.objects.create(name="企业协作平台", owner=self.lead)
        response = self.post(f"systems/{system.pk}/versions/", {"name": "v1.0", "status": "developing",
                                                                "changeLog": "首个迭代闭环"})
        self.assertEqual(response.status_code, 201, response.content)
        version = response.json()["system"]["versions"][0]
        requirement = self.post("requirements/", {"title": "需求澄清选择所属系统", "systemId": system.pk}).json()["item"]
        topic = self.post("topics/", {"title": "竞品调研", "systemId": system.pk, "projectId": self.project.pk,
                                       "researchGoal": "比较交付闭环"}).json()["item"]
        response = self.post("stories/", {"title": "写出第一张故事卡", "topicId": topic["id"],
                                          "requirementId": requirement["id"], "systemId": system.pk,
                                          "acceptance": "验收通过"})
        self.assertEqual(response.status_code, 201, response.content)
        story = response.json()["item"]
        self.assertEqual(story["requirement"]["id"], requirement["id"])
        response = self.post("iterations/", {"name": "第一迭代：需求闭环", "goal": "跑通主流程",
                                             "status": "planned", "ownerId": self.member.pk,
                                             "projectId": self.project.pk, "versionId": version["id"],
                                             "startDate": "2026-12-25", "endDate": "2027-01-05",
                                             "storyIds": [story["id"]]})
        self.assertEqual(response.status_code, 201, response.content)
        iteration = response.json()["iteration"]
        self.assertEqual(iteration["system"]["id"], system.pk)
        self.assertEqual(iteration["version"]["name"], "v1.0")
        self.assertEqual(iteration["storyTotal"], 1)
        self.assertEqual(iteration["stories"][0]["title"], "写出第一张故事卡")
        story_obj = Story.objects.get(pk=story["id"])
        self.assertEqual(story_obj.iteration_id, iteration["id"])
        self.assertEqual(story_obj.system_id, system.pk)
        # Assign the story to a different iteration via iteration update.
        response = self.post("iterations/", {"name": "第二迭代", "systemId": system.pk})
        second = response.json()["iteration"]
        self.assertEqual(self.post(f"iterations/{second['id']}/", {"storyIds": [story["id"]]}).status_code, 200)
        self.assertEqual(self.client.get(f"/api/erp/delivery/stories/{story['id']}/").json()["item"]["iteration"]["id"],
                         second["id"])
        # Every R&D management endpoint is superuser-only.
        self.login(self.member)
        self.assertEqual(self.post(f"iterations/{iteration['id']}/", {"status": "active"}).status_code, 403)
        self.login(self.admin)
        self.assertEqual(self.post(f"iterations/{iteration['id']}/", {"status": "active"}).status_code, 200)
        # Releasing a version updates its status and exposes linked iterations.
        response = self.post(f"versions/{version['id']}/", {"status": "released", "releaseDate": "2027-01-05"})
        self.assertEqual(response.status_code, 200, response.content)
        released = response.json()["version"]
        self.assertEqual(released["status"], "released")
        self.assertEqual(released["releaseDate"], "2027-01-05")
        systems = self.client.get("/api/erp/delivery/systems/").json()["systems"]
        self.assertEqual(systems[0]["versions"][0]["name"], "v1.0")
        # Deleting a version leaves the iteration in place and clears only its version link.
        self.assertEqual(self.post(f"versions/{version['id']}/", {"action": "delete"}).status_code, 200)
        self.assertFalse(SystemVersion.objects.filter(pk=version["id"]).exists())
        self.assertTrue(Iteration.objects.filter(pk=iteration["id"], version__isnull=True).exists())
        # Admin can delete an iteration; stories survive without the iteration link.
        self.login(self.admin)
        self.assertEqual(self.post(f"iterations/{second['id']}/", {"action": "delete"}).status_code, 200)
        self.assertTrue(Story.objects.filter(pk=story["id"], iteration__isnull=True).exists())
        self.assertEqual(self.post(f"iterations/{iteration['id']}/", {"action": "delete"}).status_code, 200)

    def test_tasks_workbench_notifications_and_search(self):
        self.login(self.member)
        self.assertEqual(self.client.get("/api/erp/delivery/overview/").status_code, 403)
        self.login(self.admin)
        today = timezone.localdate()
        response = self.post("tasks/", {"title": "整理业务目标与交付范围", "priority": "high",
                                        "ownerId": self.member.pk, "targetType": "project",
                                        "targetId": self.project.pk, "dueDate": str(today - timedelta(days=1))})
        self.assertEqual(response.status_code, 201, response.content)
        task = response.json()["task"]
        self.assertTrue(task["overdue"])
        self.assertEqual(task["target"]["title"], self.project.name)
        self.post("tasks/", {"title": "完成干系人访谈", "targetType": "project", "targetId": self.project.pk,
                             "status": "in_progress", "dueDate": str(today + timedelta(days=2))})
        self.post("tasks/", {"title": "已完成的准备", "targetType": "project", "targetId": self.project.pk,
                             "status": "done"})
        overview = self.client.get("/api/erp/delivery/overview/").json()
        cards = {card["key"]: card["value"] for card in overview["cards"]}
        self.assertEqual(cards["overdue"], 1)
        self.assertEqual(cards["soon"], 1)
        self.assertEqual(cards["projects"], 2)
        self.assertGreaterEqual(len(overview["actionItems"]), 2)
        self.assertEqual(overview["actionItems"][0]["urgency"], "overdue")
        self.assertEqual(overview["projects"][0]["id"], self.project.pk)
        # Completing a task updates the stats and logs activity.
        response = self.post(f"tasks/{task['id']}/", {"status": "done"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["task"]["status"], "done")
        cards = {card["key"]: card["value"] for card in self.client.get("/api/erp/delivery/overview/").json()["cards"]}
        self.assertEqual(cards["overdue"], 0)
        self.assertEqual(self.client.get("/api/erp/delivery/overview/").json()["myTasks"][0]["status"] != "",
                         True)
        # Filters and keyword search work on the API and expose real counts.
        self.login(self.admin)
        self.post("requirements/", {"title": "统一登录", "description": "单点登录", "priority": "high"})
        self.post("requirements/", {"title": "费用报销", "description": "差旅", "priority": "low"})
        response = self.client.get("/api/erp/delivery/requirements/?q=登录&priority=high").json()
        self.assertEqual(response["itemsTotal"], 1)
        self.assertEqual(response["items"][0]["title"], "统一登录")
        # The module is closed to non-superusers; the superuser sees the whole portfolio.
        self.login(self.other)
        self.assertEqual(self.client.get("/api/erp/delivery/portfolio/").status_code, 403)
        self.login(self.admin)
        payload = self.client.get("/api/erp/delivery/portfolio/").json()
        self.assertEqual({row["id"] for row in payload["projects"]}, {self.project.pk, self.other_project.pk})

    def test_template_configuration_is_admin_only(self):
        self.login(self.lead)
        payload = {"name": "需求澄清与迭代交付", "kind": "requirement", "description": "配置测试",
                   "stages": [{"name": "提出"}, {"name": "评审", "requireOutput": True}, {"name": "完成"}]}
        self.assertEqual(self.post("templates/", payload).status_code, 403)
        self.login(self.admin)
        response = self.post("templates/", payload)
        self.assertEqual(response.status_code, 201, response.content)
        template = response.json()["template"]
        self.assertEqual(template["version"], 2)
        self.assertEqual(template["status"], "draft")
        self.assertEqual(template["stageCount"], 3)
        response = self.post(f"templates/{template['id']}/", {"action": "publish", "isDefault": True})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()["template"]["isDefault"])
        self.assertEqual(WorkflowTemplate.objects.filter(kind="requirement", is_default=True).count(), 1)
        # A new requirement now uses the configured default template.
        response = self.post("requirements/", {"title": "使用新模板"})
        self.assertEqual(response.status_code, 201)
        self.assertEqual([node["name"] for node in response.json()["item"]["nodes"]], ["提出", "评审", "完成"])
        self.assertEqual(response.json()["item"]["template"]["version"], 2)

    def test_notifications_mark_read_and_activity_audit(self):
        self.login(self.admin)
        task = self.post("tasks/", {"title": "交付模块权限检查"}).json()["task"]
        Notification.objects.create(recipient=self.admin, actor=self.lead, kind="task",
                                    message="你有一项新任务：测试", link="/")
        inbox = self.client.get("/api/erp/delivery/notifications/").json()
        self.assertEqual(inbox["unread"], 1)
        self.assertEqual(inbox["notifications"][0]["kind"], "task")
        response = self.post("notifications/", {"id": "all"})
        self.assertEqual(response.json()["unread"], 0)
        self.assertEqual(self.client.get("/api/erp/delivery/notifications/").json()["unread"], 0)
        ActionLog.objects.create(actor=self.admin, action="export", target="report:project", details={"kind": "project"})
        logs = self.client.get("/api/erp/delivery/activity/?q=任务").json()
        self.assertGreaterEqual(logs["activityTotal"], 1)
        self.assertTrue(any(row["action"] in ("task_created", "task_updated") for row in logs["activity"]))
        # The unified audit timeline contains both the original finance/operations log and delivery activity.
        unified = self.client.get("/api/erp/delivery/activity/").json()
        self.assertGreaterEqual(unified["sources"]["delivery"], 1)
        self.assertEqual(unified["sources"]["finance"], 1)
        exported = next(row for row in unified["activity"]
                        if row["source"] == "finance" and row["action"] == "export")
        self.assertEqual(exported["actionLabel"], "导出业务数据")
        self.assertEqual(exported["targetTypeLabel"], "报表")
        self.assertEqual(exported["targetType"], "report")
        self.assertEqual(exported["summary"], "导出业务数据 · 报表")
        finance = self.client.get("/api/erp/delivery/activity/?source=finance").json()
        self.assertTrue(finance["activity"])
        self.assertTrue(all(row["source"] == "finance" for row in finance["activity"]))
        searched = self.client.get("/api/erp/delivery/activity/?source=finance&q=导出业务数据").json()
        self.assertTrue(any(row["action"] == "export" for row in searched["activity"]))
        # Non-superusers cannot use the module or its audit and notification endpoints.
        self.login(self.other)
        self.assertEqual(self.post(f"tasks/{task['id']}/", {"status": "done"}).status_code, 403)
        self.assertEqual(self.client.get("/api/erp/delivery/activity/?source=finance").status_code, 403)
        self.assertEqual(self.client.get("/api/erp/delivery/notifications/").status_code, 403)
