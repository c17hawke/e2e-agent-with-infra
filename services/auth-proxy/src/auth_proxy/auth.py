"""Bearer-token verification: a JWT becomes the caller's (tenant, user)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Protocol

import jwt

from auth_proxy.config import Settings

# Same rule as the backend (backend/identity.py) and agent-service (context.py).
IDENTITY_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
ASYMMETRIC_ALGORITHMS = ["RS256", "RS384", "RS512", "ES256", "ES384", "PS256"]


class AuthError(Exception):
    """The request is not authenticated. The message is for logs only, never for the client."""


@dataclass(frozen=True)
class Identity:
    tenant_id: str
    user_id: str


class SigningKeySource(Protocol):
    """What we need from ``jwt.PyJWKClient`` (tests pass a fake)."""

    def get_signing_key_from_jwt(self, token: str) -> Any: ...


class TokenVerifier:
    def __init__(self, settings: Settings, jwks_client: SigningKeySource | None = None) -> None:
        self._s = settings
        self._jwks = jwks_client
        if self._jwks is None and settings.jwks_url:
            self._jwks = jwt.PyJWKClient(settings.jwks_url, cache_keys=True, lifespan=600)

    @property
    def configured(self) -> bool:
        return self._jwks is not None or bool(self._s.jwt_secret)

    def _key_and_algorithms(self, token: str) -> tuple[Any, list[str]]:
        if self._jwks is not None:
            try:
                return self._jwks.get_signing_key_from_jwt(token).key, ASYMMETRIC_ALGORITHMS
            except jwt.PyJWKClientError as e:
                raise AuthError(f"no signing key: {e}") from e
        if self._s.jwt_secret:
            return self._s.jwt_secret, ["HS256"]
        raise AuthError("no verifier configured (set AUTH_JWKS_URL or AUTH_JWT_SECRET)")

    def verify(self, authorization: str | None) -> Identity:
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise AuthError("missing bearer token")
        token = token.strip()
        key, algorithms = self._key_and_algorithms(token)
        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=algorithms,
                audience=self._s.audience,
                issuer=self._s.issuer,
                leeway=self._s.leeway_seconds,
                options={"require": ["exp"]},
            )
        except jwt.PyJWTError as e:
            raise AuthError(f"invalid token: {e}") from e
        return Identity(
            tenant_id=self._claim(claims, self._s.tenant_claim, self._s.default_tenant),
            user_id=self._claim(claims, self._s.user_claim, None),
        )

    @staticmethod
    def _claim(claims: dict[str, Any], name: str, default: str | None) -> str:
        value = str(claims.get(name) or "").strip() or default
        if not value:
            raise AuthError(f"claim {name!r} missing")
        if not IDENTITY_PATTERN.fullmatch(value):
            raise AuthError(f"claim {name!r} is not 1-64 chars of letters, digits, _ . -")
        return value
