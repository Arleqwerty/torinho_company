from django.urls import path
from . import views

app_name = "accounting"

urlpatterns = [
    path("diario/", views.journal_list_view, name="journal_list"),
    path("diario/nuevo/", views.journal_create_manual_view, name="journal_create_manual"),
    path("diario/<int:pk>/validar/", views.journal_validate_view, name="journal_validate"),
    path("diario/<int:pk>/revertir/", views.journal_reverse_view, name="journal_reverse"),
    path("mayor/", views.ledger_view, name="ledger"),
    path("plan-cuentas/", views.accounts_config_view, name="accounts_config"),
    path("plan-cuentas/reglas/", views.update_config_view, name="update_config"),
    path("plan-cuentas/crear/", views.create_account_view, name="create_account"),
    path("simulador-compra/", views.simulate_purchase_htmx, name="simulate_purchase"),
    path("estados/", views.financial_statements_view, name="financial_statements"),
    path("estados/excel/", views.export_financial_excel_view, name="export_financial_excel"),
    path("periodos/<int:pk>/toggle/", views.toggle_period_close_view, name="toggle_period_close"),
]
