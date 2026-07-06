"""DB-backed build + verify of the LaborForgePostureCredential VC (loopback)."""

from __future__ import annotations

import json

import pytest

from modules.database import SessionLocal
from modules.federation.vc.posture_credential import (
    build_posture_credential,
    verify_posture_credential,
)
from modules.services.platform_instance_service import PlatformInstanceService


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def test_build_posture_credential_shape(db):
    vc = build_posture_credential(db, base_url="https://node.test")

    assert vc["@context"][0] == "https://www.w3.org/ns/credentials/v2"
    assert "LaborForgePostureCredential" in vc["type"]
    assert vc["issuer"] == "did:web:node.test"
    assert vc["credentialSubject"]["id"] == "did:web:node.test"
    assert "governanceAgents" in vc["credentialSubject"]
    assert vc["validFrom"] and vc["validUntil"]

    proof = vc["proof"]
    assert proof["cryptosuite"] == "eddsa-jcs-2022"
    assert proof["verificationMethod"] == "did:web:node.test#key-1"
    assert proof["proofValue"].startswith("z")


def test_posture_credential_verifies_against_instance_key(db):
    # Build, round-trip through JSON (simulate the wire), then verify as a peer.
    vc = json.loads(json.dumps(build_posture_credential(db, base_url="https://node.test")))

    identity = PlatformInstanceService(db).ensure_instance_identity()
    result = verify_posture_credential(
        vc,
        public_key=identity.public_key_b64,
        expected_issuer="did:web:node.test",
    )

    assert result.proof_valid, result.proof_error
    assert result.issuer_bound is True
    assert result.expired is False
    assert result.ok


def test_tampered_credential_fails(db):
    vc = build_posture_credential(db, base_url="https://node.test")
    # Any change to a signed field must break the proof.
    vc["credentialSubject"]["tampered"] = True

    identity = PlatformInstanceService(db).ensure_instance_identity()
    result = verify_posture_credential(vc, public_key=identity.public_key_b64)
    assert not result.proof_valid
    assert not result.ok
