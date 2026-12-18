import base64
from collections import defaultdict
from datetime import date
from decimal import Decimal
from django.contrib import messages
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import ModuleKey, Role, User
from accounts.permissions import has_module_permission, module_required
from inventory.models import FinishedProduct
from inventory.services import r2
from .models import Client, Order, OrderItem
from .services import cancel_order, create_order, issue_sales_note_and_dispatch


@module_required(ModuleKey.CLIENTES, "view")
def clients_list_view(request):
    q = (request.GET.get("q") or "").strip()
    zone = (request.GET.get("zone") or "").strip()

    qs = Client.objects.filter(active=True)
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(contact_name__icontains=q) | Q(phone__icontains=q) | Q(zone__icontains=q))
    if zone:
        qs = qs.filter(zone=zone)

    clients = list(qs.order_by("name"))
    zones = sorted({z for z in Client.objects.filter(active=True).values_list("zone", flat=True) if z})
    total_balance = sum((c.current_balance for c in clients), Decimal("0.00"))
    debtors_count = sum(1 for c in clients if c.current_balance > 0)

    return render(
        request,
        "sales/clients_list.html",
        {
            "clients": clients,
            "zones": zones,
            "q": q,
            "zone": zone,
            "total_balance": total_balance,
            "debtors_count": debtors_count,
            "type_choices": Client.ClientType.choices,
            "tier_choices": Client.PriceTier.choices,
            "can_create": has_module_permission(request.user, ModuleKey.CLIENTES, "create"),
        },
    )


@module_required(ModuleKey.CLIENTES, "create")
@require_POST
def client_create_view(request):
    name = (request.POST.get("name") or "").strip()
    phone = (request.POST.get("phone") or "").strip()
    if not name or not phone:
        messages.error(request, "Nombre comercial y teléfono son obligatorios.")
        return redirect("sales:clients_list")

    lat_raw = request.POST.get("lat") or ""
    lng_raw = request.POST.get("lng") or ""
    Client.objects.create(
        name=name,
        contact_name=(request.POST.get("contact_name") or "").strip(),
        phone=phone,
        whatsapp=(request.POST.get("whatsapp") or phone).strip(),
        address=(request.POST.get("address") or "").strip(),
        zone=(request.POST.get("zone") or "").strip(),
        client_type=request.POST.get("client_type") or Client.ClientType.TIENDA,
        price_tier=request.POST.get("price_tier") or Client.PriceTier.ESTANDAR,
        credit_limit=r2(request.POST.get("credit_limit") or "2000"),
        lat=float(lat_raw) if lat_raw else None,
        lng=float(lng_raw) if lng_raw else None,
        notes=(request.POST.get("notes") or "").strip(),
    )
    messages.success(request, f"Cliente {name} registrado.")
    return redirect("sales:clients_list")


@module_required(ModuleKey.CLIENTES, "view")
def clients_map_view(request):
    clients = [
        {
            "id": c.pk,
            "name": c.name,
            "zone": c.zone or "La Paz",
            "phone": c.phone,
            "address": c.address or "",
            "lat": c.lat,
            "lng": c.lng,
            "balance": float(c.current_balance),
            "client_type": c.get_client_type_display(),
        }
        for c in Client.objects.filter(active=True, lat__isnull=False, lng__isnull=False)
    ]
    return render(request, "sales/clients_map.html", {"clients_json": clients})


@module_required(ModuleKey.PEDIDOS, "view")
def orders_list_view(request):
    dispatch_str = (request.GET.get("dispatch_date") or "").strip()
    status = (request.GET.get("status") or "").strip()
    q = (request.GET.get("q") or "").strip()

    qs = Order.objects.select_related("client", "seller", "journal_entry").prefetch_related("items")
    if request.user.role == Role.VENDEDOR:
        qs = qs.filter(seller=request.user)
    if dispatch_str:
        qs = qs.filter(dispatch_date=dispatch_str)
    if status:
        qs = qs.filter(status=status)
    if q:
        qs = qs.filter(
            Q(code__icontains=q) | Q(sales_note_number__icontains=q) | Q(client__name__icontains=q)
        )

    orders = list(qs[:150])

    # Consolidado por producto para la fecha filtrada (o los pedidos visibles no cancelados)
    consolidated = defaultdict(lambda: {"name": "", "sale_type": "peso", "billable_qty": Decimal("0"), "non_billable_qty": Decimal("0"), "total_kg": Decimal("0")})
    total_billable_kg = Decimal("0.00")
    total_non_billable_kg = Decimal("0.00")
    total_billable_bs = Decimal("0.00")

    for o in orders:
        if o.status == Order.Status.CANCELADO:
            continue
        total_billable_bs = r2(total_billable_bs + o.billable_total)
        for it in o.items.all():
            row = consolidated[it.product_id]
            row["name"] = it.product_name
            row["sale_type"] = it.sale_type
            row["total_kg"] += it.weight_kg
            if it.line_type == OrderItem.LineType.VENTA:
                row["billable_qty"] += it.quantity
                total_billable_kg += it.weight_kg
            else:
                row["non_billable_qty"] += it.quantity
                total_non_billable_kg += it.weight_kg

    clients = Client.objects.filter(active=True).order_by("name")
    products = FinishedProduct.objects.filter(active=True).order_by("product_group", "name")
    sellers = User.objects.filter(is_active=True, role__in=[Role.VENDEDOR, Role.JEFE_VENTAS, Role.ADMIN])

    return render(
        request,
        "sales/orders_list.html",
        {
            "orders": orders,
            "consolidated_rows": sorted(consolidated.values(), key=lambda x: x["name"]),
            "total_billable_kg": total_billable_kg,
            "total_non_billable_kg": total_non_billable_kg,
            "total_kg": total_billable_kg + total_non_billable_kg,
            "total_billable_bs": total_billable_bs,
            "clients": clients,
            "products": products,
            "sellers": sellers,
            "today": timezone.localdate().isoformat(),
            "dispatch_str": dispatch_str,
            "status": status,
            "q": q,
            "status_choices": Order.Status.choices,
            "payment_choices": Order.PaymentMethod.choices,
            "line_type_choices": OrderItem.LineType.choices,
            "can_create": has_module_permission(request.user, ModuleKey.PEDIDOS, "create"),
            "can_dispatch": has_module_permission(request.user, ModuleKey.DESPACHO, "create"),
        },
    )


@module_required(ModuleKey.PEDIDOS, "create")
@require_POST
def order_create_view(request):
    client_id = request.POST.get("client_id")
    dispatch_raw = request.POST.get("dispatch_date") or ""
    payment_method = request.POST.get("payment_method") or Order.PaymentMethod.EFECTIVO
    comments = (request.POST.get("comments") or "").strip()

    prod_ids = request.POST.getlist("product_id[]")
    qtys = request.POST.getlist("quantity[]")
    line_types = request.POST.getlist("line_type[]")

    try:
        client = get_object_or_404(Client, pk=int(client_id))
        dispatch_date = date.fromisoformat(dispatch_raw) if dispatch_raw else timezone.localdate()
        items_data = []
        for idx in range(len(prod_ids)):
            if not prod_ids[idx] or not qtys[idx]:
                continue
            items_data.append(
                {
                    "product_id": int(prod_ids[idx]),
                    "quantity": Decimal(qtys[idx]),
                    "line_type": line_types[idx] if idx < len(line_types) and line_types[idx] else OrderItem.LineType.VENTA,
                }
            )
        order = create_order(
            client=client,
            seller=request.user,
            dispatch_date=dispatch_date,
            payment_method=payment_method,
            comments=comments,
            items_data=items_data,
            request=request,
        )
        if payment_method == Order.PaymentMethod.CREDITO and (client.current_balance > client.credit_limit):
            messages.warning(
                request,
                f"Pedido {order.code} creado. Aviso: {client.name} supera su límite de crédito (Saldo Bs {client.current_balance:.2f} / Límite Bs {client.credit_limit:.2f}).",
            )
        else:
            messages.success(request, f"Pedido {order.code} registrado y stock reservado para {dispatch_date:%d/%m/%Y}.")
    except Exception as exc:
        messages.error(request, str(exc))
    return redirect("sales:orders_list")


@module_required(ModuleKey.DESPACHO, "view")
def dispatch_board_view(request):
    target_date_str = (request.GET.get("date") or timezone.localdate().isoformat()).strip()
    pending_orders = Order.objects.select_related("client", "seller").prefetch_related("items").filter(
        status__in=[Order.Status.PENDIENTE, Order.Status.PREPARANDO],
        sales_note_number="",
    ).order_by("dispatch_date", "id")

    dispatched_today = Order.objects.select_related("client", "seller", "journal_entry").prefetch_related("items").exclude(
        sales_note_number=""
    ).filter(dispatch_date=target_date_str).order_by("-id")

    # Conciliación de kilos despachados vs cobrables (ej. 100 kg = 90 kg venta + 10 kg promo)
    kg_billable = Decimal("0.00")
    kg_non_billable = Decimal("0.00")
    bs_expected = Decimal("0.00")
    bs_collected = Decimal("0.00")
    for o in dispatched_today:
        bs_expected = r2(bs_expected + o.billable_total)
        bs_collected = r2(bs_collected + o.paid_amount)
        for it in o.items.all():
            if it.line_type == OrderItem.LineType.VENTA:
                kg_billable += it.weight_kg
            else:
                kg_non_billable += it.weight_kg

    return render(
        request,
        "sales/dispatch_board.html",
        {
            "target_date_str": target_date_str,
            "pending_orders": pending_orders,
            "dispatched_today": dispatched_today,
            "kg_billable": kg_billable,
            "kg_non_billable": kg_non_billable,
            "kg_total": kg_billable + kg_non_billable,
            "bs_expected": bs_expected,
            "bs_collected": bs_collected,
            "bs_pending": max(Decimal("0.00"), bs_expected - bs_collected),
            "can_dispatch": has_module_permission(request.user, ModuleKey.DESPACHO, "create"),
        },
    )


@module_required(ModuleKey.DESPACHO, "create")
@require_POST
def order_dispatch_view(request, pk: int):
    order = get_object_or_404(Order, pk=pk)
    try:
        updated = issue_sales_note_and_dispatch(order=order, user=request.user, mark_delivered=True, request=request)
        messages.success(
            request,
            f"Nota {updated.sales_note_number} emitida y despachada · Asiento {updated.journal_entry.entry_number if updated.journal_entry else 'N/A'} generado.",
        )
    except Exception as exc:
        messages.error(request, str(exc))
    next_url = request.POST.get("next") or "sales:dispatch_board"
    return redirect(next_url)


@module_required(ModuleKey.PEDIDOS, "edit")
@require_POST
def order_cancel_view(request, pk: int):
    order = get_object_or_404(Order, pk=pk)
    try:
        cancel_order(order, request.user, request=request)
        messages.warning(request, f"Pedido {order.code} cancelado y reserva liberada.")
    except Exception as exc:
        messages.error(request, str(exc))
    return redirect("sales:orders_list")


@module_required(ModuleKey.PEDIDOS, "view")
def sales_note_print_view(request, pk: int):
    """Vista térmica 58mm / 80mm optimizada para impresora portátil Bluetooth desde celular (RawBT + Print)."""
    order = get_object_or_404(
        Order.objects.select_related("client", "seller", "issued_by").prefetch_related("items"),
        pk=pk,
    )
    # Construir texto ESC/POS limpio en 32 columnas (58mm) para RawBT Android
    lines = [
        "================================",
        "        TORINHO EMBUTIDOS       ",
        "       La Paz - Bolivia         ",
        "================================",
        f"NOTA DE VENTA: {order.sales_note_number or order.code}",
        f"FECHA: {order.dispatch_date:%d/%m/%Y}",
        f"CLIENTE: {order.client.name[:23]}",
        f"ZONA: {(order.client.zone or 'La Paz')[:26]}",
        f"PAGO: {order.get_payment_method_display()}",
        "--------------------------------",
    ]
    for it in order.items.all():
        tag = "" if it.line_type == OrderItem.LineType.VENTA else f" [{it.line_type.upper()}]"
        lines.append(f"{it.product_name[:26]}{tag}")
        unit = "kg" if it.sale_type == "peso" else "u"
        amt = f"Bs {it.billable_subtotal:.2f}" if it.line_type == OrderItem.LineType.VENTA else "Bs 0.00 (NO COBR)"
        lines.append(f"  {it.quantity:.1f}{unit} x {it.unit_price:.2f} = {amt}")
    lines += [
        "--------------------------------",
        f"TOTAL COBRABLE: Bs {order.billable_total:.2f}",
        f"PAGADO:         Bs {order.paid_amount:.2f}",
        f"SALDO PEND.:    Bs {order.balance:.2f}",
        "================================",
        "  Gracias por su preferencia!   ",
        "\n\n\n",
    ]
    raw_text = "\n".join(lines)
    rawbt_b64 = base64.b64encode(raw_text.encode("utf-8")).decode("ascii")
    return render(
        request,
        "sales/sales_note_print.html",
        {
            "order": order,
            "rawbt_url": f"rawbt:base64,{rawbt_b64}",
        },
    )
