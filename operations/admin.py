from django import forms
from django.contrib import admin
from django.utils import timezone

from .models import (
    ActionLog, Allocation, Budget, Company, Cost, CostCenter, Department,
    DepartmentAuthorization, EmployeeAppointment, Entry, ExpenseCategory, FinalAccount,
    FinancialVersion, ManagementScope, Position, Project, ProjectAssignment,
    ProjectStage, ProjectTask, Role, StaffProfile, StaffRate,
)
from .services import covers, employee_company, profile_for
from .organization import assign_current_role, update_project_members
from .versions import project_data, record


class SuperuserOnly(admin.ModelAdmin):
    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    has_change_permission = has_view_permission
    has_add_permission = has_view_permission
    has_delete_permission = has_view_permission

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        ActionLog.objects.create(actor=request.user, action="admin_save",
            target=f"{obj._meta.model_name}:{obj.pk}", details={"fields": form.changed_data})

    def delete_model(self, request, obj):
        ActionLog.objects.create(actor=request.user, action="admin_delete",
            target=f"{obj._meta.model_name}:{obj.pk}", details={})
        super().delete_model(request, obj)


class ImmutableRecords(SuperuserOnly):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Company)
class CompanyAdmin(SuperuserOnly):
    list_display = ("code", "name", "active")
    search_fields = ("code", "name")
    readonly_fields = ("code",)


@admin.register(Department)
class DepartmentAdmin(SuperuserOnly):
    list_display = ("code", "name", "company", "parent", "legacy", "active")
    list_filter = ("company", "legacy", "active")
    search_fields = ("code", "name")
    autocomplete_fields = ("company", "parent")

    def get_readonly_fields(self, request, obj=None):
        return ("code", "company", "legacy") if obj else ("code", "legacy")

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


@admin.register(Position, CostCenter, ExpenseCategory)
class OrganizationCatalogAdmin(SuperuserOnly):
    list_display = ("code", "name", "active")
    search_fields = ("code", "name")
    readonly_fields = ("code",)


@admin.register(StaffProfile)
class StaffProfileAdmin(SuperuserOnly):
    list_display = ("employee_code", "user", "role", "company", "home_department", "position", "active")
    list_filter = ("role", "company", "active")
    search_fields = ("user__username", "user__first_name", "employee_code")
    autocomplete_fields = ("user", "company", "home_department", "position", "cost_center")

    def get_readonly_fields(self, request, obj=None):
        if obj and obj.user.appointments.filter(is_primary=True).exists():
            return ("employee_code", "user", "company", "home_department", "position", "cost_center", "department")
        return ("employee_code", "user") if obj else ("employee_code",)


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
class ProjectAdmin(SuperuserOnly):
    form = ProjectForm
    readonly_fields = ("code",)
    list_display = ("code", "name", "company", "owner_department", "phase", "lead", "alternate", "archived")
    list_filter = ("company", "owner_department", "phase", "archived")
    search_fields = ("code", "name")
    autocomplete_fields = ("company", "owner_department", "cost_center", "lead", "alternate", "members")

    def has_delete_permission(self, request, obj=None):
        return False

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
class ProjectStageAdmin(SuperuserOnly):
    list_display = ("name", "project", "company", "sort_order", "active")
    list_filter = ("company", "active")
    search_fields = ("name",)
    autocomplete_fields = ("project", "company")


@admin.register(ProjectTask)
class ProjectTaskAdmin(SuperuserOnly):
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
