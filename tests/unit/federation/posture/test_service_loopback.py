"""DB-backed loopback: build the local posture document and verify it exactly
as a federation peer would, against this node's own identity.

This is the single-env proof of the whole contract. When a second instance
exists, ``PostureService.fetch_and_verify_remote`` runs the same verification
against the real peer with no code change.

Uses ``flush`` (not ``commit``) for test rows so nothing is persisted to the
dev database, and ensures the instance identity exists *before* adding test
rows so identity bootstrap can't accidentally commit them.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from modules.database import SessionLocal
from modules.models import Agent, Ecosystem
from modules.federation.posture.schema import FACET_GOVERNANCE_AGENTS
from modules.federation.posture.service import PostureService
from modules.services.platform_instance_service import PlatformInstanceService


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
        name=f"Post-{uuid4().hex[:6]}",
        slug=f"post-{uuid4().hex[:6]}",
        description="posture loopback test eco",
        is_active=True,
        settings={},
    )
    db.add(eco)
    db.flush()
    return eco


def _make_governance_agent(db, eco, *, enabled=True, capabilities=None, tags=None):
    agent = Agent(
        name="Loopback Ethics",
        slug=f"loopback-ethics-{uuid4().hex[:8]}",
        ecosystem_id=eco.id,
        persona="posture loopback fixture",
        enabled=enabled,
        capabilities=capabilities if capabilities is not None else ["ethics"],
        tags=tags or [],
        is_platform_agent=True,
        consent_required=False,
    )
    db.add(agent)
    db.flush()
    return agent


def _governance_facet(document):
    return next(
        f for f in document["facets"] if f["type"] == FACET_GOVERNANCE_AGENTS
    )


def test_build_local_enumerates_governance_agent(db, ecosystem):
    PlatformInstanceService(db).ensure_instance_identity()  # before test rows
    agent = _make_governance_agent(db, ecosystem, capabilities=["ethics"])

    document = PostureService(db).build_local(base_url="http://test.local")

    facet = _governance_facet(document)
    mine = next(a for a in facet["data"]["agents"] if a["slug"] == agent.slug)
    assert "ethics_oversight" in mine["roles"]
    assert mine["active"] is True
    assert mine["default_branch"] is True
    assert mine["is_platform_agent"] is True
    # Random test slug has no canonical on-disk package → provenance not found,
    # which is exactly the honest signal we want for a non-seed agent.
    assert mine["provenance"]["found"] is False


def test_disabled_agent_reported_inactive(db, ecosystem):
    PlatformInstanceService(db).ensure_instance_identity()
    agent = _make_governance_agent(db, ecosystem, enabled=False, capabilities=["ethics"])

    document = PostureService(db).build_local(base_url="http://test.local")
    facet = _governance_facet(document)
    mine = next(a for a in facet["data"]["agents"] if a["slug"] == agent.slug)
    assert mine["active"] is False


def test_self_test_loopback_passes(db, ecosystem):
    PlatformInstanceService(db).ensure_instance_identity()
    _make_governance_agent(db, ecosystem, capabilities=["ethics"])

    report = PostureService(db).self_test(base_url="http://test.local")

    assert report["ok"] is True
    verification = report["verification"]
    assert verification["signature_valid"] is True
    assert verification["identity_bound"] is True
    # The document advertised at least one governance agent and every facet
    # was structurally verified.
    assert all(f["ok"] for f in verification["facets"])
    assert verification["governance_agents"]["total"] >= 1
    # Dev has no pinned release root key → provenance is integrity-only and the
    # document says so honestly (trust model B not yet provisioned here).
    assert verification["governance_agents"]["root_pinned"] is False
