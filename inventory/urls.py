from django.urls import path
from . import views

app_name = "inventory"

urlpatterns = [
    path("materia-prima/", views.raw_materials_list_view, name="raw_materials_list"),
    path("materia-prima/crear/", views.raw_material_create_view, name="raw_material_create"),
    path("materia-prima/<int:pk>/kardex/", views.raw_material_kardex_htmx, name="raw_material_kardex"),
    path("materia-prima/<int:pk>/ajustar/", views.raw_material_adjust_view, name="raw_material_adjust"),
    path("compras/", views.purchases_list_view, name="purchases_list"),
    path("compras/crear/", views.purchase_create_view, name="purchase_create"),
    path("producto-terminado/", views.finished_products_list_view, name="finished_products_list"),
    path("producto-terminado/crear/", views.finished_product_create_view, name="finished_product_create"),
    path("producto-terminado/<int:pk>/kardex/", views.finished_product_kardex_htmx, name="finished_product_kardex"),
]
