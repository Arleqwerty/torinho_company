from decimal import Decimal
from django.conf import settings
from django.db import models


class ChartAccount(models.Model):
    class AccountType(models.TextChoices):
        ACTIVO = "activo", "1 · Activo"
        PASIVO = "pasivo", "2 · Pasivo"
        PATRIMONIO = "patrimonio", "3 · Patrimonio"
        INGRESO = "ingreso", "4 · Ingresos"
        COSTO = "costo", "5 · Costos"
        GASTO = "gasto", "6 · Gastos"

    class Subtype(models.TextChoices):
        CORRIENTE = "corriente", "Corriente"
        NO_CORRIENTE = "no_corriente", "No Corriente"
        PATRIMONIO = "patrimonio", "Patrimonio"
        RESULTADO = "resultado", "Resultado"

    class NormalBalance(models.TextChoices):
        DEBE = "debe", "Deudor (DEBE)"
        HABER = "haber", "Acreedor (HABER)"

    code = models.CharField("Código", max_length=20, unique=True, db_index=True)
    name = models.CharField("Nombre de cuenta", max_length=140)
    account_type = models.CharField("Grupo", max_length=16, choices=AccountType.choices)
    subtype = models.CharField("Clasificación", max_length=16, choices=Subtype.choices)
    normal_balance = models.CharField("Saldo normal", max_length=8, choices=NormalBalance.choices)
    is_postable = models.BooleanField("Imputable", default=True)
    active = models.BooleanField("Activa", default=True)

    class Meta:
        ordering = ["code"]
        verbose_name = "Cuenta Contable"
        verbose_name_plural = "Plan de Cuentas"

    def __str__(self):
        return f"{self.code} · {self.name}"


class AccountingConfig(models.Model):
    class SalesTaxMode(models.TextChoices):
        NOTA_INTERNA = "nota_interna_100", "Nota interna (100% Ventas + Baja PT al costo CPP)"
        DESGLOSE_13 = "desglose_13", "Desglose 13% (87% Ventas + 13% Impuesto + Baja PT al costo CPP)"

    iva_rate = models.DecimalField("Alícuota IVA / Crédito Fiscal", max_digits=5, decimal_places=4, default=Decimal("0.1300"))
    iue_retention_rate = models.DecimalField("Impuesto / Retención IUE (8%)", max_digits=5, decimal_places=4, default=Decimal("0.0800"))
    it_retention_rate = models.DecimalField("Impuesto / Retención IT (3%)", max_digits=5, decimal_places=4, default=Decimal("0.0300"))
    sales_tax_mode = models.CharField("Modalidad contable en Ventas", max_length=24, choices=SalesTaxMode.choices, default=SalesTaxMode.NOTA_INTERNA)

    # Cuentas mapeadas
    acc_caja = models.CharField(max_length=20, default="1111")
    acc_banco = models.CharField(max_length=20, default="1112")
    acc_cxc = models.CharField(max_length=20, default="1121")
    acc_credito_fiscal = models.CharField(max_length=20, default="1125")
    acc_inventario_mp = models.CharField(max_length=20, default="1131")
    acc_inventario_pt = models.CharField(max_length=20, default="1132")
    acc_mp_en_proceso = models.CharField(max_length=20, default="1133")
    acc_cxp = models.CharField(max_length=20, default="2111")
    acc_debito_fiscal = models.CharField(max_length=20, default="2121")
    acc_it_por_pagar = models.CharField(max_length=20, default="2122")
    acc_retencion_iue = models.CharField(max_length=20, default="2123")
    acc_retencion_it = models.CharField(max_length=20, default="2124")
    acc_ventas = models.CharField(max_length=20, default="4111")
    acc_costo_ventas = models.CharField(max_length=20, default="5111")
    acc_gasto_it = models.CharField(max_length=20, default="6111")
    acc_gasto_promociones = models.CharField(max_length=20, default="6121")
    acc_gasto_mermas = models.CharField(max_length=20, default="6122")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Configuración Contable"
        verbose_name_plural = "Configuración Contable"

    @classmethod
    def get_solo(cls) -> "AccountingConfig":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @property
    def total_retention_rate(self) -> Decimal:
        return self.iue_retention_rate + self.it_retention_rate


class AccountingPeriod(models.Model):
    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField()
    is_closed = models.BooleanField(default=False)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ("year", "month")
        ordering = ["-year", "-month"]
        verbose_name = "Período Contable"
        verbose_name_plural = "Períodos Contables"

    def __str__(self):
        state = "CERRADO" if self.is_closed else "ABIERTO"
        return f"{self.year}-{self.month:02d} ({state})"


class JournalEntry(models.Model):
    class SourceType(models.TextChoices):
        APERTURA = "apertura", "Apertura"
        COMPRA = "compra", "Compra MP"
        PRODUCCION = "produccion", "Producción"
        VENTA = "venta", "Venta / Nota"
        COBRO = "cobro", "Cobro CxC"
        PAGO_PROVEEDOR = "pago_proveedor", "Pago Proveedor"
        SALIDA_ESPECIAL = "salida_especial", "Salida Especial"
        MANUAL = "manual", "Manual"
        AJUSTE = "ajuste", "Ajuste"
        REVERSION = "reversion", "Reversión"

    class Status(models.TextChoices):
        BORRADOR = "borrador", "Pendiente validar"
        VALIDADO = "validado", "Validado"
        ANULADO = "anulado", "Anulado"

    entry_number = models.CharField("N.º Asiento", max_length=24, unique=True, db_index=True)
    entry_date = models.DateField("Fecha contable", db_index=True)
    source_type = models.CharField("Origen", max_length=24, choices=SourceType.choices, db_index=True)
    source_id = models.PositiveIntegerField(null=True, blank=True)
    source_code = models.CharField("Doc. Referencia", max_length=40, blank=True, default="")
    description = models.CharField("Glosa", max_length=260)
    status = models.CharField("Estado", max_length=16, choices=Status.choices, default=Status.BORRADOR, db_index=True)
    total_debit = models.DecimalField("Total Debe", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    total_credit = models.DecimalField("Total Haber", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="journal_created"
    )
    validated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="journal_validated"
    )
    validated_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-entry_date", "-id"]
        verbose_name = "Asiento Contable"
        verbose_name_plural = "Libro Diario"

    def __str__(self):
        return f"{self.entry_number} · {self.description}"


class JournalLine(models.Model):
    entry = models.ForeignKey(JournalEntry, on_delete=models.CASCADE, related_name="lines")
    account = models.ForeignKey(ChartAccount, on_delete=models.PROTECT, related_name="journal_lines")
    account_code = models.CharField(max_length=20)
    account_name = models.CharField(max_length=140)
    debit = models.DecimalField("Debe", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    credit = models.DecimalField("Haber", max_digits=14, decimal_places=2, default=Decimal("0.00"))
    memo = models.CharField("Detalle", max_length=220, blank=True, default="")

    class Meta:
        ordering = ["id"]
        verbose_name = "Línea de Asiento"
        verbose_name_plural = "Líneas de Asiento"
