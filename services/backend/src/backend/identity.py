"""Caller identity (tenant + user) for multi-tenancy, read from request headers."""

from __future__ import annotations

import hmac
import re
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Header, HTTPException

from backend.config import Settings

IDENTITY_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


@dataclass(frozen=True)
class Identity:
    tenant_id: str
    user_id: str


def _resolve(value: str | None, default: str, name: str) -> str:
    value = (value or "").strip() or default
    if not IDENTITY_PATTERN.fullmatch(value):
        raise HTTPException(
            status_code=400, detail=f"Invalid {name}: use 1-64 chars of letters, digits, _ . -"
        )
    return value


def _from_trusted_proxy(given: str | None, secret: str) -> bool:
    return given is not None and hmac.compare_digest(given.encode(), secret.encode())


def make_identity_dependency(settings: Settings) -> Callable[..., Identity]:
    """Build the ``get_identity`` FastAPI dependency using the defaults from ``settings``."""

    def get_identity(
        x_tenant_id: str | None = Header(default=None),
        x_user_id: str | None = Header(default=None),
        x_proxy_secret: str | None = Header(default=None),
    ) -> Identity:
        """Read ``X-Tenant-Id`` / ``X-User-Id``, falling back to the settings defaults.

        The headers are trusted: the auth proxy (services/auth-proxy) sets them from a verified
        token and strips any client-supplied copies. With ``TRUSTED_PROXY_SECRET`` set, a request
        must also carry the matching ``X-Proxy-Secret`` (so only the proxy can assert an
        identity), otherwise it gets 401. The "anonymous" user gets no long-term memory.
        """
        secret = settings.trusted_proxy_secret
        if secret and not _from_trusted_proxy(x_proxy_secret, secret):
            raise HTTPException(status_code=401, detail="Not authenticated")
        return Identity(
            tenant_id=_resolve(x_tenant_id, settings.default_tenant_id, "X-Tenant-Id"),
            user_id=_resolve(x_user_id, settings.default_user_id, "X-User-Id"),
        )

    return get_identity
