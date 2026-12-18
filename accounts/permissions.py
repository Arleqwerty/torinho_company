from functools import wraps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect

from .models import ModuleKey, Role, RolePermission

# (can_view, can_create, can_edit, can_approve)
DEFAULT_ROLE_PERMISSIONS = {
    Role.ADMIN: {m: (True, True, True, True) for m in ModuleKey.values},
    Role.CONTABILIDAD: {
        ModuleKey.PANEL: (True, False, False, False),
        ModuleKey.MATERIA_PRIMA: (True, True, True, True),
        ModuleKey.COMPRAS: (True, True, True, True),
        ModuleKey.RECETAS: (True, True, True, True),
        ModuleKey.PRODUCCION: (True, True, True, True),
        ModuleKey.PRODUCTOS: (True, True, True, True),
        ModuleKey.PEDIDOS: (True, False, False, False),
        ModuleKey.DESPACHO: (True, False, False, True),
        ModuleKey.CLIENTES: (True, False, False, False),
        ModuleKey.TESORERIA: (True, True, True, True),
        ModuleKey.CONTABILIDAD: (True, True, True, True),
        ModuleKey.REPORTES: (True, True, False, True),
        ModuleKey.USUARIOS: (True, False, False, False),
    },
    Role.JEFE_VENTAS: {
        ModuleKey.PANEL: (True, False, False, False),
        ModuleKey.MATERIA_PRIMA: (False, False, False, False),
        ModuleKey.COMPRAS: (False, False, False, False),
        ModuleKey.RECETAS: (False, False, False, False),
        ModuleKey.PRODUCCION: (True, False, False, False),
        ModuleKey.PRODUCTOS: (True, False, False, False),
        ModuleKey.PEDIDOS: (True, True, True, True),
        ModuleKey.DESPACHO: (True, True, True, True),
        ModuleKey.CLIENTES: (True, True, True, False),
        ModuleKey.TESORERIA: (True, True, True, False),
        ModuleKey.CONTABILIDAD: (False, False, False, False),
        ModuleKey.REPORTES: (True, False, False, False),
        ModuleKey.USUARIOS: (False, False, False, False),
    },
    Role.VENDEDOR: {
        ModuleKey.PANEL: (True, False, False, False),
        ModuleKey.MATERIA_PRIMA: (False, False, False, False),
        ModuleKey.COMPRAS: (False, False, False, False),
        ModuleKey.RECETAS: (False, False, False, False),
        ModuleKey.PRODUCCION: (False, False, False, False),
        ModuleKey.PRODUCTOS: (True, False, False, False),
        ModuleKey.PEDIDOS: (True, True, True, False),
        ModuleKey.DESPACHO: (False, False, False, False),
        ModuleKey.CLIENTES: (True, True, True, False),
        ModuleKey.TESORERIA: (True, True, False, False),
        ModuleKey.CONTABILIDAD: (False, False, False, False),
        ModuleKey.REPORTES: (False, False, False, False),
        ModuleKey.USUARIOS: (False, False, False, False),
    },
    Role.DESPACHO: {
        ModuleKey.PANEL: (True, False, False, False),
        ModuleKey.MATERIA_PRIMA: (False, False, False, False),
        ModuleKey.COMPRAS: (False, False, False, False),
        ModuleKey.RECETAS: (False, False, False, False),
        ModuleKey.PRODUCCION: (True, False, False, False),
        ModuleKey.PRODUCTOS: (True, False, True, False),
        ModuleKey.PEDIDOS: (True, False, True, False),
        ModuleKey.DESPACHO: (True, True, True, True),
        ModuleKey.CLIENTES: (True, False, False, False),
        ModuleKey.TESORERIA: (True, True, False, False),
        ModuleKey.CONTABILIDAD: (False, False, False, False),
        ModuleKey.REPORTES: (False, False, False, False),
        ModuleKey.USUARIOS: (False, False, False, False),
    },
    Role.PRODUCCION: {
        ModuleKey.PANEL: (True, False, False, False),
        ModuleKey.MATERIA_PRIMA: (True, False, False, False),
        ModuleKey.COMPRAS: (False, False, False, False),
        ModuleKey.RECETAS: (True, False, False, False),  # Solicita cambios, NO aprueba
        ModuleKey.PRODUCCION: (True, True, True, False),
        ModuleKey.PRODUCTOS: (True, False, False, False),
        ModuleKey.PEDIDOS: (False, False, False, False),
        ModuleKey.DESPACHO: (False, False, False, False),
        ModuleKey.CLIENTES: (False, False, False, False),
        ModuleKey.TESORERIA: (False, False, False, False),
        ModuleKey.CONTABILIDAD: (False, False, False, False),
        ModuleKey.REPORTES: (False, False, False, False),
        ModuleKey.USUARIOS: (False, False, False, False),
    },
    Role.AUXILIAR: {
        ModuleKey.PANEL: (True, False, False, False),
        ModuleKey.MATERIA_PRIMA: (True, True, False, False),
        ModuleKey.COMPRAS: (True, True, False, False),
        ModuleKey.RECETAS: (True, False, False, False),
        ModuleKey.PRODUCCION: (True, False, False, False),
        ModuleKey.PRODUCTOS: (True, False, False, False),
        ModuleKey.PEDIDOS: (True, False, False, False),
        ModuleKey.DESPACHO: (True, False, False, False),
        ModuleKey.CLIENTES: (True, False, False, False),
        ModuleKey.TESORERIA: (True, False, False, False),
        ModuleKey.CONTABILIDAD: (False, False, False, False),
        ModuleKey.REPORTES: (False, False, False, False),
        ModuleKey.USUARIOS: (False, False, False, False),
    },
}


def has_module_permission(user, module: str, action: str = "view") -> bool:
    if not getattr(user, "is_authenticated", False):
        return False
    if user.is_superuser or user.role == Role.ADMIN:
        return True
    perm = RolePermission.objects.filter(role=user.role, module=module).first()
    if perm is not None:
        return bool(getattr(perm, f"can_{action}", False))
    tuple_perm = DEFAULT_ROLE_PERMISSIONS.get(user.role, {}).get(module)
    if not tuple_perm:
        return False
    idx = {"view": 0, "create": 1, "edit": 2, "approve": 3}.get(action, 0)
    return tuple_perm[idx]


def module_required(module: str, action: str = "view"):
    def decorator(view_func):
        @login_required
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not has_module_permission(request.user, module, action):
                messages.error(request, "No tienes permiso para acceder a esta sección.")
                return redirect("dashboard:panel")
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator
