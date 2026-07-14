from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.tenants.managers import TenantManager
from apps.tenants.models import Tenant


class Customer(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="customers")
    name = models.CharField(max_length=120)
    email = models.EmailField()

    objects = TenantManager()

    class Meta:
        default_manager_name = "objects"
        base_manager_name = "objects"
        constraints = [models.UniqueConstraint(fields=["tenant", "email"], name="unique_customer_email_per_tenant")]


class Order(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="orders")
    account = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="orders")
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="orders")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    objects = TenantManager()

    class Meta:
        default_manager_name = "objects"
        base_manager_name = "objects"
        indexes = [models.Index(fields=["tenant", "account", "created_at"], name="order_tenant_acct_created_idx")]

    def clean(self) -> None:
        if self.customer_id and self.customer.tenant_id != self.tenant_id:
            raise ValidationError("An order customer must belong to the same tenant.")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    sku = models.CharField(max_length=64)
    quantity = models.PositiveIntegerField(default=1)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)

    @property
    def line_total(self) -> Decimal:
        return self.unit_price * self.quantity
