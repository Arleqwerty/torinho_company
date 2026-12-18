from django.contrib import admin
from .models import AccountingConfig, AccountingPeriod, ChartAccount, JournalEntry, JournalLine


class JournalLineInline(admin.TabularInline):
    model = JournalLine
    extra = 0
    readonly_fields = ("account_code", "account_name")


@admin.register(ChartAccount)
class ChartAccountAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "account_type", "subtype", "normal_balance", "is_postable", "active")
    list_filter = ("account_type", "subtype", "normal_balance", "active")
    search_fields = ("code", "name")


@admin.register(JournalEntry)
class JournalEntryAdmin(admin.ModelAdmin):
    list_display = ("entry_number", "entry_date", "source_type", "source_code", "status", "total_debit", "total_credit")
    list_filter = ("source_type", "status")
    search_fields = ("entry_number", "description", "source_code")
    inlines = [JournalLineInline]


admin.site.register(AccountingConfig)
admin.site.register(AccountingPeriod)
