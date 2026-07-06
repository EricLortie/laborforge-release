"""End-to-end pin for the stuck-draft recovery path in
``bootstrap_pending_document_summaries``.

The doctor must:

  1. See documents whose Summary row is ``status='draft'`` (the
     pre-fix outer-join filtered these out as "already done").
  2. Distinguish "draft because workflow is genuinely running RIGHT
     NOW" from "draft because workflow died and reservation is past
     the running TTL." Only the latter gets re-queued.
  3. Release the stuck reservation and re-claim via
     ``force_refresh=True`` so the actual workflow can run again.

Why this matters: the post-seed content audit treats
``status in {draft, archived}`` as ``missing_summary``. The bootstrap
used to treat any non-archived row as done. Same data, opposite read,
no recovery path. 2026-05-23 reset: 8 of 9 reported summary gaps had a
75-char placeholder Summary row stuck in ``reservation.state='running'``
because the Summarizer LLM call failed and nothing released the
reservation.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from modules.database import SessionLocal
from modules.models import (
    Content,
    Ecosystem,
    EcosystemDocument,
    EcosystemDocumentChunk,
    EcosystemVectorCollection,
    EcosystemVectorProvider,
    Summary,
)
from modules.services.summary_dedupe_service import (
    begin_summarization_work,
    reserve_summarization_work,
)


@pytest.fixture
def db(db_session):
    """Alias to the shared SAVEPOINT-isolated session (see
    tests/_db_isolation.py). Required here because this test calls
    ``bootstrap_pending_document_summaries.apply(...)`` synchronously,
    which internally creates its own ``SessionLocal()``; without the
    SessionLocal monkey-patch in the shared fixture, the bootstrap's
    rows would leak past the rollback."""
    return db_session


@pytest.fixture
def ecosystem(db):
    eco = Ecosystem(
        name=f"BootstrapDoctor-{uuid4().hex[:6]}",
        slug=f"bootstrap-doctor-{uuid4().hex[:6]}",
        description="bootstrap stale-draft recovery test eco",
        is_active=True,
        settings={},
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    return eco


@pytest.fixture
def vector_collection(db, ecosystem):
    provider = EcosystemVectorProvider(
        ecosystem_id=ecosystem.id,
        provider_name="test-provider",
        connection_config={},
    )
    db.add(provider)
    db.flush()
    coll = EcosystemVectorCollection(
        ecosystem_id=ecosystem.id,
        provider_id=provider.id,
        collection_name=f"test-coll-{uuid4().hex[:6]}",
        embedding_dimension=1536,
    )
    db.add(coll)
    db.commit()
    db.refresh(coll)
    return coll


def _make_content_with_chunks(db, ecosystem, collection, filename="doc.md"):
    """Build a Content row in the state the bootstrap query expects:
    vector_processing_status=completed, collection + doc set, at least
    one chunk. We also create the EcosystemDocument it references and
    one chunk so the bootstrap's chunk-count check passes."""
    # Create the ecosystem document first so the FK on content.vector_document_id
    # can be satisfied.
    document = EcosystemDocument(
        ecosystem_id=ecosystem.id,
        collection_id=collection.id,
        filename=filename,
        file_path=f"/test/{filename}",
        file_size_bytes=128,
    )
    db.add(document)
    db.flush()

    content = Content(
        ecosystem_id=ecosystem.id,
        filename=filename,
        path=f"/test/{filename}",
        vector_processing_status="completed",
        vector_collection_id=collection.id,
        vector_document_id=document.id,
    )
    db.add(content)
    db.flush()

    chunk = EcosystemDocumentChunk(
        document_id=document.id,
        collection_id=collection.id,
        chunk_index=0,
        content="seed content",
        content_hash=f"hash-{document.id}",
        embedding_dimension=1536,
    )
    db.add(chunk)
    db.commit()
    db.refresh(content)
    return content


def test_bootstrap_recovers_stale_running_draft(db, ecosystem, vector_collection, monkeypatch):
    """The doctor: stale draft → release + re-queue with ``force_refresh=True``."""
    # Short running TTL so the test doesn't have to wait 15 minutes.
    monkeypatch.setenv("SUMMARY_RUNNING_TTL_SECONDS", "60")

    content = _make_content_with_chunks(db, ecosystem, vector_collection, "stale.md")

    # Build a stuck draft: claim a reservation, then back-date started_at
    # past the running TTL.
    begin_summarization_work(
        db,
        subject_type="document",
        subject_id=content.id,
        ecosystem_id=ecosystem.id,
        trigger_source="test_stale_running_setup",
    )
    db.commit()
    summary = (
        db.query(Summary)
        .filter(Summary.subject_type == "document", Summary.subject_id == content.id)
        .first()
    )
    assert summary is not None
    assert summary.status == "draft"
    data = dict(summary.extended_data or {})
    reservation = dict(data.get("summarization_reservation") or {})
    long_dead = (datetime.now(timezone.utc) - timedelta(seconds=600)).isoformat()
    reservation["started_at"] = long_dead
    reservation["reserved_at"] = long_dead
    data["summarization_reservation"] = reservation
    summary.extended_data = data
    db.commit()

    # Capture the queue side without actually running the workflow.
    queued = []
    import modules.tasks.summary_tasks as summary_tasks
    monkeypatch.setattr(
        summary_tasks.summarize_document,
        "apply_async",
        lambda kwargs=None, countdown=0, **_kw: queued.append(dict(kwargs or {})),
    )

    from modules.tasks.summary_bootstrap_tasks import (
        bootstrap_pending_document_summaries,
    )
    result = bootstrap_pending_document_summaries.apply(
        args=(ecosystem.id,), kwargs={"limit": 5}
    ).get()

    assert result["stale_drafts_recovered"] == 1, result
    assert result["queued"] == 1, result
    assert result["skipped_inflight"] == 0, result
    assert result["skipped_already_summarized"] == 0, result
    assert queued and queued[0]["content_id"] == content.id


def test_bootstrap_skips_fresh_running_draft_as_inflight(
    db, ecosystem, vector_collection, monkeypatch
):
    """A draft whose reservation is within the running TTL is genuinely
    in-flight — the doctor must NOT double-queue it."""
    monkeypatch.setenv("SUMMARY_RUNNING_TTL_SECONDS", "600")

    content = _make_content_with_chunks(db, ecosystem, vector_collection, "fresh.md")

    begin_summarization_work(
        db,
        subject_type="document",
        subject_id=content.id,
        ecosystem_id=ecosystem.id,
        trigger_source="test_fresh_running_setup",
    )
    db.commit()

    queued = []
    import modules.tasks.summary_tasks as summary_tasks
    monkeypatch.setattr(
        summary_tasks.summarize_document,
        "apply_async",
        lambda kwargs=None, countdown=0, **_kw: queued.append(dict(kwargs or {})),
    )

    from modules.tasks.summary_bootstrap_tasks import (
        bootstrap_pending_document_summaries,
    )
    result = bootstrap_pending_document_summaries.apply(
        args=(ecosystem.id,), kwargs={"limit": 5}
    ).get()

    assert result["skipped_inflight"] == 1, result
    assert result["queued"] == 0, result
    assert result["stale_drafts_recovered"] == 0, result
    assert not queued, "fresh in-flight reservation must not be re-queued"


def test_bootstrap_skips_completed_summary(db, ecosystem, vector_collection, monkeypatch):
    """Real completed summaries must continue to be skipped — the
    open-the-outer-join change must not regress the happy path."""
    monkeypatch.setenv("SUMMARY_RUNNING_TTL_SECONDS", "60")

    content = _make_content_with_chunks(db, ecosystem, vector_collection, "done.md")

    reservation = reserve_summarization_work(
        db,
        subject_type="document",
        subject_id=content.id,
        ecosystem_id=ecosystem.id,
        trigger_source="test_completed_setup",
    )
    db.commit()
    summary = db.query(Summary).get(reservation.summary_id)
    summary.status = "completed"
    summary.summary = "Real completed summary text."
    db.commit()

    queued = []
    import modules.tasks.summary_tasks as summary_tasks
    monkeypatch.setattr(
        summary_tasks.summarize_document,
        "apply_async",
        lambda kwargs=None, countdown=0, **_kw: queued.append(dict(kwargs or {})),
    )

    from modules.tasks.summary_bootstrap_tasks import (
        bootstrap_pending_document_summaries,
    )
    result = bootstrap_pending_document_summaries.apply(
        args=(ecosystem.id,), kwargs={"limit": 5}
    ).get()

    # The outer join filters out non-archived/non-draft rows; this doc
    # shouldn't even show up in the scan.
    assert result["processed"] == 0, result
    assert result["queued"] == 0, result
    assert result["stale_drafts_recovered"] == 0, result
    assert not queued
