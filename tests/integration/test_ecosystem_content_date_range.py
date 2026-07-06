"""Integration tests for the ``/api/public/ecosystems/{slug}/content`` date filter.

The ecosystem content tab gained a date-range filter (alongside pagination). It
adds ``date_from`` / ``date_to`` to ``get_ecosystem_content``, filtering on the
editorial date ``coalesce(publication_date, uploaded_at)`` — the same key the
``recent`` sort orders by — mirroring ``/api/discover/content``.

Invariants pinned here:
- ``date_from`` excludes content whose editorial date is before the bound.
- ``date_to`` excludes content whose editorial date is after the bound.
- the bound applies to ``coalesce(publication_date, uploaded_at)`` — a row with
  no ``publication_date`` is governed by its ``uploaded_at``.

Each row is scoped to a fresh ecosystem and is uncategorized + public (the
anonymous-visible path), torn down FK-safe by ``scoped_db``.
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
        name=f"Eco Content Date {suffix}",
        slug=f"eco-content-date-{suffix}",
        description="ecosystem content date-range test",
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
    publication_date: datetime | None,
    uploaded_at: datetime,
) -> Content:
    """Public, uncategorized content with a PUBLISHED summary (so it lists)."""
    suffix = uuid.uuid4().hex[:8]
    content = Content(
        filename=f"doc-{suffix}.md",
        path=f"test/{suffix}/doc.md",
        ecosystem_id=ecosystem_id,
        category="document",
        category_id=None,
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


class TestEcosystemContentDateRange:
    def test_date_from_excludes_older(self, client, scoped_db):
        db, created = scoped_db
        eco = _make_ecosystem(db, created)
        old = _make_content(db, created, ecosystem_id=eco.id,
                            publication_date=datetime(2020, 1, 1), uploaded_at=datetime(2020, 1, 1))
        recent = _make_content(db, created, ecosystem_id=eco.id,
                               publication_date=datetime(2026, 6, 17), uploaded_at=datetime(2026, 6, 17))

        unfiltered = client.get(f"/api/public/ecosystems/{eco.slug}/content").json()
        assert {old.id, recent.id} <= _ids(unfiltered)

        body = client.get(f"/api/public/ecosystems/{eco.slug}/content?date_from=2025-01-01").json()
        assert recent.id in _ids(body)
        assert old.id not in _ids(body)

    def test_date_to_excludes_newer(self, client, scoped_db):
        db, created = scoped_db
        eco = _make_ecosystem(db, created)
        old = _make_content(db, created, ecosystem_id=eco.id,
                            publication_date=datetime(2020, 1, 1), uploaded_at=datetime(2020, 1, 1))
        recent = _make_content(db, created, ecosystem_id=eco.id,
                               publication_date=datetime(2026, 6, 17), uploaded_at=datetime(2026, 6, 17))

        body = client.get(f"/api/public/ecosystems/{eco.slug}/content?date_to=2025-01-01").json()
        assert old.id in _ids(body)
        assert recent.id not in _ids(body)

    def test_filter_falls_back_to_uploaded_at_when_publication_date_null(self, client, scoped_db):
        """A row with no publication_date is governed by its uploaded_at."""
        db, created = scoped_db
        eco = _make_ecosystem(db, created)
        legacy = _make_content(db, created, ecosystem_id=eco.id,
                               publication_date=None, uploaded_at=datetime(2019, 1, 1))

        after = client.get(f"/api/public/ecosystems/{eco.slug}/content?date_from=2025-01-01").json()
        assert legacy.id not in _ids(after)

        before = client.get(f"/api/public/ecosystems/{eco.slug}/content?date_to=2025-01-01").json()
        assert legacy.id in _ids(before)
