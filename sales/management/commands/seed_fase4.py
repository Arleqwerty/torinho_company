from decimal import Decimal
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from inventory.models import FinishedProduct
from sales.models import Client, Order, OrderItem
from sales.services import create_order, issue_sales_note_and_dispatch

CLIENTS_DEMO = [
    ("Frial La Porteña", "Elena Apaza", "71234567", "Av. 20 de Octubre 2145", "Sopocachi", "frial", "estandar", "3000", -16.5089, -68.1310),
    ("Tienda Doña Rosa", "Rosa Calle", "71987654", "Calle 6, San Pedro", "San Pedro", "tienda", "estandar", "1500", -16.5035, -68.1355),
    ("Pensión El Buen Sabor", "Luis Chávez", "72011223", "Av. Saavedra 1890", "Miraflores", "restaurante", "estandar", "2000", -16.4990, -68.1230),
    ("Minimarket San Miguel", "Ana Ferrufino", "72554433", "Calle 21, Calacoto", "Calacoto", "tienda", "mayorista", "4000", -16.5390, -68.0840),
    ("Frial Los Andes", "Marcos Nina", "73112244", "Av. 16 de Julio 1520", "El Alto", "frial", "estandar", "2500", -16.4990, -68.1660),
    ("Comercial Copacabana", "Ramiro Loza", "74778899", "Av. 6 de Agosto 2200", "Miraflores", "mayorista", "mayorista", "6000", -16.5050, -68.1250),
    ("Frial Bolívar", "Hugo Ticona", "75889900", "Av. Hernando Siles 3100", "Obrajes", "frial", "estandar", "2500", -16.5230, -68.1060),
    ("Almacén Villa Adela", "Rubén Condori", "76778811", "Av. 6 de Marzo, Villa Adela", "Villa Adela", "mayorista", "mayorista", "5000", -16.5120, -68.1900),
]


class Command(BaseCommand):
    help = "Carga 8 clientes con GPS, 3 pedidos demo (incluyendo venta + promoción no cobrable) y 2 notas despachadas."

    @transaction.atomic
    def handle(self, *args, **options):
        clients = []
        for name, contact, phone, addr, zone, ctype, tier, climit, lat, lng in CLIENTS_DEMO:
            c, _ = Client.objects.get_or_create(
                name=name,
                defaults={
                    "contact_name": contact,
                    "phone": phone,
                    "whatsapp": phone,
                    "address": addr,
                    "zone": zone,
                    "client_type": ctype,
                    "price_tier": tier,
                    "credit_limit": Decimal(climit),
                    "lat": lat,
                    "lng": lng,
                },
            )
            clients.append(c)

        pt_map = {p.code: p for p in FinishedProduct.objects.all()}
        maria = User.objects.filter(email="maria@torinho.bo").first() or User.objects.first()
        despacho = User.objects.filter(email="despacho@torinho.bo").first() or maria
        conta = User.objects.filter(email="contabilidad@torinho.bo").first() or maria
        today = timezone.localdate()

        if not Order.objects.exists() and "EMB-001" in pt_map:
            # 1) Venta al contado CON PROMOCIÓN (ej. 18 kg venta + 2 kg promoción = 20 kg despachados)
            o1 = create_order(
                client=clients[0],
                seller=maria,
                dispatch_date=today,
                payment_method=Order.PaymentMethod.EFECTIVO,
                comments="Despacho mañana con promoción de lanzamiento",
                items_data=[
                    {"product_id": pt_map["EMB-001"].pk, "quantity": Decimal("18"), "line_type": OrderItem.LineType.VENTA},
                    {"product_id": pt_map["EMB-001"].pk, "quantity": Decimal("2"), "line_type": OrderItem.LineType.PROMOCION},
                ],
            )
            issue_sales_note_and_dispatch(order=o1, user=conta, mark_delivered=True)

            # 2) Venta a CRÉDITO (genera CxC 1121 para demostrar conciliación de deudores)
            o2 = create_order(
                client=clients[5],  # Mayorista
                seller=maria,
                dispatch_date=today,
                payment_method=Order.PaymentMethod.CREDITO,
                comments="Crédito 7 días · precio mayorista",
                items_data=[
                    {"product_id": pt_map["EMB-005"].pk, "quantity": Decimal("15"), "line_type": OrderItem.LineType.VENTA},
                    {"product_id": pt_map["EMB-009"].pk, "quantity": Decimal("10"), "line_type": OrderItem.LineType.VENTA},
                ],
            )
            issue_sales_note_and_dispatch(order=o2, user=despacho, mark_delivered=True)

            # 3) Pedido pendiente de despacho (con reserva activa, listo para emitir Nota de Venta en vivo)
            create_order(
                client=clients[2],
                seller=maria,
                dispatch_date=today,
                payment_method=Order.PaymentMethod.QR,
                comments="Pendiente emisión de nota en despacho",
                items_data=[
                    {"product_id": pt_map["EMB-002"].pk, "quantity": Decimal("8"), "line_type": OrderItem.LineType.VENTA},
                    {"product_id": pt_map["EMB-017"].pk, "quantity": Decimal("3"), "line_type": OrderItem.LineType.VENTA},
                ],
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Seed Fase 4 completado: {Client.objects.count()} clientes, {Order.objects.count()} pedidos/notas."
            )
        )
