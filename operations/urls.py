from django.urls import path

from . import views

urlpatterns = [
    path("session/", views.session),
    path("logout/", views.sign_out),
    path("ledger/", views.ledger),
    path("actions/<slug:action>/", views.change),
]
