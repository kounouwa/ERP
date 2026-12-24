from uuid import UUID, uuid4

from django import forms
from django.contrib import admin
from django.db import transaction
from django.http import HttpResponse, HttpResponseRedirect
from django.utils import timezone

from .models import (
    ActionLog, Allocation, AllocationRule, Budget, BusinessDeletion, Company, Cost, CostCenter, Department,
    DepartmentAuthorization, EmployeeAppointment, Entry, ExpenseCategory, FinalAccount,
    FinalAccountDraft, FinancialVersion, ManagementScope, Position, Project, ProjectAssignment,
    ProjectStage, ProjectTask, RevenueEvidence, RevenueEvidenceWithdrawal, Role, StaffProfile, StaffRate,
)
from .locking import serialize_sqlite_write
from .submissions import NumberUnavailable, claim, next_number
from .services import covers, employee_company, profile_for
from .organization import assign_current_role, default_organization_company, update_project_members
from .versions import project_data, record
from .deletions import delete_instance


class SuperuserOnly(admin.ModelAdmin):
    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    has_change_permission = has_view_permission
    has_add_permission = has_view_permission

    def has_delete_permission(self, request, obj=None):
        return False

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop('delete_selected', None)
        return actions

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        ActionLog.objects.create(actor=request.user, action="admin_save",
            target=f"{obj._meta.model_name}:{obj.pk}", details={"fields": form.changed_data})

    def delete_model(self, request, obj):
        raise PermissionError("请在业务页面使用带原因和审计的撤回流程。")



class NumberedAdmin(SuperuserOnly):
    change_form_template = 'operations/project_change_form.html'
    number_field = 'code'
    default_company = False

    @admin.display(description='编号')
    def number_display(self, obj):
        return (getattr(obj, self.number_field) or "待补发") if obj and obj.pk else '系统自动生成（按当前有效最大号升序递增）'

    @serialize_sqlite_write
    @transaction.atomic
    def add_view(self, request, form_url='', extra_context=None):
        if not self.number_prefix:
            return super().add_view(request, form_url, extra_context)
        context = {**(extra_context or {}), 'project_submission': str(uuid4())}
        if request.method != 'POST' or not self.has_add_permission(request):
            return super().add_view(request, form_url, context)
        try:
            key = UUID(request.POST.get('submissionId', ''))
            if key.version != 4:
                raise ValueError
        except ValueError:
            return HttpResponse('提交标识无效，请重新打开新增页面。', status=422)
        context['project_submission'] = str(key)
        values = {key: values for key, values in request.POST.lists()
                  if key not in ('csrfmiddlewaretoken', 'submissionId', self.number_field)}
        receipt, created, matches = claim(request.user, f'admin:{self.model._meta.model_name}', key, values)
        if not created:
            if not matches:
                return HttpResponse('该提交标识已用于其他内容。', status=409)
            return HttpResponseRedirect(receipt.response['location'])
        try:
            request.erp_number = next_number(self.model, self.number_field, self.number_prefix)
        except NumberUnavailable as exc:
            transaction.set_rollback(True)
            return HttpResponse(str(exc), status=409)
        response = super().add_view(request, form_url, context)
        if response.status_code != 302:
            transaction.set_rollback(True)
            return response
        receipt.response = {'location': response['Location'], self.number_field: request.erp_number}
        receipt.status = response.status_code
        receipt.save(update_fields=('response', 'status'))
        return response

    def get_readonly_fields(self, request, obj=None):
        if not self.number_prefix:
            return super().get_readonly_fields(request, obj)
        return (*super().get_readonly_fields(request, obj), 'number_display')

    def get_exclude(self, request, obj=None):
        if not self.number_prefix:
            return super().get_exclude(request, obj)
        return (*(super().get_exclude(request, obj) or ()), self.number_field)

    def get_changeform_initial_data(self, request):
        initial = super().get_changeform_initial_data(request)
        if self.default_company and 'company' not in initial:
            selected = default_organization_company(Company.objects.all())
            if selected:
                initial['company'] = selected
        return initial

    def save_model(self, request, obj, form, change):
        if not self.number_prefix:
            return super().save_model(request, obj, form, change)
        if not change:
            setattr(obj, self.number_field, request.erp_number)
        elif not getattr(obj, self.number_field):
            # Changing a legacy blank-number record allocates only on a valid POST.
            stored = self.model.objects.select_for_update().get(pk=obj.pk)
            number = getattr(stored, self.number_field)
            setattr(obj, self.number_field, number or next_number(self.model, self.number_field, self.number_prefix))
        super().save_model(request, obj, form, change)


class SafeDeleteAdmin(NumberedAdmin):
    def get_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def change_view(self, request, object_id, form_url='', extra_context=None):
        if request.user.is_superuser:
            obj = self.get_object(request, object_id)
            if obj is not None:
                context = {**(extra_context or {}), 'delete_url': request.path + 'delete/'}
                return super().change_view(request, object_id, form_url, context)
        return super().change_view(request, object_id, form_url, extra_context)

    def delete_view(self, request, object_id, extra_context=None):
        if not request.user.is_superuser:
            return HttpResponse('只有系统管理员可以撤回或归档。', status=403)
        if request.method != 'POST':
            obj = self.get_object(request, object_id)
            if obj is None:
                return HttpResponse('记录不存在或已经删除。', status=404)
            from django.template.response import TemplateResponse
            context = {
                **(extra_context or {}), 'title': f'撤回 {self.model._meta.verbose_name}',
                'subtitle': str(obj), 'object': obj, 'object_id': object_id,
                'has_view_permission': True, 'has_change_permission': True,
                'has_delete_permission': True, 'opts': self.model._meta,
                'app_label': self.model._meta.app_label,
            }
            return TemplateResponse(request, 'operations/admin_delete_confirm.html', context)
        reason = str(request.POST.get('delete_reason', '')).strip()
        if not reason or len(reason) > 255:
            return HttpResponse('请填写不超过 255 字的撤回原因。', status=422)
        obj = self.get_object(request, object_id)
        if obj is None:
            return HttpResponse('记录不存在或已经删除。', status=404)
        profile = profile_for(request.user)
        if profile is None:
            from types import SimpleNamespace
            from .services import ADMIN_ROLE
            profile = SimpleNamespace(role=ADMIN_ROLE, effective_company_id=None)
        response = delete_instance(request.user, profile, self.model, int(object_id), reason)
        if response.status_code >= 400:
            return response
        self.message_user(request, '记录已按受审计流程撤回或归档。')
        return HttpResponseRedirect(request.path.rsplit('delete/', 1)[0])

class ImmutableRecords(SuperuserOnly):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Company)
class CompanyAdmin(SafeDeleteAdmin):
    number_prefix = 'COM'
    list_display = ("code", "name", "active")
    search_fields = ("code", "name")


@admin.register(Department)
class DepartmentAdmin(SafeDeleteAdmin):
    number_prefix = 'DEP'
    default_company = True
    list_display = ("code", "name", "company", "parent", "legacy", "active")
    list_filter = ("company", "legacy", "active")
    search_fields = ("code", "name")
    autocomplete_fields = ("company", "parent")

    def get_readonly_fields(self, request, obj=None):
        common = super().get_readonly_fields(request, obj)
        return (*common, "company", "legacy") if obj else (*common, "legacy")

    def get_form(self, request, obj=None, **kwargs):
        form_class = super().get_form(request, obj, **kwargs)

        class DepartmentForm(form_class):
            def clean(self):
                data = super().clean()
                company = data.get("company") or self.instance.company
                parent = data.get("parent")
                if parent and parent.company_id != getattr(company, "pk", None):
                    self.add_error("parent", "上级部门必须属于同一公司。")
                seen = {self.instance.pk}
                while parent:
                    if parent.pk in seen:
                        self.add_error("parent", "上级部门不能是本部门或其下级部门。")
                        break
                    seen.add(parent.pk)
                    parent = parent.parent
                return data

        return DepartmentForm


class OrganizationCatalogAdmin(SafeDeleteAdmin):
    list_display = ("code", "name", "active")
    search_fields = ("code", "name")


@admin.register(Position)
class PositionAdmin(OrganizationCatalogAdmin):
    number_prefix = 'POS'


@admin.register(CostCenter)
class CostCenterAdmin(OrganizationCatalogAdmin):
    number_prefix = 'CC'
    default_company = True


@admin.register(ExpenseCategory)
class ExpenseCategoryAdmin(OrganizationCatalogAdmin):
    number_prefix = 'EXP'
    default_company = True


@admin.register(StaffProfile)
class StaffProfileAdmin(SafeDeleteAdmin):
    number_prefix = 'EMP'
    number_field = 'employee_code'
    default_company = True
    list_display = ("user", "role", "company", "home_department", "position", "active")
    list_filter = ("role", "company", "active")
    search_fields = ("user__username", "user__first_name", "employee_code")
    autocomplete_fields = ("user", "company", "home_department", "position", "cost_center")

    def get_readonly_fields(self, request, obj=None):
        if obj and obj.user.appointments.filter(is_primary=True).exists():
            return (*super().get_readonly_fields(request, obj), "user", "company", "home_department", "position", "cost_center", "department")
        return (*super().get_readonly_fields(request, obj), *(("user",) if obj else ()))


@admin.register(EmployeeAppointment)
class EmployeeAppointmentAdmin(ImmutableRecords):
    list_display = ("user", "company", "department", "position", "starts_on", "ends_on", "is_primary", "legacy")
    list_filter = ("company", "department", "is_primary", "legacy")
    autocomplete_fields = ("user", "company", "department", "position", "cost_center")


@admin.register(DepartmentAuthorization, ManagementScope)
class DataScopeAdmin(ImmutableRecords):
    list_display = ("profile", "department")
    autocomplete_fields = ("profile", "department")


@admin.register(StaffRate)
class StaffRateAdmin(ImmutableRecords):
    list_display = ("user", "hourly_rate", "currency", "starts_on", "ends_on", "created_by")
    list_filter = ("currency",)
    autocomplete_fields = ("user", "created_by")


class ProjectForm(forms.ModelForm):
    class Meta:
        model = Project
        fields = "__all__"

    def clean(self):
        data = super().clean()
        if self.instance.pk and FinalAccount.objects.filter(project_id=self.instance.pk).exists() and self.has_changed():
            raise forms.ValidationError("项目已决算并锁定，不能修改项目主数据。")
        lead, alternate = data.get("lead"), data.get("alternate")
        department, company = data.get("owner_department"), data.get("company")
        today = timezone.localdate()
        for field, user in (("lead", lead), ("alternate", alternate)):
            account = profile_for(user) if user else None
            if user and (not account or not user.is_active or not account.active or account.role != Role.LEAD or
                         company and employee_company(user, today) != company.pk):
                self.add_error(field, "请选择已启用的项目负责人账号。")
        if lead and lead == alternate:
            self.add_error("alternate", "代理审核人不能与项目负责人相同。")
        if department and (not company or department.company_id != company.pk or department.legacy):
            self.add_error("owner_department", "主责部门必须属于项目公司。")
        if self.instance.company_id and company and self.instance.company_id != company.pk:
            self.add_error("company", "已有项目的公司不能变更。")
        if "lead" in self.changed_data and self.instance.pk and self.instance.assignments.filter(
                role=ProjectAssignment.LEAD, legacy=False, starts_on=today).exclude(user=lead).filter(covers(today)).exists():
            self.add_error("lead", "今天已有有效负责人，请在项目任职中维护下一任职的日期。")
        members = data.get("members")
        if members is not None and any(not person.is_active or not getattr(profile_for(person), "active", False)
                or company and employee_company(person, today) != company.pk for person in members):
            self.add_error("members", "项目成员必须是已启用的员工账号。")
        return data


@admin.register(Project)
class ProjectAdmin(SafeDeleteAdmin):
    number_prefix = 'PRJ'
    default_company = True
    form = ProjectForm
    list_display = ("code", "name", "company", "owner_department", "phase", "lead", "alternate", "archived")
    list_filter = ("company", "owner_department", "phase", "archived")
    search_fields = ("code", "name")
    autocomplete_fields = ("company", "owner_department", "cost_center", "lead", "alternate", "members")

    def save_model(self, request, obj, form, change):
        if change:
            previous = Project.objects.select_for_update().get(pk=obj.pk)
            form.previous_delegate_id = previous.alternate_id
        if obj.owner_department_id:
            obj.department = obj.owner_department.name[:80]
            obj.ownership_confirmed = not obj.owner_department.legacy
        super().save_model(request, obj, form, change)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        project = form.instance
        today = timezone.localdate()
        if project.company_id and project.ownership_confirmed:
            if not change or "lead" in form.changed_data:
                assign_current_role(project, project.lead, ProjectAssignment.LEAD, today)
            if not change or "alternate" in form.changed_data:
                assign_current_role(project, project.alternate, ProjectAssignment.DELEGATE, today,
                                    previous_id=getattr(form, "previous_delegate_id", None))
            if not change or "members" in form.changed_data:
                update_project_members(project, list(project.members.values_list("pk", flat=True)), today)
        if not change or form.changed_data:
            snapshot = project_data(project)
            snapshot["member_ids"] = list(project.members.order_by("pk").values_list("pk", flat=True))
            record("project", project, "assignment", request.user, snapshot, project.pk)


@admin.register(ProjectAssignment)
class ProjectAssignmentAdmin(ImmutableRecords):
    list_display = ("project", "user", "role", "starts_on", "ends_on")
    list_filter = ("role", "project__company")
    autocomplete_fields = ("project", "user")


@admin.register(ProjectStage)
class ProjectStageAdmin(SafeDeleteAdmin):
    number_prefix = None
    change_form_template = 'admin/change_form.html'

    list_display = ("name", "project", "company", "sort_order", "active")
    list_filter = ("company", "active")
    search_fields = ("name",)
    autocomplete_fields = ("project", "company")


@admin.register(ProjectTask)
class ProjectTaskAdmin(SafeDeleteAdmin):
    number_prefix = None
    change_form_template = 'admin/change_form.html'
    list_display = ("name", "stage", "project", "active")
    list_filter = ("stage", "active")
    autocomplete_fields = ("stage", "project")


class ReadOnlyRecords(SuperuserOnly):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Budget)
class BudgetAdmin(ReadOnlyRecords):
    list_display = ("project", "amount", "frozen", "created_at")
    list_filter = ("frozen", "project__company")


@admin.register(Entry)
class EntryAdmin(ReadOnlyRecords):
    list_display = ("project", "author", "day", "minutes", "expense", "project_review", "resource_review", "posted")
    list_filter = ("project__company", "project_review", "resource_review", "posted")
    search_fields = ("project__code", "author__username", "task", "description")


@admin.register(Allocation)
class AllocationAdmin(ReadOnlyRecords):
    list_display = ("reference", "department", "start", "end", "amount", "method", "status")
    list_filter = ("method", "status", "company")


@admin.register(Cost)
class CostAdmin(ReadOnlyRecords):
    list_display = ("project", "kind", "amount", "person", "department", "occurred_on", "posted_at")
    list_filter = ("kind", "project__company", "occurred_on")


@admin.register(FinalAccount)
class FinalAccountAdmin(ReadOnlyRecords):
    list_display = ("project", "budget", "amount", "confirmed_at", "locked")
    list_filter = ("locked", "project__company")


@admin.register(FinancialVersion)
class FinancialVersionAdmin(ReadOnlyRecords):
    list_display = ("kind", "source_id", "number", "action", "created_at")
    list_filter = ("kind", "action")
    search_fields = ("=source_id", "=project_id")
    readonly_fields = ("kind", "source_id", "number", "project_id", "action", "actor", "payload", "created_at")


@admin.register(ActionLog)
class ActionLogAdmin(ReadOnlyRecords):
    list_display = ("actor", "action", "target", "created_at")
    list_filter = ("action", "created_at")
    search_fields = ("actor__username", "target")
    readonly_fields = ("actor", "action", "target", "details", "created_at")


@admin.register(BusinessDeletion)
class BusinessDeletionAdmin(ReadOnlyRecords):
    list_display = ("entity", "object_id", "label", "actor", "reason", "created_at")
    list_filter = ("entity", "created_at")
    search_fields = ("label", "reason", "actor__username")
    readonly_fields = ("entity", "object_id", "label", "reason", "snapshot", "actor", "created_at")
