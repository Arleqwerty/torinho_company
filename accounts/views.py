from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core.models import log_audit
from .models import ModuleKey, Role, RolePermission, User
from .permissions import has_module_permission, module_required

DEMO_ACCOUNTS = [
    {"label": "Administrador", "email": "admin@torinho.bo", "password": "admin123"},
    {"label": "Contabilidad (Matriz SIN)", "email": "contabilidad@torinho.bo", "password": "conta123"},
    {"label": "Producción (Ing. Raúl)", "email": "produccion@torinho.bo", "password": "prod123"},
    {"label": "Despacho y Notas", "email": "despacho@torinho.bo", "password": "despacho123"},
    {"label": "María · Ejecutiva de Ventas", "email": "maria@torinho.bo", "password": "ventas123"},
]


def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard:panel")

    error = None
    email_value = ""
    if request.method == "POST":
        email_value = (request.POST.get("email") or "").strip().lower()
        password = request.POST.get("password") or ""
        user = authenticate(request, username=email_value, password=password)
        if user is not None and user.is_active:
            login(request, user)
            log_audit(
                user=user,
                action="LOGIN",
                model_name="User",
                object_id=str(user.pk),
                description=f"Inicio de sesión exitoso ({user.get_role_display()})",
                request=request,
            )
            next_url = request.POST.get("next") or request.GET.get("next") or "/panel/"
            return redirect(next_url)
        error = "Correo o contraseña incorrectos, o la cuenta está inactiva."

    return render(
        request,
        "auth/login.html",
        {
            "error": error,
            "email_value": email_value,
            "demo_accounts": DEMO_ACCOUNTS,
            "next": request.GET.get("next", ""),
        },
    )


@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        log_audit(
            user=request.user,
            action="LOGOUT",
            model_name="User",
            object_id=str(request.user.pk),
            description="Cierre de sesión",
            request=request,
        )
    logout(request)
    return redirect("accounts:login")


@module_required(ModuleKey.USUARIOS, "view")
def users_list_view(request):
    users = User.objects.all()
    selected_role = request.GET.get("role") or Role.CONTABILIDAD
    if selected_role not in Role.values:
        selected_role = Role.CONTABILIDAD
    permissions = RolePermission.objects.filter(role=selected_role)
    can_edit = has_module_permission(request.user, ModuleKey.USUARIOS, "edit")
    return render(
        request,
        "accounts/users_list.html",
        {
            "users": users,
            "roles": Role.choices,
            "selected_role": selected_role,
            "permissions": permissions,
            "can_edit": can_edit,
        },
    )


@module_required(ModuleKey.USUARIOS, "create")
@require_POST
def user_create_view(request):
    email = (request.POST.get("email") or "").strip().lower()
    full_name = (request.POST.get("full_name") or "").strip()
    phone = (request.POST.get("phone") or "").strip()
    role = request.POST.get("role") or Role.VENDEDOR
    password = request.POST.get("password") or ""

    if not email or not full_name or len(password) < 6:
        messages.error(request, "Completa correo, nombre y una contraseña de al menos 6 caracteres.")
        return redirect("accounts:users_list")
    if User.objects.filter(email=email).exists():
        messages.error(request, f"Ya existe un usuario con el correo {email}.")
        return redirect("accounts:users_list")

    user = User.objects.create_user(
        email=email,
        password=password,
        full_name=full_name,
        phone=phone,
        role=role if role in Role.values else Role.VENDEDOR,
        is_staff=(role == Role.ADMIN),
    )
    log_audit(
        user=request.user,
        action="CREATE_USER",
        model_name="User",
        object_id=str(user.pk),
        description=f"Usuario creado: {user.email} ({user.get_role_display()})",
        request=request,
    )
    messages.success(request, f"Usuario {user.full_name} creado correctamente.")
    return redirect("accounts:users_list")


@module_required(ModuleKey.USUARIOS, "edit")
@require_POST
def toggle_permission_htmx(request, pk: int, field: str):
    if field not in ("can_view", "can_create", "can_edit", "can_approve"):
        return HttpResponse(status=400)
    perm = get_object_or_404(RolePermission, pk=pk)
    if perm.role == Role.ADMIN:
        return render(request, "accounts/_perm_row.html", {"perm": perm, "can_edit": True})
    old_val = getattr(perm, field)
    setattr(perm, field, not old_val)
    perm.save(update_fields=[field])
    log_audit(
        user=request.user,
        action="TOGGLE_PERMISSION",
        model_name="RolePermission",
        object_id=str(perm.pk),
        description=f"Permiso {perm.role}.{perm.module}.{field} -> {not old_val}",
        before_data={field: old_val},
        after_data={field: not old_val},
        request=request,
    )
    return render(request, "accounts/_perm_row.html", {"perm": perm, "can_edit": True})
