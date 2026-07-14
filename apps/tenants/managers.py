from django.db import models

from .context import get_current_tenant_id


class TenantQuerySet(models.QuerySet):
    """Querysets returned by TenantManager are always scoped before evaluation."""


class TenantManager(models.Manager.from_queryset(TenantQuerySet)):
    def get_queryset(self):
        return super().get_queryset().filter(tenant_id=get_current_tenant_id())

    def create(self, **kwargs):
        tenant_id = get_current_tenant_id()
        supplied_tenant = kwargs.get("tenant")
        supplied_tenant_id = kwargs.get("tenant_id")
        if supplied_tenant is not None and supplied_tenant.pk != tenant_id:
            raise PermissionError("Cannot create data for another tenant.")
        if supplied_tenant_id is not None and supplied_tenant_id != tenant_id:
            raise PermissionError("Cannot create data for another tenant.")
        kwargs["tenant_id"] = tenant_id
        kwargs.pop("tenant", None)
        return super().create(**kwargs)
