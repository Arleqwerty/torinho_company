from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction
from django.utils import timezone
from django_q.tasks import async_task

from accounting.models import JournalEntry
from accounting.services import post_production_entry, r2
from core.models import Notification, log_audit
from core.units import convert_unit
from inventory.models import (
    FinishedProduct,
    FinishedProductLot,
    FinishedProductMovement,
    RawMaterial,
    RawMaterialLot,
    RawMaterialMovement,
)
from inventory.services import r4
from .models import ProductionConsumption, ProductionOrder, Recipe, RecipeChangeRequest, RecipeItem


def next_production_code() -> str:
    last = ProductionOrder.objects.order_by("-id").values_list("id", flat=True).first() or 0
    return f"PROD-{last + 1:04d}"


def _resolve_recipe_items(recipe: Recipe, override_request: RecipeChangeRequest | None = None) -> list[dict]:
    """Devuelve la lista efectiva de ingredientes (receta base o sustitución aprobada por Contabilidad)."""
    if override_request is not None:
        if override_request.status != RecipeChangeRequest.Status.APROBADA:
            raise ValueError("La sustitución de receta aún no está aprobada por Contabilidad.")
        rm_map = {
            rm.pk: rm
            for rm in RawMaterial.objects.filter(
                pk__in=[int(it["raw_material_id"]) for it in override_request.proposed_items]
            )
        }
        resolved = []
        for it in override_request.proposed_items:
            rm = rm_map.get(int(it["raw_material_id"]))
            if not rm:
                raise ValueError("Uno de los insumos de la sustitución ya no existe.")
            resolved.append(
                {
                    "raw_material": rm,
                    "quantity": r4(it["quantity"]),
                    "unit": it.get("unit") or rm.unit,
                }
            )
        return resolved

    return [
        {"raw_material": item.raw_material, "quantity": item.quantity, "unit": item.unit}
        for item in recipe.items.select_related("raw_material").all()
    ]


def simulate_recipe_stock(
    recipe: Recipe,
    target_yield: Decimal,
    override_request: RecipeChangeRequest | None = None,
) -> dict:
    """Calcula insumos necesarios, faltantes en rojo y costo estimado para producir target_yield."""
    target = r4(target_yield)
    if target <= 0:
        raise ValueError("El rendimiento objetivo debe ser mayor a cero.")
    ratio = target / recipe.base_yield_kg
    items = _resolve_recipe_items(recipe, override_request)

    rows = []
    can_produce = True
    total_cost = Decimal("0.00")
    input_weight_kg = Decimal("0.0000")

    for item in items:
        rm: RawMaterial = item["raw_material"]
        scaled_qty = r4(item["quantity"] * ratio)
        needed_base = convert_unit(scaled_qty, item["unit"], rm.unit)
        deficit = max(Decimal("0.0000"), r4(needed_base - rm.stock))
        if deficit > 0:
            can_produce = False
        est_cost = r2(needed_base * rm.avg_cost)
        total_cost = r2(total_cost + est_cost)
        if rm.unit == "kg":
            input_weight_kg = r4(input_weight_kg + needed_base)
        elif rm.unit == "g":
            input_weight_kg = r4(input_weight_kg + (needed_base / Decimal("1000")))

        rows.append(
            {
                "raw_material": rm,
                "needed_qty": needed_base,
                "unit": rm.unit,
                "available_qty": rm.stock,
                "deficit_qty": deficit,
                "unit_cost": rm.avg_cost,
                "estimated_cost": est_cost,
                "ok": deficit == 0,
            }
        )

    unit_cost = r4(total_cost / target) if target > 0 else Decimal("0.0000")
    return {
        "recipe": recipe,
        "target_yield": target,
        "can_produce": can_produce,
        "total_estimated_cost": total_cost,
        "unit_estimated_cost": unit_cost,
        "input_weight_kg": input_weight_kg,
        "rows": rows,
    }


@transaction.atomic
def submit_recipe_change_request(
    *,
    recipe: Recipe,
    change_type: str,
    reason: str,
    proposed_items: list[dict],
    user,
    request=None,
) -> RecipeChangeRequest:
    if not reason.strip():
        raise ValueError("Debes indicar el motivo del cambio o sustitución de receta.")
    if not proposed_items:
        raise ValueError("La propuesta debe incluir al menos un ingrediente.")

    req = RecipeChangeRequest.objects.create(
        recipe=recipe,
        change_type=change_type,
        reason=reason.strip(),
        proposed_items=proposed_items,
        status=RecipeChangeRequest.Status.PENDIENTE,
        requested_by=user,
    )

    Notification.objects.create(
        title=f"Solicitud de cambio de receta · {recipe.product.code}",
        message=f"{user.full_name} solicitó {req.get_change_type_display().lower()} para {recipe.name}: {req.reason[:120]}",
        level=Notification.Level.WARNING,
        category=Notification.Category.RECIPE,
        target_role="contabilidad",
        link_url="/produccion/recetas/solicitudes/",
    )

    log_audit(
        user=user,
        action="RECIPE_CHANGE_REQUEST",
        model_name="RecipeChangeRequest",
        object_id=str(req.pk),
        description=f"Solicitud #{req.pk} ({req.change_type}) en {recipe} · Motivo: {req.reason[:120]}",
        after_data={"proposed_items": proposed_items},
        request=request,
    )
    return req


@transaction.atomic
def review_recipe_change_request(
    *,
    req: RecipeChangeRequest,
    reviewer,
    approve: bool,
    review_notes: str = "",
    request=None,
) -> RecipeChangeRequest:
    if req.status != RecipeChangeRequest.Status.PENDIENTE:
        raise ValueError("Esta solicitud ya fue revisada anteriormente.")

    req.status = RecipeChangeRequest.Status.APROBADA if approve else RecipeChangeRequest.Status.RECHAZADA
    req.reviewed_by = reviewer
    req.review_notes = review_notes.strip()
    req.reviewed_at = timezone.now()
    req.save(update_fields=["status", "reviewed_by", "review_notes", "reviewed_at"])

    new_recipe = None
    if approve and req.change_type == RecipeChangeRequest.ChangeType.PERMANENTE:
        old_recipe = req.recipe
        Recipe.objects.filter(product=old_recipe.product, is_active=True).update(is_active=False)
        last_ver = (
            Recipe.objects.filter(product=old_recipe.product)
            .order_by("-version")
            .values_list("version", flat=True)
            .first()
            or old_recipe.version
        )
        new_recipe = Recipe.objects.create(
            product=old_recipe.product,
            version=last_ver + 1,
            name=old_recipe.name,
            base_yield_kg=old_recipe.base_yield_kg,
            notes=f"Actualizada desde solicitud #{req.pk}: {req.reason}",
            is_active=True,
            created_by=req.requested_by,
            approved_by=reviewer,
        )
        RecipeItem.objects.bulk_create(
            [
                RecipeItem(
                    recipe=new_recipe,
                    raw_material_id=int(it["raw_material_id"]),
                    quantity=r4(it["quantity"]),
                    unit=it.get("unit") or "kg",
                )
                for it in req.proposed_items
            ]
        )

    Notification.objects.create(
        title=f"Solicitud de receta #{req.pk} {'APROBADA' if approve else 'RECHAZADA'}",
        message=f"Contabilidad ({reviewer.full_name}) {'aprobó' if approve else 'rechazó'} el cambio en {req.recipe.name}. {req.review_notes}",
        level=Notification.Level.SUCCESS if approve else Notification.Level.DANGER,
        category=Notification.Category.RECIPE,
        target_role="produccion",
        link_url="/produccion/recetas/solicitudes/",
    )

    log_audit(
        user=reviewer,
        action="RECIPE_CHANGE_APPROVED" if approve else "RECIPE_CHANGE_REJECTED",
        model_name="RecipeChangeRequest",
        object_id=str(req.pk),
        description=f"Solicitud #{req.pk} {req.status} por {reviewer.email}"
        + (f" -> Nueva versión v{new_recipe.version}" if new_recipe else ""),
        request=request,
    )
    return req


def _consume_rm_lots_fefo(rm: RawMaterial, qty_to_consume: Decimal):
    """Descuenta el consumo de los lotes más próximos a vencer (FEFO)."""
    remaining = qty_to_consume
    lots = RawMaterialLot.objects.select_for_update().filter(
        raw_material=rm, remaining_qty__gt=0
    ).order_by("expiry_date", "received_date", "id")
    for lot in lots:
        if remaining <= 0:
            break
        take = min(lot.remaining_qty, remaining)
        lot.remaining_qty = r4(lot.remaining_qty - take)
        lot.save(update_fields=["remaining_qty"])
        remaining = r4(remaining - take)


@transaction.atomic
def register_production_order(
    *,
    recipe: Recipe,
    planned_yield: Decimal,
    actual_yield: Decimal,
    production_date=None,
    override_request: RecipeChangeRequest | None = None,
    notes: str = "",
    user=None,
    request=None,
) -> ProductionOrder:
    production_date = production_date or timezone.localdate()
    planned = r4(planned_yield)
    actual = r4(actual_yield)
    if planned <= 0 or actual <= 0:
        raise ValueError("El rendimiento planeado y el real deben ser mayores a cero.")

    sim = simulate_recipe_stock(recipe, planned, override_request=override_request)
    if not sim["can_produce"]:
        missing = ", ".join(
            f"{r['raw_material'].name} (falta {r['deficit_qty']:.2f} {r['unit']})"
            for r in sim["rows"]
            if not r["ok"]
        )
        raise ValueError(f"Stock insuficiente de materia prima/insumos: {missing}.")

    code = next_production_code()
    product = FinishedProduct.objects.select_for_update().get(pk=recipe.product_id)

    total_cost = Decimal("0.00")
    input_weight_kg = Decimal("0.0000")
    consumptions_to_create = []

    for row in sim["rows"]:
        rm = RawMaterial.objects.select_for_update().get(pk=row["raw_material"].pk)
        qty = row["needed_qty"]
        if qty > rm.stock:
            raise ValueError(f"Stock insuficiente de {rm.name}. Disponible: {rm.stock} {rm.unit}.")
        line_cost = r2(qty * rm.avg_cost)
        total_cost = r2(total_cost + line_cost)

        rm.stock = r4(rm.stock - qty)
        rm.save(update_fields=["stock"])
        _consume_rm_lots_fefo(rm, qty)

        if rm.unit == "kg":
            input_weight_kg = r4(input_weight_kg + qty)
        elif rm.unit == "g":
            input_weight_kg = r4(input_weight_kg + (qty / Decimal("1000")))

        RawMaterialMovement.objects.create(
            raw_material=rm,
            movement_type=RawMaterialMovement.MovementType.PRODUCCION,
            reference_code=code,
            quantity=-qty,
            unit_cost=rm.avg_cost,
            total_cost=line_cost,
            stock_after=rm.stock,
            notes=f"Consumo lote {code} · {product.name}",
            created_by=user,
        )
        consumptions_to_create.append(
            ProductionConsumption(
                raw_material=rm,
                material_name=rm.name,
                unit=rm.unit,
                planned_qty=qty,
                actual_qty=qty,
                unit_cost=rm.avg_cost,
                total_cost=line_cost,
            )
        )

    unit_cost = r4(total_cost / actual)
    actual_kg = r4(actual * product.weight_kg_per_unit) if product.sale_type == FinishedProduct.SaleType.UNIDAD else actual
    process_loss_pct = Decimal("0.00")
    if input_weight_kg > 0 and input_weight_kg >= actual_kg:
        process_loss_pct = (
            ((input_weight_kg - actual_kg) / input_weight_kg) * Decimal("100")
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    order = ProductionOrder.objects.create(
        code=code,
        product=product,
        recipe=recipe,
        override_request=override_request,
        production_date=production_date,
        planned_yield=planned,
        actual_yield=actual,
        input_weight_kg=input_weight_kg,
        process_loss_pct=process_loss_pct,
        total_cost=total_cost,
        unit_cost=unit_cost,
        status=ProductionOrder.Status.COMPLETADO,
        notes=notes.strip(),
        created_by=user,
        completed_at=timezone.now(),
    )

    for c in consumptions_to_create:
        c.order = order
    ProductionConsumption.objects.bulk_create(consumptions_to_create)

    # Ingresar Producto Terminado y recalcular costo promedio ponderado (CPP)
    new_pt_stock = r4(product.stock + actual)
    new_pt_cost = (
        r4((product.stock * product.unit_cost + total_cost) / new_pt_stock)
        if new_pt_stock > 0
        else unit_cost
    )
    product.stock = new_pt_stock
    product.unit_cost = new_pt_cost
    product.save(update_fields=["stock", "unit_cost"])

    FinishedProductLot.objects.create(
        product=product,
        lot_code=f"{code}-PT",
        production_code=code,
        produced_date=production_date,
        expiry_date=production_date + timedelta(days=product.shelf_life_days),
        initial_qty=actual,
        remaining_qty=actual,
        unit_cost=unit_cost,
    )

    FinishedProductMovement.objects.create(
        product=product,
        movement_type=FinishedProductMovement.MovementType.PRODUCCION,
        reference_code=code,
        quantity=actual,
        unit_cost=unit_cost,
        total_cost=total_cost,
        stock_after=new_pt_stock,
        notes=f"Ingreso producción {code} (merma proceso {process_loss_pct}%)",
        created_by=user,
    )

    # Asiento contable automático de Producción: Debe 1132 PT == Haber 1131 MP
    entry_status = (
        JournalEntry.Status.VALIDADO
        if user and getattr(user, "role", "") in ("admin", "contabilidad")
        else JournalEntry.Status.BORRADOR
    )
    entry = post_production_entry(
        production_id=order.pk,
        production_code=code,
        product_name=product.name,
        actual_yield=actual,
        unit_label=product.unit_label,
        total_cost=total_cost,
        entry_date=production_date,
        created_by=user,
        status=entry_status,
        request=request,
    )
    order.journal_entry = entry
    order.save(update_fields=["journal_entry"])

    log_audit(
        user=user,
        action="PRODUCTION_COMPLETE",
        model_name="ProductionOrder",
        object_id=code,
        description=f"Lote {code} · {product.name} ({actual} {product.unit_label}) · Costo Bs {total_cost} · Asiento {entry.entry_number}",
        request=request,
    )
    transaction.on_commit(lambda: _safe_async_stock_check())
    return order


def _safe_async_stock_check():
    try:
        async_task("inventory.services.check_stock_alerts_task")
    except Exception:
        pass
