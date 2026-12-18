from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django_q.tasks import async_task

from core.models import Notification, log_audit
from .models import AccountingConfig, AccountingPeriod, ChartAccount, JournalEntry, JournalLine

Q2 = Decimal("0.01")


def r2(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(Q2, rounding=ROUND_HALF_UP)


def next_entry_number() -> str:
    last = JournalEntry.objects.order_by("-id").values_list("id", flat=True).first() or 0
    return f"AS-{last + 1:05d}"


def check_period_open(entry_date):
    closed = AccountingPeriod.objects.filter(
        year=entry_date.year, month=entry_date.month, is_closed=True
    ).exists()
    if closed:
        raise ValueError(
            f"El período contable {entry_date.year}-{entry_date.month:02d} está CERRADO y no admite nuevos asientos."
        )


def calculate_purchase_taxes(total: Decimal, invoice_type: str, cfg: AccountingConfig) -> dict:
    """
    Reglas definidas con el cliente:
    - con_factura: 87% Inventario + 13% Crédito Fiscal IVA = 100% Caja/Banco/Proveedores
    - sin_factura_retencion_11: 100% Inventario vs 8% IUE + 3% IT (11%) + 89% Caja/Banco/Proveedores
    - sin_factura_sin_retencion: 100% Inventario vs 100% Caja/Banco/Proveedores
    """
    gross = r2(total)
    if invoice_type == "con_factura":
        tax_iva = r2(gross * cfg.iva_rate)
        subtotal_inventory = r2(gross - tax_iva)
        return {
            "subtotal_inventory": subtotal_inventory,
            "tax_iva": tax_iva,
            "tax_iue": Decimal("0.00"),
            "tax_it": Decimal("0.00"),
            "tax_retention_total": Decimal("0.00"),
            "payable": gross,
        }
    if invoice_type == "sin_factura_retencion_11":
        tax_iue = r2(gross * cfg.iue_retention_rate)  # 8%
        tax_it = r2(gross * cfg.it_retention_rate)    # 3%
        tax_ret = r2(tax_iue + tax_it)                # 11%
        payable = r2(gross - tax_ret)                 # 89%
        return {
            "subtotal_inventory": gross,
            "tax_iva": Decimal("0.00"),
            "tax_iue": tax_iue,
            "tax_it": tax_it,
            "tax_retention_total": tax_ret,
            "payable": payable,
        }
    return {
        "subtotal_inventory": gross,
        "tax_iva": Decimal("0.00"),
        "tax_iue": Decimal("0.00"),
        "tax_it": Decimal("0.00"),
        "tax_retention_total": Decimal("0.00"),
        "payable": gross,
    }


def verify_ledger_integrity_task():
    """Tarea asíncrona (django-q2) que valida el rombo ¿Cuadran Cargos y Abonos?"""
    agg = JournalEntry.objects.exclude(status=JournalEntry.Status.ANULADO).aggregate(
        deb=Sum("total_debit"), cred=Sum("total_credit")
    )
    deb = agg["deb"] or Decimal("0.00")
    cred = agg["cred"] or Decimal("0.00")
    if abs(deb - cred) >= Decimal("0.01"):
        Notification.objects.create(
            title="Alerta de Revisión Contable · Descuadre detectado",
            message=f"Total Debe (Bs {deb}) difiere de Total Haber (Bs {cred}). Revisar Libro Diario.",
            level=Notification.Level.DANGER,
            category=Notification.Category.ACCOUNTING,
            target_role="contabilidad",
            link_url="/contabilidad/diario/",
        )
        return {"balanced": False, "debit": str(deb), "credit": str(cred)}
    return {"balanced": True, "debit": str(deb), "credit": str(cred)}


def enqueue_integrity_check():
    try:
        async_task("accounting.services.verify_ledger_integrity_task")
    except Exception:
        # Si aún no está levantado el worker qcluster, no bloqueamos la transacción.
        pass


@transaction.atomic
def create_journal_entry(
    *,
    entry_date=None,
    source_type: str,
    description: str,
    lines: list[dict],
    source_id: int | None = None,
    source_code: str = "",
    status: str = JournalEntry.Status.BORRADOR,
    created_by=None,
    request=None,
) -> JournalEntry:
    entry_date = entry_date or timezone.localdate()
    check_period_open(entry_date)

    cleaned = []
    for raw in lines:
        deb = r2(raw.get("debit", 0))
        cred = r2(raw.get("credit", 0))
        if deb == 0 and cred == 0:
            continue
        if deb < 0 or cred < 0:
            raise ValueError("Los montos de Debe y Haber no pueden ser negativos.")
        if deb > 0 and cred > 0:
            raise ValueError(f"La cuenta {raw.get('account_code')} no puede tener Debe y Haber simultáneos.")
        cleaned.append(
            {
                "account_code": str(raw["account_code"]).strip(),
                "debit": deb,
                "credit": cred,
                "memo": (raw.get("memo") or "").strip(),
            }
        )

    if len(cleaned) < 2:
        raise ValueError("Un asiento contable requiere al menos 2 líneas con monto mayor a cero.")

    accounts_map = {
        a.code: a for a in ChartAccount.objects.filter(code__in=[l["account_code"] for l in cleaned], active=True)
    }
    total_debit = Decimal("0.00")
    total_credit = Decimal("0.00")
    resolved = []

    for item in cleaned:
        acc = accounts_map.get(item["account_code"])
        if acc is None:
            raise ValueError(f"La cuenta contable {item['account_code']} no existe o está inactiva.")
        if not acc.is_postable:
            raise ValueError(f"La cuenta {acc.code} ({acc.name}) no es imputable.")
        total_debit = r2(total_debit + item["debit"])
        total_credit = r2(total_credit + item["credit"])
        resolved.append((acc, item["debit"], item["credit"], item["memo"]))

    if total_debit != total_credit:
        raise ValueError(
            f"Asiento descuadrado: Debe (Bs {total_debit}) ≠ Haber (Bs {total_credit})."
        )

    is_validated = status == JournalEntry.Status.VALIDADO
    entry = JournalEntry.objects.create(
        entry_number=next_entry_number(),
        entry_date=entry_date,
        source_type=source_type,
        source_id=source_id,
        source_code=source_code,
        description=description.strip(),
        status=status,
        total_debit=total_debit,
        total_credit=total_credit,
        created_by=created_by,
        validated_by=created_by if is_validated else None,
        validated_at=timezone.now() if is_validated else None,
    )

    JournalLine.objects.bulk_create(
        [
            JournalLine(
                entry=entry,
                account=acc,
                account_code=acc.code,
                account_name=acc.name,
                debit=deb,
                credit=cred,
                memo=memo,
            )
            for acc, deb, cred, memo in resolved
        ]
    )

    log_audit(
        user=created_by,
        action="JOURNAL_CREATE",
        model_name="JournalEntry",
        object_id=entry.entry_number,
        description=f"Asiento {entry.entry_number} ({entry.source_type}) · Debe=Haber Bs {total_debit}",
        request=request,
    )
    transaction.on_commit(enqueue_integrity_check)
    return entry


@transaction.atomic
def post_purchase_entry(
    *,
    purchase_id: int,
    purchase_code: str,
    supplier_name: str,
    invoice_type: str,
    invoice_number: str,
    payment_method: str,
    total: Decimal,
    entry_date=None,
    created_by=None,
    status: str = JournalEntry.Status.BORRADOR,
    request=None,
) -> JournalEntry:
    cfg = AccountingConfig.get_solo()
    taxes = calculate_purchase_taxes(total, invoice_type, cfg)
    credit_acc = (
        cfg.acc_caja if payment_method == "caja" else cfg.acc_banco if payment_method == "banco" else cfg.acc_cxp
    )

    lines = []
    if invoice_type == "con_factura":
        lines.append(
            {
                "account_code": cfg.acc_inventario_mp,
                "debit": taxes["subtotal_inventory"],
                "memo": f"87% Inventario MP · {purchase_code}",
            }
        )
        if taxes["tax_iva"] > 0:
            lines.append(
                {
                    "account_code": cfg.acc_credito_fiscal,
                    "debit": taxes["tax_iva"],
                    "memo": f"13% Crédito Fiscal IVA{f' · Fact. {invoice_number}' if invoice_number else ''}",
                }
            )
        lines.append(
            {
                "account_code": credit_acc,
                "credit": taxes["payable"],
                "memo": f"Pago compra {purchase_code} · {supplier_name}",
            }
        )
    elif invoice_type == "sin_factura_retencion_11":
        lines.append(
            {
                "account_code": cfg.acc_inventario_mp,
                "debit": taxes["subtotal_inventory"],
                "memo": f"100% Inventario MP (sin factura c/ retención 11%) · {purchase_code}",
            }
        )
        if taxes["tax_iue"] > 0:
            lines.append(
                {
                    "account_code": cfg.acc_retencion_iue,
                    "credit": taxes["tax_iue"],
                    "memo": f"Retención IUE {int(cfg.iue_retention_rate * 100)}% · {purchase_code}",
                }
            )
        if taxes["tax_it"] > 0:
            lines.append(
                {
                    "account_code": cfg.acc_retencion_it,
                    "credit": taxes["tax_it"],
                    "memo": f"Retención IT {int(cfg.it_retention_rate * 100)}% · {purchase_code}",
                }
            )
        lines.append(
            {
                "account_code": credit_acc,
                "credit": taxes["payable"],
                "memo": f"Pago neto 89% compra {purchase_code} · {supplier_name}",
            }
        )
    else:
        lines.append(
            {
                "account_code": cfg.acc_inventario_mp,
                "debit": taxes["subtotal_inventory"],
                "memo": f"100% Inventario MP (sin factura RAU/Simplif.) · {purchase_code}",
            }
        )
        lines.append(
            {
                "account_code": credit_acc,
                "credit": taxes["payable"],
                "memo": f"Pago compra {purchase_code} · {supplier_name}",
            }
        )

    return create_journal_entry(
        entry_date=entry_date,
        source_type=JournalEntry.SourceType.COMPRA,
        source_id=purchase_id,
        source_code=purchase_code,
        description=f"Compra MP {purchase_code} · {supplier_name}",
        lines=lines,
        status=status,
        created_by=created_by,
        request=request,
    )


@transaction.atomic
def post_production_entry(
    *,
    production_id: int,
    production_code: str,
    product_name: str,
    actual_yield: Decimal,
    unit_label: str,
    total_cost: Decimal,
    entry_date=None,
    created_by=None,
    status: str = JournalEntry.Status.BORRADOR,
    request=None,
) -> JournalEntry:
    cfg = AccountingConfig.get_solo()
    cost = r2(total_cost)
    if cost <= 0:
        raise ValueError("El costo total del lote debe ser mayor a cero para contabilizar.")
    return create_journal_entry(
        entry_date=entry_date,
        source_type=JournalEntry.SourceType.PRODUCCION,
        source_id=production_id,
        source_code=production_code,
        description=f"Producción {production_code} · {product_name} ({actual_yield:.1f} {unit_label})",
        lines=[
            {
                "account_code": cfg.acc_inventario_pt,
                "debit": cost,
                "memo": f"Alta PT {product_name} ({actual_yield:.1f} {unit_label})",
            },
            {
                "account_code": cfg.acc_inventario_mp,
                "credit": cost,
                "memo": f"Baja MP e insumos consumidos · {production_code}",
            },
        ],
        status=status,
        created_by=created_by,
        request=request,
    )


@transaction.atomic
def post_sale_entry(
    *,
    order_id: int,
    sales_note_number: str,
    client_name: str,
    payment_method: str,
    billable_total: Decimal,
    cogs_total: Decimal,
    promo_cost_total: Decimal = Decimal("0.00"),
    merma_cost_total: Decimal = Decimal("0.00"),
    entry_date=None,
    created_by=None,
    status: str = JournalEntry.Status.BORRADOR,
    request=None,
) -> JournalEntry | None:
    cfg = AccountingConfig.get_solo()
    billable = r2(billable_total)
    cogs = r2(cogs_total)
    promo = r2(promo_cost_total)
    merma = r2(merma_cost_total)
    total_pt_exit = r2(cogs + promo + merma)

    lines = []
    if billable > 0:
        debit_acc = (
            cfg.acc_caja
            if payment_method == "efectivo"
            else cfg.acc_banco
            if payment_method == "qr"
            else cfg.acc_cxc
        )
        if cfg.sales_tax_mode == AccountingConfig.SalesTaxMode.DESGLOSE_13:
            tax_13 = r2(billable * cfg.iva_rate)
            net_sales = r2(billable - tax_13)
            lines.append(
                {
                    "account_code": debit_acc,
                    "debit": billable,
                    "memo": f"Venta {sales_note_number} · {client_name} ({payment_method})",
                }
            )
            lines.append(
                {
                    "account_code": cfg.acc_ventas,
                    "credit": net_sales,
                    "memo": f"Ventas netas (87%) · {sales_note_number}",
                }
            )
            if tax_13 > 0:
                lines.append(
                    {
                        "account_code": cfg.acc_debito_fiscal,
                        "credit": tax_13,
                        "memo": f"Débito Fiscal / Impuesto 13% · {sales_note_number}",
                    }
                )
        else:
            # Nota interna 100% (sin factura fiscal)
            lines.append(
                {
                    "account_code": debit_acc,
                    "debit": billable,
                    "memo": f"Nota de venta {sales_note_number} · {client_name} ({payment_method})",
                }
            )
            lines.append(
                {
                    "account_code": cfg.acc_ventas,
                    "credit": billable,
                    "memo": f"Ingreso nota de venta interna · {sales_note_number}",
                }
            )

    if total_pt_exit > 0:
        if cogs > 0:
            lines.append(
                {
                    "account_code": cfg.acc_costo_ventas,
                    "debit": cogs,
                    "memo": f"Costo de ventas CPP · {sales_note_number}",
                }
            )
        if promo > 0:
            lines.append(
                {
                    "account_code": cfg.acc_gasto_promociones,
                    "debit": promo,
                    "memo": f"Gasto promociones / bonificaciones · {sales_note_number}",
                }
            )
        if merma > 0:
            lines.append(
                {
                    "account_code": cfg.acc_gasto_mermas,
                    "debit": merma,
                    "memo": f"Gasto mermas / cambios · {sales_note_number}",
                }
            )
        lines.append(
            {
                "account_code": cfg.acc_inventario_pt,
                "credit": total_pt_exit,
                "memo": f"Baja Inventario Producto Terminado · {sales_note_number}",
            }
        )

    if len(lines) < 2:
        return None

    source_type = (
        JournalEntry.SourceType.VENTA
        if billable > 0
        else JournalEntry.SourceType.SALIDA_ESPECIAL
    )
    return create_journal_entry(
        entry_date=entry_date,
        source_type=source_type,
        source_id=order_id,
        source_code=sales_note_number,
        description=f"Despacho {sales_note_number} · {client_name}",
        lines=lines,
        status=status,
        created_by=created_by,
        request=request,
    )


@transaction.atomic
def validate_journal_entry(entry: JournalEntry, user, request=None) -> JournalEntry:
    if entry.status == JournalEntry.Status.ANULADO:
        raise ValueError("No se puede validar un asiento anulado.")
    if entry.status == JournalEntry.Status.VALIDADO:
        return entry
    entry.status = JournalEntry.Status.VALIDADO
    entry.validated_by = user
    entry.validated_at = timezone.now()
    entry.save(update_fields=["status", "validated_by", "validated_at"])
    log_audit(
        user=user,
        action="JOURNAL_VALIDATE",
        model_name="JournalEntry",
        object_id=entry.entry_number,
        description=f"Asiento {entry.entry_number} validado por Contabilidad",
        request=request,
    )
    return entry


@transaction.atomic
def reverse_journal_entry(entry: JournalEntry, user, reason: str = "", request=None) -> JournalEntry:
    if entry.status == JournalEntry.Status.ANULADO:
        raise ValueError("El asiento ya está anulado.")
    entry.status = JournalEntry.Status.ANULADO
    entry.save(update_fields=["status"])
    rev_lines = [
        {
            "account_code": line.account_code,
            "debit": line.credit,
            "credit": line.debit,
            "memo": f"Reversión {entry.entry_number}",
        }
        for line in entry.lines.all()
    ]
    return create_journal_entry(
        entry_date=timezone.localdate(),
        source_type=JournalEntry.SourceType.REVERSION,
        source_id=entry.pk,
        source_code=entry.entry_number,
        description=f"Reversión de {entry.entry_number}{f' · {reason}' if reason else ''}",
        lines=rev_lines,
        status=JournalEntry.Status.VALIDADO,
        created_by=user,
        request=request,
    )


def get_account_ledger(account: ChartAccount, date_from=None, date_to=None, only_validated=False) -> dict:
    qs = JournalLine.objects.select_related("entry").filter(account=account)
    if only_validated:
        qs = qs.filter(entry__status=JournalEntry.Status.VALIDADO)
    else:
        qs = qs.exclude(entry__status=JournalEntry.Status.ANULADO)

    opening_balance = Decimal("0.00")
    if date_from:
        prev = qs.filter(entry__entry_date__lt=date_from).aggregate(
            deb=Sum("debit"), cred=Sum("credit")
        )
        p_deb = prev["deb"] or Decimal("0.00")
        p_cred = prev["cred"] or Decimal("0.00")
        opening_balance = (
            r2(p_deb - p_cred)
            if account.normal_balance == ChartAccount.NormalBalance.DEBE
            else r2(p_cred - p_deb)
        )
        qs = qs.filter(entry__entry_date__gte=date_from)

    if date_to:
        qs = qs.filter(entry__entry_date__lte=date_to)

    qs = qs.order_by("entry__entry_date", "entry__id", "id")

    running = opening_balance
    total_debit = Decimal("0.00")
    total_credit = Decimal("0.00")
    movements = []
    debit_rows = []
    credit_rows = []

    for line in qs:
        total_debit = r2(total_debit + line.debit)
        total_credit = r2(total_credit + line.credit)
        delta = (
            line.debit - line.credit
            if account.normal_balance == ChartAccount.NormalBalance.DEBE
            else line.credit - line.debit
        )
        running = r2(running + delta)
        row = {
            "line": line,
            "entry": line.entry,
            "debit": line.debit,
            "credit": line.credit,
            "running_balance": running,
        }
        movements.append(row)
        if line.debit > 0:
            debit_rows.append(row)
        if line.credit > 0:
            credit_rows.append(row)

    return {
        "account": account,
        "opening_balance": opening_balance,
        "total_debit": total_debit,
        "total_credit": total_credit,
        "closing_balance": running,
        "movements": movements,
        "debit_rows": debit_rows,
        "credit_rows": credit_rows,
    }


@transaction.atomic
def post_payment_entry(
    *,
    payment_id: int,
    order_code: str,
    client_name: str,
    method: str,
    amount: Decimal,
    entry_date=None,
    created_by=None,
    status: str = JournalEntry.Status.BORRADOR,
    request=None,
) -> JournalEntry:
    cfg = AccountingConfig.get_solo()
    amt = r2(amount)
    if amt <= 0:
        raise ValueError("El monto del cobro debe ser mayor a cero.")
    debit_acc = cfg.acc_caja if method == "efectivo" else cfg.acc_banco
    return create_journal_entry(
        entry_date=entry_date,
        source_type=JournalEntry.SourceType.COBRO,
        source_id=payment_id,
        source_code=order_code,
        description=f"Cobro {order_code} · {client_name} ({method})",
        lines=[
            {"account_code": debit_acc, "debit": amt, "memo": f"Ingreso {method} · {order_code}"},
            {"account_code": cfg.acc_cxc, "credit": amt, "memo": f"Cancelación CxC · {client_name}"},
        ],
        status=status,
        created_by=created_by,
        request=request,
    )


@transaction.atomic
def post_supplier_payment_entry(
    *,
    payment_id: int,
    purchase_code: str,
    supplier_name: str,
    method: str,
    amount: Decimal,
    entry_date=None,
    created_by=None,
    status: str = JournalEntry.Status.BORRADOR,
    request=None,
) -> JournalEntry:
    cfg = AccountingConfig.get_solo()
    amt = r2(amount)
    if amt <= 0:
        raise ValueError("El monto del pago debe ser mayor a cero.")
    credit_acc = cfg.acc_caja if method == "caja" else cfg.acc_banco
    return create_journal_entry(
        entry_date=entry_date,
        source_type=JournalEntry.SourceType.PAGO_PROVEEDOR,
        source_id=payment_id,
        source_code=purchase_code,
        description=f"Pago proveedor {purchase_code} · {supplier_name}",
        lines=[
            {"account_code": cfg.acc_cxp, "debit": amt, "memo": f"Cancelación CxP · {supplier_name}"},
            {"account_code": credit_acc, "credit": amt, "memo": f"Egreso {method} · {purchase_code}"},
        ],
        status=status,
        created_by=created_by,
        request=request,
    )


def build_financial_statements(date_from=None, date_to=None, only_validated: bool = False) -> dict:
    """
    Calcula en tiempo real desde el Mayor:
    1. Balance de Comprobación
    2. Estado de Resultados (Ingresos - Costos - Gastos = Utilidad Neta)
    3. Balance General (Activo Corriente/No Corriente == Pasivo + Patrimonio + Resultado)
    4. Flujo de Caja y Bancos (1111 + 1112)
    5. Resumen Tributario (13% IVA + 11% = 8% IUE + 3% IT)
    """
    qs = JournalLine.objects.select_related("account", "entry")
    if only_validated:
        qs = qs.filter(entry__status=JournalEntry.Status.VALIDADO)
    else:
        qs = qs.exclude(entry__status=JournalEntry.Status.ANULADO)

    if date_to:
        qs = qs.filter(entry__entry_date__lte=date_to)

    # Saldos acumulados hasta date_to (para Balance General y Comprobación)
    acc_totals = {}
    for row in qs.values(
        "account_id",
        "account__code",
        "account__name",
        "account__account_type",
        "account__subtype",
        "account__normal_balance",
    ).annotate(deb=Sum("debit"), cred=Sum("credit")):
        deb = r2(row["deb"] or 0)
        cred = r2(row["cred"] or 0)
        normal = row["account__normal_balance"]
        bal = r2(deb - cred) if normal == "debe" else r2(cred - deb)
        acc_totals[row["account__code"]] = {
            "code": row["account__code"],
            "name": row["account__name"],
            "account_type": row["account__account_type"],
            "subtype": row["account__subtype"],
            "normal_balance": normal,
            "debit": deb,
            "credit": cred,
            "balance": bal,
        }

    # Estado de Resultados (en rango [date_from, date_to])
    res_qs = qs.filter(entry__entry_date__gte=date_from) if date_from else qs
    res_totals = {}
    for row in res_qs.filter(
        account__account_type__in=["ingreso", "costo", "gasto"]
    ).values(
        "account__code",
        "account__name",
        "account__account_type",
        "account__normal_balance",
    ).annotate(deb=Sum("debit"), cred=Sum("credit")):
        deb = r2(row["deb"] or 0)
        cred = r2(row["cred"] or 0)
        bal = r2(cred - deb) if row["account__normal_balance"] == "haber" else r2(deb - cred)
        res_totals[row["account__code"]] = {
            "code": row["account__code"],
            "name": row["account__name"],
            "account_type": row["account__account_type"],
            "balance": bal,
        }

    ingresos = [v for v in sorted(res_totals.values(), key=lambda x: x["code"]) if v["account_type"] == "ingreso"]
    costos = [v for v in sorted(res_totals.values(), key=lambda x: x["code"]) if v["account_type"] == "costo"]
    gastos = [v for v in sorted(res_totals.values(), key=lambda x: x["code"]) if v["account_type"] == "gasto"]

    total_ingresos = r2(sum((x["balance"] for x in ingresos), Decimal("0.00")))
    total_costos = r2(sum((x["balance"] for x in costos), Decimal("0.00")))
    utilidad_bruta = r2(total_ingresos - total_costos)
    total_gastos = r2(sum((x["balance"] for x in gastos), Decimal("0.00")))
    utilidad_neta = r2(utilidad_bruta - total_gastos)

    # Resultado acumulado hasta date_to (para cuadrar el Balance General exactamente)
    all_ing = sum((v["balance"] for v in acc_totals.values() if v["account_type"] == "ingreso"), Decimal("0.00"))
    all_cos = sum((v["balance"] for v in acc_totals.values() if v["account_type"] == "costo"), Decimal("0.00"))
    all_gas = sum((v["balance"] for v in acc_totals.values() if v["account_type"] == "gasto"), Decimal("0.00"))
    resultado_gestion = r2(all_ing - all_cos - all_gas)

    # Balance General
    all_sorted = sorted(acc_totals.values(), key=lambda x: x["code"])
    activo_corriente = [v for v in all_sorted if v["account_type"] == "activo" and v["subtype"] == "corriente" and v["balance"] != 0]
    activo_no_corriente = [v for v in all_sorted if v["account_type"] == "activo" and v["subtype"] == "no_corriente" and v["balance"] != 0]
    pasivo_corriente = [v for v in all_sorted if v["account_type"] == "pasivo" and v["subtype"] == "corriente" and v["balance"] != 0]
    pasivo_no_corriente = [v for v in all_sorted if v["account_type"] == "pasivo" and v["subtype"] == "no_corriente" and v["balance"] != 0]
    patrimonio = [v for v in all_sorted if v["account_type"] == "patrimonio" and v["balance"] != 0]

    total_activo_corr = r2(sum((x["balance"] for x in activo_corriente), Decimal("0.00")))
    total_activo_nocorr = r2(
        sum(
            (x["balance"] if x["normal_balance"] == "debe" else -x["balance"] for x in activo_no_corriente),
            Decimal("0.00"),
        )
    )
    total_activo = r2(total_activo_corr + total_activo_nocorr)

    total_pasivo_corr = r2(sum((x["balance"] for x in pasivo_corriente), Decimal("0.00")))
    total_pasivo_nocorr = r2(sum((x["balance"] for x in pasivo_no_corriente), Decimal("0.00")))
    total_pasivo = r2(total_pasivo_corr + total_pasivo_nocorr)
    total_patrimonio = r2(sum((x["balance"] for x in patrimonio), Decimal("0.00")) + resultado_gestion)
    total_pasivo_patrimonio = r2(total_pasivo + total_patrimonio)

    # Flujo de Caja y Bancos (cuentas 1111 y 1112 en rango)
    cfg = AccountingConfig.get_solo()
    cash_codes = [cfg.acc_caja, cfg.acc_banco]
    cash_qs = res_qs.filter(account__code__in=cash_codes).order_by("entry__entry_date", "entry__id", "id")
    cash_in = r2(sum((l.debit for l in cash_qs), Decimal("0.00")))
    cash_out = r2(sum((l.credit for l in cash_qs), Decimal("0.00")))
    cash_net = r2(cash_in - cash_out)
    cash_ending = r2(
        (acc_totals.get(cfg.acc_caja, {}).get("balance") or Decimal("0.00"))
        + (acc_totals.get(cfg.acc_banco, {}).get("balance") or Decimal("0.00"))
    )

    # Resumen Tributario
    tax_summary = {
        "credito_fiscal_iva": acc_totals.get(cfg.acc_credito_fiscal, {}).get("balance") or Decimal("0.00"),
        "debito_fiscal_iva": acc_totals.get(cfg.acc_debito_fiscal, {}).get("balance") or Decimal("0.00"),
        "retencion_iue_8": acc_totals.get(cfg.acc_retencion_iue, {}).get("balance") or Decimal("0.00"),
        "retencion_it_3": acc_totals.get(cfg.acc_retencion_it, {}).get("balance") or Decimal("0.00"),
        "cxc_saldo": acc_totals.get(cfg.acc_cxc, {}).get("balance") or Decimal("0.00"),
        "cxp_saldo": acc_totals.get(cfg.acc_cxp, {}).get("balance") or Decimal("0.00"),
    }

    return {
        "trial_balance": all_sorted,
        "sum_debit": r2(sum((x["debit"] for x in all_sorted), Decimal("0.00"))),
        "sum_credit": r2(sum((x["credit"] for x in all_sorted), Decimal("0.00"))),
        "ingresos": ingresos,
        "costos": costos,
        "gastos": gastos,
        "total_ingresos": total_ingresos,
        "total_costos": total_costos,
        "utilidad_bruta": utilidad_bruta,
        "total_gastos": total_gastos,
        "utilidad_neta": utilidad_neta,
        "resultado_gestion": resultado_gestion,
        "activo_corriente": activo_corriente,
        "activo_no_corriente": activo_no_corriente,
        "pasivo_corriente": pasivo_corriente,
        "pasivo_no_corriente": pasivo_no_corriente,
        "patrimonio": patrimonio,
        "total_activo_corr": total_activo_corr,
        "total_activo_nocorr": total_activo_nocorr,
        "total_activo": total_activo,
        "total_pasivo_corr": total_pasivo_corr,
        "total_pasivo_nocorr": total_pasivo_nocorr,
        "total_pasivo": total_pasivo,
        "total_patrimonio": total_patrimonio,
        "total_pasivo_patrimonio": total_pasivo_patrimonio,
        "balance_sheet_ok": total_activo == total_pasivo_patrimonio,
        "cash_movements": list(cash_qs[:80]),
        "cash_in": cash_in,
        "cash_out": cash_out,
        "cash_net": cash_net,
        "cash_ending": cash_ending,
        "tax_summary": tax_summary,
    }
