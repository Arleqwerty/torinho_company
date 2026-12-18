from decimal import Decimal
from django.db import transaction
from django.utils import timezone

from accounting.models import JournalEntry
from accounting.services import post_sale_entry, r2
from core.models import log_audit
from inventory.models import FinishedProduct, FinishedProductLot, FinishedProductMovement
from inventory.services import r4
from .models import Client, Order, OrderItem


def next_order_code() -> str:
    last = Order.objects.order_by("-id").values_list("id", flat=True).first() or 0
    return f"T-{last + 1:04d}"


def next_sales_note_number() -> str:
    cnt = Order.objects.exclude(sales_note_number="").count()
    return f"NV-{cnt + 1:05d}"


def _consume_pt_lots_fefo(product: FinishedProduct, qty_to_consume: Decimal):
    remaining = qty_to_consume
    lots = FinishedProductLot.objects.select_for_update().filter(
        product=product, remaining_qty__gt=0
    ).order_by("expiry_date", "produced_date", "id")
    for lot in lots:
        if remaining <= 0:
            break
        take = min(lot.remaining_qty, remaining)
        lot.remaining_qty = r4(lot.remaining_qty - take)
        lot.save(update_fields=["remaining_qty"])
        remaining = r4(remaining - take)


@transaction.atomic
def create_order(
    *,
    client: Client,
    seller,
    dispatch_date=None,
    payment_method: str = Order.PaymentMethod.EFECTIVO,
    comments: str = "",
    items_data: list[dict],
    request=None,
) -> Order:
    if not client.active:
        raise ValueError("El cliente está inactivo.")
    if not items_data:
        raise ValueError("Agrega al menos un producto al pedido.")

    dispatch_date = dispatch_date or timezone.localdate()
    code = next_order_code()

    resolved = []
    billable_total = Decimal("0.00")
    non_billable_cost = Decimal("0.00")

    for row in items_data:
        product = FinishedProduct.objects.select_for_update().get(pk=int(row["product_id"]), active=True)
        qty = r4(row["quantity"])
        if qty <= 0:
            raise ValueError(f"La cantidad de {product.name} debe ser mayor a cero.")
        if qty > product.available_stock:
            raise ValueError(
                f"Stock disponible insuficiente de {product.name}. Disponible: {product.available_stock:.1f} {product.unit_label}."
            )
        line_type = row.get("line_type") or OrderItem.LineType.VENTA
        unit_price = (
            product.wholesale_price
            if client.price_tier == Client.PriceTier.MAYORISTA and product.wholesale_price
            else product.price
        )
        subtotal = r2(qty * unit_price)
        billable = subtotal if line_type == OrderItem.LineType.VENTA else Decimal("0.00")
        cost_line = r2(qty * product.unit_cost)
        weight_kg = (
            r4(qty * product.weight_kg_per_unit)
            if product.sale_type == FinishedProduct.SaleType.UNIDAD
            else qty
        )

        billable_total = r2(billable_total + billable)
        if line_type != OrderItem.LineType.VENTA:
            non_billable_cost = r2(non_billable_cost + cost_line)

        product.reserved_stock = r4(product.reserved_stock + qty)
        product.save(update_fields=["reserved_stock"])
        resolved.append(
            {
                "product": product,
                "qty": qty,
                "line_type": line_type,
                "unit_price": unit_price,
                "subtotal": subtotal,
                "billable": billable,
                "weight_kg": weight_kg,
            }
        )

    order = Order.objects.create(
        code=code,
        client=client,
        seller=seller,
        dispatch_date=dispatch_date,
        payment_method=payment_method,
        status=Order.Status.PENDIENTE,
        billable_total=billable_total,
        non_billable_cost=non_billable_cost,
        paid_amount=Decimal("0.00"),
        comments=comments.strip(),
    )

    OrderItem.objects.bulk_create(
        [
            OrderItem(
                order=order,
                product=it["product"],
                product_name=it["product"].name,
                sale_type=it["product"].sale_type,
                line_type=it["line_type"],
                quantity=it["qty"],
                weight_kg=it["weight_kg"],
                unit_price=it["unit_price"],
                unit_cost=it["product"].unit_cost,
                subtotal=it["subtotal"],
                billable_subtotal=it["billable"],
            )
            for it in resolved
        ]
    )

    log_audit(
        user=seller,
        action="ORDER_CREATE",
        model_name="Order",
        object_id=code,
        description=f"Pedido {code} · {client.name} · Cobrable Bs {billable_total}",
        request=request,
    )
    return order


@transaction.atomic
def issue_sales_note_and_dispatch(
    *,
    order: Order,
    user,
    mark_delivered: bool = True,
    request=None,
) -> Order:
    """
    Emite la Nota de Venta (NV-XXXXX), libera reserva, descuenta stock físico PT (FEFO),
    registra Kardex PT diferenciado (venta vs promo/bonificación/cambio/merma) y genera
    automáticamente el Asiento Contable de Venta + Costo de Ventas + Salidas Especiales.
    """
    order = Order.objects.select_for_update().select_related("client").get(pk=order.pk)
    if order.status == Order.Status.CANCELADO:
        raise ValueError("No se puede despachar un pedido cancelado.")
    if order.sales_note_number:
        raise ValueError(f"Este pedido ya tiene Nota de Venta emitida ({order.sales_note_number}).")

    note_number = next_sales_note_number()
    cogs_total = Decimal("0.00")
    promo_cost_total = Decimal("0.00")
    merma_cost_total = Decimal("0.00")

    mov_map = {
        OrderItem.LineType.VENTA: FinishedProductMovement.MovementType.VENTA,
        OrderItem.LineType.PROMOCION: FinishedProductMovement.MovementType.PROMOCION,
        OrderItem.LineType.BONIFICACION: FinishedProductMovement.MovementType.BONIFICACION,
        OrderItem.LineType.CAMBIO: FinishedProductMovement.MovementType.CAMBIO,
        OrderItem.LineType.MERMA: FinishedProductMovement.MovementType.MERMA,
    }

    for item in order.items.select_related("product").all():
        product = FinishedProduct.objects.select_for_update().get(pk=item.product_id)
        if item.quantity > product.stock:
            raise ValueError(
                f"Stock físico insuficiente de {product.name}. Físico: {product.stock:.1f} {product.unit_label}."
            )
        product.stock = r4(product.stock - item.quantity)
        product.reserved_stock = max(Decimal("0.0000"), r4(product.reserved_stock - item.quantity))
        product.save(update_fields=["stock", "reserved_stock"])
        _consume_pt_lots_fefo(product, item.quantity)

        line_cost = r2(item.quantity * product.unit_cost)
        item.unit_cost = product.unit_cost
        item.save(update_fields=["unit_cost"])

        if item.line_type == OrderItem.LineType.VENTA:
            cogs_total = r2(cogs_total + line_cost)
        elif item.line_type in (OrderItem.LineType.PROMOCION, OrderItem.LineType.BONIFICACION):
            promo_cost_total = r2(promo_cost_total + line_cost)
        else:
            merma_cost_total = r2(merma_cost_total + line_cost)

        FinishedProductMovement.objects.create(
            product=product,
            movement_type=mov_map.get(item.line_type, FinishedProductMovement.MovementType.VENTA),
            reference_code=note_number,
            quantity=-item.quantity,
            unit_cost=product.unit_cost,
            total_cost=line_cost,
            stock_after=product.stock,
            notes=f"{item.get_line_type_display()} · {note_number} · {order.client.name}",
            created_by=user,
        )

    order.sales_note_number = note_number
    order.issued_by = user
    order.issued_at = timezone.now()
    order.status = Order.Status.ENTREGADO if mark_delivered else Order.Status.EN_RUTA
    if mark_delivered:
        order.delivered_at = timezone.now()
    if order.payment_method != Order.PaymentMethod.CREDITO:
        order.paid_amount = order.billable_total

    entry_status = (
        JournalEntry.Status.VALIDADO
        if user and getattr(user, "role", "") in ("admin", "contabilidad")
        else JournalEntry.Status.BORRADOR
    )
    je = post_sale_entry(
        order_id=order.pk,
        sales_note_number=note_number,
        client_name=order.client.name,
        payment_method=order.payment_method,
        billable_total=order.billable_total,
        cogs_total=cogs_total,
        promo_cost_total=promo_cost_total,
        merma_cost_total=merma_cost_total,
        entry_date=order.dispatch_date,
        created_by=user,
        status=entry_status,
        request=request,
    )
    order.journal_entry = je
    order.save()

    log_audit(
        user=user,
        action="SALES_NOTE_DISPATCH",
        model_name="Order",
        object_id=note_number,
        description=f"Nota {note_number} despachada ({order.client.name}) · Cobrable Bs {order.billable_total} · Asiento {je.entry_number if je else 'N/A'}",
        request=request,
    )
    return order


@transaction.atomic
def cancel_order(order: Order, user, request=None) -> Order:
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.status == Order.Status.CANCELADO:
        return order
    if order.sales_note_number:
        raise ValueError("Este pedido ya fue despachado y contabilizado; revierte el asiento en Contabilidad.")
    for item in order.items.all():
        product = FinishedProduct.objects.select_for_update().get(pk=item.product_id)
        product.reserved_stock = max(Decimal("0.0000"), r4(product.reserved_stock - item.quantity))
        product.save(update_fields=["reserved_stock"])
    order.status = Order.Status.CANCELADO
    order.save(update_fields=["status"])
    log_audit(
        user=user,
        action="ORDER_CANCEL",
        model_name="Order",
        object_id=order.code,
        description=f"Pedido {order.code} cancelado y reserva liberada.",
        request=request,
    )
    return order
