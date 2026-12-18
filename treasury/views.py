from datetime import date
from decimal import Decimal
from django.contrib import messages
from django.db.models import Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounting.services import r2
from accounts.models import ModuleKey
from accounts.permissions import has_module_permission, module_required
from inventory.models import Purchase
from sales.models import Order
from .models import CashRegisterClose, CustomerPayment, SupplierPayment
from .services import compute_expected_cash_for_date, register_customer_payment, register_supplier_payment


@module_required(ModuleKey.TESORERIA, "view")
def collections_view(request):
    all_valid_orders = list(
        Order.objects.select_related("client", "seller")
        .exclude(status=Order.Status.CANCELADO)
        .exclude(sales_note_number="")
        .order_by("-dispatch_date", "-id")
    )
    pending_orders = [o for o in all_valid_orders if o.balance > 0]
    total_expected = r2(sum((o.billable_total for o in all_valid_orders), Decimal("0.00")))
    total_collected = r2(sum((o.paid_amount for o in all_valid_orders), Decimal("0.00")))
    total_receivable = r2(sum((o.balance for o in pending_orders), Decimal("0.00")))

    payments = CustomerPayment.objects.select_related("order", "client", "journal_entry", "received_by")[:80]
    return render(
        request,
        "treasury/collections.html",
        {
            "pending_orders": pending_orders,
            "payments": payments,
            "total_expected": total_expected,
            "total_collected": total_collected,
            "total_receivable": total_receivable,
            "debtor_orders_count": len(pending_orders),
            "method_choices": CustomerPayment.Method.choices,
            "today": timezone.localdate().isoformat(),
            "can_create": has_module_permission(request.user, ModuleKey.TESORERIA, "create"),
        },
    )


@module_required(ModuleKey.TESORERIA, "create")
@require_POST
def register_payment_view(request, order_id: int):
    order = get_object_or_404(Order, pk=order_id)
    amount = request.POST.get("amount") or "0"
    method = request.POST.get("method") or CustomerPayment.Method.EFECTIVO
    pay_date_raw = request.POST.get("payment_date") or ""
    reference = request.POST.get("reference") or ""
    notes = request.POST.get("notes") or ""
    try:
        pay_date = date.fromisoformat(pay_date_raw) if pay_date_raw else timezone.localdate()
        pay = register_customer_payment(
            order=order,
            amount=Decimal(amount),
            method=method,
            payment_date=pay_date,
            reference=reference,
            notes=notes,
            user=request.user,
            request=request,
        )
        messages.success(
            request,
            f"Cobro de Bs {pay.amount:.2f} registrado · Asiento {pay.journal_entry.entry_number} generado.",
        )
    except Exception as exc:
        messages.error(request, str(exc))
    return redirect("treasury:collections")


@module_required(ModuleKey.TESORERIA, "view")
def cash_and_cxp_view(request):
    today = timezone.localdate()
    expected_today = compute_expected_cash_for_date(today)
    closes = CashRegisterClose.objects.select_related("closed_by")[:30]

    # Compras a crédito con saldo por pagar (CxP)
    credit_purchases = []
    for p in Purchase.objects.filter(payment_method=Purchase.PaymentMethod.CREDITO).order_by("-purchase_date"):
        paid = p.supplier_payments.aggregate(tot=Sum("amount"))["tot"] or Decimal("0.00")
        net_payable = r2(p.total - p.tax_iue - p.tax_it)
        pending = max(Decimal("0.00"), r2(net_payable - paid))
        if pending > 0:
            credit_purchases.append({"purchase": p, "paid": paid, "pending": pending})

    supplier_payments = SupplierPayment.objects.select_related("purchase", "journal_entry")[:40]
    return render(
        request,
        "treasury/cash_and_cxp.html",
        {
            "today": today.isoformat(),
            "expected_today": expected_today,
            "closes": closes,
            "credit_purchases": credit_purchases,
            "supplier_payments": supplier_payments,
            "can_create": has_module_permission(request.user, ModuleKey.TESORERIA, "create"),
        },
    )


@module_required(ModuleKey.TESORERIA, "create")
@require_POST
def cash_close_create_view(request):
    close_date_raw = request.POST.get("close_date") or ""
    counted_raw = request.POST.get("counted_cash") or "0"
    notes = (request.POST.get("notes") or "").strip()
    try:
        close_date = date.fromisoformat(close_date_raw) if close_date_raw else timezone.localdate()
        expected = compute_expected_cash_for_date(close_date)
        counted = r2(counted_raw)
        diff = r2(counted - expected)
        CashRegisterClose.objects.update_or_create(
            close_date=close_date,
            defaults={
                "expected_cash": expected,
                "counted_cash": counted,
                "difference": diff,
                "notes": notes,
                "closed_by": request.user,
            },
        )
        messages.success(
            request,
            f"Arqueo de caja {close_date:%d/%m/%Y} guardado · Esperado Bs {expected:.2f} / Contado Bs {counted:.2f} (Dif. Bs {diff:+.2f}).",
        )
    except Exception as exc:
        messages.error(request, str(exc))
    return redirect("treasury:cash_and_cxp")


@module_required(ModuleKey.TESORERIA, "create")
@require_POST
def supplier_payment_create_view(request, purchase_id: int):
    purchase = get_object_or_404(Purchase, pk=purchase_id)
    amount = request.POST.get("amount") or "0"
    method = request.POST.get("method") or SupplierPayment.Method.BANCO
    reference = request.POST.get("reference") or ""
    try:
        sp = register_supplier_payment(
            purchase=purchase,
            amount=Decimal(amount),
            method=method,
            reference=reference,
            user=request.user,
            request=request,
        )
        messages.success(
            request,
            f"Pago a proveedor {sp.supplier_name} por Bs {sp.amount:.2f} registrado · Asiento {sp.journal_entry.entry_number}.",
        )
    except Exception as exc:
        messages.error(request, str(exc))
    return redirect("treasury:cash_and_cxp")
