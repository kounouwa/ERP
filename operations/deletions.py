"""Audited withdrawal for unposted drafts and safe deactivation of plans."""

import json

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError, Q
from django.http import JsonResponse
from django.utils import timezone

from .locking import lock_project, serialize_sqlite_write
from .models import (
    ActionLog, Allocation, AllocationRule, Budget, BusinessDeletion, BusinessSubmission, Company, CompletionForecast, Cost,
    CostCenter, Department, EmployeeAppointment, Entry, ExpenseCategory, FinalAccount,
    FinalAccountDraft, FinancialVersion, Position, Project, ProjectAssignment,
    ProjectMilestone, ProjectMonthlyPlan, ProjectStage, ProjectTask, RevenueEvidence,
    DepartmentAuthorization, ManagementScope, RevenueEvidenceWithdrawal, Review, Role, StaffProfile, StaffRate,
)
from .services import ADMIN_ROLE, scope_company


DELETEABLE_ENTITIES = {
    'company': ('company', Company), 'department': ('department', Department),
    'position': ('position', Position), 'cost-center': ('cost-center', CostCenter),
    'expense-category': ('expense-category', ExpenseCategory),
    'project': ('project', Project), 'assignment': ('assignment', ProjectAssignment),
    'stage': ('stage', ProjectStage), 'task': ('task', ProjectTask),
    'allocation-rule': ('allocation-rule', AllocationRule), 'rate': ('rate', StaffRate),
    'budget': ('budget', Budget), 'entry': ('entry', Entry), 'allocation': ('allocation', Allocation),
    'evidence': ('evidence', RevenueEvidence), 'final-draft': ('final-draft', FinalAccountDraft),
    'milestone': ('milestone', ProjectMilestone), 'monthly-plan': ('monthly-plan', ProjectMonthlyPlan),
    'staff': ('staff', StaffProfile), 'appointment': ('appointment', EmployeeAppointment),
    'department-scope': ('department-scope', DepartmentAuthorization),
    'management-scope': ('management-scope', ManagementScope),
}
ENTITY_FOR_MODEL = {model: entity for entity, (_, model) in DELETEABLE_ENTITIES.items()}


def fail(message, status=409):
    return JsonResponse({'error': message}, status=status)


def _snapshot(instance):
    result = {}
    for field in instance._meta.concrete_fields:
        value = getattr(instance, field.attname, None)
        if hasattr(value, 'isoformat'):
            value = value.isoformat()
        result[field.attname] = value if isinstance(value, (bool, int, float, type(None))) else str(value)
    return result


def _label(entity, instance):
    for field in ('code', 'reference', 'employee_code', 'name'):
        value = getattr(instance, field, None)
        if value:
            return str(value)[:120]
    return f'{entity}-{instance.pk}'


def _audit(user, instance, entity, reason, object_id=None, *, label=None, snapshot=None):
    label = label or _label(entity, instance)
    snapshot = snapshot if snapshot is not None else _snapshot(instance)
    target_id = object_id or snapshot.get('id') or instance.pk
    ActionLog.objects.create(actor=user, action='delete', target=f'{entity}:{target_id}',
        details={'label': label, 'reason': reason, 'snapshot': snapshot})
    BusinessDeletion.objects.create(entity=entity, object_id=target_id, label=label,
        reason=reason, snapshot=snapshot, actor=user)


def _deletion_instance(request_user, entity, instance, response):
    if response.status_code != 200 or entity in ('budget', 'entry', 'evidence', 'final-draft'):
        return instance
    model = DELETEABLE_ENTITIES[entity][1]
    return model.objects.filter(pk=instance.pk).first() or instance


def _admin(profile, user):
    return profile.role == ADMIN_ROLE or user.is_superuser


def _in_scope(profile, user, instance):
    if _admin(profile, user):
        return True
    company_id = scope_company(profile)
    if company_id is None:
        return False
    if isinstance(instance, Company):
        return instance.pk == company_id
    if isinstance(instance, (Department, CostCenter, ExpenseCategory)):
        return instance.company_id == company_id
    if isinstance(instance, Position):
        return True
    if isinstance(instance, StaffRate):
        return instance.company_id in (None, company_id)
    if isinstance(instance, ProjectStage):
        return instance.company_id in (None, company_id)
    if isinstance(instance, Project):
        return instance.company_id == company_id
    if isinstance(instance, StaffProfile):
        return instance.company_id == company_id
    if isinstance(instance, EmployeeAppointment):
        return instance.company_id == company_id
    if isinstance(instance, DepartmentAuthorization):
        return instance.department.company_id == company_id
    if isinstance(instance, ManagementScope):
        return instance.company_id == company_id
    if isinstance(instance, Allocation):
        return instance.company_id in (None, company_id)
    if isinstance(instance, AllocationRule):
        return instance.department.company_id == company_id
    if isinstance(instance, FinalAccountDraft):
        return instance.project.company_id == company_id
    if isinstance(instance, ProjectMilestone):
        return instance.project.company_id == company_id
    if isinstance(instance, ProjectMonthlyPlan):
        return instance.project.company_id == company_id
    if isinstance(instance, Entry):
        return instance.project.company_id == company_id
    if isinstance(instance, Budget):
        return instance.project.company_id == company_id
    if isinstance(instance, RevenueEvidence):
        return instance.project.company_id == company_id
    if isinstance(instance, ProjectAssignment):
        return instance.project.company_id == company_id
    if isinstance(instance, ProjectTask):
        return instance.project.company_id == company_id if instance.project_id else instance.stage.company_id == company_id
    if hasattr(instance, 'project_id') and instance.project_id:
        return instance.project.company_id == company_id
    if hasattr(instance, 'stage_id') and instance.stage_id:
        return instance.project is None or instance.project.company_id == company_id
    return False


def _can_delete(profile, user, entity, instance):
    admin = _admin(profile, user)
    if admin:
        return True
    if profile.role == Role.FINANCE:
        if entity in ('company', 'department', 'position', 'cost-center', 'expense-category',
                      'staff', 'appointment', 'project', 'assignment', 'stage', 'task',
                      'department-scope', 'management-scope'):
            return False
        return _in_scope(profile, user, instance)
    if profile.role == Role.LEAD:
        if entity == 'budget':
            if not _project_lead_scope(profile, user, instance.project):
                return False
            return _budget_draft_only(instance)
        if entity == 'entry':
            if not _project_lead_scope(profile, user, instance.project):
                return False
            return _entry_draft_only(instance)
        return False
    if profile.role == Role.MEMBER:
        return entity == 'entry' and instance.author_id == user.pk and _entry_draft_only(instance)
    return False


def _project_lead_scope(profile, user, project):
    if project.lead_id == user.pk:
        return True
    return ProjectAssignment.objects.filter(
        project=project, user=user, role=ProjectAssignment.LEAD, legacy=False,
        starts_on__lte=timezone.localdate(),
    ).filter(Q(ends_on__isnull=True) | Q(ends_on__gte=timezone.localdate())).exists()


def _budget_draft_only(instance):
    if instance.withdrawn or instance.frozen or instance.returned_reason:
        return False
    if FinalAccount.objects.filter(project=instance.project).exists():
        return False
    if FinalAccountDraft.objects.filter(budget=instance).exists():
        return False
    if FinancialVersion.objects.filter(kind='budget', source_id=instance.pk,
                                       action__in=('monthly_submitted', 'freeze', 'frozen',
                                                   'return-budget', 'returned', 'final')).exists():
        return False
    return not instance.project.budgets.filter(pk__gt=instance.pk, frozen=True).exists()


def _entry_draft_only(instance):
    if instance.withdrawn or instance.posted:
        return False
    if instance.project_review != 'pending' or instance.resource_review != 'pending':
        return False
    if FinalAccount.objects.filter(project=instance.project).exists():
        return False
    return not FinancialVersion.objects.filter(kind='entry', source_id=instance.pk,
                                               action__in=('review', 'reviewed', 'post', 'posted', 'final')).exists()


def _delete_company(instance):
    if (instance.appointments.exists() or instance.projects.exists() or instance.staff.exists()
            or instance.cost_centers.exists() or instance.expense_categories.exists()
            or instance.management_scopes.exists() or instance.allocations.exists()
            or instance.project_stages.exists() or instance.departments.exists()):
        return fail('公司仍有关联任职、项目或档案，不能删除；请改为停用。')
    instance.delete()
    return JsonResponse({'id': instance.pk, 'deleted': True})


def _delete_department(instance):
    if (instance.children.exists() or instance.appointments.exists() or instance.staff_profiles.exists()
            or instance.owned_projects.exists() or instance.cost_centers.exists()
            or instance.authorizations.exists() or instance.management_scopes.exists()
            or instance.allocations.exists() or instance.costs.exists() or instance.entries.exists()
            or AllocationRule.objects.filter(department=instance).exists()):
        return fail('部门仍有关联下级、员工、项目或成本数据，不能删除；请改为停用。')
    instance.delete()
    return JsonResponse({'id': instance.pk, 'deleted': True})


def _delete_position(instance):
    if instance.staff_profiles.exists() or instance.appointments.exists():
        return fail('岗位仍被员工任职引用，不能删除；请改为停用。')
    instance.delete()
    return JsonResponse({'id': instance.pk, 'deleted': True})


def _delete_cost_center(instance):
    if instance.staff_profiles.exists() or instance.appointments.exists() or instance.projects.exists():
        return fail('成本中心仍被员工或项目引用，不能删除；请改为停用。')
    instance.delete()
    return JsonResponse({'id': instance.pk, 'deleted': True})


def _delete_expense_category(instance):
    if Entry.objects.filter(expense_category=instance.code, project__company=instance.company).exists():
        return fail('费用类别已有历史填报记录，不能删除；请改为停用。')
    instance.delete()
    return JsonResponse({'id': instance.pk, 'deleted': True})


def _delete_project(instance):
    if (instance.entries.exists() or instance.budgets.exists() or instance.costs.exists()
            or instance.revenue_evidence.exists() or hasattr(instance, 'final_account')
            or hasattr(instance, 'final_account_draft')
            or instance.completion_forecasts.exists() or instance.tasks.exists()):
        return fail('项目已有预算、投入、收入、决算或预测记录，不能删除；请改为归档。')
    if FinancialVersion.objects.filter(kind='project', source_id=instance.pk).exists():
        return fail('项目档案已留有审计版本，不能删除；请改为归档。')
    if CompletionForecast.objects.filter(project=instance).exists():
        return fail('项目已有预计完工成本快照，不能删除；请改为归档。')
    if instance.assignments.exists() or instance.stages.exists() or instance.milestones.exists() or instance.monthly_plans.exists():
        return fail('项目仍有分派、阶段、里程碑或月计划，不能删除；请先清理草稿或改为归档。')
    instance.archived = True
    instance.save(update_fields=('archived',))
    return JsonResponse({'id': instance.pk, 'deleted': True, 'archived': True})


def _delete_assignment(instance):
    if instance.legacy:
        return fail('历史待确认分派请保留并维护有效期，不能删除。')
    if instance.role == ProjectAssignment.LEAD and instance.project.lead_id == instance.user_id:
        return fail('当前项目负责人不能直接删除，请先改派项目负责人。')
    if instance.role == ProjectAssignment.DELEGATE and instance.project.alternate_id == instance.user_id:
        return fail('当前代理审核人不能直接删除，请先改派代理审核人。')
    instance.delete()
    return JsonResponse({'id': instance.pk, 'deleted': True})


def _delete_stage(instance):
    if instance.tasks.exists() or (instance.project and instance.project.stages.filter(active=True).count() <= 1):
        return fail('阶段仍有任务，或是项目唯一阶段，不能删除；请改为停用。')
    instance.delete()
    return JsonResponse({'id': instance.pk, 'deleted': True})


def _delete_task(instance):
    project = instance.project or (instance.stage.project if instance.stage_id else None)
    if Entry.objects.filter(project=project, stage=instance.stage.name, task=instance.name).exists():
        return fail('任务已有历史工时记录，不能删除；请改为停用。')
    instance.delete()
    return JsonResponse({'id': instance.pk, 'deleted': True})


def _delete_rule(instance):
    if (FinancialVersion.objects.filter(kind='allocation_rule', source_id=instance.pk).exists()
            or Allocation.objects.filter(rule_version__source_id=instance.pk).exists()):
        return fail('分摊规则已有审计或使用版本，不能物理删除；请改为停用。')
    if instance.active:
        return fail('启用的分摊规则不能直接删除；请先停用并保留历史配置。')
    instance.delete()
    return JsonResponse({'id': instance.pk, 'deleted': True})


def _delete_rate(instance):
    if (FinancialVersion.objects.filter(kind='rate', source_id=instance.pk).exists()
            or Cost.objects.filter(entry__author=instance.user, occurred_on__range=(
                instance.starts_on, instance.ends_on or timezone.localdate())).exists()):
        return fail('费率已有审计版本或入账来源，不能删除；请保留并按后续期间新增。')
    instance.delete()
    return JsonResponse({'id': instance.pk, 'deleted': True})


def _delete_budget(instance, user, reason):
    project = instance.project
    if instance.withdrawn:
        return fail('该预算草稿已经撤回，无需重复操作。', 409)
    if instance.frozen or instance.returned_reason:
        return fail('冻结或退回的预算版本不能删除。')
    if FinalAccount.objects.filter(project=project).exists():
        return fail('项目已最终决算，预算版本锁定。')
    if FinalAccountDraft.objects.filter(budget=instance).exists():
        return fail('预算已用于决算预填写，不能删除。')
    if not _budget_draft_only(instance):
        return fail('预算已提交审核或冻结，不能删除。')
    instance.withdrawn = True
    instance.withdrawn_at = timezone.now()
    instance.withdrawn_by = user
    instance.withdraw_reason = reason
    instance.save(update_fields=('withdrawn', 'withdrawn_at', 'withdrawn_by', 'withdraw_reason'))
    return JsonResponse({'id': instance.pk, 'deleted': True, 'withdrawn': True})


def _delete_entry(instance, user, reason):
    if instance.withdrawn:
        return fail('该投入草稿已经撤回，无需重复操作。', 409)
    if instance.posted or FinalAccount.objects.filter(project=instance.project).exists():
        return fail('已入账或已决算项目的投入不能删除。')
    if instance.project_review != 'pending' or instance.resource_review != 'pending':
        return fail('投入已进入审批链，不能物理删除；请走退回流程并保留审批记录。')
    if FinancialVersion.objects.filter(kind='entry', source_id=instance.pk,
                                       action__in=('review', 'reviewed', 'post', 'posted', 'final')).exists():
        return fail('投入已留有财务版本，不能删除。')
    instance.withdrawn = True
    instance.withdrawn_at = timezone.now()
    instance.withdrawn_by = user
    instance.withdraw_reason = reason
    instance.save(update_fields=('withdrawn', 'withdrawn_at', 'withdrawn_by', 'withdraw_reason'))
    return JsonResponse({'id': instance.pk, 'deleted': True, 'withdrawn': True})


def _delete_allocation(instance):
    if instance.status == 'posted' or Cost.objects.filter(allocation=instance).exists():
        return fail('已入账分摊批次不能删除；需要更正请走分摊冲回流程。')
    if FinalAccount.objects.filter(project__costs__allocation=instance).exists():
        return fail('分摊涉及已决算项目，不能删除。')
    if instance.rule_version_id:
        return fail('按已配置规则生成的分摊批次须保留规则版本依据，不能物理删除。')
    instance.delete()
    return JsonResponse({'id': instance.pk, 'deleted': True})


def _delete_evidence(instance, user, reason):
    if hasattr(instance, 'withdrawal'):
        return fail('该收入凭据已经撤回，无需重复操作。', 409)
    if instance.recognitions.exists() or FinalAccount.objects.filter(project=instance.project).exists():
        return fail('凭据已有收入确认或项目已决算，不能删除；收入确认可走冲销。')
    RevenueEvidenceWithdrawal.objects.create(evidence=instance, reason=reason, actor=user)
    return JsonResponse({'id': instance.pk, 'deleted': True, 'withdrawn': True})


def _delete_final_draft(instance, user, reason):
    if FinalAccount.objects.filter(project=instance.project).exists():
        return fail('项目已最终决算，预填写锁定。')
    if instance.withdrawn:
        return fail('该决算预填写已经撤回，无需重复操作。', 409)
    instance.withdrawn = True
    instance.withdrawn_at = timezone.now()
    instance.withdrawn_by = user
    instance.withdraw_reason = reason
    instance.save(update_fields=('withdrawn', 'withdrawn_at', 'withdrawn_by', 'withdraw_reason'))
    return JsonResponse({'id': instance.pk, 'deleted': True, 'withdrawn': True})


def _delete_milestone(instance):
    if FinalAccount.objects.filter(project=instance.project).exists():
        return fail('项目已最终决算，里程碑锁定。')
    instance.active = False
    instance.save(update_fields=('active',))
    return JsonResponse({'id': instance.pk, 'deleted': True})


def _delete_plan(instance):
    if instance.actual or instance.month < timezone.localdate().replace(day=1):
        return fail('已入账或已过去月份的成本计划不能删除；可改为停用。')
    if FinalAccount.objects.filter(project=instance.project).exists():
        return fail('项目已最终决算，成本计划锁定。')
    instance.active = False
    instance.save(update_fields=('active',))
    return JsonResponse({'id': instance.pk, 'deleted': True})


def _delete_staff(instance):
    if (instance.user.appointments.exists()
            or instance.user.erp_entries.exists() or instance.user.erp_rates.exists()
            or instance.user.project_assignments.exists()
            or instance.user.erp_led_projects.exists() or instance.user.erp_review_projects.exists()
            or instance.user.erp_projects.exists() or instance.user.erp_costs.exists()
            or instance.department_authorizations.exists() or instance.management_scopes.exists()
            or instance.user.created_allocations.exists()
            or instance.user.created_erp_rates.exists()
            or instance.user.updated_budget_lines.exists()
            or instance.user.created_final_drafts.exists()
            or instance.user.updated_final_drafts.exists()
            or instance.user.updated_erp_parameters.exists()
            or BusinessSubmission.objects.filter(user=instance.user).exists()
            or BusinessDeletion.objects.filter(actor=instance.user).exists()
            or ActionLog.objects.filter(actor=instance.user).exists()):
        return fail('人员仍有关联任职、项目、投入、费率或授权，不能删除；请改为停用账号。')
    instance.delete()
    return JsonResponse({'id': instance.pk, 'deleted': True})


def _delete_appointment(instance):
    if instance.legacy:
        return fail('历史任职记录须保留并维护有效期，不能删除。')
    if instance.ends_on is None or instance.ends_on >= timezone.localdate():
        return fail('当前或未来生效的任职不能直接删除；请维护失效日期或新增后续任职。')
    instance.delete()
    return JsonResponse({'id': instance.pk, 'deleted': True})


def _delete_department_scope(instance):
    instance.delete()
    return JsonResponse({'id': instance.pk, 'deleted': True})


def _delete_management_scope(instance):
    instance.delete()
    return JsonResponse({'id': instance.pk, 'deleted': True})


@serialize_sqlite_write
def delete_instance(request_user, profile, entity, object_id, reason):
    if isinstance(entity, type):
        model = entity
        entity = ENTITY_FOR_MODEL.get(model)
    else:
        model = DELETEABLE_ENTITIES.get(entity, (None, None))[1]
    if model is None or entity is None:
        return fail('删除对象不存在。', 404)
    try:
        with transaction.atomic():
            instance = model.objects.select_for_update().filter(pk=object_id).first()
            if instance is None:
                return fail('记录不存在或已经删除。', 404)
            if not _in_scope(profile, request_user, instance):
                return fail('记录不在当前授权范围。', 403)
            if not _can_delete(profile, request_user, entity, instance):
                return fail('当前角色没有删除权限，或该记录已进入生效流程。', 403)
            if entity == 'project':
                instance = lock_project(instance.pk)
            before_snapshot = _snapshot(instance)
            before_label = _label(entity, instance)
            handlers = {
                'company': _delete_company, 'department': _delete_department,
                'position': _delete_position, 'cost-center': _delete_cost_center,
                'expense-category': _delete_expense_category, 'project': _delete_project,
                'assignment': _delete_assignment, 'stage': _delete_stage,
                'task': _delete_task, 'allocation-rule': _delete_rule,
                'rate': _delete_rate, 'budget': _delete_budget, 'entry': _delete_entry,
                'allocation': _delete_allocation, 'evidence': _delete_evidence,
                'final-draft': _delete_final_draft, 'milestone': _delete_milestone,
                'monthly-plan': _delete_plan, 'staff': _delete_staff,
                'appointment': _delete_appointment, 'department-scope': _delete_department_scope,
                'management-scope': _delete_management_scope,
            }
            if entity in ('budget', 'entry', 'evidence', 'final-draft'):
                response = handlers[entity](instance, request_user, reason)
            else:
                response = handlers[entity](instance)
            if response.status_code >= 400:
                transaction.set_rollback(True)
                return response
            if response.status_code == 200:
                _audit(request_user, _deletion_instance(request_user, entity, instance, response),
                       entity, reason, object_id=object_id, label=before_label, snapshot=before_snapshot)
            return response
    except ProtectedError:
        return fail('记录仍被关联业务引用，不能删除。')
    except IntegrityError:
        return fail('记录仍被关联业务引用，不能删除。')
    except ValidationError as exc:
        return fail(' '.join(exc.messages), 422)


def delete_draft(request, profile, entity, object_id):
    if entity not in DELETEABLE_ENTITIES:
        return fail('删除对象不存在。', 404)
    try:
        data = json.loads(request.body) if request.body else {}
    except (ValueError, UnicodeError):
        return fail('请输入有效的 JSON。', 422)
    reason = str(data.get('reason', '')).strip()
    if not reason or len(reason) > 255:
        return fail('请填写不超过 255 字的撤回原因。', 422)
    return delete_instance(request.user, profile, entity, object_id, reason)
