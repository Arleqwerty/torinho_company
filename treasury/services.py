from decimal import Decimal
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from accounting.models import JournalEntry
from accounting.services import post_payment_entry, post_supplier_payment_entry, r2
from core.models import log_audit
from inventory.models import Purchase
from sales.models import Order
from .models import CashRegisterClose, CustomerPayment, SupplierPayment


@transaction.atomic
def register_customer_payment(
    *,
    order: Order,
    amount: Decimal,
    method: str = CustomerPayment.Method.EFECTIVO,
    payment_date=None,
    reference: str = "",
    notes: str = "",
    user=None,
    request=None,
) -> CustomerPayment:
    order = Order.objects.select_for_update().select_related("client").get(pk=order.pk)
    if order.status == Order.Status.CANCELADO:
        raise ValueError("No se puede cobrar un pedido cancelado.")
    amt = r2(amount)
    if amt <= 0:
        raise ValueError("El monto del cobro debe ser mayor a cero.")
    if amt > order.balance:
        raise ValueError(f"El monto (Bs {amt}) supera el saldo pendiente de la nota (Bs {order.balance}).")

    payment_date = payment_date or timezone.localdate()
    payment = CustomerPayment.objects.create(
        order=order,
        client=order.client,
        payment_date=payment_date,
        amount=amt,
        method=method,
        reference=reference.strip(),
        notes=notes.strip(),
        received_by=user,
    )

    order.paid_amount = r2(order.paid_amount + amt)
    order.save(update_fields=["paid_amount"])

    entry_status = (
        JournalEntry.Status.VALIDADO
        if user and getattr(user, "role", "") in ("admin", "contabilidad")
        else JournalEntry.Status.BORRADOR
    )
    je = post_payment_entry(
        payment_id=payment.pk,
        order_code=order.sales_note_number or order.code,
        client_name=order.client.name,
        method=method,
        amount=amt,
        entry_date=payment_date,
        created_by=user,
        status=entry_status,
        request=request,
    )
    payment.journal_entry = je
    payment.save(update_fields=["journal_entry"])

    log_audit(
        user=user,
        action="CUSTOMER_PAYMENT",
        model_name="CustomerPayment",
        object_id=str(payment.pk),
        description=f"Cobro Bs {amt} ({method}) en {order.sales_note_number or order.code} · {order.client.name} · Asiento {je.entry_number}",
        request=request,
    )
    return payment


@transaction.atomic
def register_supplier_payment(
    *,
    purchase: Purchase,
    amount: Decimal,
    method: str = SupplierPayment.Method.BANCO,
    payment_date=None,
    reference: str = "",
    notes: str = "",
    user=None,
    request=None,
) -> SupplierPayment:
    purchase = Purchase.objects.select_for_update().get(pk=purchase.pk)
    paid_so_far = purchase.supplier_payments.aggregate(tot=Sum("amount"))["tot"] or Decimal("0.00")
    pending = max(Decimal("0.00"), r2(purchase.total - purchase.tax_iue - purchase.tax_it - paid_so_far))
    amt = r2(amount)
    if amt <= 0:
        raise ValueError("El monto a pagar debe ser mayor a cero.")
    if amt > pending:
        raise ValueError(f"El monto (Bs {amt}) supera el saldo por pagar (Bs {pending}).")

    payment_date = payment_date or timezone.localdate()
    sp = SupplierPayment.objects.create(
        purchase=purchase,
        supplier_name=purchase.supplier_name,
        payment_date=payment_date,
        amount=amt,
        method=method,
        reference=reference.strip(),
        notes=notes.strip(),
        paid_by=user,
    )

    entry_status = (
        JournalEntry.Status.VALIDADO
        if user and getattr(user, "role", "") in ("admin", "contabilidad")
        else JournalEntry.Status.BORRADOR
    )
    je = post_supplier_payment_entry(
        payment_id=sp.pk,
        purchase_code=purchase.code,
        supplier_name=purchase.supplier_name,
        method=method,
        amount=amt,
        entry_date=payment_date,
        created_by=user,
        status=entry_status,
        request=request,
    )
    sp.journal_entry = je
    sp.save(update_fields=["journal_entry"])
    return sp


def compute_expected_cash_for_date(target_date) -> Decimal:
    """Efectivo esperado del día: ventas al contado efectivo despachadas + cobros CxC en efectivo."""
    cash_sales = (
        Order.objects.exclude(status=Order.Status.CANCELADO)
        .exclude(sales_note_number="")
        .filter(dispatch_date=target_date, payment_method=Order.PaymentMethod.EFECTIVO)
        .aggregate(tot=Sum("billable_total"))["tot"]
        or Decimal("0.00")
    )
    cash_collections = (
        CustomerPayment.objects.filter(payment_date=target_date, method=CustomerPayment.Method.EFECTIVO)
        .aggregate(tot=Sum("amount"))["tot"]
        or Decimal("0.00")
    )
    return r2(cash_sales + cash_collections)
