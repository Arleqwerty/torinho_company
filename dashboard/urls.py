from django.urls import path
from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.panel_view, name="panel"),
    path("audit-partial/", views.panel_audit_partial, name="audit_partial"),
]
