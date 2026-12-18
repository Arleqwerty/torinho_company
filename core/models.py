from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    action = models.CharField(max_length=60)
    model_name = models.CharField(max_length=80)
    object_id = models.CharField(max_length=64, blank=True, default="")
    description = models.TextField()
    before_data = models.JSONField(null=True, blank=True)
    after_data = models.JSONField(null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Registro de Auditoría"
        verbose_name_plural = "Bitácora de Auditoría"

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} · {self.action} ({self.model_name})"


class Notification(models.Model):
    class Level(models.TextChoices):
        INFO = "info", "Información"
        WARNING = "warning", "Advertencia"
        DANGER = "danger", "Crítico / Rojo"
        SUCCESS = "success", "Confirmación"

    class Category(models.TextChoices):
        STOCK = "stock", "Stock Bajo"
        FEFO = "fefo", "Vencimiento Lote"
        RECIPE = "recipe", "Solicitud Receta"
        ACCOUNTING = "accounting", "Revisión Contable"
        TREASURY = "treasury", "Cobros / Caja"

    title = models.CharField(max_length=140)
    message = models.TextField()
    level = models.CharField(max_length=16, choices=Level.choices, default=Level.INFO)
    category = models.CharField(max_length=24, choices=Category.choices, default=Category.STOCK)
    target_role = models.CharField(max_length=24, blank=True, default="")
    link_url = models.CharField(max_length=200, blank=True, default="")
    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["is_read", "-created_at"]
        verbose_name = "Alerta"
        verbose_name_plural = "Alertas del Sistema"

    def __str__(self):
        return f"[{self.get_level_display()}] {self.title}"


def log_audit(
    *,
    user=None,
    action: str,
    model_name: str,
    object_id: str = "",
    description: str = "",
    before_data=None,
    after_data=None,
    request=None,
):
    ip = None
    if request is not None:
        xff = request.META.get("HTTP_X_FORWARDED_FOR")
        ip = xff.split(",")[0].strip() if xff else request.META.get("REMOTE_ADDR")
    return AuditLog.objects.create(
        user=user if getattr(user, "is_authenticated", False) else None,
        action=action,
        model_name=model_name,
        object_id=str(object_id or ""),
        description=description,
        before_data=before_data,
        after_data=after_data,
        ip_address=ip,
    )
