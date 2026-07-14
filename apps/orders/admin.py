from django.contrib import admin

from .models import Customer, Order, OrderItem


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("id", "customer", "account", "created_at")
    list_select_related = ("customer", "account")
    search_fields = ("customer__email", "customer__name")
    list_per_page = 100
    show_full_result_count = False


admin.site.register(Customer)
admin.site.register(OrderItem)
