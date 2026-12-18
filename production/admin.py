from django.contrib import admin
from .models import ProductionConsumption, ProductionOrder, Recipe, RecipeChangeRequest, RecipeItem


class RecipeItemInline(admin.TabularInline):
    model = RecipeItem
    extra = 0


@admin.register(Recipe)
class RecipeAdmin(admin.ModelAdmin):
    list_display = ("product", "version", "name", "base_yield_kg", "is_active", "approved_by")
    list_filter = ("is_active",)
    inlines = [RecipeItemInline]


@admin.register(RecipeChangeRequest)
class RecipeChangeRequestAdmin(admin.ModelAdmin):
    list_display = ("id", "recipe", "change_type", "status", "requested_by", "reviewed_by", "created_at")
    list_filter = ("change_type", "status")


@admin.register(ProductionOrder)
class ProductionOrderAdmin(admin.ModelAdmin):
    list_display = ("code", "production_date", "product", "actual_yield", "total_cost", "unit_cost", "process_loss_pct", "journal_entry")
    list_filter = ("status",)


admin.site.register(ProductionConsumption)
