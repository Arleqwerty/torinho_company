from datetime import date
from decimal import Decimal
from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import ModuleKey
from accounts.permissions import has_module_permission, module_required
from inventory.models import FinishedProduct, RawMaterial
from inventory.services import r4
from .models import ProductionOrder, Recipe, RecipeChangeRequest, RecipeItem
from .services import (
    register_production_order,
    review_recipe_change_request,
    simulate_recipe_stock,
    submit_recipe_change_request,
)


@module_required(ModuleKey.RECETAS, "view")
def recipes_list_view(request):
    recipes = Recipe.objects.filter(is_active=True).select_related("product", "approved_by").prefetch_related("items__raw_material")
    products = FinishedProduct.objects.filter(active=True).order_by("product_group", "name")
    materials = RawMaterial.objects.filter(active=True).order_by("category", "name")
    pending_requests = RecipeChangeRequest.objects.filter(status=RecipeChangeRequest.Status.PENDIENTE).count()

    return render(
        request,
        "production/recipes_list.html",
        {
            "recipes": recipes,
            "products": products,
            "materials": materials,
            "pending_requests": pending_requests,
            "can_create_recipe": has_module_permission(request.user, ModuleKey.RECETAS, "create"),
            "can_approve_recipe": has_module_permission(request.user, ModuleKey.RECETAS, "approve"),
        },
    )


@module_required(ModuleKey.RECETAS, "create")
@require_POST
def recipe_create_view(request):
    """Solo Contabilidad / Admin pueden crear recetas directamente."""
    product_id = request.POST.get("product_id")
    name = (request.POST.get("name") or "").strip()
    base_yield = request.POST.get("base_yield_kg") or "60"
    notes = (request.POST.get("notes") or "").strip()
    mat_ids = request.POST.getlist("raw_material_id[]")
    qtys = request.POST.getlist("quantity[]")
    units = request.POST.getlist("unit[]")

    try:
        product = get_object_or_404(FinishedProduct, pk=int(product_id))
        items = []
        for idx in range(len(mat_ids)):
            if not mat_ids[idx] or not qtys[idx]:
                continue
            items.append((int(mat_ids[idx]), r4(qtys[idx]), units[idx] if idx < len(units) and units[idx] else "kg"))
        if not items:
            raise ValueError("Agrega al menos un ingrediente a la receta.")

        with transaction.atomic():
            Recipe.objects.filter(product=product, is_active=True).update(is_active=False)
            last_ver = (
                Recipe.objects.filter(product=product).order_by("-version").values_list("version", flat=True).first()
                or 0
            )
            recipe = Recipe.objects.create(
                product=product,
                version=last_ver + 1,
                name=name or f"Fórmula {product.name}",
                base_yield_kg=r4(base_yield),
                notes=notes,
                is_active=True,
                created_by=request.user,
                approved_by=request.user,
            )
            RecipeItem.objects.bulk_create(
                [RecipeItem(recipe=recipe, raw_material_id=rm_id, quantity=q, unit=u) for rm_id, q, u in items]
            )
        messages.success(request, f"Receta {recipe.name} (v{recipe.version}) creada y activada por Contabilidad.")
    except Exception as exc:
        messages.error(request, str(exc))
    return redirect("production:recipes_list")


@module_required(ModuleKey.RECETAS, "view")
def recipe_simulate_htmx(request, pk: int):
    recipe = get_object_or_404(Recipe.objects.select_related("product").prefetch_related("items__raw_material"), pk=pk)
    try:
        target = Decimal(request.GET.get("target_yield") or str(recipe.base_yield_kg))
        sim = simulate_recipe_stock(recipe, target)
    except Exception as exc:
        return render(request, "production/_simulate_result.html", {"error": str(exc)})
    return render(request, "production/_simulate_result.html", {"sim": sim})


@module_required(ModuleKey.RECETAS, "view")
@require_POST
def recipe_request_change_view(request, pk: int):
    """Producción o cualquier usuario con vista de recetas solicita cambio/sustitución para autorización de Contabilidad."""
    recipe = get_object_or_404(Recipe, pk=pk)
    change_type = request.POST.get("change_type") or RecipeChangeRequest.ChangeType.EXCEPCION_LOTE
    reason = (request.POST.get("reason") or "").strip()
    mat_ids = request.POST.getlist("raw_material_id[]")
    qtys = request.POST.getlist("quantity[]")
    units = request.POST.getlist("unit[]")

    try:
        proposed = []
        rm_names = dict(RawMaterial.objects.values_list("id", "name"))
        for idx in range(len(mat_ids)):
            if not mat_ids[idx] or not qtys[idx]:
                continue
            rm_id = int(mat_ids[idx])
            proposed.append(
                {
                    "raw_material_id": rm_id,
                    "material_name": rm_names.get(rm_id, f"ID {rm_id}"),
                    "quantity": str(r4(qtys[idx])),
                    "unit": units[idx] if idx < len(units) and units[idx] else "kg",
                }
            )
        req = submit_recipe_change_request(
            recipe=recipe,
            change_type=change_type,
            reason=reason,
            proposed_items=proposed,
            user=request.user,
            request=request,
        )
        messages.success(
            request,
            f"Solicitud #{req.pk} enviada a la matriz de Contabilidad para su autorización.",
        )
    except Exception as exc:
        messages.error(request, str(exc))
    return redirect("production:recipe_requests_list")


@module_required(ModuleKey.RECETAS, "view")
def recipe_requests_list_view(request):
    requests_qs = RecipeChangeRequest.objects.select_related(
        "recipe__product", "requested_by", "reviewed_by"
    )[:80]
    return render(
        request,
        "production/recipe_requests_list.html",
        {
            "requests_list": requests_qs,
            "can_approve": has_module_permission(request.user, ModuleKey.RECETAS, "approve"),
        },
    )


@module_required(ModuleKey.RECETAS, "approve")
@require_POST
def recipe_request_review_view(request, pk: int):
    req = get_object_or_404(RecipeChangeRequest.objects.select_related("recipe__product"), pk=pk)
    decision = request.POST.get("decision")
    review_notes = (request.POST.get("review_notes") or "").strip()
    try:
        review_recipe_change_request(
            req=req,
            reviewer=request.user,
            approve=(decision == "approve"),
            review_notes=review_notes,
            request=request,
        )
        messages.success(
            request,
            f"Solicitud #{req.pk} {'APROBADA' if decision == 'approve' else 'RECHAZADA'} correctamente.",
        )
    except Exception as exc:
        messages.error(request, str(exc))
    return redirect("production:recipe_requests_list")


@module_required(ModuleKey.PRODUCCION, "view")
def production_orders_list_view(request):
    orders = ProductionOrder.objects.select_related(
        "product", "recipe", "journal_entry", "created_by", "override_request"
    ).prefetch_related("consumptions")[:100]
    recipes = Recipe.objects.filter(is_active=True).select_related("product")
    approved_overrides = RecipeChangeRequest.objects.filter(
        status=RecipeChangeRequest.Status.APROBADA,
        change_type=RecipeChangeRequest.ChangeType.EXCEPCION_LOTE,
    ).select_related("recipe__product")

    total_produced_cost = sum((o.total_cost for o in orders), Decimal("0.00"))
    total_batches = len(orders)
    avg_loss = (
        sum((o.process_loss_pct for o in orders), Decimal("0.00")) / total_batches
        if total_batches > 0
        else Decimal("0.00")
    )

    return render(
        request,
        "production/orders_list.html",
        {
            "orders": orders,
            "recipes": recipes,
            "approved_overrides": approved_overrides,
            "total_produced_cost": total_produced_cost,
            "total_batches": total_batches,
            "avg_loss": avg_loss,
            "today": timezone.localdate().isoformat(),
            "can_create": has_module_permission(request.user, ModuleKey.PRODUCCION, "create"),
        },
    )


@module_required(ModuleKey.PRODUCCION, "create")
@require_POST
def production_order_create_view(request):
    recipe_id = request.POST.get("recipe_id")
    planned_yield = request.POST.get("planned_yield") or "60"
    actual_yield = request.POST.get("actual_yield") or planned_yield
    prod_date_raw = request.POST.get("production_date") or ""
    override_id = request.POST.get("override_request_id") or ""
    notes = (request.POST.get("notes") or "").strip()

    try:
        recipe = get_object_or_404(Recipe.objects.select_related("product"), pk=int(recipe_id))
        override = (
            get_object_or_404(RecipeChangeRequest, pk=int(override_id)) if override_id else None
        )
        prod_date = date.fromisoformat(prod_date_raw) if prod_date_raw else timezone.localdate()
        order = register_production_order(
            recipe=recipe,
            planned_yield=Decimal(planned_yield),
            actual_yield=Decimal(actual_yield),
            production_date=prod_date,
            override_request=override,
            notes=notes,
            user=request.user,
            request=request,
        )
        messages.success(
            request,
            f"Lote {order.code} completado ({order.actual_yield:.1f} {order.product.unit_label}) · "
            f"Costo real Bs {order.total_cost:.2f} · Asiento {order.journal_entry.entry_number} generado.",
        )
    except Exception as exc:
        messages.error(request, str(exc))
    return redirect("production:orders_list")
