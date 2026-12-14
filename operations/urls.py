from django.urls import path

from . import views

urlpatterns = [
    path("session/", views.session),
    path("logout/", views.sign_out),
    path("ledger/", views.ledger),
    path("history/<slug:kind>/<int:source_id>/", views.history),
    path("history/<slug:kind>/<int:source_id>/<int:version_id>/", views.history),
    path("actions/<slug:action>/", views.change),
]
