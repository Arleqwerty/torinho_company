from decimal import Decimal
from django.conf import settings
from django.db import models
from django.utils import timezone


class CustomerPayment(models.Model):
    class Method(models.TextChoices):
        EFECTIVO = "efectivo", "Efectivo (Caja 1111)"
        QR = "qr", "QR (Banco 1112)"
        BANCO = "banco", "Transferencia / Depósito (Banco 1112)"

    order = models.ForeignKey("sales.Order", on_delete=models.PROTECT, related_name="payments")
    client = models.ForeignKey("sales.Client", on_delete=models.PROTECT, related_name="payments")
    payment_date = models.DateField("Fecha cobro", default=timezone.localdate, db_index=True)
    amount = models.DecimalField("Monto cobrado (Bs)", max_digits=14, decimal_places=2)
    method = models.CharField("Medio de cobro", max_length=16, choices=Method.choices, default=Method.EFECTIVO)
    reference = models.CharField("Referencia / Comprobante", max_length=80, blank=True, default="")
    notes = models.CharField("Observaciones", max_length=240, blank=True, default="")
    journal_entry = models.ForeignKey(
        "accounting.JournalEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="customer_payments"
    )
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-payment_date", "-id"]
        verbose_name = "Cobro a Cliente"
        verbose_name_plural = "Cobros a Clientes (CxC)"


class SupplierPayment(models.Model):
    class Method(models.TextChoices):
        CAJA = "caja", "Caja M/N (1111)"
        BANCO = "banco", "Banco / Transferencia (1112)"

    purchase = models.ForeignKey("inventory.Purchase", on_delete=models.PROTECT, related_name="supplier_payments")
    supplier_name = models.CharField(max_length=140)
    payment_date = models.DateField("Fecha pago", default=timezone.localdate, db_index=True)
    amount = models.DecimalField("Monto pagado (Bs)", max_digits=14, decimal_places=2)
    method = models.CharField("Medio de pago", max_length=16, choices=Method.choices, default=Method.BANCO)
    reference = models.CharField("Referencia", max_length=80, blank=True, default="")
    notes = models.CharField("Observaciones", max_length=240, blank=True, default="")
    journal_entry = models.ForeignKey(
        "accounting.JournalEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="supplier_payments"
    )
    paid_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-payment_date", "-id"]
        verbose_name = "Pago a Proveedor"
        verbose_name_plural = "Pagos a Proveedores (CxP)"


class CashRegisterClose(models.Model):
    close_date = models.DateField("Fecha arqueo", unique=True, default=timezone.localdate)
    expected_cash = models.DecimalField("Efectivo esperado sistema (Bs)", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    counted_cash = models.DecimalField("Efectivo contado físico (Bs)", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    difference = models.DecimalField("Diferencia (Sobrante / Faltante)", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    notes = models.CharField("Observaciones", max_length=300, blank=True, default="")
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-close_date"]
        verbose_name = "Arqueo de Caja Diario"
        verbose_name_plural = "Arqueos de Caja Diarios"
