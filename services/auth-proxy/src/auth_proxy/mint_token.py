"""Dev helper: sign a short-lived HS256 token with AUTH_JWT_SECRET.

    uv run mint-token --tenant acme --user alice [--ttl 3600]

Prints only the token, so ``TOKEN=$(uv run mint-token ...)`` works. With a real identity
provider (AUTH_JWKS_URL) tokens come from it instead, and this helper is not used.
"""

from __future__ import annotations

import argparse
import time

import jwt

from auth_proxy.config import get_settings


def mint(secret: str, tenant: str, user: str, ttl: int, settings=None) -> str:
    settings = settings or get_settings()
    now = int(time.time())
    claims = {
        settings.user_claim: user,
        settings.tenant_claim: tenant,
        "iat": now,
        "exp": now + ttl,
    }
    if settings.audience:
        claims["aud"] = settings.audience
    if settings.issuer:
        claims["iss"] = settings.issuer
    return jwt.encode(claims, secret, algorithm="HS256")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--user", required=True)
    parser.add_argument("--ttl", type=int, default=3600, help="seconds until it expires")
    args = parser.parse_args()
    settings = get_settings()
    if not settings.jwt_secret:
        raise SystemExit("Set AUTH_JWT_SECRET (in the root .env or the environment) first.")
    print(mint(settings.jwt_secret, args.tenant, args.user, args.ttl, settings))


if __name__ == "__main__":
    main()
