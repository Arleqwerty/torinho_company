from django.urls import path
from . import views

app_name = "treasury"

urlpatterns = [
    path("cobros/", views.collections_view, name="collections"),
    path("cobros/<int:order_id>/pagar/", views.register_payment_view, name="register_payment"),
    path("arqueo/", views.cash_and_cxp_view, name="cash_and_cxp"),
    path("arqueo/cerrar/", views.cash_close_create_view, name="cash_close_create"),
    path("proveedores/<int:purchase_id>/pagar/", views.supplier_payment_create_view, name="supplier_payment_create"),
]
