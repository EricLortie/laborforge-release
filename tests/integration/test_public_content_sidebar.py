"""Integration tests for the content sidebar resolver + GET /content/{id}/sidebar.

Phase 1.1 of the content-sidebar-widgets initiative
(docs/architecture/CONTENT_SIDEBAR_WIDGETS_PLAN.md). Covers the two
cached-tier widgets shipped in this phase — ``key_takeaways`` (from the
content's published Summary) and ``collection_nav`` (prev/next within a
published collection) — plus the "no empty widgets" drop behaviour and the
endpoint response shape the frontend will consume.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from modules.api.public.utils import _resolve_public_content_visible_levels
from modules.database import SessionLocal
from modules.models import Agent, Content, ContentCollection, Ecosystem, Summary
from modules.permissions.access_policy import AccessPolicyChecker
from modules.services.content_sidebar import (
    SidebarContext,
    resolve_content_sidebar,
)
from modules.services.content_sidebar.hydrators import (
    hydrate_agent_panel,
    hydrate_related_reads,
)
from runtime.api import app


# ---------------------------------------------------------------------------
# Fixtures — self-cleaning, mirroring tests/integration/test_public_content_agents.py.
# ---------------------------------------------------------------------------


@pytest.fixture
def integration_db():
    """Yields a DB session and tracks rows for ordered FK-safe cleanup."""
    db = SessionLocal()
    created: dict[str, list[int]] = {
        "summary": [],
        "content": [],
        "collection": [],
        "agent": [],
        "ecosystem": [],
    }
    try:
        yield db, created
    finally:
        # FK-safe order: summaries + content + collections all CASCADE/SET
        # NULL off ecosystem; agents must have ecosystem.primary_agent_id
        # nulled before deletion. Ecosystems go last.
        for sid in created["summary"]:
            row = db.query(Summary).filter(Summary.id == sid).first()
            if row:
                db.delete(row)
        db.commit()
        for cid in created["content"]:
            row = db.query(Content).filter(Content.id == cid).first()
            if row:
                db.delete(row)
        db.commit()
        for kid in created["collection"]:
            row = db.query(ContentCollection).filter(ContentCollection.id == kid).first()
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
        name=f"Content Sidebar Test {suffix}",
        slug=f"content-sidebar-test-{suffix}",
        description="sidebar resolver integration test",
        access_level="public",
        listed=True,
        is_active=True,
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    created["ecosystem"].append(eco.id)
    return eco


def _make_collection(
    db: Session, created: dict, *, ecosystem_id: int, status: str = "published"
) -> ContentCollection:
    suffix = uuid.uuid4().hex[:8]
    collection = ContentCollection(
        ecosystem_id=ecosystem_id,
        slug=f"series-{suffix}",
        title=f"Test Series {suffix}",
        collection_type="series",
        status=status,
        access_level="public",
    )
    db.add(collection)
    db.commit()
    db.refresh(collection)
    created["collection"].append(collection.id)
    return collection


def _make_agent(
    db: Session,
    created: dict,
    *,
    ecosystem_id: int,
    name: str = "Author",
    slug: str = "author",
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
        chat_policy="open",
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
    collection_id: int | None = None,
    collection_position: int | None = None,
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
        collection_id=collection_id,
        collection_position=collection_position,
        created_by_agent_id=created_by_agent_id,
    )
    db.add(content)
    db.commit()
    db.refresh(content)
    created["content"].append(content.id)
    return content


def _make_summary(
    db: Session,
    created: dict,
    *,
    content_id: int,
    ecosystem_id: int,
    title: str = "Server Title",
    key_points: list | None = None,
    tags: list | None = None,
    sentiment: str = "neutral",
    category: str | None = "research",
    status: str = "published",
) -> Summary:
    summary = Summary(
        ecosystem_id=ecosystem_id,
        subject_type="document",
        subject_id=content_id,
        title=title,
        summary="The real content body summary from the server.",
        key_points=key_points if key_points is not None else [],
        tags=tags if tags is not None else [],
        sentiment=sentiment,
        category=category,
        status=status,
        generation_method="manual",
    )
    db.add(summary)
    db.commit()
    db.refresh(summary)
    created["summary"].append(summary.id)
    return summary


def _ctx(
    db: Session,
    content: Content,
    ecosystem: Ecosystem,
    *,
    agents_provider=None,
    related_provider=None,
) -> SidebarContext:
    return SidebarContext(
        db=db,
        content=content,
        ecosystem=ecosystem,
        viewer=None,
        ip_address=None,
        visible_access_levels=_resolve_public_content_visible_levels(ecosystem, None),
        agents_provider=agents_provider,
        related_provider=related_provider,
    )


def _widget(widgets: list, wtype: str) -> dict | None:
    return next((w for w in widgets if w["type"] == wtype), None)


# ---------------------------------------------------------------------------
# Resolver-level tests — exercise hydration + drop behaviour directly.
# ---------------------------------------------------------------------------


class TestKeyTakeawaysWidget:
    def test_hydrated_from_published_summary(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="kt-hydrate")
        content = _make_content(db, created, ecosystem_id=eco.id)
        _make_summary(
            db,
            created,
            content_id=content.id,
            ecosystem_id=eco.id,
            title="Why This Matters",
            key_points=["First insight", "Second insight"],
            tags=["api", "launch"],
            sentiment="positive",
            category="research",
        )

        widgets = resolve_content_sidebar(_ctx(db, content, eco))
        kt = _widget(widgets, "key_takeaways")

        assert kt is not None, "key_takeaways should be present"
        assert kt["state"] == "ready"
        assert kt["data"]["title"] == "Why This Matters"
        assert kt["data"]["key_points"] == ["First insight", "Second insight"]
        assert kt["data"]["tags"] == ["api", "launch"]
        assert kt["data"]["sentiment"] == "positive"
        assert kt["data"]["category"] == "research"

    def test_absent_without_summary(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="kt-nosummary")
        content = _make_content(db, created, ecosystem_id=eco.id)

        widgets = resolve_content_sidebar(_ctx(db, content, eco))
        assert _widget(widgets, "key_takeaways") is None

    def test_absent_when_summary_has_no_points_or_tags(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="kt-empty")
        content = _make_content(db, created, ecosystem_id=eco.id)
        _make_summary(
            db,
            created,
            content_id=content.id,
            ecosystem_id=eco.id,
            key_points=[],
            tags=[],
        )

        widgets = resolve_content_sidebar(_ctx(db, content, eco))
        assert _widget(widgets, "key_takeaways") is None

    def test_absent_for_draft_summary(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="kt-draft")
        content = _make_content(db, created, ecosystem_id=eco.id)
        _make_summary(
            db,
            created,
            content_id=content.id,
            ecosystem_id=eco.id,
            key_points=["hidden"],
            status="draft",
        )

        widgets = resolve_content_sidebar(_ctx(db, content, eco))
        assert _widget(widgets, "key_takeaways") is None


class TestCollectionNavWidget:
    def _three_item_series(self, db, created, *, status="published"):
        eco = _make_ecosystem(db, created, slug_suffix="coll")
        collection = _make_collection(
            db, created, ecosystem_id=eco.id, status=status
        )
        items = [
            _make_content(
                db,
                created,
                ecosystem_id=eco.id,
                collection_id=collection.id,
                collection_position=pos,
            )
            for pos in (1, 2, 3)
        ]
        return eco, collection, items

    def test_middle_item_has_prev_and_next(self, integration_db):
        db, created = integration_db
        eco, _collection, items = self._three_item_series(db, created)

        widgets = resolve_content_sidebar(_ctx(db, items[1], eco))
        nav = _widget(widgets, "collection_nav")

        assert nav is not None
        assert nav["data"]["position"] == 2
        assert nav["data"]["total"] == 3
        assert nav["data"]["prev"]["id"] == items[0].id
        assert nav["data"]["next"]["id"] == items[2].id

    def test_first_item_has_no_prev(self, integration_db):
        db, created = integration_db
        eco, _collection, items = self._three_item_series(db, created)

        nav = _widget(
            resolve_content_sidebar(_ctx(db, items[0], eco)), "collection_nav"
        )
        assert nav is not None
        assert nav["data"]["position"] == 1
        assert nav["data"]["prev"] is None
        assert nav["data"]["next"]["id"] == items[1].id

    def test_last_item_has_no_next(self, integration_db):
        db, created = integration_db
        eco, _collection, items = self._three_item_series(db, created)

        nav = _widget(
            resolve_content_sidebar(_ctx(db, items[2], eco)), "collection_nav"
        )
        assert nav is not None
        assert nav["data"]["position"] == 3
        assert nav["data"]["next"] is None
        assert nav["data"]["prev"]["id"] == items[1].id

    def test_absent_without_collection(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="coll-none")
        content = _make_content(db, created, ecosystem_id=eco.id)

        nav = _widget(
            resolve_content_sidebar(_ctx(db, content, eco)), "collection_nav"
        )
        assert nav is None

    def test_absent_for_draft_collection(self, integration_db):
        db, created = integration_db
        eco, _collection, items = self._three_item_series(
            db, created, status="draft"
        )

        nav = _widget(
            resolve_content_sidebar(_ctx(db, items[1], eco)), "collection_nav"
        )
        assert nav is None

    def test_absent_for_solo_item_collection(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="coll-solo")
        collection = _make_collection(db, created, ecosystem_id=eco.id)
        solo = _make_content(
            db,
            created,
            ecosystem_id=eco.id,
            collection_id=collection.id,
            collection_position=1,
        )

        nav = _widget(
            resolve_content_sidebar(_ctx(db, solo, eco)), "collection_nav"
        )
        assert nav is None, "a collection with one item has nothing to navigate"


class TestWidgetOrdering:
    def test_key_takeaways_precedes_collection_nav(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="order")
        collection = _make_collection(db, created, ecosystem_id=eco.id)
        first = _make_content(
            db,
            created,
            ecosystem_id=eco.id,
            collection_id=collection.id,
            collection_position=1,
        )
        _make_content(
            db,
            created,
            ecosystem_id=eco.id,
            collection_id=collection.id,
            collection_position=2,
        )
        _make_summary(
            db,
            created,
            content_id=first.id,
            ecosystem_id=eco.id,
            key_points=["a point"],
        )

        types = [w["type"] for w in resolve_content_sidebar(_ctx(db, first, eco))]
        assert types == ["key_takeaways", "collection_nav"]


class TestAgentPanelWidget:
    def _provider(self, *roles):
        """Build a fake ranked-agents provider like _collect_relevant_agents_for_content."""
        return lambda: [
            {
                "role": role,
                "agent": {
                    "id": idx + 1,
                    "slug": f"{role}-agent",
                    "name": role.title(),
                    "display_name": None,
                    "avatar_url": None,
                    "can_chat": True,
                    "chat_policy": "open",
                    "ecosystem": {"id": 99, "slug": "home", "name": "Home"},
                },
            }
            for idx, role in enumerate(roles)
        ]

    def test_absent_without_provider(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="panel-noprov")
        content = _make_content(db, created, ecosystem_id=eco.id)

        widgets = resolve_content_sidebar(_ctx(db, content, eco))
        assert _widget(widgets, "agent_panel") is None

    def test_shapes_ranked_agents_in_order(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="panel-shape")
        content = _make_content(db, created, ecosystem_id=eco.id)

        widgets = resolve_content_sidebar(
            _ctx(db, content, eco, agents_provider=self._provider("author", "admin"))
        )
        panel = _widget(widgets, "agent_panel")

        assert panel is not None
        agents = panel["data"]["agents"]
        assert [a["role"] for a in agents] == ["author", "admin"]
        assert agents[0]["id"] == 1
        assert agents[0]["can_chat"] is True
        assert agents[0]["ecosystem"]["slug"] == "home"

    def test_absent_when_provider_returns_empty(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="panel-empty")
        content = _make_content(db, created, ecosystem_id=eco.id)

        widgets = resolve_content_sidebar(
            _ctx(db, content, eco, agents_provider=lambda: [])
        )
        assert _widget(widgets, "agent_panel") is None

    def test_skips_entries_without_agent_id(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="panel-noid")
        content = _make_content(db, created, ecosystem_id=eco.id)

        # Provider yields one valid + one malformed (no agent id) entry.
        provider = lambda: [
            {"role": "author", "agent": {"id": 5, "slug": "a", "name": "A"}},
            {"role": "admin", "agent": {}},
        ]
        panel = _widget(
            resolve_content_sidebar(_ctx(db, content, eco, agents_provider=provider)),
            "agent_panel",
        )
        assert panel is not None
        assert [a["id"] for a in panel["data"]["agents"]] == [5]

    def test_max_config_caps_roster(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="panel-max")
        content = _make_content(db, created, ecosystem_id=eco.id)
        ctx = _ctx(
            db, content, eco, agents_provider=self._provider("author", "primary", "admin")
        )

        # Direct hydrator call to exercise the config cap (Phase-2 surface).
        result = hydrate_agent_panel(ctx, {"max": 2})
        assert result is not None
        assert len(result["agents"]) == 2


class TestRelatedReadsWidget:
    def test_absent_without_provider(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="rr-noprov")
        content = _make_content(db, created, ecosystem_id=eco.id)

        widgets = resolve_content_sidebar(_ctx(db, content, eco))
        assert _widget(widgets, "related_reads") is None

    def test_flattens_and_dedups_in_priority_order(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="rr-dedup")
        content = _make_content(db, created, ecosystem_id=eco.id)

        provider = lambda: {
            "same_category": [{"id": 10, "slug": "x", "title": "X"}],
            "same_agent": [
                {"id": 10, "slug": "x", "title": "X"},  # dup of same_category
                {"id": 11, "slug": "y", "title": "Y"},
            ],
            "recent": [{"id": 12, "slug": "z", "title": "Z"}],
        }
        rr = _widget(
            resolve_content_sidebar(_ctx(db, content, eco, related_provider=provider)),
            "related_reads",
        )
        assert rr is not None
        # default count=3; dedup drops the second id=10.
        assert [i["id"] for i in rr["data"]["items"]] == [10, 11, 12]
        assert rr["data"]["scope"] == "ecosystem"

    def test_respects_count_cap(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="rr-count")
        content = _make_content(db, created, ecosystem_id=eco.id)
        provider = lambda: {
            "same_category": [{"id": i, "slug": str(i)} for i in (1, 2, 3)],
            "same_agent": [{"id": i, "slug": str(i)} for i in (4, 5)],
            "recent": [],
        }
        ctx = _ctx(db, content, eco, related_provider=provider)

        # Direct hydrator call with an explicit count (Phase-2 config surface).
        result = hydrate_related_reads(ctx, {"scope": "ecosystem", "count": 2})
        assert [i["id"] for i in result["items"]] == [1, 2]

    def test_absent_when_provider_returns_empty(self, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="rr-empty")
        content = _make_content(db, created, ecosystem_id=eco.id)

        widgets = resolve_content_sidebar(
            _ctx(db, content, eco, related_provider=lambda: {})
        )
        assert _widget(widgets, "related_reads") is None


# ---------------------------------------------------------------------------
# Endpoint smoke test — full FastAPI request through the route.
# ---------------------------------------------------------------------------


class TestPublicContentSidebarEndpoint:
    @pytest.fixture
    def client(self):
        return TestClient(app)

    def test_returns_widget_stack(self, client, integration_db):
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="endpoint")
        content = _make_content(db, created, ecosystem_id=eco.id)
        _make_summary(
            db,
            created,
            content_id=content.id,
            ecosystem_id=eco.id,
            key_points=["endpoint insight"],
            tags=["smoke"],
        )

        response = client.get(f"/api/public/content/{content.id}/sidebar")

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["content_id"] == content.id
        assert body["ecosystem_slug"] == eco.slug
        assert body["category"] == "document"
        kt = _widget(body["widgets"], "key_takeaways")
        assert kt is not None
        assert kt["data"]["key_points"] == ["endpoint insight"]

    def test_agent_panel_and_related_reads_wired_via_endpoint(
        self, client, integration_db
    ):
        """End-to-end: the endpoint's provider closures feed agent_panel +
        related_reads. Verifies the api->service wiring, not just shaping."""
        db, created = integration_db
        eco = _make_ecosystem(db, created, slug_suffix="endpoint-wire")
        author = _make_agent(db, created, ecosystem_id=eco.id, name="Author", slug="author")
        content = _make_content(
            db, created, ecosystem_id=eco.id, created_by_agent_id=author.id
        )
        # A sibling in the same ecosystem so related_reads has something to show.
        sibling = _make_content(db, created, ecosystem_id=eco.id)

        response = client.get(f"/api/public/content/{content.id}/sidebar")

        assert response.status_code == 200, response.text
        body = response.json()

        panel = _widget(body["widgets"], "agent_panel")
        assert panel is not None, "agent_panel should be wired via the endpoint"
        author_entry = next(
            (a for a in panel["data"]["agents"] if a["role"] == "author"), None
        )
        assert author_entry is not None
        assert author_entry["id"] == author.id

        rr = _widget(body["widgets"], "related_reads")
        assert rr is not None, "related_reads should be wired via the endpoint"
        assert sibling.id in [i["id"] for i in rr["data"]["items"]]

    def test_unknown_content_returns_404(self, client):
        response = client.get("/api/public/content/999999999/sidebar")
        assert response.status_code == 404
