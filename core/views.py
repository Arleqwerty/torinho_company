from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST

from .models import AuditLog, Notification


def _alerts_for_user(user):
    qs = Notification.objects.all()
    if user.role != "admin":
        qs = qs.filter(Q(target_role="") | Q(target_role=user.role))
    return qs


@login_required
def alerts_badge(request):
    unread = _alerts_for_user(request.user).filter(is_read=False).count()
    return render(request, "partials/_alerts_badge.html", {"unread_count": unread})


@login_required
def alerts_list(request):
    alerts = _alerts_for_user(request.user)[:12]
    return render(request, "partials/_alerts_list.html", {"alerts": alerts})


@login_required
@require_POST
def mark_alert_read(request, pk: int):
    alert = get_object_or_404(Notification, pk=pk)
    alert.is_read = True
    alert.save(update_fields=["is_read"])
    alerts = _alerts_for_user(request.user)[:12]
    response = render(request, "partials/_alerts_list.html", {"alerts": alerts})
    response["HX-Trigger"] = "alertsUpdated"
    return response


@login_required
def audit_log_view(request):
    logs = AuditLog.objects.select_related("user")[:120]
    return render(request, "core/audit_log.html", {"logs": logs})
