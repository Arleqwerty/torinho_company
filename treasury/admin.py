from django.contrib import admin
from .models import CashRegisterClose, CustomerPayment, SupplierPayment

admin.site.register(CustomerPayment)
admin.site.register(SupplierPayment)
admin.site.register(CashRegisterClose)
