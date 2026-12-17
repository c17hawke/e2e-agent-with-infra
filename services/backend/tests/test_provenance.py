"""Provenance verification: hash, Ed25519 signature, key handling."""

from __future__ import annotations

import base64

from backend.provenance import Provenance, load_public_key, verify

ANSWER = "Ünïcode answer — with “quotes”."


def test_verified(signer):
    record = Provenance.model_validate(signer.record(ANSWER))
    assert verify(record, ANSWER, signer.public_key_b64).status == "verified"


def test_hash_mismatch_is_invalid_even_without_a_key(signer):
    record = Provenance.model_validate(signer.record(ANSWER, signed=False))
    assert verify(record, ANSWER + "!", None).status == "invalid"


def test_unsigned_and_no_key(signer):
    unsigned = Provenance.model_validate(signer.record(ANSWER, signed=False))
    assert verify(unsigned, ANSWER, signer.public_key_b64).status == "unsigned"
    signed = Provenance.model_validate(signer.record(ANSWER))
    assert verify(signed, ANSWER, None).status == "no_key"
    assert verify(signed, ANSWER, "not base64!").status == "no_key"


def test_bad_signature_is_invalid(signer):
    record = signer.record(ANSWER)
    other = type(signer)()
    assert verify(Provenance.model_validate(record), ANSWER, other.public_key_b64).status == (
        "invalid"
    )
    tampered = Provenance.model_validate({**record, "context_id": "other"})
    assert verify(tampered, ANSWER, signer.public_key_b64).status == "invalid"
    garbage = Provenance.model_validate({**record, "signature": "%%%"})
    assert verify(garbage, ANSWER, signer.public_key_b64).status == "invalid"
    wrong_alg = Provenance.model_validate({**record, "alg": "RS256"})
    assert verify(wrong_alg, ANSWER, signer.public_key_b64).status == "invalid"


def test_extra_fields_are_part_of_the_signed_bytes(signer):
    record = signer.record(ANSWER, extra_field="kept")
    parsed = Provenance.model_validate(record)
    assert verify(parsed, ANSWER, signer.public_key_b64).status == "verified"


def test_load_public_key_rejects_wrong_length():
    import pytest

    assert load_public_key(None) is None
    with pytest.raises(ValueError):
        load_public_key(base64.b64encode(b"short").decode())


def test_signed_record_verifies_after_struct_round_trip(signer):
    """version=1 was signed; after Struct/MessageToDict it is 1.0 and must still verify."""
    from google.protobuf.json_format import MessageToDict
    from google.protobuf.struct_pb2 import Struct

    record = signer.record(ANSWER, retries=2)
    struct = Struct()
    struct.update({"provenance": record})
    received = MessageToDict(struct)["provenance"]
    assert received["version"] == 1.0 and isinstance(received["version"], float)
    parsed = Provenance.model_validate(received)
    assert parsed.version == 1 and parsed.model_dump()["retries"] == 2
    assert verify(parsed, ANSWER, signer.public_key_b64).status == "verified"
