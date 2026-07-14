from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.test import RequestFactory

from apps.orders.views import broken_summary, summary


def _request_for(account):
    request = RequestFactory().get("/api/orders/summary/")
    request.user = account
    return request


def test_optimized_summary_eliminates_n_plus_one(tenant_a, tenant_context, account, order_factory):
    tenant_context(tenant_a)
    for number in range(6):
        order_factory(tenant=tenant_a, account=account, number=number)

    request = _request_for(account)
    with CaptureQueriesContext(connection) as broken_queries:
        response = broken_summary(request)
    assert response.status_code == 200

    with CaptureQueriesContext(connection) as optimized_queries:
        response = summary(request)
    assert response.status_code == 200

    # Broken: base query plus customer, count, and item query for each order.
    assert len(broken_queries) >= 19
    # Optimized: one aggregate/join query and one prefetch query. PostgreSQL can
    # add connection/session setup queries, so allow a small constant overhead.
    assert len(optimized_queries) <= 4
    assert len(optimized_queries) < len(broken_queries)
