"""Role-agent fallback resolver tests.

`AgentService.resolve_role_agent` is the router that lets a single-agent
ecosystem (the "solo agent" profile) absorb every specialist role. The
load-bearing guarantees, asserted here against the schema-isolated test DB:

  - an ecosystem-local agent with the requested slug wins (step 1);
  - when no agent carries the role slug, resolution falls back to the
    ecosystem's primary agent (step 3) — this is what routes summariser /
    guard / auditor work up to the one agent on a solo install;
  - `fallback_to_primary=False` preserves the historic fail-closed (`None`)
    behaviour for callers that want it;
  - `require_enabled=True` skips disabled rows.

These deliberately use globally-unique slugs (Agent.slug is unique) and a
target-ecosystem primary so the assertions don't depend on a real seeded
"admin" ecosystem being present.

Run:
    docker exec laborforge-dev-api-1 pytest tests/unit/test_role_agent_fallback.py -v
"""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from typing import Iterator

import pytest
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.models import Agent, Ecosystem
from modules.services.entity_management.agent_service import AgentService


def _unique(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _agent(db: Session, *, ecosystem_id: int, slug: str, enabled: bool = True) -> Agent:
    agent = Agent(
        name=slug,
        slug=slug,
        email=f"{uuid.uuid4().hex[:8]}@role-fallback-test.local",
        ecosystem_id=ecosystem_id,
        is_platform_agent=False,
        enabled=enabled,
    )
    db.add(agent)
    db.flush()
    return agent


@contextmanager
def _solo_world(db: Session) -> Iterator[dict]:
    """A single ecosystem whose primary agent is the only conversational
    agent — the shape the solo profile produces."""
    created: list[object] = []

    eco = Ecosystem(
        name=_unique("Solo Test"),
        slug=_unique("solo-test"),
        description="ephemeral solo ecosystem for role-fallback tests",
        is_active=True,
    )
    db.add(eco)
    db.flush()
    created.append(eco)

    primary = _agent(db, ecosystem_id=eco.id, slug=_unique("solo-primary"))
    created.append(primary)
    eco.primary_agent_id = primary.id

    db.commit()
    try:
        yield {"ecosystem": eco, "primary": primary, "created": created}
    finally:
        for obj in reversed(created):
            try:
                db.delete(obj)
            except Exception:
                pass
        try:
            db.commit()
        except Exception:
            db.rollback()


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


class TestRoleAgentFallback:
    def test_local_role_agent_wins(self, db):
        """Step 1: an ecosystem-local agent carrying the role slug is returned
        directly, no fallback."""
        with _solo_world(db) as w:
            eco = w["ecosystem"]
            role_slug = _unique("summarizer")
            local = _agent(db, ecosystem_id=eco.id, slug=role_slug)
            w["created"].append(local)
            db.commit()

            svc = AgentService(db, ecosystem_id=eco.id)
            resolved = svc.resolve_role_agent(role_slug)
            assert resolved is not None
            assert resolved.id == local.id

    def test_missing_role_falls_back_to_primary(self, db):
        """Step 3: with no agent for the role anywhere, resolution lands on the
        ecosystem's primary agent. This is the solo-profile behaviour."""
        with _solo_world(db) as w:
            eco = w["ecosystem"]
            svc = AgentService(db, ecosystem_id=eco.id)
            resolved = svc.resolve_role_agent(_unique("nonexistent-role"))
            assert resolved is not None
            assert resolved.id == w["primary"].id

    def test_fallback_disabled_returns_none(self, db):
        """fallback_to_primary=False preserves fail-closed behaviour."""
        with _solo_world(db) as w:
            eco = w["ecosystem"]
            svc = AgentService(db, ecosystem_id=eco.id)
            resolved = svc.resolve_role_agent(
                _unique("nonexistent-role"),
                fallback_to_primary=False,
                include_system=False,
            )
            assert resolved is None

    def test_require_enabled_skips_disabled_local(self, db):
        """require_enabled=True hides a disabled local role agent; without it the
        disabled row is still returned."""
        with _solo_world(db) as w:
            eco = w["ecosystem"]
            role_slug = _unique("guard")
            disabled = _agent(db, ecosystem_id=eco.id, slug=role_slug, enabled=False)
            w["created"].append(disabled)
            db.commit()

            svc = AgentService(db, ecosystem_id=eco.id)

            # enabled-only + no fallback -> the disabled row is skipped
            assert (
                svc.resolve_role_agent(
                    role_slug,
                    require_enabled=True,
                    include_system=False,
                    fallback_to_primary=False,
                )
                is None
            )

            # without require_enabled the disabled row resolves
            resolved = svc.resolve_role_agent(
                role_slug,
                require_enabled=False,
                include_system=False,
                fallback_to_primary=False,
            )
            assert resolved is not None
            assert resolved.id == disabled.id
