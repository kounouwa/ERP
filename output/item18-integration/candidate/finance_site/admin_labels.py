from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin, UserAdmin
from django.contrib.auth.models import Group, User


VERBS = {"add": "新增", "change": "修改", "delete": "删除", "view": "查看"}
MODULES = {
    "admin": "后台管理", "auth": "认证和授权", "contacts": "联系表单",
    "contenttypes": "内容类型", "operations": "ERP 人员与项目", "sessions": "会话",
}


def permission_label(permission):
    verb, _, _ = permission.codename.partition("_")
    content_type = permission.content_type
    model = content_type.model_class()
    if model is None or verb not in VERBS:
        return permission.name
    module = MODULES.get(content_type.app_label, model._meta.app_config.verbose_name)
    return f"{module} | {VERBS[verb]}{model._meta.verbose_name}"


class ChinesePermissionForms:
    def formfield_for_manytomany(self, db_field, request, **kwargs):
        field = super().formfield_for_manytomany(db_field, request, **kwargs)
        if db_field.name in ("permissions", "user_permissions") and field:
            field.label_from_instance = permission_label
        return field


admin.site.unregister((User, Group))


@admin.register(User)
class ChineseUserAdmin(ChinesePermissionForms, UserAdmin):
    pass


@admin.register(Group)
class ChineseGroupAdmin(ChinesePermissionForms, GroupAdmin):
    pass
