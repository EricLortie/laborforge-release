"""did:web identifiers and the instance DID document."""

from __future__ import annotations

import pytest

from modules.database import SessionLocal
from modules.federation.doc_signing import b64decode
from modules.federation.identity.did_web import (
    agent_did,
    build_instance_did_document,
    instance_did,
)
from modules.federation.identity.multikey import decode_ed25519_multikey
from modules.services.platform_instance_service import PlatformInstanceService


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://node.example.org", "did:web:node.example.org"),
        ("http://laborforge.local", "did:web:laborforge.local"),
        ("https://localhost:17000", "did:web:localhost%3A17000"),
        ("https://host.example/base", "did:web:host.example:base"),
    ],
)
def test_instance_did_encoding(url, expected):
    assert instance_did(url) == expected


def test_agent_did():
    assert agent_did("https://node.example.org", "ethicist") == \
        "did:web:node.example.org:agents:ethicist"


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def test_build_instance_did_document(db):
    base_url = "https://node.test"
    doc = build_instance_did_document(db, base_url=base_url)

    assert doc["id"] == "did:web:node.test"
    assert doc["@context"][0] == "https://www.w3.org/ns/did/v1"

    vm = doc["verificationMethod"][0]
    assert vm["type"] == "Multikey"
    assert vm["id"] == "did:web:node.test#key-1"
    assert vm["controller"] == "did:web:node.test"
    assert doc["assertionMethod"] == ["did:web:node.test#key-1"]

    # The published Multikey must decode to the instance's actual Ed25519 key.
    identity = PlatformInstanceService(db).ensure_instance_identity()
    assert decode_ed25519_multikey(vm["publicKeyMultibase"]) == b64decode(identity.public_key_b64)

    # Service endpoints are anchored at the base URL.
    service_types = {s["type"] for s in doc["service"]}
    assert {"NodeInfo", "LaborForgePosture", "A2A"}.issubset(service_types)
    assert all(s["serviceEndpoint"].startswith(base_url) for s in doc["service"])
