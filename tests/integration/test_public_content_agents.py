"""Integration tests for GET /api/public/content/{id}/agents.

The endpoint returns the ordered list of agents that should appear in the
"chat about this content" picker on the content view sidebar. Replaces a
4-query waterfall on the frontend; tests cover the ranking, dedup, and
visibility behaviors that the frontend used to enforce.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from modules.api.public.content import _collect_relevant_agents_for_content
from modules.database import SessionLocal
from modules.models import Agent, Content, Ecosystem
from modules.permissions.access_policy import AccessPolicyChecker
from runtime.api import app


# ---------------------------------------------------------------------------
# Fixtures — each fixture cleans up after itself via the explicit teardown
# in the surrounding integration_db fixture. We don't rely on a global
# rollback because the test session shares a real Postgres against which
# the application code expects committed rows.
# ---------------------------------------------------------------------------


@pytest.fixture
def integration_db():
    """Yields a DB session and tracks rows for cleanup."""
    db = SessionLocal()
    created: dict[str, list[int]] = {
        "content": [],
        "agent": [],
        "ecosystem": [],
    }
    try:
        yield db, created
    finally:
        # Reverse-order delete so FK constraints don't bite. Content
        # first (no FK targets created here), then ecosystems must have
        # their primary_agent_id nulled out before we can delete the
        # agents they reference (ecosystems_primary_agent_id_fkey).
        for cid in created["content"]:
            row = db.query(Content).filter(Content.id == cid).first()
            if row:
                db.delete(row)
        db.commit()
        for eid in created["ecosystem"]:
            row = db.query(Ecosystem).filter(Ecosystem.id == eid).first()
            if row and row.primary_agent_id:
                row.primary_agent_id = None
        db.commit()
        for aid in created["agent"]:
            row = db.query(Agent).filter(Agent.id == aid).first()
            if row:
                db.delete(row)
        db.commit()
        for eid in created["ecosystem"]:
            row = db.query(Ecosystem).filter(Ecosystem.id == eid).first()
            if row:
                db.delete(row)
        db.commit()
        db.close()


def _make_ecosystem(db: Session, created: dict, *, slug_suffix: str) -> Ecosystem:
    suffix = f"{slug_suffix}-{uuid.uuid4().hex[:8]}"
    eco = Ecosystem(
        name=f"Content Agents Test {suffix}",
        slug=f"content-agents-test-{suffix}",
        description="ranking endpoint integration test",
        access_level="public",
        listed=True,
        is_active=True,
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    created["ecosystem"].append(eco.id)
    return eco


def _make_agent(
    db: Session,
    created: dict,
    *,
    ecosystem_id: int,
    name: str,
    slug: str,
    chat_policy: str = "open",
) -> Agent:
    suffix = uuid.uuid4().hex[:8]
    agent = Agent(
        name=name,
        slug=f"{slug}-{suffix}",
        ecosystem_id=ecosystem_id,
        provider=None,
        model=None,
        persona=f"persona for {name}",
        access_level="public",
        chat_policy=chat_policy,
        listed=True,
        is_active=True,
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    created["agent"].append(agent.id)
    return agent


def _make_content(
    db: Session,
    created: dict,
    *,
    ecosystem_id: int,
    filename: str = "test-doc.md",
    created_by_agent_id: int | None = None,
) -> Content:
    suffix = uuid.uuid4().hex[:8]
    content = Content(
        filename=filename,
        path=f"test/{suffix}/{filename}",
        ecosystem_id=ecosystem_id,
        category="document",
        slug=f"test-doc-{suffix}",
        uploaded_at=None,
        is_private=False,
        access_level="public",
        created_by_agent_id=created_by_agent_id,
    )
    db.add(content)
    db.commit()
    db.refresh(content)
    created["content"].append(content.id)
    return content


# ---------------------------------------------------------------------------
# Helper-level unit tests — exercises the ranking logic without going
# through the FastAPI dependency chain.
# ---------------------------------------------------------------------------


class TestCollectRelevantAgentsForContent:
    """Helper-level tests.

    The endpoint's admin slot resolves the platform-wide agent with
    `slug == "admin"`. The dev DB has this row seeded already, so these
    tests assert role progression rather than exact agent IDs — the
    admin slot is filled by the real platform agent and we let it.
    """

    def test_three_roles_returned_in_author_primary_admin_order(
        self, integration_db
    ):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="three-distinct")

        author = _make_agent(
            db, created, ecosystem_id=eco.id, name="Author", slug="author"
        )
        primary = _make_agent(
            db, created, ecosystem_id=eco.id, name="Primary", slug="primary"
        )
        eco.primary_agent_id = primary.id
        db.commit()

        content = _make_content(
            db, created, ecosystem_id=eco.id, created_by_agent_id=author.id
        )

        checker = AccessPolicyChecker(db)
        results = _collect_relevant_agents_for_content(
            content=content,
            ecosystem=eco,
            db=db,
            checker=checker,
            viewer=None,
            ip_address=None,
        )

        roles = [r["role"] for r in results]
        # Author and primary should be there in order; admin slot only
        # if the platform has seeded the admin agent (it does in dev,
        # so we require all three).
        assert roles == ["author", "primary", "admin"]
        # Author and primary slots should match our fixtures exactly.
        assert results[0]["agent"]["id"] == author.id
        assert results[1]["agent"]["id"] == primary.id
        # Admin slot is whichever agent has slug="admin" — verify the
        # slug rather than the id so this isn't seed-data-coupled.
        assert results[2]["agent"]["slug"] == "admin"

    def test_author_same_as_primary_dedups_with_author_role_kept(
        self, integration_db
    ):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="dedup")

        shared = _make_agent(
            db, created, ecosystem_id=eco.id, name="Shared", slug="shared"
        )
        eco.primary_agent_id = shared.id
        db.commit()

        content = _make_content(
            db, created, ecosystem_id=eco.id, created_by_agent_id=shared.id
        )

        checker = AccessPolicyChecker(db)
        results = _collect_relevant_agents_for_content(
            content=content,
            ecosystem=eco,
            db=db,
            checker=checker,
            viewer=None,
            ip_address=None,
        )

        # `shared` appears once with role=author (higher priority);
        # admin follows. No second `primary` entry.
        roles = [r["role"] for r in results]
        assert roles == ["author", "admin"]
        assert results[0]["agent"]["id"] == shared.id

    def test_no_primary_configured_skips_primary_slot(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="no-primary")
        # Do NOT set ecosystem.primary_agent_id.

        author = _make_agent(
            db, created, ecosystem_id=eco.id, name="Author", slug="author"
        )

        content = _make_content(
            db, created, ecosystem_id=eco.id, created_by_agent_id=author.id
        )

        checker = AccessPolicyChecker(db)
        results = _collect_relevant_agents_for_content(
            content=content,
            ecosystem=eco,
            db=db,
            checker=checker,
            viewer=None,
            ip_address=None,
        )

        assert [r["role"] for r in results] == ["author", "admin"]

    def test_orphan_content_with_no_author_skips_author_slot(
        self, integration_db
    ):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="orphan")

        primary = _make_agent(
            db, created, ecosystem_id=eco.id, name="Primary", slug="primary"
        )
        eco.primary_agent_id = primary.id
        db.commit()

        # No created_by_agent_id and no legacy agent_id — orphaned content.
        content = _make_content(db, created, ecosystem_id=eco.id)

        checker = AccessPolicyChecker(db)
        results = _collect_relevant_agents_for_content(
            content=content,
            ecosystem=eco,
            db=db,
            checker=checker,
            viewer=None,
            ip_address=None,
        )

        assert [r["role"] for r in results] == ["primary", "admin"]


# ---------------------------------------------------------------------------
# Endpoint smoke test — full FastAPI request through the route, asserts
# response shape matches what the frontend will consume.
# ---------------------------------------------------------------------------


class TestPublicContentAgentsEndpoint:
    @pytest.fixture
    def client(self):
        return TestClient(app)

    def test_returns_canonical_payload_with_ordered_results(
        self, client, integration_db
    ):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="endpoint-smoke")
        author = _make_agent(
            db, created, ecosystem_id=eco.id, name="Author", slug="author"
        )
        primary = _make_agent(
            db, created, ecosystem_id=eco.id, name="Primary", slug="primary"
        )
        eco.primary_agent_id = primary.id
        db.commit()
        admin = _make_agent(
            db, created, ecosystem_id=eco.id, name="Admin", slug="admin"
        )
        content = _make_content(
            db, created, ecosystem_id=eco.id, created_by_agent_id=author.id
        )

        response = client.get(f"/api/public/content/{content.id}/agents")

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["content_id"] == content.id
        assert body["ecosystem_slug"] == eco.slug
        assert [r["role"] for r in body["results"]] == ["author", "primary", "admin"]
        # Author slot is our fixture; admin slot is the seeded platform agent.
        assert body["results"][0]["agent"]["id"] == author.id
        assert body["results"][1]["agent"]["id"] == primary.id
        assert body["results"][2]["agent"]["slug"] == "admin"
        # Each agent payload must carry the canonical public fields the
        # frontend sidebar already consumes — same shape as
        # /api/public/agents/{slug}.
        first = body["results"][0]["agent"]
        for required in ("id", "slug", "name", "can_chat", "chat_policy"):
            assert required in first, f"missing field {required!r} in payload"
        # The endpoint enriches each agent with its home ecosystem so
        # the frontend can route conversation creation + voice WebSocket
        # targets without a second query.
        assert "ecosystem" in first, "agent.ecosystem missing"
        assert first["ecosystem"]["id"] == eco.id
        assert first["ecosystem"]["slug"] == eco.slug

    def test_unknown_content_returns_404(self, client):
        response = client.get("/api/public/content/999999999/agents")
        assert response.status_code == 404
