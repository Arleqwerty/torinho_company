from django.urls import path
from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("usuarios/", views.users_list_view, name="users_list"),
    path("usuarios/crear/", views.user_create_view, name="user_create"),
    path(
        "usuarios/permisos/<int:pk>/<str:field>/toggle/",
        views.toggle_permission_htmx,
        name="toggle_permission",
    ),
]
