import os
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.test import Client
from django.utils import timezone

from operations.models import (
    Company, CostCenter, Department, DepartmentAuthorization, EmployeeAppointment, ExpenseCategory, ManagementScope,
    Position, Project, ProjectAssignment, ProjectStage, ProjectTask, Role, StaffProfile,
)


class Command(BaseCommand):
    help = "Build fictional, role-based browser acceptance data in an empty, explicitly named SQLite database."

    @transaction.atomic
    def handle(self, **options):
        if connection.vendor != "sqlite" or not os.environ.get("ERP_SQLITE_PATH"):
            raise CommandError("Set ERP_DJANGO_DB=sqlite and ERP_SQLITE_PATH to a new review database first.")
        users = get_user_model().objects
        if users.exists() or Company.objects.exists():
            raise CommandError("The review fixture needs an empty database.")
        password = os.environ.get("ERP_REVIEW_PASSWORD")
        if not password:
            raise CommandError("Set ERP_REVIEW_PASSWORD for the review accounts.")

        today = timezone.localdate()
        start = today - timedelta(days=90)
        company = Company.objects.create(code="RV-A", name="远航项目服务（验收）")
        other = Company.objects.create(code="RV-B", name="第二公司（权限隔离）")
        root = Department.objects.create(company=company, code="HQ", name="项目服务中心")
        project_department = Department.objects.create(company=company, parent=root, code="ENG", name="工程项目部")
        delivery = Department.objects.create(company=company, parent=root, code="DEL", name="交付资源部")
        second_delivery = Department.objects.create(company=company, parent=delivery, code="OPS", name="实施组")
        other_department = Department.objects.create(company=other, code="HQ", name="隔离部门")
        position = Position.objects.create(code="OPS", name="项目实施工程师")
        center = CostCenter.objects.create(company=company, department=project_department, code="PC-01", name="项目交付成本中心")
        ExpenseCategory.objects.create(company=company, code="TRAVEL", name="差旅费")
        ExpenseCategory.objects.create(company=company, code="SUPPLY", name="项目耗材")

        def staff(username, name, role, department, **grants):
            account = users.create_user(f"review-{username}", first_name=name, password=password)
            profile = StaffProfile.objects.create(user=account, role=role, company=department.company,
                department=department.name, home_department=department, position=position, **grants)
            EmployeeAppointment.objects.create(user=account, company=department.company, department=department,
                                               position=position, starts_on=start)
            return account, profile

        admin = users.create_superuser("review-admin", first_name="系统管理员", password=password)
        lead, _ = staff("lead", "项目负责人", Role.LEAD, project_department)
        delegate, _ = staff("delegate", "项目代理人", Role.LEAD, delivery)
        member, _ = staff("member", "交付员工", Role.MEMBER, delivery)
        resource, resource_profile = staff("resource", "交付资源负责人", Role.RESOURCE, delivery)
        other_resource, other_resource_profile = staff("resource-ops", "实施组负责人", Role.RESOURCE, second_delivery)
        finance, _ = staff("finance", "公司财务", Role.FINANCE, root,
                           can_view_rates=True, can_view_person_amounts=True)
        management, management_profile = staff("management", "经营管理人员", Role.MANAGEMENT, root)
        outside_lead, _ = staff("outside", "第二公司负责人", Role.LEAD, other_department)
        DepartmentAuthorization.objects.create(profile=resource_profile, department=delivery)
        DepartmentAuthorization.objects.create(profile=other_resource_profile, department=second_delivery)
        ManagementScope.objects.create(profile=management_profile, company=company)

        def project(code, name, department, manager, members, alternate=None):
            item = Project.objects.create(code=code, name=name, company=department.company, owner_department=department,
                department=department.name, lead=manager, alternate=alternate, phase="实施",
                description="独立验收项目，用于核对项目档案、审批及成本归集。")
            item.members.set(members)
            assignment_rows = [(manager, ProjectAssignment.LEAD), *((person, ProjectAssignment.MEMBER) for person in members)]
            if alternate:
                assignment_rows.append((alternate, ProjectAssignment.DELEGATE))
            for person, role in assignment_rows:
                ProjectAssignment.objects.create(project=item, user=person, role=role, starts_on=start)
            stage = ProjectStage.objects.create(project=item, company=department.company, name="实施")
            ProjectTask.objects.create(project=item, stage=stage, name="实施联调")
            return item

        active = project("RV-100", "客户交付项目", project_department, lead, [member], delegate)
        active.cost_center = center
        active.save(update_fields=("cost_center",))
        closed = project("RV-200", "已决算样例", project_department, lead, [member])
        project("RV-300", "地区实施项目", second_delivery, delegate, [member])
        project("RV-X", "第二公司隔离项目", other_department, outside_lead, [])

        clients = {}
        for account in (admin, lead, delegate, member, resource, other_resource, finance, management):
            client = Client(HTTP_HOST="127.0.0.1")
            client.force_login(account)
            clients[account.pk] = client

        def post(account, endpoint, **data):
            response = clients[account.pk].post(f"/api/erp/{endpoint}/", data, content_type="application/json")
            if response.status_code not in (200, 201):
                raise CommandError(f"Review fixture failed at {endpoint}: {response.status_code} {response.content.decode()}")
            return response.json()

        def action(account, name, project, **data):
            return post(account, f"actions/{name}", project=project.pk, **data)

        def add_entry(project, day, description, minutes, expense="0"):
            return action(member, "entry", project, day=day.isoformat(), stage="实施", task="实施联调",
                          description=description, minutes=minutes, expense=expense,
                          expense_category="TRAVEL" if expense != "0" else "")["id"]

        transfer = today - timedelta(days=3)
        old_day = transfer - timedelta(days=1)
        post(admin, "organization/actions/appointment", user=member.pk, department=second_delivery.pk,
             position=position.pk, startsOn=transfer.isoformat())
        post(finance, "organization/actions/rate", user=member.pk, startsOn=start.isoformat(), hourlyRate="120.0000")
        for item, amount in ((active, "240.00"), (closed, "800.00")):
            version = action(lead, "budget", item, amount=amount, note="首次冻结预算")["id"]
            action(finance, "freeze", item, id=version)
        action(lead, "budget", active, amount="1200.00", note="追加实施投入预算，等待财务复核")

        old = add_entry(active, old_day, "调岗前的跨部门投入", 120, "35.50")
        for reviewer in (lead, resource):
            action(reviewer, "review", active, id=old, decision="approved")
        action(finance, "post", active, id=old)
        ready = add_entry(active, transfer, "已经双审，等待财务入账", 45)
        for reviewer in (lead, other_resource):
            action(reviewer, "review", active, id=ready, decision="approved")
        returned = add_entry(active, today, "申请差旅报销", 15, "30.00")
        action(lead, "review", active, id=returned, decision="returned", note="请在工作内容补充行程。")
        add_entry(active, today, "刚提交的项目投入", 60)

        closed_entry = add_entry(closed, old_day, "历史项目部署及验收", 60)
        for reviewer in (lead, resource):
            action(reviewer, "review", closed, id=closed_entry, decision="approved")
        action(finance, "post", closed, id=closed_entry)
        rule = post(finance, "organization/actions/allocation-rule", department=project_department.pk,
            code="SHARED", name="试点共同费用", method="custom", beneficiaries=[active.pk, closed.pk],
            weights={str(active.pk): "2", str(closed.pk): "1"})
        post(finance, "actions/allocate", reference="RV-ALLOC-01", department_id=project_department.pk,
             start=old_day.isoformat(), end=old_day.isoformat(), amount="28.41", rule_id=rule["id"])
        frozen = closed.budgets.filter(frozen=True).order_by("-pk").first()
        post(finance, f"projects/{closed.pk}/planning/final-draft", budget=frozen.pk, note="验收样例预填写")
        action(finance, "close", closed)
        post(finance, "actions/allocate", reference="RV-ALLOC-02", department_id=project_department.pk,
             start=today.isoformat(), end=today.isoformat(), amount="14.02", beneficiaries=[active.pk])
        self.stdout.write("Review fixture created. Accounts use the review- prefix and ERP_REVIEW_PASSWORD.")
