from decimal import Decimal
from django.conf import settings
from django.db import models
from django.utils import timezone


class Recipe(models.Model):
    product = models.ForeignKey(
        "inventory.FinishedProduct", on_delete=models.CASCADE, related_name="recipes"
    )
    version = models.PositiveIntegerField("Versión", default=1)
    name = models.CharField("Nombre de fórmula", max_length=160)
    base_yield_kg = models.DecimalField(
        "Rendimiento base del lote", max_digits=12, decimal_places=4, default=Decimal("60.0000")
    )
    notes = models.TextField("Notas técnicas", blank=True, default="")
    is_active = models.BooleanField("Vigente", default=True, db_index=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="recipes_created"
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="recipes_approved"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["product__code", "-version"]
        unique_together = ("product", "version")
        verbose_name = "Receta"
        verbose_name_plural = "Recetas"

    def __str__(self):
        return f"{self.product.code} · {self.name} (v{self.version})"


class RecipeItem(models.Model):
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name="items")
    raw_material = models.ForeignKey(
        "inventory.RawMaterial", on_delete=models.PROTECT, related_name="recipe_usages"
    )
    quantity = models.DecimalField("Cantidad base", max_digits=14, decimal_places=4)
    unit = models.CharField("Unidad", max_length=12, default="kg")

    class Meta:
        ordering = ["raw_material__category", "raw_material__code"]
        verbose_name = "Ingrediente de Receta"
        verbose_name_plural = "Ingredientes de Receta"


class RecipeChangeRequest(models.Model):
    class ChangeType(models.TextChoices):
        PERMANENTE = "permanente", "Cambio permanente (nueva versión)"
        EXCEPCION_LOTE = "excepcion_lote", "Sustitución excepcional para 1 lote"

    class Status(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente de Contabilidad"
        APROBADA = "aprobada", "Aprobada"
        RECHAZADA = "rechazada", "Rechazada"

    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name="change_requests")
    change_type = models.CharField("Tipo de cambio", max_length=20, choices=ChangeType.choices, default=ChangeType.EXCEPCION_LOTE)
    reason = models.TextField("Motivo / Justificación")
    proposed_items = models.JSONField("Detalle propuesto")
    status = models.CharField("Estado", max_length=16, choices=Status.choices, default=Status.PENDIENTE, db_index=True)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="recipe_requests_made"
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="recipe_requests_reviewed"
    )
    review_notes = models.TextField("Observaciones de Contabilidad", blank=True, default="")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Solicitud de Cambio de Receta"
        verbose_name_plural = "Solicitudes de Cambio de Receta"


class ProductionOrder(models.Model):
    class Status(models.TextChoices):
        BORRADOR = "borrador", "Borrador"
        COMPLETADO = "completado", "Completado y Contabilizado"
        ANULADO = "anulado", "Anulado"

    code = models.CharField("Código Lote", max_length=24, unique=True, db_index=True)
    product = models.ForeignKey(
        "inventory.FinishedProduct", on_delete=models.PROTECT, related_name="production_orders"
    )
    recipe = models.ForeignKey(Recipe, on_delete=models.PROTECT, related_name="production_orders")
    override_request = models.ForeignKey(
        RecipeChangeRequest, on_delete=models.SET_NULL, null=True, blank=True, related_name="production_orders"
    )
    production_date = models.DateField("Fecha de producción", default=timezone.localdate, db_index=True)
    planned_yield = models.DecimalField("Rendimiento planeado", max_digits=12, decimal_places=4, default=Decimal("60.0000"))
    actual_yield = models.DecimalField("Rendimiento real obtenido", max_digits=12, decimal_places=4, default=Decimal("60.0000"))
    input_weight_kg = models.DecimalField("Peso masa entrada (kg)", max_digits=12, decimal_places=4, default=Decimal("0.0000"))
    process_loss_pct = models.DecimalField("Merma de proceso (%)", max_digits=6, decimal_places=2, default=Decimal("0.00"))
    total_cost = models.DecimalField("Costo real del lote (Bs)", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    unit_cost = models.DecimalField("Costo unitario real (Bs)", max_digits=14, decimal_places=4, default=Decimal("0.0000"))
    status = models.CharField("Estado", max_length=16, choices=Status.choices, default=Status.COMPLETADO, db_index=True)
    notes = models.CharField("Observaciones", max_length=300, blank=True, default="")
    journal_entry = models.ForeignKey(
        "accounting.JournalEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="production_orders"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="productions_created"
    )
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-production_date", "-id"]
        verbose_name = "Orden de Producción"
        verbose_name_plural = "Órdenes de Producción"

    def __str__(self):
        return f"{self.code} · {self.product.name} ({self.actual_yield} {self.product.unit_label})"


class ProductionConsumption(models.Model):
    order = models.ForeignKey(ProductionOrder, on_delete=models.CASCADE, related_name="consumptions")
    raw_material = models.ForeignKey("inventory.RawMaterial", on_delete=models.PROTECT)
    material_name = models.CharField(max_length=140)
    unit = models.CharField(max_length=12)
    planned_qty = models.DecimalField(max_digits=14, decimal_places=4)
    actual_qty = models.DecimalField(max_digits=14, decimal_places=4)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4)
    total_cost = models.DecimalField(max_digits=14, decimal_places=2)
