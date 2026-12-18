from django.urls import path
from . import views

app_name = "core"

urlpatterns = [
    path("alerts/badge/", views.alerts_badge, name="alerts_badge"),
    path("alerts/list/", views.alerts_list, name="alerts_list"),
    path("alerts/<int:pk>/read/", views.mark_alert_read, name="mark_alert_read"),
    path("auditoria/", views.audit_log_view, name="audit_log"),
]
