from datetime import timedelta
from decimal import Decimal
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from inventory.models import FinishedProduct, RawMaterial
from production.models import ProductionOrder, Recipe, RecipeChangeRequest, RecipeItem
from production.services import register_production_order, submit_recipe_change_request

FINISHED_PRODUCTS_DEMO = [
    # 8 tipos de producto (Salchichas x4, Chorizo x4, Mortadela x2, Leonesa x2, Primavera x2, Queso de chancho x2, Jamón x2)
    ("EMB-001", "Salchicha vienesa granel", "Salchichas", "Granel kg", "peso", "32.00", "29.50", "21.50", "54", "15", "1.0", 25),
    ("EMB-002", "Salchicha parrillera granel", "Salchichas", "Granel kg", "peso", "38.00", "35.00", "25.00", "68", "15", "1.0", 25),
    ("EMB-003", "Salchicha vienesa paq. 500 g", "Salchichas", "Paquete 500 g", "unidad", "17.00", "15.50", "11.20", "68", "20", "0.5", 25),
    ("EMB-004", "Salchicha parrillera paq. 6 u.", "Salchichas", "Paquete 6 u.", "unidad", "19.00", "17.50", "12.60", "84", "20", "0.5", 25),
    ("EMB-005", "Chorizo criollo granel", "Chorizo", "Granel kg", "peso", "45.00", "42.00", "29.80", "58", "15", "1.0", 20),
    ("EMB-006", "Chorizo español granel", "Chorizo", "Granel kg", "peso", "52.00", "48.00", "34.50", "40", "10", "1.0", 30),
    ("EMB-007", "Chorizo criollo paq. 1 kg", "Chorizo", "Paquete 1 kg", "unidad", "46.00", "43.00", "30.40", "36", "12", "1.0", 20),
    ("EMB-008", "Chorizo parrillero paq. 500 g", "Chorizo", "Paquete 500 g", "unidad", "24.00", "22.00", "15.80", "44", "12", "0.5", 20),
    ("EMB-009", "Mortadela especial barra", "Mortadela", "Barra kg", "peso", "28.00", "26.00", "18.40", "76", "15", "1.0", 35),
    ("EMB-010", "Mortadela loncheada 250 g", "Mortadela", "Loncheado 250 g", "unidad", "18.00", "16.50", "11.00", "40", "12", "0.25", 25),
    ("EMB-011", "Leonesa tradicional barra", "Leonesa", "Barra kg", "peso", "31.00", "28.50", "20.20", "42", "12", "1.0", 35),
    ("EMB-012", "Leonesa loncheada 250 g", "Leonesa", "Loncheado 250 g", "unidad", "19.00", "17.50", "11.80", "34", "10", "0.25", 25),
    ("EMB-013", "Primavera con vegetales barra", "Primavera", "Barra kg", "peso", "33.00", "30.50", "21.60", "28", "10", "1.0", 30),
    ("EMB-014", "Primavera loncheada 250 g", "Primavera", "Loncheado 250 g", "unidad", "20.00", "18.50", "12.40", "26", "10", "0.25", 25),
    ("EMB-015", "Queso de chancho barra", "Queso de chancho", "Barra kg", "peso", "40.00", "37.00", "26.50", "18", "10", "1.0", 20),
    ("EMB-016", "Queso de chancho loncheado 250 g", "Queso de chancho", "Loncheado 250 g", "unidad", "22.00", "20.00", "13.50", "22", "10", "0.25", 20),
    ("EMB-017", "Jamón ahumado barra", "Jamón", "Barra kg", "peso", "68.00", "63.00", "44.00", "26", "10", "1.0", 40),
    ("EMB-018", "Jamón loncheado 200 g", "Jamón", "Loncheado 200 g", "unidad", "22.00", "20.00", "14.20", "46", "12", "0.2", 30),
]


class Command(BaseCommand):
    help = "Carga 18 Productos Terminados (8 grupos), recetas base de 60 kg, 1 solicitud pendiente y 1 lote producido."

    @transaction.atomic
    def handle(self, *args, **options):
        pt_map = {}
        for code, name, grp, pres, stype, price, wprice, ucost, stock, minst, wkg, shelf in FINISHED_PRODUCTS_DEMO:
            p, _ = FinishedProduct.objects.get_or_create(
                code=code,
                defaults={
                    "name": name,
                    "product_group": grp,
                    "presentation": pres,
                    "sale_type": stype,
                    "price": Decimal(price),
                    "wholesale_price": Decimal(wprice),
                    "unit_cost": Decimal(ucost),
                    "stock": Decimal(stock),
                    "min_stock": Decimal(minst),
                    "weight_kg_per_unit": Decimal(wkg),
                    "shelf_life_days": shelf,
                },
            )
            pt_map[code] = p

        rm_map = {rm.code: rm for rm in RawMaterial.objects.all()}
        conta = User.objects.filter(email="contabilidad@torinho.bo").first() or User.objects.first()
        prod_user = User.objects.filter(email="produccion@torinho.bo").first() or conta

        recipes_spec = [
            (
                "EMB-001",
                "Fórmula Salchicha Vienesa (Lote 60 kg)",
                Decimal("60"),
                [
                    ("MP-002", "28", "kg"),
                    ("MP-004", "12", "kg"),
                    ("INS-036", "14", "kg"),
                    ("INS-001", "4", "kg"),
                    ("INS-004", "2", "kg"),
                    ("INS-005", "1.1", "kg"),
                    ("INS-006", "180", "g"),
                    ("INS-007", "240", "g"),
                    ("INS-029", "600", "g"),
                    ("INS-037", "45", "unidad"),
                ],
            ),
            (
                "EMB-005",
                "Fórmula Chorizo Criollo (Lote 60 kg)",
                Decimal("60"),
                [
                    ("MP-001", "32", "kg"),
                    ("MP-003", "14", "kg"),
                    ("MP-004", "10", "kg"),
                    ("INS-036", "5", "kg"),
                    ("INS-005", "1.2", "kg"),
                    ("INS-006", "150", "g"),
                    ("INS-020", "300", "g"),
                    ("INS-024", "400", "g"),
                    ("INS-030", "800", "g"),
                    ("INS-039", "40", "unidad"),
                ],
            ),
            (
                "EMB-009",
                "Fórmula Mortadela Especial (Lote 60 kg)",
                Decimal("60"),
                [
                    ("MP-002", "24", "kg"),
                    ("MP-004", "14", "kg"),
                    ("INS-036", "16", "kg"),
                    ("INS-001", "5", "kg"),
                    ("INS-004", "2.5", "kg"),
                    ("INS-005", "1.1", "kg"),
                    ("INS-007", "250", "g"),
                    ("INS-031", "700", "g"),
                    ("INS-040", "20", "unidad"),
                ],
            ),
        ]

        created_recipes = {}
        for pcode, rname, byield, items in recipes_spec:
            prod = pt_map[pcode]
            recipe, created = Recipe.objects.get_or_create(
                product=prod,
                version=1,
                defaults={
                    "name": rname,
                    "base_yield_kg": byield,
                    "is_active": True,
                    "created_by": conta,
                    "approved_by": conta,
                },
            )
            created_recipes[pcode] = recipe
            if created:
                RecipeItem.objects.bulk_create(
                    [
                        RecipeItem(recipe=recipe, raw_material=rm_map[rc], quantity=Decimal(qty), unit=unit)
                        for rc, qty, unit in items
                        if rc in rm_map
                    ]
                )

        # Solicitud de sustitución de carne pendiente para demostrar control exclusivo de Contabilidad
        if not RecipeChangeRequest.objects.exists() and "EMB-005" in created_recipes:
            chorizo_recipe = created_recipes["EMB-005"]
            proposed = []
            for it in chorizo_recipe.items.select_related("raw_material"):
                if it.raw_material.code == "MP-003":
                    alt = rm_map["MP-002"]
                    proposed.append(
                        {
                            "raw_material_id": alt.pk,
                            "material_name": alt.name,
                            "quantity": str(it.quantity),
                            "unit": it.unit,
                        }
                    )
                else:
                    proposed.append(
                        {
                            "raw_material_id": it.raw_material.pk,
                            "material_name": it.raw_material.name,
                            "quantity": str(it.quantity),
                            "unit": it.unit,
                        }
                    )
            submit_recipe_change_request(
                recipe=chorizo_recipe,
                change_type=RecipeChangeRequest.ChangeType.EXCEPCION_LOTE,
                reason="Stock bajo en Recorte magro 80/20 (MP-003); se solicita sustituir por Paleta de cerdo (MP-002) para el lote de mañana.",
                proposed_items=proposed,
                user=prod_user,
            )

        # 1 Lote de producción completado (60 kg Salchicha Vienesa) con asiento automático 1132 vs 1131
        if not ProductionOrder.objects.exists() and "EMB-001" in created_recipes:
            register_production_order(
                recipe=created_recipes["EMB-001"],
                planned_yield=Decimal("60"),
                actual_yield=Decimal("58.5"),
                production_date=timezone.localdate() - timedelta(days=1),
                notes="Lote demo 60 kg · cocción estándar (merma de proceso registrada)",
                user=conta,
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Seed Fase 3 completado: {FinishedProduct.objects.count()} PT, "
                f"{Recipe.objects.count()} recetas, {RecipeChangeRequest.objects.count()} solicitudes, "
                f"{ProductionOrder.objects.count()} lotes producidos."
            )
        )
