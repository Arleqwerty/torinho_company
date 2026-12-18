from datetime import timedelta
from decimal import Decimal
from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.shortcuts import render
from django.utils import timezone

from accounting.models import JournalEntry
from accounting.services import build_financial_statements
from core.models import AuditLog
from inventory.models import FinishedProduct, Purchase, RawMaterial
from production.models import ProductionOrder, RecipeChangeRequest
from sales.models import Order


@login_required
def panel_view(request):
    today = timezone.localdate()
    month_start = today.replace(day=1)

    fs = build_financial_statements(date_from=month_start, date_to=today, only_validated=False)

    all_rm = list(RawMaterial.objects.filter(active=True))
    low_rm = [m for m in all_rm if m.is_low_stock]
    mp_value = sum((m.total_value for m in all_rm), Decimal("0.00"))
    mp_carne_val = sum((m.total_value for m in all_rm if m.category == RawMaterial.Category.CARNE), Decimal("0.00"))
    mp_insumo_val = sum((m.total_value for m in all_rm if m.category == RawMaterial.Category.INSUMO), Decimal("0.00"))

    all_pt = list(FinishedProduct.objects.filter(active=True))
    pt_value = sum((p.total_value for p in all_pt), Decimal("0.00"))

    pending_recipes = RecipeChangeRequest.objects.filter(
        status=RecipeChangeRequest.Status.PENDIENTE
    ).count()
    pending_journal = JournalEntry.objects.filter(status=JournalEntry.Status.BORRADOR).count()
    pending_dispatch = Order.objects.filter(
        status__in=[Order.Status.PENDIENTE, Order.Status.PREPARANDO], sales_note_number=""
    ).count()
    recent_orders = Order.objects.select_related("client", "seller")[:6]
    recent_batches = ProductionOrder.objects.select_related("product", "journal_entry")[:5]
    recent_audits = AuditLog.objects.select_related("user")[:6]

    # --- Datos reales para los 4 Dashboards (ApexCharts) ---
    # 1. Serie últimos 10 días: Ventas cobrables, Compras MP y Producción (Bs)
    days = [today - timedelta(days=offset) for offset in range(9, -1, -1)]
    sales_by_day = dict(
        Order.objects.exclude(status=Order.Status.CANCELADO)
        .filter(dispatch_date__gte=days[0], dispatch_date__lte=today)
        .values("dispatch_date")
        .annotate(tot=Sum("billable_total"))
        .values_list("dispatch_date", "tot")
    )
    purchases_by_day = dict(
        Purchase.objects.filter(purchase_date__gte=days[0], purchase_date__lte=today)
        .values("purchase_date")
        .annotate(tot=Sum("total"))
        .values_list("purchase_date", "tot")
    )
    prod_by_day = dict(
        ProductionOrder.objects.filter(production_date__gte=days[0], production_date__lte=today)
        .values("production_date")
        .annotate(tot=Sum("total_cost"))
        .values_list("production_date", "tot")
    )

    trend_chart = {
        "labels": [d.strftime("%d/%m") for d in days],
        "sales": [float(sales_by_day.get(d) or 0) for d in days],
        "purchases": [float(purchases_by_day.get(d) or 0) for d in days],
        "production": [float(prod_by_day.get(d) or 0) for d in days],
    }

    # 2. Donut de Cobranza y Salidas Especiales (Cobrado vs Por Cobrar vs No Cobrable)
    valid_orders = list(Order.objects.exclude(status=Order.Status.CANCELADO).exclude(sales_note_number=""))
    collected_total = sum((o.paid_amount for o in valid_orders), Decimal("0.00"))
    receivable_total = sum((o.balance for o in valid_orders), Decimal("0.00"))
    non_billable_total = sum((o.non_billable_cost for o in valid_orders), Decimal("0.00"))
    collections_chart = {
        "labels": ["Cobrado (Caja/Banco)", "Por Cobrar (CxC)", "Promos / Mermas (Costo)"],
        "values": [float(collected_total), float(receivable_total), float(non_billable_total)],
    }

    # 3. Top 6 Productos Terminados por valor en inventario (Bs)
    top_pt = sorted(all_pt, key=lambda p: p.total_value, reverse=True)[:6]
    pt_chart = {
        "labels": [p.name[:24] for p in top_pt],
        "values": [float(p.total_value) for p in top_pt],
        "margins": [float(p.margin_pct) for p in top_pt],
    }

    # 4. Composición de Inventarios (MP Carne, MP Insumos, Producto Terminado)
    inventory_chart = {
        "labels": ["MP · Cortes de Carne", "MP · Insumos y Aditivos", "Producto Terminado (PT)"],
        "values": [float(mp_carne_val), float(mp_insumo_val), float(pt_value)],
    }

    # 5. Estado de Resultados visual (Ingresos vs Costo de Ventas vs Gastos vs Utilidad Neta)
    pnl_chart = {
        "labels": ["Ingresos", "Costo de Ventas", "Gastos / Promos", "Utilidad Neta"],
        "values": [
            float(fs["total_ingresos"]),
            float(fs["total_costos"]),
            float(fs["total_gastos"]),
            float(fs["utilidad_neta"]),
        ],
    }

    return render(
        request,
        "dashboard/panel.html",
        {
            "fs": fs,
            "mp_value": mp_value,
            "pt_value": pt_value,
            "low_rm": low_rm[:8],
            "low_rm_count": len(low_rm),
            "pending_recipes": pending_recipes,
            "pending_journal": pending_journal,
            "pending_dispatch": pending_dispatch,
            "recent_orders": recent_orders,
            "recent_batches": recent_batches,
            "recent_audits": recent_audits,
            "trend_chart": trend_chart,
            "collections_chart": collections_chart,
            "pt_chart": pt_chart,
            "inventory_chart": inventory_chart,
            "pnl_chart": pnl_chart,
        },
    )


@login_required
def panel_audit_partial(request):
    recent_audits = AuditLog.objects.select_related("user")[:6]
    return render(request, "dashboard/_audit_table.html", {"recent_audits": recent_audits})
