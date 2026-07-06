"""Integration tests for the content-discovery facet-count scope.

Regression guard for the bug where the category filter dropdown on
``/discover/content`` advertised counts that the listing could not show —
e.g. "Architecture (39)" navigating to "0 of 0 items". The two endpoints
computed visibility over *different* scopes:

- ``GET /api/discover/content``           (listing)  filtered to rows with a
  PUBLISHED Summary (unpublished rows 404 on the detail endpoint).
- ``GET /api/discover/content/categories`` (counts)  did NOT, so it counted
  rows that never appear in the listing.

The fix aligns the categories count query with the listing's published-summary
filter. These tests pin the invariant: **a category's advertised count equals
the number of items the public listing actually returns for that category.**

Run against the real dev Postgres; every row created here is scoped to a
unique category slug so coexisting seed data can't perturb the assertions,
and is torn down in FK-safe order by the ``scoped_db`` fixture.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.models import Content, ContentCategory, Ecosystem, Summary
from runtime.api import app


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def scoped_db():
    """Yield a DB session and tear down created rows in FK-safe order."""
    db = SessionLocal()
    created: dict[str, list[int]] = {
        "summary": [],
        "content": [],
        "category": [],
        "ecosystem": [],
    }
    try:
        yield db, created
    finally:
        # summaries → content (FK: category_id) → categories → ecosystem.
        for model, key in (
            (Summary, "summary"),
            (Content, "content"),
            (ContentCategory, "category"),
            (Ecosystem, "ecosystem"),
        ):
            for row_id in created[key]:
                row = db.query(model).filter(model.id == row_id).first()
                if row:
                    db.delete(row)
            db.commit()
        db.close()


@pytest.fixture
def client():
    return TestClient(app)


def _make_ecosystem(db: Session, created: dict, *, access_level="public", listed=True) -> Ecosystem:
    suffix = uuid.uuid4().hex[:8]
    eco = Ecosystem(
        name=f"Facet Scope Test {suffix}",
        slug=f"facet-scope-test-{suffix}",
        description="content category facet-count scope test",
        access_level=access_level,
        listed=listed,
        is_active=True,
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    created["ecosystem"].append(eco.id)
    return eco


def _make_category(db: Session, created: dict, *, ecosystem_id: int, is_public=True) -> ContentCategory:
    suffix = uuid.uuid4().hex[:8]
    cat = ContentCategory(
        ecosystem_id=ecosystem_id,
        slug=f"facet-cat-{suffix}",
        name=f"Facet Cat {suffix}",
        is_public=is_public,
    )
    db.add(cat)
    db.commit()
    db.refresh(cat)
    created["category"].append(cat.id)
    return cat


def _make_content(db: Session, created: dict, *, ecosystem_id: int, category_id: int) -> Content:
    suffix = uuid.uuid4().hex[:8]
    content = Content(
        filename=f"doc-{suffix}.md",
        path=f"test/{suffix}/doc.md",
        ecosystem_id=ecosystem_id,
        category="document",
        category_id=category_id,
        slug=f"facet-doc-{suffix}",
        is_private=False,
        access_level="public",
    )
    db.add(content)
    db.commit()
    db.refresh(content)
    created["content"].append(content.id)
    return content


def _make_summary(db: Session, created: dict, *, ecosystem_id: int, content_id: int, status: str) -> Summary:
    summary = Summary(
        ecosystem_id=ecosystem_id,
        subject_type="document",
        subject_id=content_id,
        title=f"Summary for {content_id}",
        summary="A published summary body.",
        status=status,
        generation_method="manual",
    )
    db.add(summary)
    db.commit()
    db.refresh(summary)
    created["summary"].append(summary.id)
    return summary


def _find_category(payload: dict, slug: str):
    for c in payload.get("categories", []):
        if c["slug"] == slug:
            return c
    return None


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestContentCategoryFacetScope:
    """The categories endpoint must count over the listing's visibility scope."""

    def test_count_equals_listing_total_only_published_summaries(self, client, scoped_db):
        """Mixed content: only the item with a PUBLISHED summary is counted.

        Before the fix the count was 3 (every row, regardless of summary)
        while the listing showed 1 — the exact "Architecture (39) → 0 items"
        class of bug. After the fix both are 1.
        """
        db, created = scoped_db
        eco = _make_ecosystem(db, created)
        cat = _make_category(db, created, ecosystem_id=eco.id)

        # 1 publishable, 1 with no summary, 1 with a draft summary.
        published = _make_content(db, created, ecosystem_id=eco.id, category_id=cat.id)
        _make_summary(db, created, ecosystem_id=eco.id, content_id=published.id, status="published")

        _make_content(db, created, ecosystem_id=eco.id, category_id=cat.id)  # no summary

        drafted = _make_content(db, created, ecosystem_id=eco.id, category_id=cat.id)
        _make_summary(db, created, ecosystem_id=eco.id, content_id=drafted.id, status="draft")

        # Anonymous facet count for our category.
        cats = client.get("/api/discover/content/categories")
        assert cats.status_code == 200, cats.text
        mine = _find_category(cats.json(), cat.slug)
        assert mine is not None, "category with publishable content should be advertised"
        assert mine["count"] == 1

        # Anonymous listing total for the same category.
        listing = client.get(f"/api/discover/content?category={cat.slug}")
        assert listing.status_code == 200, listing.text
        total = listing.json()["total"]

        # The invariant the bug violated: advertised count == listing total.
        assert total == 1
        assert mine["count"] == total

    def test_category_with_no_publishable_content_is_not_advertised(self, client, scoped_db):
        """A category whose only content lacks a published summary is omitted.

        This is the "phantom category" case: the listing returns 0, so the
        dropdown must not advertise the category at all (no "(39)" that
        yields nothing).
        """
        db, created = scoped_db
        eco = _make_ecosystem(db, created)
        cat = _make_category(db, created, ecosystem_id=eco.id)

        # Only unpublishable content (no published summary anywhere).
        orphan = _make_content(db, created, ecosystem_id=eco.id, category_id=cat.id)
        _make_summary(db, created, ecosystem_id=eco.id, content_id=orphan.id, status="archived")

        cats = client.get("/api/discover/content/categories")
        assert cats.status_code == 200, cats.text
        assert _find_category(cats.json(), cat.slug) is None

        listing = client.get(f"/api/discover/content?category={cat.slug}")
        assert listing.status_code == 200, listing.text
        assert listing.json()["total"] == 0
