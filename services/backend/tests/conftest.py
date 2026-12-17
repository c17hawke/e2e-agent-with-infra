"""Tests never depend on the developer's root .env (loaded by backend.config at import)."""

import pytest


@pytest.fixture(autouse=True)
def _clean_identity_env(monkeypatch):
    for name in (
        "TRUSTED_PROXY_SECRET",
        "DEFAULT_TENANT_ID",
        "DEFAULT_USER_ID",
        "PROVENANCE_PUBLIC_KEY",
    ):
        monkeypatch.delenv(name, raising=False)


class Signer:
    """A test Ed25519 keypair that builds provenance records the way the agent service does."""

    def __init__(self) -> None:
        import base64

        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

        self._key = Ed25519PrivateKey.generate()
        raw = self._key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.public_key_b64 = base64.b64encode(raw).decode()

    def record(self, answer: str, signed: bool = True, **overrides) -> dict:
        import base64
        import hashlib
        import json

        record = {
            "version": 1,
            "id": "0123456789abcdef0123456789abcdef",
            "sha256": hashlib.sha256(answer.encode("utf-8")).hexdigest(),
            "generator": "nimbus-assistant",
            "models": ["orchestrator-llm", "worker-llm"],
            "created_at": "2026-12-18T10:00:00Z",
            "context_id": "ctx-1",
            "trace_id": None,
            "digital_source_type": (
                "http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"
            ),
            "alg": "Ed25519" if signed else None,
            "kid": "test-key" if signed else None,
            "signature": None,
        }
        record.update(overrides)
        if signed:
            payload = {k: v for k, v in record.items() if k != "signature"}
            data = json.dumps(
                payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
            record["signature"] = base64.b64encode(self._key.sign(data)).decode()
        return record


@pytest.fixture
def signer() -> Signer:
    return Signer()
