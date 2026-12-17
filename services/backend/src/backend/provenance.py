"""AI provenance records from the agent service, and their verification.

The agent attaches a record to its "answer" artifact (metadata ``provenance``). It holds the
SHA-256 of the answer text and, when the agent has a signing key, an Ed25519 signature over the
canonical JSON of every other field::

    json.dumps({k: v for k, v in record.items() if k != "signature"},
               sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

The backend checks it with ``PROVENANCE_PUBLIC_KEY`` (base64 of the raw 32-byte Ed25519 key).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Any, Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

IPTC_TRAINED_ALGORITHMIC_MEDIA = (
    "http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"
)
GENERATOR = "nimbus-assistant"

VerifyStatus = Literal["verified", "unsigned", "no_key", "invalid"]


class Provenance(BaseModel):
    """The agent's provenance record for one answer (field names match the signed JSON)."""

    # Unknown fields are kept: they are part of the signed bytes.
    model_config = ConfigDict(extra="allow")

    version: int = 1
    id: str = Field(min_length=1, max_length=128)
    sha256: str = Field(min_length=64, max_length=64)
    generator: str = GENERATOR
    models: list[str] = Field(default_factory=list)
    created_at: str
    context_id: str | None = None
    trace_id: str | None = None
    digital_source_type: str = IPTC_TRAINED_ALGORITHMIC_MEDIA
    alg: str | None = None
    kid: str | None = None
    signature: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _whole_floats_to_int(cls, data: Any) -> Any:
        """A2A metadata is a protobuf Struct, where every number is a double: ``version`` 1
        arrives as 1.0. The agent signed the int, so turn whole-number floats back into ints
        (top level) before the canonical JSON is rebuilt."""
        if isinstance(data, dict):
            return {
                k: int(v) if isinstance(v, float) and v.is_integer() else v for k, v in data.items()
            }
        return data

    def canonical_bytes(self) -> bytes:
        """The bytes the agent signed: every field except ``signature``, canonical JSON."""
        payload = self.model_dump(mode="json", exclude={"signature"})
        return json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")


@dataclass(frozen=True)
class VerifyResult:
    status: VerifyStatus
    reason: str = ""

    @property
    def ok(self) -> bool:
        return self.status != "invalid"


def parse_provenance(metadata: dict[str, Any] | None) -> Provenance | None:
    """The record in an artifact's metadata, or None (older agent, or a malformed record)."""
    record = (metadata or {}).get("provenance")
    if not isinstance(record, dict):
        return None
    try:
        return Provenance.model_validate(record)
    except ValidationError:
        return None


def answer_sha256(answer: str) -> str:
    return hashlib.sha256(answer.encode("utf-8")).hexdigest()


def load_public_key(public_key_b64: str | None) -> Ed25519PublicKey | None:
    """Parse ``PROVENANCE_PUBLIC_KEY``; raises ValueError when it is set but not a valid key."""
    if not public_key_b64:
        return None
    try:
        raw = base64.b64decode(public_key_b64.strip(), validate=True)
    except (binascii.Error, ValueError) as e:
        raise ValueError("PROVENANCE_PUBLIC_KEY is not valid base64") from e
    if len(raw) != 32:
        raise ValueError("PROVENANCE_PUBLIC_KEY must be a raw 32-byte Ed25519 public key")
    return Ed25519PublicKey.from_public_bytes(raw)


def verify(record: Provenance, answer: str, public_key_b64: str | None) -> VerifyResult:
    """Check ``record`` against ``answer``.

    - ``invalid``: the answer's hash differs, or the signature does not verify.
    - ``unsigned``: the hash matches but the agent did not sign the record.
    - ``no_key``: signed, but the backend has no ``PROVENANCE_PUBLIC_KEY`` to check it.
    - ``verified``: hash and signature both check out.
    """
    if not hmac.compare_digest(answer_sha256(answer), record.sha256.lower()):
        return VerifyResult("invalid", "answer does not match the provenance hash")
    if not record.signature:
        return VerifyResult("unsigned")
    if record.alg != "Ed25519":
        return VerifyResult("invalid", f"unsupported signature algorithm {record.alg!r}")
    try:
        key = load_public_key(public_key_b64)
    except ValueError as e:
        return VerifyResult("no_key", str(e))
    if key is None:
        return VerifyResult("no_key")
    try:
        signature = base64.b64decode(record.signature, validate=True)
        key.verify(signature, record.canonical_bytes())
    except (binascii.Error, ValueError, InvalidSignature):
        return VerifyResult("invalid", "bad signature")
    return VerifyResult("verified")
