import os
import random
from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from operations.models import (
    Allocation, Budget, Company, Cost, CostCenter, Department, EmployeeAppointment,
    Entry, FinalAccount, ManagementScope, Position, Project, ProjectAssignment,
    ProjectMilestone, ProjectMonthlyPlan, ProjectStage, ProjectTask, RevenueEvidence,
    RevenueRecognition, Role, StaffProfile, StaffRate,
)
from operations.versions import track_budget


DEPARTMENTS = (("APP", "应用系统开发部", "platform"), ("DATA", "数据开发部", "data"), ("AI", "AI开发部", "ai"))
NAMES = "陈思远 李欣怡 王子墨 刘雨桐 张明轩 赵一诺 周景然 吴佳宁 徐文博 孙雨晴 胡承宇 郑佳怡 朱俊杰 秦若涵 何嘉树 郭晓彤 马骏驰 罗梓萱 梁宇航 宋诗涵 谢昊然 唐可欣 韩嘉佑 曹心怡 彭子轩 曾语桐 萧文昊 田梦瑶".split()
TITLES = ("初级开发工程师", "开发工程师", "高级开发工程师", "技术负责人", "数据工程师", "算法工程师")
PROJECTS = {
    "platform": "智能制造协同门户 供应链运营中台 统一身份认证平台 客户服务工作台 经营指标驾驶舱 移动巡检系统 产品配置中心 研发效能平台 合同管理系统 质量追溯平台".split(),
    "data": "销售主题数据集市 供应链数据治理 湖仓一体分析平台 客户主数据管理 财务数据中台 设备遥测数据管道 经营分析数据仓 数据质量监控系统 指标口径管理平台 批流融合计算服务".split(),
    "ai": "智能客服问答助手 合同风险识别模型 生产排程优化引擎 知识检索增强平台 视觉质检算法服务 需求预测模型 研发代码助手 智能工单分拨 文档抽取流水线 设备故障预警模型".split(),
}
CENT = Decimal("0.01")


def add_month(day, count):
    index = day.year * 12 + day.month - 1 + count
    year, month = divmod(index, 12)
    month += 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


class Command(BaseCommand):
    help = "Idempotently create the fictional 3-department WDERP demo in an isolated SQLite database."

    @transaction.atomic
    def handle(self, **options):
        if getattr(settings, "ERP_ENVIRONMENT", "production") != "demo":
            raise CommandError(
                "演示种子只能在独立演示环境执行：请设置 ERP_ENVIRONMENT=demo，"
                "并使用单独的演示数据库，不能写入生产库。")
        database_path = os.environ.get("ERP_SQLITE_PATH")
        if connection.vendor != "sqlite" or not database_path:
            raise CommandError("Demo seed requires ERP_DJANGO_DB=sqlite and an explicit ERP_SQLITE_PATH.")
        password = os.environ.get("ERP_DEMO_PASSWORD")
        if not password or len(password) < 12:
            raise CommandError("Set ERP_DEMO_PASSWORD to a local password of at least 12 characters.")
        users = get_user_model()
        company = Company.objects.filter(code="WD-DEMO").first()
        if company:
            summary = self.verify(company)
            self.stdout.write("WDERP demo already exists. Verified without inserting duplicates.")
            self.stdout.write(summary)
            return
        if users.objects.exists() or Company.objects.exists():
            raise CommandError("The explicitly named demo database must be empty before the first seed.")

        rng = random.Random(20261217)
        today = timezone.localdate()
        first_month = today.replace(day=1)
        company = Company.objects.create(code="WD-DEMO", name="WDERP 本机演示公司")
        admin = users.objects.create_superuser("demo-admin", password=password, first_name="演示系统管理员")
        finance = users.objects.create_user("demo-finance", password=password, first_name="演示财务负责人")
        StaffProfile.objects.create(user=finance, role=Role.FINANCE, company=company,
                                    can_view_rates=True, can_view_person_amounts=True)
        manager = users.objects.create_user("demo-management", password=password, first_name="演示总经理")
        management = StaffProfile.objects.create(user=manager, role=Role.MANAGEMENT, company=company)
        ManagementScope.objects.create(profile=management, company=company)

        departments, centers = {}, {}
        for code, name, kind in DEPARTMENTS:
            department = Department.objects.create(company=company, code=code, name=name)
            departments[kind] = department
            centers[kind] = CostCenter.objects.create(company=company, department=department,
                code="CC-" + code, name=name + "项目成本中心")
        positions = [Position.objects.create(code="WD-%02d" % i, name=title) for i, title in enumerate(TITLES, 1)]

        people = {kind: [] for _, _, kind in DEPARTMENTS}
        for index, name in enumerate(NAMES):
            kind = DEPARTMENTS[index % len(DEPARTMENTS)][2]
            department = departments[kind]
            role = Role.LEAD
            employee = users.objects.create_user("demo-employee-%02d" % (index + 1), password=password,
                                                 first_name=name)
            position = positions[index % len(positions)]
            StaffProfile.objects.create(user=employee, role=role, employee_code="WD%04d" % (index + 1),
                company=company, home_department=department, position=position, department=department.name)
            EmployeeAppointment.objects.create(user=employee, company=company, department=department,
                position=position, starts_on=date(today.year - 4, 1, 1))
            rate = Decimal(rng.randrange(130, 321))
            StaffRate.objects.create(user=employee, company=company, starts_on=date(today.year - 4, 1, 1),
                                     hourly_rate=rate, created_by=admin)
            people[kind].append((employee, rate))

        project_number = 0
        for department_code, department_name, kind in DEPARTMENTS:
            department = departments[kind]
            team = people[kind]
            for index, project_name in enumerate(PROJECTS[kind], 1):
                project_number += 1
                if index <= 2:
                    start_offset = -18 + index
                elif index <= 7:
                    start_offset = -6 + index % 2
                else:
                    start_offset = index - 8
                duration = 7 + index % 4
                starts_on = add_month(first_month, start_offset).replace(day=1)
                ends_on = add_month(starts_on, duration) - timedelta(days=1)
                lead_index = (index - 1) % len(team)
                lead = team[lead_index][0]
                assigned = [team[(lead_index + offset) % len(team)] for offset in range(1, 4)]
                code = "WD-%s-%02d" % (department_code, index)
                project_type = ("delivery", "platform", "data", "ai")[(project_number - 1) % 4]
                revenue_method = "invoice" if index % 2 == 0 else "acceptance"
                stage = ProjectStage.objects.create(company=company, name="交付实施", sort_order=1)
                project = Project.objects.create(code=code, name=project_name, project_type=project_type,
                    department=department_name, company=company, owner_department=department,
                    cost_center=centers[kind], lead=lead, phase="执行中", starts_on=starts_on, ends_on=ends_on,
                    planned_cost=Decimal("0.00"), revenue_method=revenue_method,
                    description="WDERP 独立演示样例。人员和交易均为虚构。")
                project.members.set([person for person, _ in assigned])
                ProjectAssignment.objects.create(project=project, user=lead, role=ProjectAssignment.LEAD,
                                                 starts_on=starts_on)
                for person, _ in assigned:
                    ProjectAssignment.objects.create(project=project, user=person,
                        role=ProjectAssignment.MEMBER, starts_on=starts_on)
                task = ProjectTask.objects.create(project=project, stage=stage, name="开发、测试与验收")

                monthly = []
                month = starts_on
                month_index = 0
                while month <= ends_on:
                    employee, rate = assigned[month_index % len(assigned)]
                    hours = Decimal(rng.randrange(36, 101)) / Decimal("4")
                    labor = (hours * rate).quantize(CENT)
                    direct = Decimal(rng.randrange(180000, 650001)) / 100
                    allocated = Decimal(rng.randrange(80000, 220001)) / 100
                    total = labor + direct + allocated
                    while total < Decimal("10000.00"):
                        direct += Decimal("500.00")
                        total = labor + direct + allocated
                    while total > Decimal("50000.00"):
                        direct -= Decimal("500.00")
                        total = labor + direct + allocated
                    actual = month < first_month
                    monthly.append((month, employee, rate, hours, labor, direct, allocated, total, actual))
                    ProjectMonthlyPlan.objects.create(project=project, month=month, labor_cost=labor,
                        direct_cost=direct, allocated_cost=allocated, actual=actual)
                    if actual:
                        entry = Entry.objects.create(project=project, author=employee,
                            department_at_occurrence=department, department_snapshot=department.name,
                            ownership_confirmed=True, day=month + timedelta(days=14), stage=stage.name,
                            task=task.name, description="演示已审核工时及直接费用", minutes=int(hours * 60),
                            expense=direct, expense_category="项目直接费用", project_review="approved",
                            resource_review="approved", posted=True)
                        Cost.objects.create(project=project, kind="labor", amount=labor, entry=entry,
                            person=employee, department=department, company=company, occurred_on=entry.day)
                        Cost.objects.create(project=project, kind="expense", amount=direct, entry=entry,
                            department=department, company=company, occurred_on=entry.day)
                        allocation = Allocation.objects.create(reference="WD-%s-%s" % (code, month.strftime("%Y%m")),
                            department=department.name, department_ref=department, start=month, end=month,
                            amount=allocated, status="posted", method=Allocation.CUSTOM, weights={str(project.pk): "1"},
                            beneficiary_ids=[project.pk], company=company, created_by=finance)
                        Cost.objects.create(project=project, kind="allocated", amount=allocated,
                            allocation=allocation, department=department, company=company, occurred_on=entry.day)
                    month = add_month(month, 1).replace(day=1)
                    month_index += 1

                project_cost = sum((row[7] for row in monthly), Decimal("0.00"))
                project.planned_cost = project_cost
                project.phase = "已完成" if ends_on < today else "计划中" if starts_on > today else "执行中"
                project.save(update_fields=("planned_cost", "phase"))
                budget = Budget.objects.create(project=project, amount=project_cost, note="首版年度项目预算",
                                               frozen=False)
                track_budget(budget, "created", lead)
                revision = Budget.objects.create(project=project,
                    amount=(project_cost * Decimal("1.04")).quantize(CENT), note="修订预算冻结基线",
                    frozen=True, frozen_at=timezone.now(), adjusts=budget)
                track_budget(revision, "frozen", finance)

                contract_amount = (project_cost * Decimal("1.36")).quantize(CENT)
                project.contract_amount = contract_amount
                project.save(update_fields=("contract_amount",))
                milestone_amounts = [(contract_amount / 3).quantize(CENT)] * 2
                milestone_amounts.append(contract_amount - sum(milestone_amounts))
                for milestone_index, (label, amount) in enumerate(zip(("方案评审", "阶段交付", "最终验收"), milestone_amounts)):
                    due = min(add_month(starts_on, max(1, duration * (milestone_index + 1) // 3)), ends_on)
                    milestone_progress = Decimal("100.00") if due < today else Decimal("35.00") if milestone_index == 0 and starts_on < today else Decimal("0.00")
                    reference = "DEMO-%s-%02d" % (code, milestone_index + 1)
                    ProjectMilestone.objects.create(project=project, name=label, due_on=due, amount=amount,
                        weight=Decimal("33.3333") if milestone_index < 2 else Decimal("33.3334"),
                        progress=milestone_progress, evidence=reference if due < today else "")
                    evidence = RevenueEvidence.objects.create(project=project, kind=revenue_method,
                        reference=reference, amount=amount, expected_on=due, created_by=finance)
                    if due < today:
                        first_part = (amount * Decimal("0.60")).quantize(CENT)
                        for part, value in enumerate((first_part, amount - first_part), 1):
                            RevenueRecognition.objects.create(evidence=evidence,
                                request_key="seed-%s-%02d-%d" % (code, milestone_index + 1, part),
                                amount=value, recognized_on=due, created_by=finance)

                if ends_on < today:
                    final_budget = revision
                    final_cost = sum((row[7] for row in monthly if row[8]), Decimal("0.00"))
                    FinalAccount.objects.create(project=project, budget=final_budget, amount=final_cost, locked=True)

        self.stdout.write("WDERP demo generated.")
        self.stdout.write("Demo roles: demo-management, demo-finance, demo-admin, demo-employee-01 through demo-employee-%02d." % len(NAMES))
        self.stdout.write(self.verify(company))

    def verify(self, company):
        projects = Project.objects.filter(company=company).select_related("owner_department")
        from django.db.models import Count
        department_counts = list(projects.values("owner_department_id").annotate(count=Count("pk")))
        if projects.count() != 30 or len(department_counts) != 3 or any(row["count"] != 10 for row in department_counts):
            raise CommandError("Existing WD-DEMO data does not contain exactly 30 projects across 3 departments.")
        rows = list(ProjectMonthlyPlan.objects.filter(project__company=company).order_by("month"))
        if not rows or any(not Decimal("10000.00") <= row.labor_cost + row.direct_cost + row.allocated_cost <= Decimal("50000.00") for row in rows):
            raise CommandError("Monthly project plan cost is outside the 10,000 to 50,000 CNY range.")
        if ProjectMonthlyPlan.objects.filter(project__company=company, actual=True).count() == 0:
            raise CommandError("Demo has no posted historical cost months.")
        if Cost.objects.filter(project__company=company).count() == 0:
            raise CommandError("Demo has no posted cost transactions.")
        total = sum((row.amount for row in Cost.objects.filter(project__company=company)), Decimal("0.00"))
        actual_plan = sum((row.labor_cost + row.direct_cost + row.allocated_cost for row in ProjectMonthlyPlan.objects.filter(project__company=company, actual=True)), Decimal("0.00"))
        if total != actual_plan:
            raise CommandError("Posted cost total does not reconcile to historical monthly plans.")
        for project in projects:
            project_months = list(ProjectMonthlyPlan.objects.filter(project=project).order_by("month").values_list("month", flat=True))
            cursor = project.starts_on.replace(day=1)
            expected_months = []
            while cursor <= project.ends_on:
                expected_months.append(cursor)
                cursor = add_month(cursor, 1).replace(day=1)
            if project_months != expected_months:
                raise CommandError("Monthly plan does not cover every project execution month.")
            evidence_total = sum((item.amount for item in RevenueEvidence.objects.filter(project=project)), Decimal("0.00"))
            project_recognized = sum((item.amount for item in RevenueRecognition.objects.filter(evidence__project=project)), Decimal("0.00"))
            if evidence_total != project.contract_amount or project_recognized > evidence_total:
                raise CommandError("Project milestone evidence does not reconcile to contract and recognized amounts.")
        current_month = timezone.localdate().replace(day=1)
        future_months = set(ProjectMonthlyPlan.objects.filter(project__company=company, month__gte=current_month,
            actual=False).values_list("month", flat=True))
        expected_future = {add_month(current_month, offset).replace(day=1) for offset in range(3)}
        if not expected_future.issubset(future_months):
            raise CommandError("Demo plans do not cover the current and following two natural months.")
        evidence = RevenueEvidence.objects.filter(project__company=company)
        confirmed = sum((item.amount for item in RevenueRecognition.objects.filter(evidence__project__company=company)), Decimal("0.00"))
        if sum((item.amount for item in evidence), Decimal("0.00")) < confirmed:
            raise CommandError("Recognized revenue exceeds source evidence.")
        monthly = ProjectMonthlyPlan.objects.filter(project__company=company).count()
        return "Projects: 30 across 3 departments; monthly plans: %d; cost-plan range: %s–%s CNY; posted cost: %s CNY; recognized revenue: %s CNY." % (
            monthly, min(row.labor_cost + row.direct_cost + row.allocated_cost for row in rows),
            max(row.labor_cost + row.direct_cost + row.allocated_cost for row in rows), total, confirmed)
