from django.urls import path

from . import monthly_views, views

urlpatterns = [
    path("session/", views.session),
    path("logout/", views.sign_out),
    path("usage-guide/", views.usage_guide),
    path("ledger/", views.ledger),
    path("catalog/<int:project_id>/", views.catalog),
    path("organization/", views.organization),
    path("organization/actions/<slug:action>/", views.organization_action),
    path("reports/<slug:kind>/", views.report),
    path("reports/<slug:kind>/csv/", views.report_csv),
    path("forecasts/", views.forecast_summary),
    path("forecasts/projects/<int:project_id>/", views.forecast_history),
    path("forecasts/projects/<int:project_id>/capture/", views.forecast_capture),
    path("forecasts/projects/<int:project_id>/<int:version>/", views.forecast_history),
    path("revenue/", views.revenue_summary),
    path("revenue/projects/<int:project_id>/", views.revenue_project),
    path("revenue/actions/<slug:action>/", views.revenue_action),
    path("projects/<int:project_id>/planning/", views.project_planning),
    path("projects/<int:project_id>/planning/<slug:action>/", views.project_planning_action),
    path("system/", views.system),
    path("monthly/tasks/", monthly_views.tasks),
    path("monthly/projects/<int:project_id>/", monthly_views.detail),
    path("monthly/projects/<int:project_id>/<slug:action>/", monthly_views.action),
    path("history/<slug:kind>/<int:source_id>/", views.history),
    path("history/<slug:kind>/<int:source_id>/<int:version_id>/", views.history),
    path("actions/<slug:action>/", views.change),
    path("delete/<slug:entity>/<int:object_id>/", views.delete_action),
]
