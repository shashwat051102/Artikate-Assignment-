from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model

from apps.orders.models import Customer, Order, OrderItem
from apps.tenants.context import reset_current_tenant, set_current_tenant_id
from apps.tenants.models import Tenant


@pytest.fixture
def tenant_a(db):
    return Tenant.objects.create(name="Tenant A", slug="tenant-a")


@pytest.fixture
def tenant_b(db):
    return Tenant.objects.create(name="Tenant B", slug="tenant-b")


@pytest.fixture
def tenant_context():
    tokens = []

    def bind(tenant):
        token = set_current_tenant_id(tenant.pk)
        tokens.append(token)
        return token

    yield bind
    while tokens:
        reset_current_tenant(tokens.pop())


@pytest.fixture
def account(db):
    return get_user_model().objects.create_user(username="dashboard", password="password")


def create_order(*, tenant, account, number: int):
    """Factory must run while the supplied tenant is active."""
    customer = Customer.objects.create(
        tenant=tenant,
        name=f"Customer {number}",
        email=f"customer-{tenant.pk}-{number}@example.test",
    )
    order = Order.objects.create(tenant=tenant, account=account, customer=customer)
    OrderItem.objects.create(order=order, sku=f"SKU-{number}-1", quantity=2, unit_price=Decimal("12.50"))
    OrderItem.objects.create(order=order, sku=f"SKU-{number}-2", quantity=1, unit_price=Decimal("5.00"))
    return order


@pytest.fixture
def order_factory():
    return create_order
