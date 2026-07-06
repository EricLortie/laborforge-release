"""Integration tests for the ``/api/public/ecosystems/{slug}/content`` sort_by.

The ecosystem Content tab gained sort tabs (Recent / A–Z / Featured), mirroring
the ``/api/discover/content`` directory. This pins the ordering contract that
backs them:

- ``recent``       → newest editorial date first (coalesce(publication_date, uploaded_at) desc)
- ``alphabetical`` → by filename asc
- ``featured``     → editorial picks first, then chronological
- (no sort_by)     → back-compat editorial order (featured-first, then chronological)

Each row is scoped to a unique, freshly-created ecosystem so coexisting
seed/dev data can't perturb the per-ecosystem ordering, and rows are torn down
in FK-safe order by the ``scoped_db`` fixture. Content is uncategorized
(``category_id=None``) + public, which is the visible path for an anonymous
viewer on a public ecosystem.
"""

from datetime import datetime

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.models import Content, Ecosystem, Summary
from runtime.api import app


@pytest.fixture
def scoped_db():
    db = SessionLocal()
    created: dict[str, list[int]] = {"summary": [], "content": [], "ecosystem": []}
    try:
        yield db, created
    finally:
        for model, key in ((Summary, "summary"), (Content, "content"), (Ecosystem, "ecosystem")):
            for row_id in created[key]:
                row = db.query(model).filter(model.id == row_id).first()
                if row:
                    db.delete(row)
            db.commit()
        db.close()


@pytest.fixture
def client():
    return TestClient(app)


def _make_ecosystem(db: Session, created: dict) -> Ecosystem:
    suffix = uuid.uuid4().hex[:8]
    eco = Ecosystem(
        name=f"Content Sort Test {suffix}",
        slug=f"content-sort-test-{suffix}",
        description="ecosystem content sort_by test",
        access_level="public",
        listed=True,
        is_active=True,
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    created["ecosystem"].append(eco.id)
    return eco


def _make_content(
    db: Session,
    created: dict,
    *,
    ecosystem_id: int,
    filename: str,
    publication_date: datetime,
    is_featured: bool,
) -> Content:
    """Public, uncategorized content with a PUBLISHED summary (so it lists)."""
    suffix = uuid.uuid4().hex[:8]
    content = Content(
        filename=filename,
        path=f"test/{suffix}/{filename}",
        ecosystem_id=ecosystem_id,
        category="document",
        category_id=None,
        slug=f"sort-doc-{suffix}",
        is_private=False,
        access_level="public",
        publication_date=publication_date,
        uploaded_at=publication_date,
        is_featured=is_featured,
    )
    db.add(content)
    db.commit()
    db.refresh(content)
    created["content"].append(content.id)

    summary = Summary(
        ecosystem_id=ecosystem_id,
        subject_type="document",
        subject_id=content.id,
        title=f"Summary for {content.id}",
        summary="A published summary body.",
        status="published",
        generation_method="manual",
    )
    db.add(summary)
    db.commit()
    db.refresh(summary)
    created["summary"].append(summary.id)
    return content


def _order(payload: dict, ids: set[int]) -> list[int]:
    return [item["id"] for item in payload.get("results", []) if item["id"] in ids]


class TestEcosystemContentSort:
    """sort_by orders ecosystem content; default preserves editorial order."""

    @pytest.fixture
    def fixture_set(self, scoped_db):
        db, created = scoped_db
        eco = _make_ecosystem(db, created)
        # banana: oldest, not featured | apple: newest, not featured | cherry: middle, featured
        a = _make_content(db, created, ecosystem_id=eco.id, filename="banana.md",
                          publication_date=datetime(2026, 1, 1), is_featured=False)
        b = _make_content(db, created, ecosystem_id=eco.id, filename="apple.md",
                          publication_date=datetime(2026, 6, 1), is_featured=False)
        c = _make_content(db, created, ecosystem_id=eco.id, filename="cherry.md",
                          publication_date=datetime(2026, 3, 1), is_featured=True)
        return eco, {"a": a.id, "b": b.id, "c": c.id}

    def test_recent_is_newest_editorial_date_first(self, client, fixture_set):
        eco, ids = fixture_set
        body = client.get(f"/api/public/ecosystems/{eco.slug}/content?sort_by=recent").json()
        # apple (Jun) > cherry (Mar) > banana (Jan)
        assert _order(body, set(ids.values())) == [ids["b"], ids["c"], ids["a"]]

    def test_alphabetical_is_filename_asc(self, client, fixture_set):
        eco, ids = fixture_set
        body = client.get(f"/api/public/ecosystems/{eco.slug}/content?sort_by=alphabetical").json()
        # apple > banana > cherry
        assert _order(body, set(ids.values())) == [ids["b"], ids["a"], ids["c"]]

    def test_featured_is_editorial_picks_first(self, client, fixture_set):
        eco, ids = fixture_set
        body = client.get(f"/api/public/ecosystems/{eco.slug}/content?sort_by=featured").json()
        # cherry (featured) first, then by date desc: apple (Jun), banana (Jan)
        assert _order(body, set(ids.values())) == [ids["c"], ids["b"], ids["a"]]

    def test_default_no_sort_by_is_featured_first_then_chronological(self, client, fixture_set):
        """Back-compat: omitting sort_by keeps the prior editorial order."""
        eco, ids = fixture_set
        body = client.get(f"/api/public/ecosystems/{eco.slug}/content").json()
        assert _order(body, set(ids.values())) == [ids["c"], ids["b"], ids["a"]]
