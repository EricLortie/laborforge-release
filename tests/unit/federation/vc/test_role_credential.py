"""User did:web + role credential (individual tier, lean)."""

from __future__ import annotations

import json
from uuid import uuid4

import pytest

from modules.database import SessionLocal
from modules.federation.identity.did_web import build_user_did_document, user_did
from modules.federation.vc.role_credential import (
    build_user_role_credential,
    verify_user_role_credential,
)
from modules.models import Ecosystem, User, UserEcosystemMembership
from modules.services.platform_instance_service import PlatformInstanceService


def test_user_did_document_shape():
    doc = build_user_did_document(base_url="https://node.test", user_id=42)
    assert doc["id"] == "did:web:node.test:users:42"
    assert doc["controller"] == "did:web:node.test"
    assert doc["assertionMethod"] == ["did:web:node.test#key-1"]
    assert user_did("https://node.test", 42) == "did:web:node.test:users:42"


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def membership(db):
    eco = Ecosystem(
        name=f"Role-{uuid4().hex[:6]}", slug=f"role-{uuid4().hex[:6]}",
        description="role credential test eco", is_active=True, settings={},
    )
    db.add(eco)
    db.flush()
    user = User(email=f"u-{uuid4().hex[:8]}@test.local", username=f"u-{uuid4().hex[:8]}")
    db.add(user)
    db.flush()
    db.add(UserEcosystemMembership(user_id=user.id, ecosystem_id=eco.id, role="admin"))
    db.flush()
    return user, eco


def test_build_and_verify_role_credential(db, membership):
    user, eco = membership
    vc = build_user_role_credential(
        db, base_url="https://node.test", user_id=user.id, ecosystem_id=eco.id
    )
    assert vc is not None
    assert "LaborForgeRoleCredential" in vc["type"]
    assert vc["issuer"] == "did:web:node.test"

    subj = vc["credentialSubject"]
    assert subj["id"] == f"did:web:node.test:users:{user.id}"
    assert subj["role"] == "admin"
    assert subj["ecosystem"] == eco.slug

    wire = json.loads(json.dumps(vc))
    identity = PlatformInstanceService(db).ensure_instance_identity()
    result = verify_user_role_credential(
        wire, public_key=identity.public_key_b64, expected_issuer="did:web:node.test"
    )
    assert result.proof_valid, result.proof_error
    assert result.issuer_bound is True
    assert result.expired is False
    assert result.role == "admin"
    assert result.ok


def test_no_membership_returns_none(db, membership):
    user, _ = membership
    other = Ecosystem(
        name=f"Other-{uuid4().hex[:6]}", slug=f"other-{uuid4().hex[:6]}",
        is_active=True, settings={},
    )
    db.add(other)
    db.flush()
    assert build_user_role_credential(
        db, base_url="https://node.test", user_id=user.id, ecosystem_id=other.id
    ) is None


def test_tampered_role_credential_fails(db, membership):
    user, eco = membership
    vc = build_user_role_credential(
        db, base_url="https://node.test", user_id=user.id, ecosystem_id=eco.id
    )
    vc["credentialSubject"]["role"] = "superadmin"  # privilege-escalation attempt

    identity = PlatformInstanceService(db).ensure_instance_identity()
    result = verify_user_role_credential(vc, public_key=identity.public_key_b64)
    assert not result.proof_valid
    assert not result.ok
