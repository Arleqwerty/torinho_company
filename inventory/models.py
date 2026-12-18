from decimal import Decimal
from django.conf import settings
from django.db import models
from django.utils import timezone


class Supplier(models.Model):
    name = models.CharField("Proveedor", max_length=140)
    nit = models.CharField("NIT / CI", max_length=32, blank=True, default="")
    phone = models.CharField("Teléfono", max_length=32, blank=True, default="")
    notes = models.TextField("Notas", blank=True, default="")
    active = models.BooleanField("Activo", default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Proveedor"
        verbose_name_plural = "Proveedores"

    def __str__(self):
        return self.name


class RawMaterial(models.Model):
    class Category(models.TextChoices):
        CARNE = "carne", "Carne (Corte de cerdo)"
        INSUMO = "insumo", "Insumo / Aditivo / Empaque"

    class Unit(models.TextChoices):
        KG = "kg", "kg"
        G = "g", "g"
        L = "l", "l"
        ML = "ml", "ml"
        UNIDAD = "unidad", "unidad"

    code = models.CharField("Código", max_length=24, unique=True, db_index=True)
    name = models.CharField("Nombre", max_length=140)
    category = models.CharField("Categoría", max_length=16, choices=Category.choices, default=Category.INSUMO, db_index=True)
    unit = models.CharField("Unidad", max_length=12, choices=Unit.choices, default=Unit.KG)
    stock = models.DecimalField("Stock actual", max_digits=14, decimal_places=4, default=Decimal("0.0000"))
    min_stock = models.DecimalField("Stock mínimo", max_digits=14, decimal_places=4, default=Decimal("5.0000"))
    avg_cost = models.DecimalField("Costo promedio (CPP)", max_digits=14, decimal_places=4, default=Decimal("0.0000"))
    notes = models.CharField("Notas", max_length=300, blank=True, default="")
    active = models.BooleanField("Activo", default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["category", "code"]
        verbose_name = "Materia Prima / Insumo"
        verbose_name_plural = "Materia Prima e Insumos"

    def __str__(self):
        return f"{self.code} · {self.name}"

    @property
    def is_low_stock(self) -> bool:
        return self.stock <= self.min_stock

    @property
    def total_value(self) -> Decimal:
        return (self.stock * self.avg_cost).quantize(Decimal("0.01"))


class Purchase(models.Model):
    class InvoiceType(models.TextChoices):
        CON_FACTURA = "con_factura", "Con Factura (87% Inventario / 13% Crédito Fiscal)"
        SIN_FACTURA_RET_11 = "sin_factura_retencion_11", "Sin Factura c/ Impuesto 11% (8% IUE + 3% IT)"
        SIN_FACTURA_RAU = "sin_factura_sin_retencion", "Sin Factura (RAU / Simplificado 100%)"

    class PaymentMethod(models.TextChoices):
        CAJA = "caja", "Caja M/N (1111)"
        BANCO = "banco", "Banco / QR (1112)"
        CREDITO = "credito", "Crédito Proveedor (2111)"

    code = models.CharField("Código", max_length=24, unique=True, db_index=True)
    supplier = models.ForeignKey(Supplier, on_delete=models.SET_NULL, null=True, blank=True, related_name="purchases")
    supplier_name = models.CharField("Proveedor", max_length=140)
    invoice_type = models.CharField("Modalidad Tributaria", max_length=32, choices=InvoiceType.choices, default=InvoiceType.CON_FACTURA)
    invoice_number = models.CharField("N.º Factura / Recibo", max_length=40, blank=True, default="")
    payment_method = models.CharField("Forma de Pago", max_length=16, choices=PaymentMethod.choices, default=PaymentMethod.CAJA)
    purchase_date = models.DateField("Fecha contable", default=timezone.localdate, db_index=True)
    subtotal_inventory = models.DecimalField("Valor a Inventario (1131)", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    tax_iva = models.DecimalField("Crédito Fiscal IVA (13%)", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    tax_iue = models.DecimalField("Retención IUE (8%)", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    tax_it = models.DecimalField("Retención IT (3%)", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total = models.DecimalField("Total Compra", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    notes = models.CharField("Observaciones", max_length=300, blank=True, default="")
    journal_entry = models.ForeignKey(
        "accounting.JournalEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="purchases"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-purchase_date", "-id"]
        verbose_name = "Compra de Materia Prima"
        verbose_name_plural = "Compras de Materia Prima"

    def __str__(self):
        return f"{self.code} · {self.supplier_name} (Bs {self.total})"


class PurchaseItem(models.Model):
    purchase = models.ForeignKey(Purchase, on_delete=models.CASCADE, related_name="items")
    raw_material = models.ForeignKey(RawMaterial, on_delete=models.PROTECT, related_name="purchase_items")
    material_name = models.CharField(max_length=140)
    unit = models.CharField(max_length=12)
    quantity = models.DecimalField(max_digits=14, decimal_places=4)
    unit_price = models.DecimalField(max_digits=14, decimal_places=4)
    net_unit_cost = models.DecimalField(max_digits=14, decimal_places=4)
    line_total = models.DecimalField(max_digits=14, decimal_places=2)
    expiry_date = models.DateField("Fecha vencimiento lote", null=True, blank=True)


class RawMaterialLot(models.Model):
    """Control FEFO de lotes de materia prima (carne y aditivos perecederos)."""
    raw_material = models.ForeignKey(RawMaterial, on_delete=models.CASCADE, related_name="lots")
    lot_code = models.CharField("Lote", max_length=40, db_index=True)
    purchase = models.ForeignKey(Purchase, on_delete=models.SET_NULL, null=True, blank=True, related_name="lots")
    received_date = models.DateField(default=timezone.localdate)
    expiry_date = models.DateField("Vencimiento", null=True, blank=True, db_index=True)
    initial_qty = models.DecimalField(max_digits=14, decimal_places=4)
    remaining_qty = models.DecimalField(max_digits=14, decimal_places=4)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["expiry_date", "received_date", "id"]
        verbose_name = "Lote Materia Prima (FEFO)"
        verbose_name_plural = "Lotes Materia Prima (FEFO)"

    @property
    def days_to_expiry(self) -> int | None:
        if not self.expiry_date:
            return None
        return (self.expiry_date - timezone.localdate()).days


class RawMaterialMovement(models.Model):
    class MovementType(models.TextChoices):
        COMPRA = "compra", "Compra"
        PRODUCCION = "produccion", "Producción"
        AJUSTE_ENTRADA = "ajuste_entrada", "Ajuste (+)"
        AJUSTE_SALIDA = "ajuste_salida", "Ajuste (−)"
        ANULACION = "anulacion", "Anulación"

    raw_material = models.ForeignKey(RawMaterial, on_delete=models.CASCADE, related_name="movements")
    movement_type = models.CharField(max_length=20, choices=MovementType.choices)
    reference_code = models.CharField(max_length=40, blank=True, default="")
    quantity = models.DecimalField(max_digits=14, decimal_places=4)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4, default=Decimal("0.0000"))
    total_cost = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    stock_after = models.DecimalField(max_digits=14, decimal_places=4)
    notes = models.CharField(max_length=300, blank=True, default="")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Movimiento Kardex MP"
        verbose_name_plural = "Kardex Materia Prima"


class FinishedProduct(models.Model):
    class ProductGroup(models.TextChoices):
        SALCHICHAS = "Salchichas", "Salchichas"
        CHORIZO = "Chorizo", "Chorizo"
        MORTADELA = "Mortadela", "Mortadela"
        LEONESA = "Leonesa", "Leonesa"
        PRIMAVERA = "Primavera", "Primavera"
        QUESO_CHANCHO = "Queso de chancho", "Queso de chancho"
        JAMON = "Jamón", "Jamón"
        OTROS = "Otros / Ahumados", "Otros / Ahumados"

    class SaleType(models.TextChoices):
        PESO = "peso", "Por peso (kg)"
        UNIDAD = "unidad", "Por unidad / paquete"

    code = models.CharField("Código", max_length=24, unique=True, db_index=True)
    name = models.CharField("Nombre del producto", max_length=140)
    product_group = models.CharField("Tipo / Familia (8 grupos)", max_length=32, choices=ProductGroup.choices, db_index=True)
    presentation = models.CharField("Presentación", max_length=60, default="Granel kg")
    sale_type = models.CharField("Tipo de venta", max_length=12, choices=SaleType.choices, default=SaleType.PESO)
    price = models.DecimalField("Precio estándar (Bs)", max_digits=12, decimal_places=2)
    wholesale_price = models.DecimalField("Precio mayorista (Bs)", max_digits=12, decimal_places=2, null=True, blank=True)
    unit_cost = models.DecimalField("Costo unitario CPP (Bs)", max_digits=14, decimal_places=4, default=Decimal("0.0000"))
    stock = models.DecimalField("Stock físico", max_digits=14, decimal_places=4, default=Decimal("0.0000"))
    reserved_stock = models.DecimalField("Stock reservado", max_digits=14, decimal_places=4, default=Decimal("0.0000"))
    min_stock = models.DecimalField("Stock mínimo", max_digits=14, decimal_places=4, default=Decimal("10.0000"))
    weight_kg_per_unit = models.DecimalField("Peso por unidad (kg)", max_digits=8, decimal_places=4, default=Decimal("1.0000"))
    shelf_life_days = models.PositiveSmallIntegerField("Vida útil (días FEFO)", default=30)
    active = models.BooleanField("Activo", default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["product_group", "code"]
        verbose_name = "Producto Terminado"
        verbose_name_plural = "Productos Terminados"

    def __str__(self):
        return f"{self.code} · {self.name}"

    @property
    def available_stock(self) -> Decimal:
        return max(Decimal("0.0000"), self.stock - self.reserved_stock)

    @property
    def is_low_stock(self) -> bool:
        return self.available_stock <= self.min_stock

    @property
    def total_value(self) -> Decimal:
        return (self.stock * self.unit_cost).quantize(Decimal("0.01"))

    @property
    def margin_pct(self) -> Decimal:
        if self.price <= 0:
            return Decimal("0.0")
        return (((self.price - self.unit_cost) / self.price) * Decimal("100")).quantize(Decimal("0.1"))

    @property
    def unit_label(self) -> str:
        return "kg" if self.sale_type == self.SaleType.PESO else "unid."


class FinishedProductLot(models.Model):
    product = models.ForeignKey(FinishedProduct, on_delete=models.CASCADE, related_name="lots")
    lot_code = models.CharField("Lote PT", max_length=40, db_index=True)
    production_code = models.CharField("Orden Prod.", max_length=32, blank=True, default="")
    produced_date = models.DateField(default=timezone.localdate)
    expiry_date = models.DateField("Vencimiento", null=True, blank=True, db_index=True)
    initial_qty = models.DecimalField(max_digits=14, decimal_places=4)
    remaining_qty = models.DecimalField(max_digits=14, decimal_places=4)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["expiry_date", "produced_date", "id"]
        verbose_name = "Lote Producto Terminado (FEFO)"
        verbose_name_plural = "Lotes Producto Terminado (FEFO)"


class FinishedProductMovement(models.Model):
    class MovementType(models.TextChoices):
        PRODUCCION = "produccion", "Producción (+)"
        VENTA = "venta", "Venta (−)"
        PROMOCION = "promocion", "Promoción (−)"
        BONIFICACION = "bonificacion", "Bonificación (−)"
        CAMBIO = "cambio", "Cambio (−)"
        MERMA = "merma", "Merma (−)"
        AJUSTE_ENTRADA = "ajuste_entrada", "Ajuste (+)"
        AJUSTE_SALIDA = "ajuste_salida", "Ajuste (−)"

    product = models.ForeignKey(FinishedProduct, on_delete=models.CASCADE, related_name="movements")
    movement_type = models.CharField(max_length=20, choices=MovementType.choices)
    reference_code = models.CharField(max_length=40, blank=True, default="")
    quantity = models.DecimalField(max_digits=14, decimal_places=4)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4, default=Decimal("0.0000"))
    total_cost = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    stock_after = models.DecimalField(max_digits=14, decimal_places=4)
    notes = models.CharField(max_length=300, blank=True, default="")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "Movimiento Kardex PT"
        verbose_name_plural = "Kardex Producto Terminado"
