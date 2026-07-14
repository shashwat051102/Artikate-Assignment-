import pytest
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.test import RequestFactory, override_settings

from apps.orders.models import Customer, Order
from apps.tenants.context import (
    TenantContextMissing,
    get_current_tenant_id,
    reset_current_tenant,
    set_current_tenant_id,
)
from apps.tenants.middleware import TenantContextMiddleware


@pytest.mark.django_db
def test_all_queryset_and_base_manager_cannot_leak_other_tenant(tenant_a, tenant_b, tenant_context, account, order_factory):
    tenant_context(tenant_a)
    order_a = order_factory(tenant=tenant_a, account=account, number=1)

    token_b = set_current_tenant_id(tenant_b.pk)
    try:
        order_b = order_factory(tenant=tenant_b, account=account, number=2)
    finally:
        # Return to tenant A before testing its automatic scope.
        reset_current_tenant(token_b)

    assert list(Order.objects.all()) == [order_a]
    assert list(Order._base_manager.all()) == [order_a]
    assert not Order.objects.filter(pk=order_b.pk).exists()
    assert Order.objects.filter(pk=order_b.pk).update(customer=order_a.customer) == 0
    assert Order.objects.filter(pk=order_b.pk).delete()[0] == 0
    with pytest.raises(Order.DoesNotExist):
        Order.objects.get(pk=order_b.pk)


@pytest.mark.django_db
def test_creating_for_another_tenant_is_rejected(tenant_a, tenant_b, tenant_context, account):
    tenant_context(tenant_a)
    customer_a = Customer.objects.create(tenant=tenant_a, name="A", email="a@example.test")
    with pytest.raises(PermissionError):
        Order.objects.create(tenant=tenant_b, account=account, customer=customer_a)

    token_b = set_current_tenant_id(tenant_b.pk)
    try:
        customer_b = Customer.objects.create(tenant=tenant_b, name="B", email="b@example.test")
    finally:
        reset_current_tenant(token_b)
    with pytest.raises((ValidationError, Customer.DoesNotExist)):
        Order.objects.create(tenant=tenant_a, account=account, customer=customer_b)


@pytest.mark.django_db
def test_missing_tenant_context_fails_closed(tenant_a, account):
    with pytest.raises(TenantContextMissing):
        list(Order.objects.all())


@pytest.mark.django_db
@override_settings(ALLOWED_HOSTS=[".example.test"])
def test_middleware_binds_and_resets_tenant_context(tenant_a):
    observed = []

    def response(_request):
        observed.append(get_current_tenant_id())
        return HttpResponse("ok")

    request = RequestFactory().get("/", HTTP_HOST="tenant-a.example.test")
    middleware = TenantContextMiddleware(response)
    assert middleware(request).status_code == 200
    assert observed == [tenant_a.pk]
    with pytest.raises(TenantContextMissing):
        get_current_tenant_id()
