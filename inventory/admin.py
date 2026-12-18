from django.contrib import admin
from .models import (
    FinishedProduct,
    FinishedProductLot,
    FinishedProductMovement,
    Purchase,
    PurchaseItem,
    RawMaterial,
    RawMaterialLot,
    RawMaterialMovement,
    Supplier,
)


class PurchaseItemInline(admin.TabularInline):
    model = PurchaseItem
    extra = 0


@admin.register(RawMaterial)
class RawMaterialAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "category", "unit", "stock", "min_stock", "avg_cost", "active")
    list_filter = ("category", "unit", "active")
    search_fields = ("code", "name")


@admin.register(Purchase)
class PurchaseAdmin(admin.ModelAdmin):
    list_display = ("code", "purchase_date", "supplier_name", "invoice_type", "payment_method", "subtotal_inventory", "tax_iva", "total", "journal_entry")
    list_filter = ("invoice_type", "payment_method")
    search_fields = ("code", "supplier_name", "invoice_number")
    inlines = [PurchaseItemInline]


admin.site.register(Supplier)
admin.site.register(RawMaterialLot)
admin.site.register(RawMaterialMovement)
admin.site.register(FinishedProduct)
admin.site.register(FinishedProductLot)
admin.site.register(FinishedProductMovement)
