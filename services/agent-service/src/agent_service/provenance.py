"""Signed provenance records for agent answers (Ed25519).

Each answer artifact carries a record that says it is AI-generated, which hash of the text it
covers, and (when a key is configured) an Ed25519 signature over the record. The backend
verifies it with the public key. Contract (the backend implements the same):

- ``sha256`` is the hex SHA-256 of the answer text, UTF-8 encoded;
- the signed bytes are the record without ``signature``, as
  ``json.dumps(..., sort_keys=True, separators=(",", ":"), ensure_ascii=False)`` in UTF-8;
- ``signature`` is the standard (padded) base64 of the 64-byte Ed25519 signature.

Keys: ``PROVENANCE_SIGNING_KEY`` is the base64 of the raw 32-byte Ed25519 private key (seed),
``PROVENANCE_KEY_ID`` names it (default ``k1``). Without a key (or with an invalid one) records
are unsigned (``alg`` / ``kid`` / ``signature`` are None) and a warning is logged once: signing
never fails a request. ``uv run provenance-keygen`` makes a key pair.

The record holds no user data: only ids, a hash and model aliases.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

logger = logging.getLogger(__name__)

VERSION = 1
GENERATOR = "nimbus-assistant"
MODELS = ["orchestrator-llm", "worker-llm"]
DIGITAL_SOURCE_TYPE = "http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"
ALG = "Ed25519"
DEFAULT_KEY_ID = "k1"

_warned = False


def _warn_once(message: str) -> None:
    global _warned
    if not _warned:
        _warned = True
        logger.warning(message)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def signed_bytes(record: dict[str, Any]) -> bytes:
    """The canonical bytes the signature covers: every field except ``signature``."""
    unsigned = {k: v for k, v in record.items() if k != "signature"}
    return json.dumps(unsigned, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class ProvenanceSigner:
    """Builds (and, with a key, signs) provenance records. ``key=None`` = unsigned records."""

    def __init__(self, key: Ed25519PrivateKey | None = None, key_id: str = DEFAULT_KEY_ID):
        self._key = key
        self.key_id = key_id

    @property
    def signs(self) -> bool:
        return self._key is not None

    @classmethod
    def from_env(cls) -> ProvenanceSigner:
        """From ``PROVENANCE_SIGNING_KEY`` / ``PROVENANCE_KEY_ID``; unsigned when unset/invalid."""
        from agent_service.config import _env  # loads the repo-root .env for local runs

        raw = _env("PROVENANCE_SIGNING_KEY")
        key_id = _env("PROVENANCE_KEY_ID") or DEFAULT_KEY_ID
        if not raw:
            _warn_once("PROVENANCE_SIGNING_KEY is not set: answer provenance records are unsigned")
            return cls(None, key_id)
        try:
            seed = base64.b64decode(raw, validate=True)
            key = Ed25519PrivateKey.from_private_bytes(seed)  # ValueError unless 32 bytes
        except (binascii.Error, ValueError):
            _warn_once(
                "PROVENANCE_SIGNING_KEY is not a base64 32-byte Ed25519 key: "
                "answer provenance records are unsigned"
            )
            return cls(None, key_id)
        return cls(key, key_id)

    def record(
        self, answer: str, *, context_id: str, trace_id: str | None = None
    ) -> dict[str, Any]:
        """The provenance record for ``answer`` (the exact text sent to the client)."""
        record: dict[str, Any] = {
            "version": VERSION,
            "id": uuid.uuid4().hex,
            "sha256": sha256_hex(answer),
            "generator": GENERATOR,
            "models": list(MODELS),
            "created_at": _utc_now(),
            "context_id": context_id,
            "trace_id": trace_id,
            "digital_source_type": DIGITAL_SOURCE_TYPE,
            "alg": ALG if self._key is not None else None,
            "kid": self.key_id if self._key is not None else None,
            "signature": None,
        }
        if self._key is not None:
            try:
                signature = self._key.sign(signed_bytes(record))
                record["signature"] = base64.b64encode(signature).decode("ascii")
            except Exception:  # never fail a request over provenance
                logger.warning("Could not sign the provenance record", exc_info=True)
                record["alg"] = record["kid"] = None
        return record


def _normalize(record: dict[str, Any]) -> dict[str, Any]:
    """Undo the protobuf ``Struct`` round trip (A2A metadata), which turns every number into a
    float: ``version`` 1 arrives as 1.0 and would change the signed bytes."""
    return {k: int(v) if isinstance(v, float) and v.is_integer() else v for k, v in record.items()}


def verify(record: dict[str, Any], answer: str, public_key_b64: str) -> bool:
    """True if ``record`` is signed by ``public_key_b64`` and covers exactly ``answer``."""
    try:
        record = _normalize(dict(record))
        if record.get("alg") != ALG or not record.get("signature"):
            return False
        if record.get("sha256") != sha256_hex(answer):
            return False
        public_key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64))
        public_key.verify(base64.b64decode(record["signature"]), signed_bytes(record))
        return True
    except (InvalidSignature, binascii.Error, ValueError, TypeError):
        return False


def generate_keypair() -> tuple[str, str]:
    """A new (private seed, public key) pair, each the base64 of 32 raw bytes."""
    key = Ed25519PrivateKey.generate()
    seed = key.private_bytes_raw()
    public = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return base64.b64encode(seed).decode("ascii"), base64.b64encode(public).decode("ascii")


def main() -> None:
    """``uv run provenance-keygen``: print a new key pair as ``.env`` lines."""
    private, public = generate_keypair()
    print(f"PROVENANCE_SIGNING_KEY={private}")
    print(f"PROVENANCE_PUBLIC_KEY={public}")
    print(f"PROVENANCE_KEY_ID={DEFAULT_KEY_ID}")
