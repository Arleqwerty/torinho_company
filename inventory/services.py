from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction
from django.utils import timezone
from django_q.tasks import async_task

from accounting.models import AccountingConfig, JournalEntry
from accounting.services import calculate_purchase_taxes, post_purchase_entry, r2
from core.models import Notification, log_audit
from .models import (
    Purchase,
    PurchaseItem,
    RawMaterial,
    RawMaterialLot,
    RawMaterialMovement,
    Supplier,
)

Q4 = Decimal("0.0001")


def r4(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(Q4, rounding=ROUND_HALF_UP)


def next_purchase_code() -> str:
    last = Purchase.objects.order_by("-id").values_list("id", flat=True).first() or 0
    return f"CMP-{last + 1:04d}"


def check_stock_alerts_task():
    """Tarea asíncrona que revisa ítems bajo stock mínimo y lotes próximos a vencer (<= 5 días)."""
    low_count = RawMaterial.objects.filter(active=True).extra(where=["stock <= min_stock"]).count()
    soon_date = timezone.localdate() + timezone.timedelta(days=5)
    expiring_count = RawMaterialLot.objects.filter(
        remaining_qty__gt=0, expiry_date__isnull=False, expiry_date__lte=soon_date
    ).count()

    if low_count > 0:
        Notification.objects.update_or_create(
            category=Notification.Category.STOCK,
            title="Alerta Roja · Materia Prima bajo stock mínimo",
            defaults={
                "message": f"Hay {low_count} ítems de materia prima/insumos en rojo que requieren compra antes de producir.",
                "level": Notification.Level.DANGER,
                "target_role": "",
                "link_url": "/inventario/materia-prima/?low=1",
                "is_read": False,
            },
        )
    if expiring_count > 0:
        Notification.objects.update_or_create(
            category=Notification.Category.FEFO,
            title="Alerta FEFO · Lotes próximos a vencer",
            defaults={
                "message": f"{expiring_count} lotes de materia prima vencen en los próximos 5 días. Priorizar en producción.",
                "level": Notification.Level.WARNING,
                "target_role": "produccion",
                "link_url": "/inventario/materia-prima/",
                "is_read": False,
            },
        )
    return {"low_count": low_count, "expiring_count": expiring_count}


@transaction.atomic
def register_purchase(
    *,
    supplier_id: int | None,
    supplier_name: str,
    invoice_type: str,
    invoice_number: str,
    payment_method: str,
    purchase_date=None,
    notes: str = "",
    items_data: list[dict],
    user=None,
    request=None,
) -> Purchase:
    if not items_data:
        raise ValueError("Debes agregar al menos una materia prima o insumo.")

    purchase_date = purchase_date or timezone.localdate()
    cfg = AccountingConfig.get_solo()
    net_factor = (Decimal("1") - cfg.iva_rate) if invoice_type == "con_factura" else Decimal("1")

    supplier = Supplier.objects.filter(pk=supplier_id).first() if supplier_id else None
    resolved_lines = []
    total = Decimal("0.00")

    for row in items_data:
        rm = RawMaterial.objects.select_for_update().get(pk=row["raw_material_id"], active=True)
        qty = r4(row["quantity"])
        unit_price = r4(row["unit_price"])
        if qty <= 0 or unit_price <= 0:
            raise ValueError(f"Cantidad y precio de {rm.name} deben ser mayores a cero.")
        line_total = r2(qty * unit_price)
        net_unit_cost = r4(unit_price * net_factor)
        line_net = r2(qty * net_unit_cost)
        total = r2(total + line_total)
        resolved_lines.append(
            {
                "rm": rm,
                "qty": qty,
                "unit_price": unit_price,
                "net_unit_cost": net_unit_cost,
                "line_total": line_total,
                "line_net": line_net,
                "expiry_date": row.get("expiry_date") or None,
            }
        )

    taxes = calculate_purchase_taxes(total, invoice_type, cfg)
    code = next_purchase_code()

    purchase = Purchase.objects.create(
        code=code,
        supplier=supplier,
        supplier_name=supplier_name.strip() or (supplier.name if supplier else "Proveedor varios"),
        invoice_type=invoice_type,
        invoice_number=invoice_number.strip(),
        payment_method=payment_method,
        purchase_date=purchase_date,
        subtotal_inventory=taxes["subtotal_inventory"],
        tax_iva=taxes["tax_iva"],
        tax_iue=taxes["tax_iue"],
        tax_it=taxes["tax_it"],
        total=total,
        notes=notes.strip(),
        created_by=user,
    )

    for idx, line in enumerate(resolved_lines, start=1):
        rm = line["rm"]
        new_stock = r4(rm.stock + line["qty"])
        new_avg = (
            r4((rm.stock * rm.avg_cost + line["line_net"]) / new_stock)
            if new_stock > 0
            else line["net_unit_cost"]
        )

        PurchaseItem.objects.create(
            purchase=purchase,
            raw_material=rm,
            material_name=rm.name,
            unit=rm.unit,
            quantity=line["qty"],
            unit_price=line["unit_price"],
            net_unit_cost=line["net_unit_cost"],
            line_total=line["line_total"],
            expiry_date=line["expiry_date"],
        )

        rm.stock = new_stock
        rm.avg_cost = new_avg
        rm.save(update_fields=["stock", "avg_cost"])

        RawMaterialLot.objects.create(
            raw_material=rm,
            lot_code=f"{code}-L{idx}",
            purchase=purchase,
            received_date=purchase_date,
            expiry_date=line["expiry_date"],
            initial_qty=line["qty"],
            remaining_qty=line["qty"],
            unit_cost=line["net_unit_cost"],
        )

        RawMaterialMovement.objects.create(
            raw_material=rm,
            movement_type=RawMaterialMovement.MovementType.COMPRA,
            reference_code=code,
            quantity=line["qty"],
            unit_cost=line["net_unit_cost"],
            total_cost=line["line_net"],
            stock_after=new_stock,
            notes=f"Compra {code} · {purchase.supplier_name}",
            created_by=user,
        )

    entry_status = (
        JournalEntry.Status.VALIDADO
        if user and getattr(user, "role", "") in ("admin", "contabilidad")
        else JournalEntry.Status.BORRADOR
    )
    entry = post_purchase_entry(
        purchase_id=purchase.pk,
        purchase_code=code,
        supplier_name=purchase.supplier_name,
        invoice_type=invoice_type,
        invoice_number=purchase.invoice_number,
        payment_method=payment_method,
        total=total,
        entry_date=purchase_date,
        created_by=user,
        status=entry_status,
        request=request,
    )
    purchase.journal_entry = entry
    purchase.save(update_fields=["journal_entry"])

    log_audit(
        user=user,
        action="PURCHASE_CREATE",
        model_name="Purchase",
        object_id=code,
        description=f"Compra {code} ({purchase.supplier_name}) · Bs {total} · Asiento {entry.entry_number}",
        request=request,
    )

    transaction.on_commit(lambda: _safe_async_stock_check())
    return purchase


def _safe_async_stock_check():
    try:
        async_task("inventory.services.check_stock_alerts_task")
    except Exception:
        pass
