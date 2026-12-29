"""Idempotent, audited remediation for production cost-master and test-data issues.

The command layer defaults to a read-only report. Only an explicit ``--apply``
call changes master data, withdraws empty test drafts, or materializes a
monthly baseline from an existing frozen annual budget.
"""

from decimal import Decimal, InvalidOperation
import re

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .allocation import rule_payload
from .forms import STAGES
from .models import (
    ActionLog, Allocation, AllocationRule, BudgetLine, Company, Cost, Department, Entry, ExpenseCategory,
    Project, ProjectStage, ProjectTask, StaffRate, SystemParameter,
)
from .services import applicable_staff_rates, employee_company
from .versions import latest, record, track_budget
from . import monthly


STANDARD_CATEGORIES = (
    ("DIRECT", "项目直接费用"),
    ("TRAVEL", "差旅费"),
    ("PROCUREMENT", "采购费"),
    ("OUTSOURCE", "外包服务费"),
    ("OTHER", "办公及其他"),
    ("UNCLASSIFIED", "未分类"),
)

STANDARD_STAGE_TASKS = {
    "需求提出": ("需求调研", "需求整理"),
    "范围确认": ("范围澄清", "范围确认"),
    "项目评估": ("技术评估", "成本评估"),
    "报价": ("报价编制", "报价复核"),
    "报价确认": ("客户沟通", "报价确认"),
    "蓝图设计": ("方案设计", "蓝图编制"),
    "蓝图确认": ("方案评审", "蓝图签认"),
    "开发": ("方案设计", "编码开发", "内部评审"),
    "配置": ("环境配置", "参数配置"),
    "实施": ("部署上线", "数据迁移", "用户培训"),
    "测试": ("系统测试", "缺陷修复", "回归测试"),
    "试运行": ("试运行支持", "问题跟踪"),
    "验收": ("验收准备", "客户验收"),
    "售后": ("上线支持", "运维响应"),
}


def seed_company_master_data(company, actor=None, apply=False):
    """Add standard categories, stages/tasks and three allocation-rule methods."""
    summary = {"categories": 0, "stages": 0, "tasks": 0, "rules": 0, "ruleVersions": 0}
    existing_categories = ExpenseCategory.objects.filter(company=company)
    for code, name in STANDARD_CATEGORIES:
        if existing_categories.filter(Q(code=code) | Q(name=name)).exists():
            continue
        summary["categories"] += 1
        if apply:
            ExpenseCategory.objects.create(company=company, code=code, name=name, active=True)

    for index, stage_name in enumerate(STAGES, start=1):
        stage = ProjectStage.objects.filter(project__isnull=True, company=company, name=stage_name).first()
        if stage is None:
            summary["stages"] += 1
            if apply:
                stage = ProjectStage.objects.create(company=company, name=stage_name,
                                                    sort_order=index * 10, active=True)
            else:
                summary["tasks"] += len(STANDARD_STAGE_TASKS.get(stage_name, ()))
        if stage is not None:
            for task_name in STANDARD_STAGE_TASKS.get(stage_name, ()):
                if ProjectTask.objects.filter(project__isnull=True, stage=stage, name=task_name).exists():
                    continue
                summary["tasks"] += 1
                if apply:
                    ProjectTask.objects.create(project=None, stage=stage, name=task_name, active=True)

    for department in Department.objects.filter(company=company, active=True, legacy=False).order_by("pk"):
        projects = list(Project.objects.filter(company=company, owner_department=department,
                                               ownership_confirmed=True, archived=False).order_by("pk"))
        rule_specs = [
            ("STD-HOURS", "标准规则·按已入账工时分摊", Allocation.HOURS, {}, []),
            ("STD-DIRECTCOST", "标准规则·按部门直接成本分摊", Allocation.DEPARTMENT, {}, []),
        ]
        if projects:
            weights = {str(project.pk): "1" for project in projects}
            rule_specs.append(("STD-EQUAL", "标准规则·按项目固定权重均分", Allocation.CUSTOM, weights, []))
        for code, name, method, weights, beneficiaries in rule_specs:
            rule = AllocationRule.objects.filter(department=department, code=code).first()
            if rule is None:
                summary["rules"] += 1
                if not apply:
                    if actor is not None:
                        summary["ruleVersions"] += 1
                    continue
                rule = AllocationRule.objects.create(
                    department=department, code=code, name=name, method=method, weights=weights,
                    beneficiary_ids=beneficiaries, active=True)
            if actor is not None and latest("allocation_rule", rule.pk) is None:
                summary["ruleVersions"] += 1
                if apply:
                    record("allocation_rule", rule, "created", actor, rule_payload(rule))
    if apply and actor is not None:
        ActionLog.objects.create(actor=actor, action="remediate-masterdata",
                                 target=f"company:{company.pk}", details=summary)
    return summary


def seed_master_data(actor, apply=False):
    totals = {"companies": Company.objects.count(), "categories": 0, "stages": 0, "tasks": 0,
              "rules": 0, "ruleVersions": 0}
    for company in Company.objects.all().order_by("pk"):
        result = seed_company_master_data(company, actor, apply)
        for key in ("categories", "stages", "tasks", "rules", "ruleVersions"):
            totals[key] += result[key]
    return totals


def suspicious_test_projects():
    """Identify only empty numeric/test-named stubs; never guess by contract alone."""
    result = []
    candidates = Project.objects.filter(archived=False, contract_amount=0).order_by("pk")
    for project in candidates.prefetch_related("budgets"):
        name = project.name.strip()
        lowered = name.lower()
        code = project.code.strip().lower()
        looks_like_stub = (
            re.fullmatch(r"(?:prj[-_ ]?)?\d[\d _-]*", lowered) is not None
            or lowered.startswith(("test", "测试")) or code.startswith(("test", "tst-")) or "测试" in name
        )
        if not looks_like_stub:
            continue
        if project.budgets.filter(frozen=True).exists():
            continue
        if Cost.objects.filter(project=project).exists() or Entry.objects.filter(project=project, posted=True).exists():
            continue
        if hasattr(project, "final_account"):
            continue
        result.append(project)
    return result


@transaction.atomic
def archive_test_project(project, actor, reason="测试数据清理（零合同、无冻结预算、无已入账成本）"):
    project = Project.objects.select_for_update().get(pk=project.pk)
    if project.budgets.filter(frozen=True).exists() or Cost.objects.filter(project=project).exists():
        raise ValueError("项目已存在冻结预算或已入账成本，不能按测试项目归档。")
    if Entry.objects.filter(project=project, posted=True).exists() or hasattr(project, "final_account"):
        raise ValueError("项目已有已入账工时或最终决算，不能按测试项目归档。")
    withdrawn = 0
    for budget in project.budgets.filter(withdrawn=False):
        if budget.frozen:
            raise ValueError("项目存在冻结预算，不能按测试项目归档。")
        budget.withdrawn = True
        budget.withdrawn_at = timezone.now()
        budget.withdrawn_by = actor
        budget.withdraw_reason = reason
        budget.save(update_fields=("withdrawn", "withdrawn_at", "withdrawn_by", "withdraw_reason"))
        withdrawn += 1
    project.archived = True
    project.save(update_fields=("archived",))
    ActionLog.objects.create(actor=actor, action="archive-test-project", target=f"project:{project.pk}",
                             details={"code": project.code, "name": project.name, "withdrawnBudgets": withdrawn,
                                      "reason": reason})
    return {"project": project.pk, "code": project.code, "withdrawnBudgets": withdrawn}


def archive_test_projects(actor, apply=False, project_ids=None):
    projects = list(suspicious_test_projects())
    if project_ids:
        extra = list(Project.objects.filter(pk__in=project_ids, archived=False).order_by("pk"))
        known = {item.pk for item in projects}
        projects.extend(item for item in extra if item.pk not in known)
    results = []
    for project in projects:
        if apply:
            results.append(archive_test_project(project, actor))
        else:
            results.append({"project": project.pk, "code": project.code, "name": project.name})
    return results


def materialize_annual_baselines(actor, apply=False):
    results = []
    projects = Project.objects.filter(archived=False).order_by("pk")
    for project in projects:
        budget = project.budgets.filter(frozen=True).order_by("-pk").first()
        if budget is None or budget.lines.exists():
            continue
        if hasattr(project, "final_account"):
            continue
        months = monthly.annual_budget_months(project, budget)
        results.append({"project": project.pk, "code": project.code, "budget": budget.pk,
                        "months": len(months), "amount": str(budget.amount)})
        if apply:
            monthly.persist_annual_baseline(project, actor)
            version = track_budget(budget, "baseline_generated", actor)
            ActionLog.objects.create(actor=actor, action="remediate-monthly-baseline",
                                     target=f"budget:{budget.pk}",
                                     details={"project": project.pk, "months": len(months), "version": version.pk})
    return results


def missing_rates(day=None):
    day = day or timezone.localdate()
    missing = []
    from django.contrib.auth import get_user_model
    users = get_user_model().objects.filter(is_active=True, erp_profile__active=True).select_related("erp_profile")
    for user in users:
        company_id = employee_company(user, day)
        if not company_id:
            profile = user.erp_profile
            company_id = profile.company_id if not user.appointments.filter(is_primary=True).exists() else None
        if not company_id:
            continue
        rates = applicable_staff_rates(user, day, company_id, company_id)
        if len(rates) != 1:
            missing.append({"user": user.pk, "username": user.get_username(),
                            "name": user.first_name or user.get_username(),
                            "company": company_id, "rates": len(rates)})
    return missing


def fill_missing_rates(actor, raw_rate, apply=False):
    try:
        hourly_rate = Decimal(str(raw_rate))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("默认费率格式无效。")
    if not hourly_rate.is_finite() or hourly_rate <= 0 or hourly_rate != hourly_rate.quantize(Decimal("0.0001")):
        raise ValueError("默认费率须为大于零的数字，最多四位小数。")
    if apply and actor is None:
        raise ValueError("补齐费率需要指定操作人。")
    missing = [row for row in missing_rates() if row["rates"] == 0]
    if apply:
        from django.contrib.auth import get_user_model
        from .organization import record_rate
        users = get_user_model().objects
        for row in missing:
            user = users.get(pk=row["user"])
            item = StaffRate.objects.create(user=user, company_id=row["company"],
                                            starts_on=timezone.localdate(), hourly_rate=hourly_rate,
                                            created_by=actor)
            record_rate(item, user, actor, "created")
            ActionLog.objects.create(actor=actor, action="remediate-rate", target=f"rate:{item.pk}",
                                     details={"user": user.pk, "company": row["company"],
                                              "reason": "缺少有效费率，使用管理员确认的默认费率补齐"})
    return missing
