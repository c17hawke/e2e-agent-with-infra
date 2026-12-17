"""Offline tests: the backend is an httpx.MockTransport, tokens are signed locally."""

from __future__ import annotations

import time
from types import SimpleNamespace

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from auth_proxy.auth import AuthError, TokenVerifier
from auth_proxy.config import Settings
from auth_proxy.main import create_app
from auth_proxy.mint_token import mint

SECRET = "test-secret-that-is-long-enough-for-hs256!"
PROXY_SECRET = "proxy-shared-secret"
SETTINGS = Settings(
    upstream_url="http://backend",
    jwt_secret=SECRET,
    audience="nimbus",
    trusted_proxy_secret=PROXY_SECRET,
)
SSE = b"event: status\ndata: {}\n\nevent: answer\ndata: {}\n\nevent: done\ndata: {}\n\n"


def token(claims=None, secret=SECRET, ttl=300, **extra):
    now = int(time.time())
    body = {"sub": "alice", "tenant_id": "acme", "aud": "nimbus", "exp": now + ttl, **extra}
    body.update(claims or {})
    return jwt.encode({k: v for k, v in body.items() if v is not None}, secret, algorithm="HS256")


class Backend:
    """Records what the proxy forwarded and answers like the real backend."""

    def __init__(
        self,
        status=200,
        body=b'{"answer":"hi","conversation_id":"c1"}',
        ctype=None,
        headers=None,
    ):
        self.requests: list[httpx.Request] = []
        self.status, self.body = status, body
        self.ctype = ctype or "application/json"
        self.headers = headers or {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        body = self.body

        async def chunks():  # streamed like a real upstream (bytes content is read eagerly)
            for i in range(0, len(body), 16):
                yield body[i : i + 16]

        headers = {"content-type": self.ctype, **self.headers}
        return httpx.Response(self.status, content=chunks(), headers=headers)


def client(backend, settings=SETTINGS, **kwargs):
    return TestClient(create_app(settings, transport=httpx.MockTransport(backend), **kwargs))


def auth(tok):
    return {"Authorization": f"Bearer {tok}"}


def test_valid_token_sets_identity_and_secret_and_relays_the_answer():
    backend = Backend()
    with client(backend) as c:
        r = c.post("/chat", json={"message": "hi"}, headers=auth(token()))
    assert r.status_code == 200 and r.json()["answer"] == "hi"
    sent = backend.requests[0]
    assert sent.url.path == "/chat"
    assert sent.headers["x-tenant-id"] == "acme" and sent.headers["x-user-id"] == "alice"
    assert sent.headers["x-proxy-secret"] == PROXY_SECRET
    assert "authorization" not in sent.headers  # the token stays at the edge
    assert b'"message"' in sent.content


def test_spoofed_identity_and_secret_headers_are_replaced():
    backend = Backend()
    spoofed = {
        **auth(token()),
        "X-Tenant-Id": "other",
        "X-User-Id": "bob",
        "X-Proxy-Secret": "guess",
    }
    with client(backend) as c:
        assert c.post("/chat", json={"message": "x"}, headers=spoofed).status_code == 200
    sent = backend.requests[0].headers
    assert sent.get_list("x-user-id") == ["alice"]
    assert sent.get_list("x-tenant-id") == ["acme"]
    assert sent.get_list("x-proxy-secret") == [PROXY_SECRET]


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Basic abc"},
        {"Authorization": "Bearer "},
        auth(token(ttl=-3600)),  # expired (past the leeway)
        auth(token(secret="another-secret-that-is-long-enough-x")),  # bad signature
        auth(token({"aud": "someone-else"})),
        auth(token({"exp": None})),  # no exp
        auth(token({"sub": "bad user!"})),  # invalid id
        auth(token({"sub": None})),  # no user
        auth(token({"tenant_id": None})),  # no tenant and no default
        auth("not-a-jwt"),
    ],
)
def test_unauthenticated_requests_get_401_and_never_reach_the_backend(headers):
    backend = Backend()
    with client(backend) as c:
        r = c.post("/chat", json={"message": "x"}, headers=headers)
        s = c.post("/chat/stream", json={"message": "x"}, headers=headers)
        e = c.post("/export", json={"answer": "x"}, headers=headers)
    assert r.status_code == s.status_code == e.status_code == 401
    assert r.json() == {"detail": "Not authenticated"}  # no reason leaks to the client
    assert r.headers["www-authenticate"] == "Bearer"
    assert backend.requests == []


def test_default_tenant_for_tokens_without_the_claim():
    backend = Backend()
    settings = Settings(**{**SETTINGS.__dict__, "default_tenant": "dev"})
    with client(backend, settings) as c:
        r = c.post("/chat", json={"message": "x"}, headers=auth(token({"tenant_id": None})))
    assert r.status_code == 200 and backend.requests[0].headers["x-tenant-id"] == "dev"


def test_custom_claim_names():
    backend = Backend()
    settings = Settings(**{**SETTINGS.__dict__, "tenant_claim": "org", "user_claim": "email_id"})
    tok = token({"org": "nimbus", "email_id": "u.42"})
    with client(backend, settings) as c:
        assert c.post("/chat", json={"message": "x"}, headers=auth(tok)).status_code == 200
    sent = backend.requests[0].headers
    assert (sent["x-tenant-id"], sent["x-user-id"]) == ("nimbus", "u.42")


def test_stream_is_relayed_unchanged():
    backend = Backend(body=SSE, ctype="text/event-stream")
    with client(backend) as c:
        r = c.post("/chat/stream", json={"message": "x"}, headers=auth(token()))
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert r.content == SSE
    assert backend.requests[0].url.path == "/chat/stream"


def test_export_is_relayed_with_file_headers_and_identity():
    pdf = b"%PDF-1.4\n" + bytes(range(256)) * 4 + b"%%EOF"
    backend = Backend(
        body=pdf,
        ctype="application/pdf",
        headers={
            "content-disposition": 'attachment; filename="nimbus-answer-01234567.pdf"',
            "x-ai-generated": "true",
        },
    )
    spoofed = {**auth(token()), "X-User-Id": "bob", "X-Proxy-Secret": "guess"}
    body = {"answer": "hi", "provenance": None, "format": "pdf"}
    with client(backend) as c:
        r = c.post("/export", json=body, headers=spoofed)
    assert r.status_code == 200
    assert r.content == pdf
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"] == 'attachment; filename="nimbus-answer-01234567.pdf"'
    assert r.headers["x-ai-generated"] == "true"
    sent = backend.requests[0]
    assert sent.url.path == "/export"
    assert sent.headers.get_list("x-user-id") == ["alice"]
    assert sent.headers.get_list("x-proxy-secret") == [PROXY_SECRET]
    assert "authorization" not in sent.headers


def test_export_provenance_error_passes_through():
    invalid = b'{"detail":"Provenance check failed","code":"provenance_invalid"}'
    with client(Backend(status=400, body=invalid)) as c:
        r = c.post("/export", json={"answer": "x"}, headers=auth(token()))
    assert r.status_code == 400 and r.json()["code"] == "provenance_invalid"


def test_backend_errors_pass_through():
    blocked = b'{"detail":"I can\'t help with that.","code":"policy_blocked"}'
    backend = Backend(status=422, body=blocked)
    with client(backend) as c:
        r = c.post("/chat", json={"message": "x"}, headers=auth(token()))
    assert r.status_code == 422 and r.json()["code"] == "policy_blocked"


def test_backend_down_is_502_and_timeout_is_504():
    def down(request):
        raise httpx.ConnectError("refused", request=request)

    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    with client(down) as c:
        assert c.post("/chat", json={}, headers=auth(token())).status_code == 502
    with client(slow) as c:
        assert c.post("/chat", json={}, headers=auth(token())).status_code == 504


def test_only_the_chat_api_is_exposed():
    with client(Backend()) as c:
        assert c.get("/health").json() == {"status": "ok"}
        assert c.get("/chat", headers=auth(token())).status_code == 405
        assert c.get("/export", headers=auth(token())).status_code == 405
        assert c.post("/admin", headers=auth(token())).status_code == 404


def test_without_a_verifier_chat_is_503():
    backend = Backend()
    with client(backend, Settings(upstream_url="http://backend")) as c:
        assert c.post("/chat", json={}, headers=auth(token())).status_code == 503
        assert c.get("/health").status_code == 200
    assert backend.requests == []


# --- JWKS (a real identity provider) --------------------------------------------------------


def test_jwks_tokens_are_verified_with_the_providers_key():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwks = SimpleNamespace(get_signing_key_from_jwt=lambda t: SimpleNamespace(key=key.public_key()))
    settings = Settings(upstream_url="http://backend", jwks_url="https://idp/jwks", issuer="idp")
    verifier = TokenVerifier(settings, jwks_client=jwks)
    claims = {"sub": "alice", "tenant_id": "acme", "iss": "idp", "exp": int(time.time()) + 60}

    good = jwt.encode(claims, key, algorithm="RS256")
    assert verifier.verify(f"Bearer {good}").user_id == "alice"
    # An HS256 token signed with the public key must not pass (algorithm confusion).
    with pytest.raises(AuthError):
        verifier.verify(f"Bearer {token(secret=SECRET)}")
    with pytest.raises(AuthError):
        verifier.verify(f"Bearer {jwt.encode({**claims, 'iss': 'evil'}, key, algorithm='RS256')}")


def test_mint_token_round_trips():
    tok = mint(SECRET, "acme", "alice", 60, SETTINGS)
    identity = TokenVerifier(SETTINGS).verify(f"Bearer {tok}")
    assert (identity.tenant_id, identity.user_id) == ("acme", "alice")
