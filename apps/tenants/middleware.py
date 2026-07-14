from django.http import Http404

from .context import reset_current_tenant, set_current_tenant_id
from .models import Tenant


class TenantContextMiddleware:
    """Binds the tenant selected by the request subdomain for one request only."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        host = request.get_host().split(":", 1)[0].lower()
        labels = host.split(".")
        # localhost/testserver have no tenant subdomain; leave context unbound.
        if len(labels) < 3:
            return self.get_response(request)

        try:
            tenant = Tenant.objects.get(slug=labels[0])
        except Tenant.DoesNotExist as exc:
            raise Http404("Unknown tenant") from exc

        token = set_current_tenant_id(tenant.pk)
        try:
            return self.get_response(request)
        finally:
            reset_current_tenant(token)
