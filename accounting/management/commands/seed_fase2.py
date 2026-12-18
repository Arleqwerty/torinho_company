from datetime import timedelta
from decimal import Decimal
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from accounting.models import AccountingConfig, ChartAccount, JournalEntry
from accounting.services import create_journal_entry, r2
from inventory.models import Purchase, RawMaterial, RawMaterialLot, Supplier
from inventory.services import check_stock_alerts_task, register_purchase

SIN_ACCOUNTS = [
    ("1111", "Caja Moneda Nacional (Bs)", "activo", "corriente", "debe"),
    ("1112", "Bancos Moneda Nacional (QR / Transf.)", "activo", "corriente", "debe"),
    ("1121", "Cuentas por Cobrar Comerciales", "activo", "corriente", "debe"),
    ("1125", "Crédito Fiscal IVA (13%)", "activo", "corriente", "debe"),
    ("1131", "Inventario de Materia Prima e Insumos", "activo", "corriente", "debe"),
    ("1132", "Inventario de Producto Terminado", "activo", "corriente", "debe"),
    ("1133", "Materia Prima en Proceso", "activo", "corriente", "debe"),
    ("1211", "Maquinaria y Equipo Industrial", "activo", "no_corriente", "debe"),
    ("1212", "Vehículos de Reparto", "activo", "no_corriente", "debe"),
    ("1219", "(-) Depreciación Acumulada", "activo", "no_corriente", "haber"),
    ("2111", "Cuentas por Pagar Proveedores", "pasivo", "corriente", "haber"),
    ("2121", "Débito Fiscal IVA por Pagar (13%)", "pasivo", "corriente", "haber"),
    ("2122", "Impuesto a las Transacciones (IT) por Pagar (3%)", "pasivo", "corriente", "haber"),
    ("2123", "Retenciones IUE por Pagar (8%)", "pasivo", "corriente", "haber"),
    ("2124", "Retenciones IT por Pagar (3%)", "pasivo", "corriente", "haber"),
    ("2125", "IUE por Pagar Anual (25%)", "pasivo", "corriente", "haber"),
    ("2211", "Préstamos Bancarios a Largo Plazo", "pasivo", "no_corriente", "haber"),
    ("2221", "Previsión para Indemnizaciones", "pasivo", "no_corriente", "haber"),
    ("3111", "Capital Social", "patrimonio", "patrimonio", "haber"),
    ("3121", "Reserva Legal y Ajuste de Capital", "patrimonio", "patrimonio", "haber"),
    ("3131", "Resultados Acumulados", "patrimonio", "patrimonio", "haber"),
    ("4111", "Ventas de Producto Terminado", "ingreso", "resultado", "haber"),
    ("4191", "(-) Devoluciones y Descuentos sobre Ventas", "ingreso", "resultado", "debe"),
    ("5111", "Costo de Ventas", "costo", "resultado", "debe"),
    ("6111", "Impuesto a las Transacciones (IT 3%)", "gasto", "resultado", "debe"),
    ("6121", "Promociones y Bonificaciones", "gasto", "resultado", "debe"),
    ("6122", "Mermas y Cambios de Producto", "gasto", "resultado", "debe"),
    ("6131", "Gastos Administrativos y Operativos", "gasto", "resultado", "debe"),
]

RAW_MATERIALS_DEMO = [
    # 5 cortes de carne de cerdo
    ("MP-001", "Pierna de cerdo deshuesada", "carne", "kg", "185", "60", "29.50"),
    ("MP-002", "Paleta de cerdo (espaldilla)", "carne", "kg", "140", "50", "26.80"),
    ("MP-003", "Recorte magro de cerdo 80/20", "carne", "kg", "32", "45", "23.00"),  # ROJO
    ("MP-004", "Tocino dorsal (grasa firme)", "carne", "kg", "95", "35", "16.50"),
    ("MP-005", "Cuero y cabeza de cerdo (emulsión/queso)", "carne", "kg", "22", "30", "12.00"),  # ROJO
    # 45 insumos y aditivos
    ("INS-001", "Fécula de papa", "insumo", "kg", "65", "20", "14.20"),
    ("INS-002", "Almidón de maíz", "insumo", "kg", "48", "15", "10.50"),
    ("INS-003", "Harina de trigo industrial", "insumo", "kg", "52", "20", "7.80"),
    ("INS-004", "Proteína aislada de soya", "insumo", "kg", "34", "15", "36.00"),
    ("INS-005", "Sal común refinada", "insumo", "kg", "80", "25", "3.20"),
    ("INS-006", "Sal curante (nitrito de sodio 6%)", "insumo", "kg", "4.5", "6", "28.00"),  # ROJO
    ("INS-007", "Tripolifosfato de sodio (fosfato)", "insumo", "kg", "18", "8", "42.00"),
    ("INS-008", "Eritorbato de sodio (antioxidante)", "insumo", "kg", "6", "4", "78.00"),
    ("INS-009", "Ácido ascórbico", "insumo", "kg", "4", "2", "85.00"),
    ("INS-010", "Glutamato monosódico", "insumo", "kg", "14", "5", "32.00"),
    ("INS-011", "Carragenina refinada", "insumo", "kg", "7.5", "4", "110.00"),
    ("INS-012", "Dextrosa anhidra", "insumo", "kg", "24", "10", "16.00"),
    ("INS-013", "Azúcar blanca refinada", "insumo", "kg", "35", "10", "6.50"),
    ("INS-014", "Sorbato de potasio", "insumo", "kg", "3.2", "3", "72.00"),
    ("INS-015", "Lactato de sodio líquido", "insumo", "l", "16", "6", "29.00"),
    ("INS-016", "Humo líquido natural", "insumo", "l", "5.5", "8", "68.00"),  # ROJO
    ("INS-017", "Colorante carmín cochinilla", "insumo", "kg", "2.2", "1.5", "210.00"),
    ("INS-018", "Pimienta negra molida", "insumo", "kg", "11", "4", "74.00"),
    ("INS-019", "Pimienta blanca molida", "insumo", "kg", "6.5", "3", "86.00"),
    ("INS-020", "Ajo en polvo deshidratado", "insumo", "kg", "15", "5", "44.00"),
    ("INS-021", "Cebolla en polvo", "insumo", "kg", "12", "4", "38.00"),
    ("INS-022", "Comino molido", "insumo", "kg", "9", "4", "52.00"),
    ("INS-023", "Orégano seco molido", "insumo", "kg", "8", "3", "41.00"),
    ("INS-024", "Pimentón dulce (paprika)", "insumo", "kg", "14", "6", "48.00"),
    ("INS-025", "Ají rojo molido picante", "insumo", "kg", "10", "4", "39.00"),
    ("INS-026", "Nuez moscada molida", "insumo", "kg", "2.8", "1.5", "135.00"),
    ("INS-027", "Coriandro molido", "insumo", "kg", "4.2", "2", "46.00"),
    ("INS-028", "Jengibre en polvo", "insumo", "kg", "3.5", "1.5", "58.00"),
    ("INS-029", "Condimento integral Salchicha Vienesa", "insumo", "kg", "18", "8", "64.00"),
    ("INS-030", "Condimento integral Chorizo Criollo", "insumo", "kg", "7", "10", "62.00"),  # ROJO
    ("INS-031", "Condimento integral Mortadela / Leonesa", "insumo", "kg", "14", "6", "59.00"),
    ("INS-032", "Condimento integral Jamón Cocido", "insumo", "kg", "11", "5", "67.00"),
    ("INS-033", "Aceitunas verdes sin carozo", "insumo", "kg", "19", "8", "34.00"),
    ("INS-034", "Pimiento morrón en cubos (Primavera)", "insumo", "kg", "12", "6", "28.00"),
    ("INS-035", "Arveja y zanahoria deshidratada (Primavera)", "insumo", "kg", "9", "4", "31.00"),
    ("INS-036", "Hielo en escamas (agua de proceso)", "insumo", "kg", "220", "80", "1.20"),
    ("INS-037", "Tripa celulósica cal. 22 (Salchicha)", "insumo", "unidad", "420", "150", "0.85"),
    ("INS-038", "Tripa de colágeno cal. 26 (Parrillera)", "insumo", "unidad", "95", "120", "1.40"),  # ROJO
    ("INS-039", "Tripa natural de cerdo cal. 30/32 (Chorizo)", "insumo", "unidad", "260", "100", "1.65"),
    ("INS-040", "Funda poliamida cal. 90 (Mortadela/Leonesa)", "insumo", "unidad", "180", "60", "2.30"),
    ("INS-041", "Funda termocontraíble Jamón", "insumo", "unidad", "140", "50", "2.90"),
    ("INS-042", "Clips metálicos aluminio (caja 1000 u.)", "insumo", "unidad", "18", "6", "45.00"),
    ("INS-043", "Hilo choricero algodón (cono)", "insumo", "unidad", "15", "5", "18.00"),
    ("INS-044", "Bolsa al vacío 20×30 cm", "insumo", "unidad", "850", "300", "0.45"),
    ("INS-045", "Etiquetas adhesivas TORINHO (rollo 500 u.)", "insumo", "unidad", "12", "5", "35.00"),
]


class Command(BaseCommand):
    help = "Carga el Plan de Cuentas SIN, configuración 87/13 y 11% (8% IUE + 3% IT), 50 MP, lotes FEFO y compras demo."

    @transaction.atomic
    def handle(self, *args, **options):
        for code, name, acc_type, sub, normal in SIN_ACCOUNTS:
            ChartAccount.objects.get_or_create(
                code=code,
                defaults={
                    "name": name,
                    "account_type": acc_type,
                    "subtype": sub,
                    "normal_balance": normal,
                    "is_postable": True,
                    "active": True,
                },
            )
        AccountingConfig.get_solo()

        suppliers_data = [
            ("Frigorífico Porcino Santa Cruz", "1028374021", "77123456"),
            ("Granja Porcina El Alto (Sin Factura)", "", "76223344"),
            ("Aditivos y Condimentos Andinos SRL", "2049182015", "71543210"),
            ("Empaques Plásticos La Paz", "1847291019", "72334455"),
        ]
        suppliers = []
        for name, nit, phone in suppliers_data:
            s, _ = Supplier.objects.get_or_create(name=name, defaults={"nit": nit, "phone": phone})
            suppliers.append(s)

        today = timezone.localdate()
        rm_map = {}
        opening_mp_val = Decimal("0.00")
        for code, name, cat, unit, stock, min_s, avg_c in RAW_MATERIALS_DEMO:
            rm, created = RawMaterial.objects.get_or_create(
                code=code,
                defaults={
                    "name": name,
                    "category": cat,
                    "unit": unit,
                    "stock": Decimal(stock),
                    "min_stock": Decimal(min_s),
                    "avg_cost": Decimal(avg_c),
                },
            )
            rm_map[code] = rm
            if created:
                opening_mp_val = r2(opening_mp_val + Decimal(stock) * Decimal(avg_c))
                # Crear lote inicial FEFO para cortes de carne
                if cat == "carne":
                    days = 4 if code == "MP-003" else 14
                    RawMaterialLot.objects.create(
                        raw_material=rm,
                        lot_code=f"INI-{code}",
                        received_date=today - timedelta(days=2),
                        expiry_date=today + timedelta(days=days),
                        initial_qty=Decimal(stock),
                        remaining_qty=Decimal(stock),
                        unit_cost=Decimal(avg_c),
                    )

        conta = User.objects.filter(email="contabilidad@torinho.bo").first() or User.objects.first()

        if not JournalEntry.objects.exists():
            cash = Decimal("30000.00")
            bank = Decimal("55000.00")
            equip = Decimal("85000.00")
            capital = r2(cash + bank + opening_mp_val + equip)
            create_journal_entry(
                entry_date=today.replace(day=1),
                source_type=JournalEntry.SourceType.APERTURA,
                source_code="APERTURA",
                description="Asiento de apertura · Saldos iniciales Caja, Bancos, Inventario MP y Maquinaria",
                status=JournalEntry.Status.VALIDADO,
                created_by=conta,
                lines=[
                    {"account_code": "1111", "debit": cash, "memo": "Saldo inicial Caja M/N"},
                    {"account_code": "1112", "debit": bank, "memo": "Saldo inicial Bancos M/N"},
                    {"account_code": "1131", "debit": opening_mp_val, "memo": "Inventario inicial Materia Prima e Insumos"},
                    {"account_code": "1211", "debit": equip, "memo": "Maquinaria y equipo de planta"},
                    {"account_code": "3111", "credit": capital, "memo": "Capital Social inicial"},
                ],
            )

        if not Purchase.objects.exists():
            # 1) Compra con factura (87% Inventario / 13% Crédito Fiscal) = Bs 1.000 exactos
            register_purchase(
                supplier_id=suppliers[0].pk,
                supplier_name=suppliers[0].name,
                invoice_type=Purchase.InvoiceType.CON_FACTURA,
                invoice_number="004821",
                payment_method=Purchase.PaymentMethod.BANCO,
                purchase_date=today - timedelta(days=3),
                notes="Ejemplo exacto 87% Inventario (870) + 13% Crédito Fiscal (130) = 1.000",
                items_data=[
                    {"raw_material_id": rm_map["MP-001"].pk, "quantity": Decimal("20"), "unit_price": Decimal("30"), "expiry_date": today + timedelta(days=12)},
                    {"raw_material_id": rm_map["MP-002"].pk, "quantity": Decimal("16"), "unit_price": Decimal("25"), "expiry_date": today + timedelta(days=10)},
                ],
                user=conta,
            )
            # 2) Compra sin factura con impuesto/retención 11% (8% IUE + 3% IT) = Bs 1.000 exactos
            register_purchase(
                supplier_id=suppliers[1].pk,
                supplier_name=suppliers[1].name,
                invoice_type=Purchase.InvoiceType.SIN_FACTURA_RET_11,
                invoice_number="",
                payment_method=Purchase.PaymentMethod.CAJA,
                purchase_date=today - timedelta(days=1),
                notes="Ejemplo exacto 11% (8% IUE = 80 + 3% IT = 30) · Pago neto 890",
                items_data=[
                    {"raw_material_id": rm_map["MP-004"].pk, "quantity": Decimal("50"), "unit_price": Decimal("20"), "expiry_date": today + timedelta(days=5)},
                ],
                user=conta,
            )

        check_stock_alerts_task()
        self.stdout.write(
            self.style.SUCCESS(
                f"Seed Fase 2 completado: {ChartAccount.objects.count()} cuentas, "
                f"{RawMaterial.objects.count()} MP/insumos, {Purchase.objects.count()} compras, "
                f"{JournalEntry.objects.count()} asientos."
            )
        )
