"""Regression: the post-seed deterministic summary backfill must tolerate a
concurrent summary insert (the async LLM summarizer that runs once the seeding
gate clears) instead of failing the whole audit batch with a uq_summary_subject
UniqueViolation — which surfaced as a spurious seed exit 14 on the first credited
prod launch (2026-06-13)."""

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from sqlalchemy.exc import IntegrityError

import modules.seeding.post_seed_content_audit as psca


def _fake_content(cid=48):
    return SimpleNamespace(
        id=cid,
        ecosystem_id=7,
        filename=f"doc{cid}.md",
        path=None,  # no file read
        vector_processing_status="completed",
        vector_document_id="d",
        vector_collection_id="c",
    )


def _db_with(candidate, flush_raises):
    db = MagicMock()

    def query_side(model):
        q = MagicMock()
        if getattr(model, "__name__", "") == "Summary":
            q.filter.return_value.all.return_value = []  # existing_summaries empty
        else:  # Content candidates query (3 filters -> order_by -> limit -> all)
            (
                q.filter.return_value.filter.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value
            ) = [candidate]
        return q

    db.query.side_effect = query_side

    @contextmanager
    def _savepoint():
        yield  # does not suppress exceptions (mirrors real begin_nested)

    db.begin_nested.side_effect = _savepoint
    if flush_raises:
        db.flush.side_effect = IntegrityError("INSERT", {}, Exception("dup"))
    return db


def _patches(db):
    # Don't patch Summary — the existing_summaries query references its class
    # attributes (Summary.subject_type/status). A transient Summary(**kwargs)
    # instance needs no DB; db is mocked so nothing persists.
    return (
        patch.object(psca, "SessionLocal", return_value=db),
        patch.object(psca, "_fallback_summary_text", return_value="x"),
    )


def test_tolerates_concurrent_summary_race():
    db = _db_with(_fake_content(), flush_raises=True)
    p1, p2 = _patches(db)
    with p1, p2:
        created = psca._create_deterministic_summary_backfill(limit=5)
    assert created == 0  # collided row skipped, not counted
    db.commit.assert_not_called()  # nothing created -> no batch commit; no exception


def test_inserts_when_no_conflict():
    db = _db_with(_fake_content(), flush_raises=False)
    p1, p2 = _patches(db)
    with p1, p2:
        created = psca._create_deterministic_summary_backfill(limit=5)
    assert created == 1
    db.commit.assert_called_once()
