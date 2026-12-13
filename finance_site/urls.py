from django.contrib import admin
from django.urls import path

from contacts import views

admin.site.site_header = "项目财务管理后台"
admin.site.site_title = "项目财务管理"
admin.site.index_title = "后台管理"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/csrf/", views.csrf),
    path("api/contact-submissions/", views.submit_contact),
]
