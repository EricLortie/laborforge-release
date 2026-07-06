"""Agent DID documents + federatable-agent directory (tier 3)."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from modules.database import SessionLocal
from modules.models import Agent, Ecosystem
from modules.federation.identity.did_web import (
    agent_is_federatable,
    build_agent_did_document,
    build_agent_directory,
)


def test_agent_did_document_shape():
    doc = build_agent_did_document(base_url="https://node.test", slug="ethicist")
    assert doc["id"] == "did:web:node.test:agents:ethicist"
    assert doc["controller"] == "did:web:node.test"
    assert any(s["type"] == "A2AAgentCard" for s in doc["service"])


def test_federatable_filter():
    ok = SimpleNamespace(listed=True, is_active=True, access_level="public")
    inherit = SimpleNamespace(listed=True, is_active=True, access_level="inherit")
    assert agent_is_federatable(ok)
    assert agent_is_federatable(inherit)
    assert not agent_is_federatable(SimpleNamespace(listed=False, is_active=True, access_level="public"))
    assert not agent_is_federatable(SimpleNamespace(listed=True, is_active=True, access_level="private"))
    assert not agent_is_federatable(SimpleNamespace(listed=True, is_active=False, access_level="public"))


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def ecosystem(db):
    eco = Ecosystem(
        name=f"Dir-{uuid4().hex[:6]}", slug=f"dir-{uuid4().hex[:6]}",
        description="agent directory test eco", is_active=True, settings={},
    )
    db.add(eco)
    db.flush()
    return eco


def test_directory_lists_only_federatable_agents(db, ecosystem):
    fed = Agent(
        name="Fed One", slug=f"fed-{uuid4().hex[:8]}", ecosystem_id=ecosystem.id,
        persona="t", enabled=True, listed=True, access_level="public", consent_required=False,
    )
    hidden = Agent(
        name="Hidden One", slug=f"hid-{uuid4().hex[:8]}", ecosystem_id=ecosystem.id,
        persona="t", enabled=True, listed=False, access_level="public", consent_required=False,
    )
    db.add_all([fed, hidden])
    db.flush()

    directory = build_agent_directory(db, base_url="https://node.test")
    slugs = {a["slug"] for a in directory["agents"]}
    assert fed.slug in slugs
    assert hidden.slug not in slugs

    entry = next(a for a in directory["agents"] if a["slug"] == fed.slug)
    assert entry["did"] == f"did:web:node.test:agents:{fed.slug}"
    assert entry["did_url"] == f"https://node.test/agents/{fed.slug}/did.json"
    assert entry["a2a_card_url"] == "https://node.test/.well-known/agent.json"
