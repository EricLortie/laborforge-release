"""Integration tests for the ``/api/discover/content`` datetime range filter.

The datetime-first slice of the index-control system
(``docs/architecture/INDEX_CONTROLS_DESIGN.md``) adds ``date_from`` / ``date_to``
query params to content discovery. They filter on the **editorial date** —
``coalesce(publication_date, uploaded_at)`` — the same timestamp the default
``recent`` sort orders by, so filter and ordering agree on a document's age.

These tests pin three invariants:

- ``date_from`` excludes content whose editorial date is before the bound.
- ``date_to`` excludes content whose editorial date is after the bound.
- the bound is applied to ``coalesce(publication_date, uploaded_at)`` — a row
  with no ``publication_date`` is governed by its ``uploaded_at``.

Every row is scoped to a unique category slug and queried with ``category=...``
so coexisting seed/dev data can't perturb the per-category totals. Rows are torn
down in FK-safe order by the ``scoped_db`` fixture.
"""

from datetime import datetime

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


def _make_ecosystem(db: Session, created: dict) -> Ecosystem:
    suffix = uuid.uuid4().hex[:8]
    eco = Ecosystem(
        name=f"Date Range Test {suffix}",
        slug=f"date-range-test-{suffix}",
        description="content date-range filter test",
        access_level="public",
        listed=True,
        is_active=True,
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    created["ecosystem"].append(eco.id)
    return eco


def _make_category(db: Session, created: dict, *, ecosystem_id: int) -> ContentCategory:
    suffix = uuid.uuid4().hex[:8]
    cat = ContentCategory(
        ecosystem_id=ecosystem_id,
        slug=f"date-cat-{suffix}",
        name=f"Date Cat {suffix}",
        is_public=True,
    )
    db.add(cat)
    db.commit()
    db.refresh(cat)
    created["category"].append(cat.id)
    return cat


def _make_published_content(
    db: Session,
    created: dict,
    *,
    ecosystem_id: int,
    category_id: int,
    publication_date: datetime | None,
    uploaded_at: datetime,
) -> Content:
    """A content row (with a PUBLISHED summary, so it shows in the listing)."""
    suffix = uuid.uuid4().hex[:8]
    content = Content(
        filename=f"doc-{suffix}.md",
        path=f"test/{suffix}/doc.md",
        ecosystem_id=ecosystem_id,
        category="document",
        category_id=category_id,
        slug=f"date-doc-{suffix}",
        is_private=False,
        access_level="public",
        publication_date=publication_date,
        uploaded_at=uploaded_at,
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


def _ids(payload: dict) -> set[int]:
    return {item["id"] for item in payload.get("results", [])}


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestContentDateRangeFilter:
    """date_from / date_to bound the editorial date of returned content."""

    def test_date_from_excludes_older_content(self, client, scoped_db):
        db, created = scoped_db
        eco = _make_ecosystem(db, created)
        cat = _make_category(db, created, ecosystem_id=eco.id)

        old = _make_published_content(
            db, created, ecosystem_id=eco.id, category_id=cat.id,
            publication_date=datetime(2020, 1, 1), uploaded_at=datetime(2020, 1, 1),
        )
        recent = _make_published_content(
            db, created, ecosystem_id=eco.id, category_id=cat.id,
            publication_date=datetime(2026, 6, 17), uploaded_at=datetime(2026, 6, 17),
        )

        # No filter: both visible for this category.
        unfiltered = client.get(f"/api/discover/content?category={cat.slug}")
        assert unfiltered.status_code == 200, unfiltered.text
        assert _ids(unfiltered.json()) == {old.id, recent.id}

        # date_from after the old doc: only the recent doc survives.
        filtered = client.get(
            f"/api/discover/content?category={cat.slug}&date_from=2025-01-01"
        )
        assert filtered.status_code == 200, filtered.text
        body = filtered.json()
        assert _ids(body) == {recent.id}
        assert body["total"] == 1

    def test_date_to_excludes_newer_content(self, client, scoped_db):
        db, created = scoped_db
        eco = _make_ecosystem(db, created)
        cat = _make_category(db, created, ecosystem_id=eco.id)

        old = _make_published_content(
            db, created, ecosystem_id=eco.id, category_id=cat.id,
            publication_date=datetime(2020, 1, 1), uploaded_at=datetime(2020, 1, 1),
        )
        recent = _make_published_content(
            db, created, ecosystem_id=eco.id, category_id=cat.id,
            publication_date=datetime(2026, 6, 17), uploaded_at=datetime(2026, 6, 17),
        )

        filtered = client.get(
            f"/api/discover/content?category={cat.slug}&date_to=2025-01-01"
        )
        assert filtered.status_code == 200, filtered.text
        body = filtered.json()
        assert _ids(body) == {old.id}
        assert recent.id not in _ids(body)

    def test_range_is_inclusive_on_both_bounds(self, client, scoped_db):
        db, created = scoped_db
        eco = _make_ecosystem(db, created)
        cat = _make_category(db, created, ecosystem_id=eco.id)

        on_bound = _make_published_content(
            db, created, ecosystem_id=eco.id, category_id=cat.id,
            publication_date=datetime(2026, 1, 1), uploaded_at=datetime(2026, 1, 1),
        )

        body = client.get(
            f"/api/discover/content?category={cat.slug}"
            f"&date_from=2026-01-01&date_to=2026-01-01"
        ).json()
        assert on_bound.id in _ids(body)

    def test_filter_falls_back_to_uploaded_at_when_publication_date_is_null(
        self, client, scoped_db
    ):
        """A row with no publication_date is governed by its uploaded_at."""
        db, created = scoped_db
        eco = _make_ecosystem(db, created)
        cat = _make_category(db, created, ecosystem_id=eco.id)

        # No editorial publication_date; uploaded long ago.
        legacy = _make_published_content(
            db, created, ecosystem_id=eco.id, category_id=cat.id,
            publication_date=None, uploaded_at=datetime(2019, 1, 1),
        )

        # Bounded to "since 2025" → excluded via the uploaded_at fallback.
        after = client.get(
            f"/api/discover/content?category={cat.slug}&date_from=2025-01-01"
        ).json()
        assert legacy.id not in _ids(after)

        # Bounded to "before 2025" → included (effective date is 2019).
        before = client.get(
            f"/api/discover/content?category={cat.slug}&date_to=2025-01-01"
        ).json()
        assert legacy.id in _ids(before)
