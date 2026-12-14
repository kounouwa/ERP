from django import forms
from django.contrib import admin

from .models import FinancialVersion, Project, Role, StaffProfile
from .services import profile_for
from .versions import project_data, record


class SuperuserOnly(admin.ModelAdmin):
    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    has_change_permission = has_view_permission
    has_add_permission = has_view_permission
    has_delete_permission = has_view_permission


@admin.register(StaffProfile)
class StaffProfileAdmin(SuperuserOnly):
    list_display = ("user", "role", "department")
    list_filter = ("role", "department")
    search_fields = ("user__username", "department")
    autocomplete_fields = ("user",)


class ProjectForm(forms.ModelForm):
    class Meta:
        model = Project
        fields = "__all__"

    def clean(self):
        data = super().clean()
        lead, alternate = data.get("lead"), data.get("alternate")
        for field, user in (("lead", lead), ("alternate", alternate)):
            if user and (not user.is_active or getattr(profile_for(user), "role", None) != Role.LEAD):
                self.add_error(field, "请选择已启用的项目负责人账号。")
        if lead and lead == alternate:
            self.add_error("alternate", "代理审核人不能与项目负责人相同。")
        members = data.get("members")
        if members is not None and members.exclude(is_active=True, erp_profile__role=Role.MEMBER).exists():
            self.add_error("members", "只能分派已启用的项目成员账号。")
        return data


@admin.register(Project)
class ProjectAdmin(SuperuserOnly):
    form = ProjectForm
    list_display = ("code", "name", "department", "lead", "alternate")
    list_filter = ("department",)
    search_fields = ("code", "name")
    autocomplete_fields = ("lead", "alternate", "members")

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return ("code", "department") if obj and (
            obj.entries.exists() or obj.costs.exists() or obj.budgets.exists()
        ) else ()

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        form.base_fields["alternate"].help_text = "负责人本人提交工时或费用时，由该人员承担项目线审核。"
        return form

    def save_model(self, request, obj, form, change):
        if change:
            Project.objects.select_for_update().get(pk=obj.pk)
        super().save_model(request, obj, form, change)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        project = form.instance
        if not change or form.changed_data:
            snapshot = project_data(project)
            snapshot["member_ids"] = list(project.members.order_by("pk").values_list("pk", flat=True))
            record("project", project, "assignment", request.user, snapshot, project.pk)


@admin.register(FinancialVersion)
class FinancialVersionAdmin(SuperuserOnly):
    list_display = ("kind", "source_id", "number", "action", "created_at")
    list_filter = ("kind", "action")
    search_fields = ("=source_id", "=project_id")
    readonly_fields = ("kind", "source_id", "number", "project_id", "action", "actor", "payload", "created_at")

    def has_add_permission(self, request):
        return False

    has_change_permission = has_add_permission
    has_delete_permission = has_add_permission
