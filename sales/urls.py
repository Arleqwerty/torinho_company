from django.urls import path
from . import views

app_name = "sales"

urlpatterns = [
    path("clientes/", views.clients_list_view, name="clients_list"),
    path("clientes/crear/", views.client_create_view, name="client_create"),
    path("mapa/", views.clients_map_view, name="clients_map"),
    path("pedidos/", views.orders_list_view, name="orders_list"),
    path("pedidos/crear/", views.order_create_view, name="order_create"),
    path("pedidos/<int:pk>/despachar/", views.order_dispatch_view, name="order_dispatch"),
    path("pedidos/<int:pk>/cancelar/", views.order_cancel_view, name="order_cancel"),
    path("pedidos/<int:pk>/nota/", views.sales_note_print_view, name="sales_note_print"),
    path("despacho/", views.dispatch_board_view, name="dispatch_board"),
]
