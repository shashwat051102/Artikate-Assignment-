from contextvars import ContextVar, Token


_current_tenant_id: ContextVar[int | None] = ContextVar("current_tenant_id", default=None)


class TenantContextMissing(RuntimeError):
    """Raised instead of returning unscoped data when no tenant is bound."""


def set_current_tenant_id(tenant_id: int) -> Token:
    return _current_tenant_id.set(tenant_id)


def reset_current_tenant(token: Token) -> None:
    _current_tenant_id.reset(token)


def get_current_tenant_id() -> int:
    tenant_id = _current_tenant_id.get()
    if tenant_id is None:
        raise TenantContextMissing("Tenant context is required for this query.")
    return tenant_id
