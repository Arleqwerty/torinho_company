from django.contrib import admin
from .models import Client, Order, OrderItem


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ("name", "zone", "client_type", "price_tier", "phone", "credit_limit", "active")
    list_filter = ("client_type", "price_tier", "zone", "active")
    search_fields = ("name", "contact_name", "phone", "zone")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("code", "sales_note_number", "dispatch_date", "client", "seller", "payment_method", "status", "billable_total", "paid_amount", "journal_entry")
    list_filter = ("status", "payment_method", "dispatch_date")
    search_fields = ("code", "sales_note_number", "client__name")
    inlines = [OrderItemInline]
