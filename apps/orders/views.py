from django.contrib.auth.decorators import login_required
from django.db.models import DecimalField, ExpressionWrapper, F, Prefetch, Sum
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from .models import Order, OrderItem


@login_required
@require_GET
def broken_summary(request):
    """Deliberately inefficient implementation used for the assessment diagnosis."""
    orders = Order.objects.filter(account=request.user).order_by("-created_at")
    payload = []
    for order in orders:
        # Each property access causes additional related-object queries.
        payload.append({
            "id": order.id,
            "customer": order.customer.name,
            "item_count": order.items.count(),
            "total": str(sum((item.line_total for item in order.items.all()), start=0)),
        })
    return JsonResponse({"orders": payload})


@login_required
@require_GET
def summary(request):
    line_total = ExpressionWrapper(
        F("items__unit_price") * F("items__quantity"),
        output_field=DecimalField(max_digits=12, decimal_places=2),
    )
    item_queryset = OrderItem.objects.only("id", "order_id", "sku", "quantity", "unit_price")
    orders = (
        Order.objects.filter(account=request.user)
        .select_related("customer")
        .prefetch_related(Prefetch("items", queryset=item_queryset))
        .annotate(total=Sum(line_total))
        .order_by("-created_at")
    )
    payload = [{
        "id": order.id,
        "customer": order.customer.name,
        "item_count": len(order.items.all()),
        "total": str(order.total or 0),
    } for order in orders]
    return JsonResponse({"orders": payload})
