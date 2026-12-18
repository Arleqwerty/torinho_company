from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone


class Role(models.TextChoices):
    ADMIN = "admin", "Administrador"
    CONTABILIDAD = "contabilidad", "Contabilidad (Matriz)"
    JEFE_VENTAS = "jefe_ventas", "Jefe de Ventas"
    VENDEDOR = "vendedor", "Ejecutivo de Ventas"
    DESPACHO = "despacho", "Despacho y Notas"
    PRODUCCION = "produccion", "Producción"
    AUXILIAR = "auxiliar", "Auxiliar"


class ModuleKey(models.TextChoices):
    PANEL = "panel", "Panel"
    MATERIA_PRIMA = "materia_prima", "Materia Prima e Insumos"
    COMPRAS = "compras", "Compras MP"
    RECETAS = "recetas", "Recetas (Control Contable)"
    PRODUCCION = "produccion", "Producción y Lotes"
    PRODUCTOS = "productos", "Producto Terminado"
    PEDIDOS = "pedidos", "Pedidos"
    DESPACHO = "despacho", "Despacho y Notas"
    CLIENTES = "clientes", "Clientes y Mapa"
    TESORERIA = "tesoreria", "Cobros, CxP y Caja"
    CONTABILIDAD = "contabilidad", "Contabilidad (Diario / Mayor)"
    REPORTES = "reportes", "Estados Financieros y Reportes"
    USUARIOS = "usuarios", "Usuarios y Permisos"


class UserManager(BaseUserManager):
    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("El correo electrónico es obligatorio.")
        email = self.normalize_email(email).lower()
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("full_name", "Administrador TORINHO")
        extra_fields.setdefault("role", Role.ADMIN)
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)
        return self.create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    email = models.EmailField("Correo electrónico", unique=True, db_index=True)
    full_name = models.CharField("Nombre completo", max_length=120)
    phone = models.CharField("Teléfono", max_length=24, blank=True, default="")
    role = models.CharField("Rol", max_length=24, choices=Role.choices, default=Role.VENDEDOR)
    is_active = models.BooleanField("Activo", default=True)
    is_staff = models.BooleanField("Acceso Django Admin", default=False)
    date_joined = models.DateTimeField("Fecha de registro", default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        ordering = ["full_name"]
        verbose_name = "Usuario"
        verbose_name_plural = "Usuarios"

    def __str__(self):
        return f"{self.full_name} ({self.email})"

    @property
    def initials(self) -> str:
        parts = [p for p in self.full_name.split() if p]
        return "".join(p[0].upper() for p in parts[:2]) or self.email[:2].upper()


class RolePermission(models.Model):
    role = models.CharField(max_length=24, choices=Role.choices)
    module = models.CharField(max_length=32, choices=ModuleKey.choices)
    can_view = models.BooleanField(default=False)
    can_create = models.BooleanField(default=False)
    can_edit = models.BooleanField(default=False)
    can_approve = models.BooleanField(default=False)

    class Meta:
        unique_together = ("role", "module")
        ordering = ["role", "module"]
        verbose_name = "Permiso por Rol"
        verbose_name_plural = "Matriz de Permisos por Rol"

    def __str__(self):
        return f"{self.role} · {self.module}"
