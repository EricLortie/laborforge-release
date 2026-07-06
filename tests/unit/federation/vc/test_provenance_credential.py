"""DB-backed build + verify of the per-agent provenance VC (loopback)."""

from __future__ import annotations

import json

import pytest

from modules.database import SessionLocal
from modules.federation.posture._paths import PACKAGES_DIR, PLATFORM_PUBLIC_KEY_PATH
from modules.federation.vc.provenance_credential import (
    build_provenance_credential,
    verify_provenance_credential,
)
from modules.services.platform_instance_service import PlatformInstanceService

pytestmark = pytest.mark.skipif(
    not (PACKAGES_DIR.exists() and PLATFORM_PUBLIC_KEY_PATH.exists()),
    reason="requires on-disk agent packages and platform public key",
)


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def test_build_provenance_credential_shape(db):
    vc = build_provenance_credential(db, base_url="https://node.test", slug="ethicist")
    assert vc is not None

    assert "LaborForgeAgentProvenanceCredential" in vc["type"]
    assert vc["issuer"] == "did:web:node.test"
    subj = vc["credentialSubject"]
    assert subj["id"] == "did:web:node.test:agents:ethicist"

    att = subj["attestation"]
    assert att["_type"] == "https://in-toto.io/Statement/v1"
    assert att["subject"][0]["name"] == "agents/ethicist"
    assert att["subject"][0]["digest"]["sha256"]
    assert att["predicateType"] == "https://laborforge.io/provenance/agent/v1"

    # The full signed manifest is embedded as re-verifiable evidence.
    assert isinstance(subj["manifest"], dict) and subj["manifest"].get("signature")
    assert vc["proof"]["cryptosuite"] == "eddsa-jcs-2022"


def test_provenance_credential_verifies(db):
    vc = json.loads(json.dumps(build_provenance_credential(db, base_url="https://node.test", slug="ethicist")))
    identity = PlatformInstanceService(db).ensure_instance_identity()

    result = verify_provenance_credential(vc, public_key=identity.public_key_b64)

    assert result.proof_valid, result.proof_error
    assert result.manifest_provenance_verified, result.provenance_error
    assert result.subject_digest_ok is True
    # No pinned release root in this env → integrity-only, reported honestly.
    assert result.root_pinned is False
    assert result.ok


def test_unknown_agent_returns_none(db):
    assert build_provenance_credential(db, base_url="https://node.test", slug="not-a-real-agent-xyz") is None


def test_tampered_provenance_fails(db):
    vc = build_provenance_credential(db, base_url="https://node.test", slug="ethicist")
    vc["credentialSubject"]["attestation"]["predicate"]["packageId"] = "forged"

    identity = PlatformInstanceService(db).ensure_instance_identity()
    result = verify_provenance_credential(vc, public_key=identity.public_key_b64)
    assert not result.proof_valid
    assert not result.ok
