from decimal import Decimal
from django.conf import settings
from django.db import models
from django.db.models import Sum
from django.utils import timezone


class Client(models.Model):
    class ClientType(models.TextChoices):
        TIENDA = "tienda", "Tienda de barrio"
        FRIAL = "frial", "Frial / Carnicería"
        RESTAURANTE = "restaurante", "Restaurante / Pensión"
        MAYORISTA = "mayorista", "Mayorista"

    class PriceTier(models.TextChoices):
        ESTANDAR = "estandar", "Precio Estándar"
        MAYORISTA = "mayorista", "Precio Mayorista"

    name = models.CharField("Nombre comercial", max_length=140)
    contact_name = models.CharField("Contacto", max_length=120, blank=True, default="")
    phone = models.CharField("Teléfono", max_length=24)
    whatsapp = models.CharField("WhatsApp", max_length=24, blank=True, default="")
    address = models.CharField("Dirección", max_length=220, blank=True, default="")
    zone = models.CharField("Zona", max_length=80, blank=True, default="", db_index=True)
    client_type = models.CharField("Tipo", max_length=20, choices=ClientType.choices, default=ClientType.TIENDA)
    price_tier = models.CharField("Lista de precios", max_length=16, choices=PriceTier.choices, default=PriceTier.ESTANDAR)
    credit_limit = models.DecimalField("Límite de crédito (Bs)", max_digits=12, decimal_places=2, default=Decimal("2000.00"))
    lat = models.FloatField("Latitud", null=True, blank=True)
    lng = models.FloatField("Longitud", null=True, blank=True)
    notes = models.TextField("Notas", blank=True, default="")
    active = models.BooleanField("Activo", default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Cliente"
        verbose_name_plural = "Clientes"

    def __str__(self):
        return f"{self.name} ({self.zone or 'La Paz'})"

    @property
    def current_balance(self) -> Decimal:
        agg = self.orders.exclude(status=Order.Status.CANCELADO).aggregate(
            tot=Sum("billable_total"), paid=Sum("paid_amount")
        )
        tot = agg["tot"] or Decimal("0.00")
        paid = agg["paid"] or Decimal("0.00")
        return max(Decimal("0.00"), tot - paid)


class Order(models.Model):
    class PaymentMethod(models.TextChoices):
        EFECTIVO = "efectivo", "Efectivo (Contado)"
        QR = "qr", "QR / Transferencia"
        CREDITO = "credito", "Crédito (CxC)"

    class Status(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente"
        PREPARANDO = "preparando", "Preparando"
        EN_RUTA = "en_ruta", "En ruta / Despachado"
        ENTREGADO = "entregado", "Entregado"
        CANCELADO = "cancelado", "Cancelado"

    code = models.CharField("Código Pedido", max_length=24, unique=True, db_index=True)
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="orders")
    seller = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="orders_sold")
    dispatch_date = models.DateField("Fecha de despacho", default=timezone.localdate, db_index=True)
    payment_method = models.CharField("Forma de pago", max_length=16, choices=PaymentMethod.choices, default=PaymentMethod.EFECTIVO)
    status = models.CharField("Estado", max_length=16, choices=Status.choices, default=Status.PENDIENTE, db_index=True)
    sales_note_number = models.CharField("N.º Nota de Venta", max_length=24, blank=True, default="", db_index=True)
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="notes_issued"
    )
    issued_at = models.DateTimeField(null=True, blank=True)
    billable_total = models.DecimalField("Total Cobrable (Bs)", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    non_billable_cost = models.DecimalField("Costo Salidas Especiales (Bs)", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    paid_amount = models.DecimalField("Monto Cobrado (Bs)", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    comments = models.CharField("Observaciones", max_length=350, blank=True, default="")
    journal_entry = models.ForeignKey(
        "accounting.JournalEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="orders"
    )
    delivered_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-dispatch_date", "-id"]
        verbose_name = "Pedido / Nota de Venta"
        verbose_name_plural = "Pedidos y Notas de Venta"

    def __str__(self):
        return f"{self.sales_note_number or self.code} · {self.client.name}"

    @property
    def balance(self) -> Decimal:
        if self.status == self.Status.CANCELADO:
            return Decimal("0.00")
        return max(Decimal("0.00"), self.billable_total - self.paid_amount)


class OrderItem(models.Model):
    class LineType(models.TextChoices):
        VENTA = "venta", "Venta cobrable"
        PROMOCION = "promocion", "Promoción (no cobrable)"
        BONIFICACION = "bonificacion", "Bonificación (no cobrable)"
        CAMBIO = "cambio", "Cambio (no cobrable)"
        MERMA = "merma", "Merma (no cobrable)"

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("inventory.FinishedProduct", on_delete=models.PROTECT, related_name="order_items")
    product_name = models.CharField(max_length=140)
    sale_type = models.CharField(max_length=12)
    line_type = models.CharField("Tipo de salida", max_length=16, choices=LineType.choices, default=LineType.VENTA)
    quantity = models.DecimalField(max_digits=14, decimal_places=4)
    weight_kg = models.DecimalField("Peso equivalente (kg)", max_digits=14, decimal_places=4, default=Decimal("0.0000"))
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4, default=Decimal("0.0000"))
    subtotal = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    billable_subtotal = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
