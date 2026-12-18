from datetime import date, timedelta
from decimal import Decimal
from django.contrib import messages
from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounting.models import AccountingConfig
from accounts.models import ModuleKey
from accounts.permissions import has_module_permission, module_required
from .models import (
    FinishedProduct,
    FinishedProductLot,
    FinishedProductMovement,
    Purchase,
    RawMaterial,
    RawMaterialLot,
    RawMaterialMovement,
    Supplier,
)
from .services import r2, r4, register_purchase


@module_required(ModuleKey.MATERIA_PRIMA, "view")
def raw_materials_list_view(request):
    q = (request.GET.get("q") or "").strip()
    category = (request.GET.get("category") or "").strip()
    low_only = request.GET.get("low") == "1"

    qs = RawMaterial.objects.filter(active=True)
    if q:
        qs = qs.filter(Q(code__icontains=q) | Q(name__icontains=q))
    if category in (RawMaterial.Category.CARNE, RawMaterial.Category.INSUMO):
        qs = qs.filter(category=category)
    if low_only:
        qs = qs.filter(stock__lte=F("min_stock"))

    materials = list(qs.order_by("category", "code"))
    materials.sort(key=lambda m: (not m.is_low_stock, m.category, m.code))

    all_active = list(RawMaterial.objects.filter(active=True))
    low_items = [m for m in all_active if m.is_low_stock]
    total_value = sum((m.total_value for m in all_active), Decimal("0.00"))
    soon_date = timezone.localdate() + timedelta(days=7)
    expiring_lots = RawMaterialLot.objects.select_related("raw_material").filter(
        remaining_qty__gt=0, expiry_date__isnull=False, expiry_date__lte=soon_date
    )[:10]

    ctx = {
        "materials": materials,
        "low_items": low_items,
        "expiring_lots": expiring_lots,
        "total_items": len(all_active),
        "carne_count": sum(1 for m in all_active if m.category == RawMaterial.Category.CARNE),
        "insumo_count": sum(1 for m in all_active if m.category == RawMaterial.Category.INSUMO),
        "total_value": total_value,
        "q": q,
        "category": category,
        "low_only": low_only,
        "can_create": has_module_permission(request.user, ModuleKey.MATERIA_PRIMA, "create"),
        "can_edit": has_module_permission(request.user, ModuleKey.MATERIA_PRIMA, "edit"),
        "can_buy": has_module_permission(request.user, ModuleKey.COMPRAS, "create"),
    }
    if request.headers.get("HX-Request"):
        return render(request, "inventory/_raw_materials_table.html", ctx)
    return render(request, "inventory/raw_materials_list.html", ctx)


@module_required(ModuleKey.MATERIA_PRIMA, "create")
@require_POST
def raw_material_create_view(request):
    code = (request.POST.get("code") or "").strip().upper()
    name = (request.POST.get("name") or "").strip()
    category = request.POST.get("category") or RawMaterial.Category.INSUMO
    unit = request.POST.get("unit") or RawMaterial.Unit.KG
    try:
        stock = r4(request.POST.get("stock") or "0")
        min_stock = r4(request.POST.get("min_stock") or "5")
        avg_cost = r4(request.POST.get("avg_cost") or "0")
        if not code or not name:
            raise ValueError("Código y nombre son obligatorios.")
        if RawMaterial.objects.filter(code=code).exists():
            raise ValueError(f"Ya existe un ítem con el código {code}.")
        with transaction.atomic():
            rm = RawMaterial.objects.create(
                code=code,
                name=name,
                category=category,
                unit=unit,
                stock=stock,
                min_stock=min_stock,
                avg_cost=avg_cost,
                notes=(request.POST.get("notes") or "").strip(),
            )
            if stock > 0:
                RawMaterialMovement.objects.create(
                    raw_material=rm,
                    movement_type=RawMaterialMovement.MovementType.AJUSTE_ENTRADA,
                    reference_code=rm.code,
                    quantity=stock,
                    unit_cost=avg_cost,
                    total_cost=r2(stock * avg_cost),
                    stock_after=stock,
                    notes="Stock inicial al registrar ítem",
                    created_by=request.user,
                )
        messages.success(request, f"Ítem {rm.code} · {rm.name} creado.")
    except Exception as exc:
        messages.error(request, str(exc))
    return redirect("inventory:raw_materials_list")


@module_required(ModuleKey.MATERIA_PRIMA, "view")
def raw_material_kardex_htmx(request, pk: int):
    rm = get_object_or_404(RawMaterial, pk=pk)
    movements = rm.movements.select_related("created_by")[:60]
    lots = rm.lots.filter(remaining_qty__gt=0)
    return render(
        request,
        "inventory/_kardex_modal.html",
        {
            "rm": rm,
            "movements": movements,
            "lots": lots,
            "can_edit": has_module_permission(request.user, ModuleKey.MATERIA_PRIMA, "edit"),
        },
    )


@module_required(ModuleKey.MATERIA_PRIMA, "edit")
@require_POST
def raw_material_adjust_view(request, pk: int):
    rm = get_object_or_404(RawMaterial, pk=pk)
    adj_type = request.POST.get("adj_type")
    notes = (request.POST.get("notes") or "Ajuste manual").strip()
    try:
        qty = r4(request.POST.get("quantity") or "0")
        if qty <= 0:
            raise ValueError("La cantidad debe ser mayor a cero.")
        with transaction.atomic():
            rm = RawMaterial.objects.select_for_update().get(pk=pk)
            if adj_type == RawMaterialMovement.MovementType.AJUSTE_SALIDA:
                if qty > rm.stock:
                    raise ValueError(f"Stock insuficiente. Disponible: {rm.stock} {rm.unit}.")
                rm.stock = r4(rm.stock - qty)
                rm.save(update_fields=["stock"])
                RawMaterialMovement.objects.create(
                    raw_material=rm,
                    movement_type=RawMaterialMovement.MovementType.AJUSTE_SALIDA,
                    reference_code=rm.code,
                    quantity=-qty,
                    unit_cost=rm.avg_cost,
                    total_cost=r2(qty * rm.avg_cost),
                    stock_after=rm.stock,
                    notes=notes,
                    created_by=request.user,
                )
            else:
                unit_cost = r4(request.POST.get("unit_cost") or rm.avg_cost)
                line_total = r2(qty * unit_cost)
                new_stock = r4(rm.stock + qty)
                new_avg = r4((rm.stock * rm.avg_cost + line_total) / new_stock) if new_stock > 0 else unit_cost
                rm.stock = new_stock
                rm.avg_cost = new_avg
                rm.save(update_fields=["stock", "avg_cost"])
                RawMaterialMovement.objects.create(
                    raw_material=rm,
                    movement_type=RawMaterialMovement.MovementType.AJUSTE_ENTRADA,
                    reference_code=rm.code,
                    quantity=qty,
                    unit_cost=unit_cost,
                    total_cost=line_total,
                    stock_after=new_stock,
                    notes=notes,
                    created_by=request.user,
                )
        messages.success(request, f"Kardex de {rm.code} actualizado.")
    except Exception as exc:
        messages.error(request, str(exc))
    return redirect("inventory:raw_materials_list")


@module_required(ModuleKey.COMPRAS, "view")
def purchases_list_view(request):
    purchases = Purchase.objects.prefetch_related("items").select_related("journal_entry", "created_by")[:120]
    suppliers = Supplier.objects.filter(active=True)
    materials = RawMaterial.objects.filter(active=True).order_by("category", "name")
    cfg = AccountingConfig.get_solo()

    total_spent = sum((p.total for p in purchases), Decimal("0.00"))
    total_inv = sum((p.subtotal_inventory for p in purchases), Decimal("0.00"))
    total_iva = sum((p.tax_iva for p in purchases), Decimal("0.00"))
    total_ret = sum((p.tax_iue + p.tax_it for p in purchases), Decimal("0.00"))

    return render(
        request,
        "inventory/purchases_list.html",
        {
            "purchases": purchases,
            "suppliers": suppliers,
            "materials": materials,
            "cfg": cfg,
            "total_spent": total_spent,
            "total_inv": total_inv,
            "total_iva": total_iva,
            "total_ret": total_ret,
            "today": timezone.localdate().isoformat(),
            "invoice_choices": Purchase.InvoiceType.choices,
            "payment_choices": Purchase.PaymentMethod.choices,
            "can_create": has_module_permission(request.user, ModuleKey.COMPRAS, "create"),
        },
    )


@module_required(ModuleKey.COMPRAS, "create")
@require_POST
def purchase_create_view(request):
    supplier_id_raw = request.POST.get("supplier_id") or ""
    supplier_name = (request.POST.get("supplier_name") or "").strip()
    invoice_type = request.POST.get("invoice_type") or Purchase.InvoiceType.CON_FACTURA
    invoice_number = (request.POST.get("invoice_number") or "").strip()
    payment_method = request.POST.get("payment_method") or Purchase.PaymentMethod.CAJA
    purchase_date_raw = request.POST.get("purchase_date") or ""
    notes = (request.POST.get("notes") or "").strip()

    mat_ids = request.POST.getlist("raw_material_id[]")
    qtys = request.POST.getlist("quantity[]")
    prices = request.POST.getlist("unit_price[]")
    expiries = request.POST.getlist("expiry_date[]")

    try:
        purchase_date = date.fromisoformat(purchase_date_raw) if purchase_date_raw else timezone.localdate()
        items_data = []
        for idx in range(len(mat_ids)):
            if not mat_ids[idx] or not qtys[idx] or not prices[idx]:
                continue
            exp_val = date.fromisoformat(expiries[idx]) if idx < len(expiries) and expiries[idx] else None
            items_data.append(
                {
                    "raw_material_id": int(mat_ids[idx]),
                    "quantity": Decimal(qtys[idx]),
                    "unit_price": Decimal(prices[idx]),
                    "expiry_date": exp_val,
                }
            )

        purchase = register_purchase(
            supplier_id=int(supplier_id_raw) if supplier_id_raw else None,
            supplier_name=supplier_name,
            invoice_type=invoice_type,
            invoice_number=invoice_number,
            payment_method=payment_method,
            purchase_date=purchase_date,
            notes=notes,
            items_data=items_data,
            user=request.user,
            request=request,
        )
        messages.success(
            request,
            f"Compra {purchase.code} registrada · Asiento {purchase.journal_entry.entry_number} generado y cuadrado.",
        )
    except Exception as exc:
        messages.error(request, str(exc))
    return redirect("inventory:purchases_list")


@module_required(ModuleKey.PRODUCTOS, "view")
def finished_products_list_view(request):
    q = (request.GET.get("q") or "").strip()
    group = (request.GET.get("group") or "").strip()
    low_only = request.GET.get("low") == "1"

    qs = FinishedProduct.objects.filter(active=True)
    if q:
        qs = qs.filter(Q(code__icontains=q) | Q(name__icontains=q) | Q(presentation__icontains=q))
    if group:
        qs = qs.filter(product_group=group)

    products = list(qs.order_by("product_group", "code"))
    if low_only:
        products = [p for p in products if p.is_low_stock]

    all_active = list(FinishedProduct.objects.filter(active=True))
    low_items = [p for p in all_active if p.is_low_stock]
    total_value = sum((p.total_value for p in all_active), Decimal("0.00"))
    groups_count = len({p.product_group for p in all_active})

    ctx = {
        "products": products,
        "low_items": low_items,
        "total_items": len(all_active),
        "groups_count": groups_count,
        "total_value": total_value,
        "group_choices": FinishedProduct.ProductGroup.choices,
        "q": q,
        "group": group,
        "low_only": low_only,
        "can_create": has_module_permission(request.user, ModuleKey.PRODUCTOS, "create"),
    }
    if request.headers.get("HX-Request"):
        return render(request, "inventory/_finished_products_table.html", ctx)
    return render(request, "inventory/finished_products_list.html", ctx)


@module_required(ModuleKey.PRODUCTOS, "create")
@require_POST
def finished_product_create_view(request):
    code = (request.POST.get("code") or "").strip().upper()
    name = (request.POST.get("name") or "").strip()
    product_group = request.POST.get("product_group") or FinishedProduct.ProductGroup.SALCHICHAS
    presentation = (request.POST.get("presentation") or "Granel kg").strip()
    sale_type = request.POST.get("sale_type") or FinishedProduct.SaleType.PESO
    try:
        price = r2(request.POST.get("price") or "0")
        wholesale_raw = request.POST.get("wholesale_price") or ""
        wholesale_price = r2(wholesale_raw) if wholesale_raw else None
        unit_cost = r4(request.POST.get("unit_cost") or "0")
        stock = r4(request.POST.get("stock") or "0")
        min_stock = r4(request.POST.get("min_stock") or "10")
        weight = r4(request.POST.get("weight_kg_per_unit") or "1")
        shelf_life = int(request.POST.get("shelf_life_days") or "30")

        if not code or not name or price <= 0:
            raise ValueError("Código, nombre y precio mayor a cero son obligatorios.")
        if FinishedProduct.objects.filter(code=code).exists():
            raise ValueError(f"Ya existe un producto con el código {code}.")

        with transaction.atomic():
            p = FinishedProduct.objects.create(
                code=code,
                name=name,
                product_group=product_group,
                presentation=presentation,
                sale_type=sale_type,
                price=price,
                wholesale_price=wholesale_price,
                unit_cost=unit_cost,
                stock=stock,
                min_stock=min_stock,
                weight_kg_per_unit=weight,
                shelf_life_days=shelf_life,
            )
            if stock > 0:
                FinishedProductMovement.objects.create(
                    product=p,
                    movement_type=FinishedProductMovement.MovementType.AJUSTE_ENTRADA,
                    reference_code=p.code,
                    quantity=stock,
                    unit_cost=unit_cost,
                    total_cost=r2(stock * unit_cost),
                    stock_after=stock,
                    notes="Stock inicial al crear producto",
                    created_by=request.user,
                )
        messages.success(request, f"Producto {p.code} · {p.name} registrado.")
    except Exception as exc:
        messages.error(request, str(exc))
    return redirect("inventory:finished_products_list")


@module_required(ModuleKey.PRODUCTOS, "view")
def finished_product_kardex_htmx(request, pk: int):
    product = get_object_or_404(FinishedProduct, pk=pk)
    movements = product.movements.select_related("created_by")[:60]
    lots = product.lots.filter(remaining_qty__gt=0)
    return render(
        request,
        "inventory/_pt_kardex_modal.html",
        {"product": product, "movements": movements, "lots": lots},
    )
