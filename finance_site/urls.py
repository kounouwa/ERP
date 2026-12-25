from django.conf import settings
from django.contrib import admin
from django.shortcuts import redirect
from django.urls import include, path

from contacts import views
from . import admin_labels

admin.site.site_header = "WD项目成本管理系统管理后台"
admin.site.site_title = "WD项目成本管理系统管理后台"
admin.site.index_title = "WD项目成本管理系统"
admin.site.site_url = settings.ERP_FRONTEND_URL
admin.site.login_template = "operations/admin_login.html"


def frontend_home(request):
    url = settings.ERP_FRONTEND_URL
    if request.GET.get("role_login") == "1":
        url += ("&" if "?" in url else "?") + "role_login=1"
    return redirect(url)


urlpatterns = [
    path("", frontend_home, name="frontend-home"),
    path("api/erp/delivery/", include("delivery.urls")),
    path("api/erp/", include("operations.urls")),
    path("admin/", admin.site.urls),
    path("api/csrf/", views.csrf),
    path("api/contact-submissions/", views.submit_contact),
]
