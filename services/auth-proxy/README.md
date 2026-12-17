# auth-proxy

The public entry point for the chat API in production. It verifies the caller's JWT, sets the trusted identity headers and relays the request to the backend.

- `POST /chat`, `POST /chat/stream` (SSE) and `POST /export` (file download) are forwarded to `UPSTREAM_URL` (default `http://backend:8000`) after `Authorization: Bearer <JWT>` is verified. `GET /health` is answered locally. Every other path is 404. A missing or invalid token gets 401 `{"detail": "Not authenticated"}`. The reason only goes to the logs.
- Client copies of `X-Tenant-Id`, `X-User-Id` and `X-Proxy-Secret` are dropped. The proxy sets them from the token's claims (`AUTH_TENANT_CLAIM`, default `tenant_id`; `AUTH_USER_CLAIM`, default `sub`) and from `TRUSTED_PROXY_SECRET`. The backend needs the same `TRUSTED_PROXY_SECRET`.
- Token verification uses one of two sources:
  - `AUTH_JWKS_URL`: an identity provider such as Keycloak or Auth0, with RS/ES/PS algorithms.
  - Otherwise `AUTH_JWT_SECRET`: HS256, for dev.

  `exp` is required. `AUTH_JWT_AUDIENCE` and `AUTH_JWT_ISSUER` are checked when set. `AUTH_DEFAULT_TENANT` is used for tokens that have no tenant claim. With no verifier configured, chat requests get 503.
- Other env: `CORS_ORIGINS`, `UPSTREAM_TIMEOUT_SECONDS` (default 130), `LOG_LEVEL`.
- Dev token: `uv run mint-token --tenant acme --user alice [--ttl 3600]`. It prints an HS256 token signed with `AUTH_JWT_SECRET`.
- Run from source: `uv sync && uv run auth-proxy`. Tests: `uv run pytest`.
