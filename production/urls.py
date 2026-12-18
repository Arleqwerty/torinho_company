from django.urls import path
from . import views

app_name = "production"

urlpatterns = [
    path("recetas/", views.recipes_list_view, name="recipes_list"),
    path("recetas/crear/", views.recipe_create_view, name="recipe_create"),
    path("recetas/<int:pk>/simular/", views.recipe_simulate_htmx, name="recipe_simulate"),
    path("recetas/<int:pk>/solicitar-cambio/", views.recipe_request_change_view, name="recipe_request_change"),
    path("recetas/solicitudes/", views.recipe_requests_list_view, name="recipe_requests_list"),
    path("recetas/solicitudes/<int:pk>/revisar/", views.recipe_request_review_view, name="recipe_request_review"),
    path("ordenes/", views.production_orders_list_view, name="orders_list"),
    path("ordenes/crear/", views.production_order_create_view, name="order_create"),
]
