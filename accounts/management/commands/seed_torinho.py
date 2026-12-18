from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.models import ModuleKey, Role, RolePermission, User
from accounts.permissions import DEFAULT_ROLE_PERMISSIONS
from core.models import Notification


DEMO_USERS = [
    ("Administrador TORINHO", "admin@torinho.bo", "admin123", Role.ADMIN, "71234567", True, True),
    ("Lic. Patricia Condori", "contabilidad@torinho.bo", "conta123", Role.CONTABILIDAD, "71200011", False, False),
    ("Carlos Alarcón", "jefe.ventas@torinho.bo", "ventas123", Role.JEFE_VENTAS, "71550022", False, False),
    ("María Quispe", "maria@torinho.bo", "ventas123", Role.VENDEDOR, "71987654", False, False),
    ("Jorge Mamani", "jorge@torinho.bo", "ventas123", Role.VENDEDOR, "72011223", False, False),
    ("Caterine Flores", "caterine@torinho.bo", "ventas123", Role.VENDEDOR, "72441122", False, False),
    ("Diego Choque", "diego@torinho.bo", "ventas123", Role.VENDEDOR, "72889911", False, False),
    ("Roberto Vargas", "despacho@torinho.bo", "despacho123", Role.DESPACHO, "73100044", False, False),
    ("Ing. Raúl Mendoza", "produccion@torinho.bo", "prod123", Role.PRODUCCION, "73500055", False, False),
    ("Sofía Ticona", "auxiliar@torinho.bo", "aux123", Role.AUXILIAR, "73900066", False, False),
]


class Command(BaseCommand):
    help = "Carga los 10 usuarios demo (acceso por correo), matriz de permisos y alertas iniciales."

    @transaction.atomic
    def handle(self, *args, **options):
        created_users = 0
        for full_name, email, password, role, phone, is_staff, is_superuser in DEMO_USERS:
            user, created = User.objects.get_or_create(
                email=email,
                defaults={
                    "full_name": full_name,
                    "role": role,
                    "phone": phone,
                    "is_staff": is_staff,
                    "is_superuser": is_superuser,
                    "is_active": True,
                },
            )
            if created:
                user.set_password(password)
                user.save()
                created_users += 1

        created_perms = 0
        for role in Role.values:
            for mod in ModuleKey.values:
                v, c, e, a = DEFAULT_ROLE_PERMISSIONS.get(role, {}).get(mod, (False, False, False, False))
                _, created = RolePermission.objects.get_or_create(
                    role=role,
                    module=mod,
                    defaults={
                        "can_view": v,
                        "can_create": c,
                        "can_edit": e,
                        "can_approve": a,
                    },
                )
                if created:
                    created_perms += 1

        if not Notification.objects.exists():
            Notification.objects.bulk_create(
                [
                    Notification(
                        title="Base Fase 1 lista en PostgreSQL",
                        message="Sistema TORINHO en Django + Tabler + HTMX + Cola asíncrona django-q2 operativo.",
                        level=Notification.Level.SUCCESS,
                        category=Notification.Category.ACCOUNTING,
                        target_role="",
                        link_url="/panel/",
                    ),
                    Notification(
                        title="Reglas Contables SIN preparadas para Fase 2",
                        message="87% Inventario / 13% Crédito Fiscal y Retención 11% (8% IUE + 3% IT) listas para activar.",
                        level=Notification.Level.INFO,
                        category=Notification.Category.ACCOUNTING,
                        target_role=Role.CONTABILIDAD,
                        link_url="/panel/",
                    ),
                    Notification(
                        title="Control de Recetas exclusivo para Contabilidad",
                        message="La matriz de permisos bloquea la edición libre de recetas al rol Producción.",
                        level=Notification.Level.WARNING,
                        category=Notification.Category.RECIPE,
                        target_role=Role.CONTABILIDAD,
                        link_url="/usuarios/",
                    ),
                ]
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Seed Fase 1 completado: {created_users} usuarios creados, {created_perms} permisos inicializados."
            )
        )
