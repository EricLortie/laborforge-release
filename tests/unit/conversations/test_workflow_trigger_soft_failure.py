"""Pin the regression: workflow_trigger must distinguish "execution
completed without raising" from "the load-bearing tool actually ran."

The document-summarization and conversation-analysis workflows both end
with a Summarizer agent that's *supposed* to call ``create_summary``.
But when the Summarizer's LLM call exhausts retries (rate limits,
provider outages, model unavailability) the workflow can return text
like ``"[ALL PROVIDERS FAILED]"`` without invoking ``create_summary``,
and the workflow execution itself exits ``status='completed'`` because
no node raised.

Before this fix, ``trigger_document_summarization`` /
``trigger_conversation_analysis`` returned ``success=True`` in that
case. The Celery wrapper then skipped the reservation-release path,
the Summary row stayed at ``status='draft'`` with the 75-char
reservation placeholder, and the bootstrap doctor had to recover it
15+ minutes later (or, before the doctor existed, never).

Fix: after the workflow execution reports completed, the trigger
verifies that the Summary row transitioned out of ``draft``. If not,
return ``success=False, soft_failure=True`` so the upstream wrapper
raises ``NonRetryableSummarizationError`` and the release path fires.

These tests pin the durable-outcome check directly.
"""

from __future__ import annotations

from typing import Any, AsyncIterator, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest


@pytest.fixture
def mock_async_db():
    """An async session that responds to the durable-Summary-status check
    with whatever the test sets up.
    """
    db = MagicMock()
    db.execute = AsyncMock()
    return db


def _make_chunk(status: str = "completed", **extra) -> Dict[str, Any]:
    chunk = {"execution_id": 42, "status": status}
    chunk.update(extra)
    return chunk


async def _stream(chunks):
    for c in chunks:
        yield c


def _patch_workflow_pipeline(monkeypatch, workflow_chunks, summary_status):
    """Bypass the real workflow executor and DB lookups, returning the
    chunk stream we want and the Summary.status the durable-outcome
    check should see.
    """
    # Stub the Summarizer-agent lookup.
    async def _find_summarizer(_db, _eco_id):
        agent = MagicMock()
        agent.id = 1
        return agent
    monkeypatch.setattr(
        "modules.conversations.workflow_trigger._find_summarizer_agent",
        _find_summarizer,
    )

    # Stub the workflow-row lookup AND the durable-Summary-status check.
    # Both go through self.db.execute(...). We dispatch by the order of
    # calls: first the workflow SELECT, then (after the stream runs) the
    # Summary.status SELECT.
    call_count = {"n": 0}

    async def _execute(_stmt):
        call_count["n"] += 1
        result = MagicMock()
        if call_count["n"] == 1:
            # First call: workflow row lookup
            workflow = MagicMock()
            workflow.id = 99
            result.scalar_one_or_none = MagicMock(return_value=workflow)
        else:
            # Second call: durable Summary.status check
            result.scalar_one_or_none = MagicMock(return_value=summary_status)
        return result

    # Stub the WorkflowExecutor's execute_workflow to return our chunk stream.
    class _StubExecutor:
        def execute_workflow(self, **_kw):
            return _stream(workflow_chunks)

    monkeypatch.setattr(
        "modules.conversations.workflow_trigger.WorkflowExecutor",
        _StubExecutor,
    )

    return _execute


@pytest.mark.asyncio
async def test_document_workflow_completed_but_summary_still_draft_returns_soft_failure(monkeypatch):
    """The regression: workflow exits completed, but Summary.status is
    still 'draft' → return success=False with soft_failure=True."""
    from modules.conversations.workflow_trigger import WorkflowTrigger

    execute_fn = _patch_workflow_pipeline(
        monkeypatch,
        workflow_chunks=[_make_chunk(status="completed")],
        summary_status="draft",  # The bug condition
    )

    db = MagicMock()
    db.execute = AsyncMock(side_effect=execute_fn)
    trigger = WorkflowTrigger(db, ecosystem_id=42)

    result = await trigger.trigger_document_summarization(
        content_id=1234,
        content_title="test.md",
        content_type="text/markdown",
        chunk_count=3,
        collection_name="test-coll",
    )

    assert result["success"] is False, result
    assert result.get("soft_failure") is True
    assert "create_summary" in (result.get("error") or "").lower() or "draft" in (result.get("error") or "").lower()
    assert result.get("workflow_execution_id") == 42


@pytest.mark.asyncio
async def test_document_workflow_completed_and_summary_completed_returns_success(monkeypatch):
    """Sanity: when create_summary did run (Summary.status == 'completed'),
    the trigger reports success=True."""
    from modules.conversations.workflow_trigger import WorkflowTrigger

    execute_fn = _patch_workflow_pipeline(
        monkeypatch,
        workflow_chunks=[_make_chunk(status="completed")],
        summary_status="completed",  # Tool was called, row transitioned
    )

    db = MagicMock()
    db.execute = AsyncMock(side_effect=execute_fn)
    trigger = WorkflowTrigger(db, ecosystem_id=42)

    result = await trigger.trigger_document_summarization(
        content_id=1234,
        content_title="test.md",
        content_type="text/markdown",
        chunk_count=3,
        collection_name="test-coll",
    )

    assert result["success"] is True, result
    assert "soft_failure" not in result or result["soft_failure"] is False


@pytest.mark.asyncio
async def test_document_workflow_completed_but_summary_missing_returns_soft_failure(monkeypatch):
    """If the workflow exited completed but there's no Summary row at
    all, that's also a soft failure (create_summary was never called)."""
    from modules.conversations.workflow_trigger import WorkflowTrigger

    execute_fn = _patch_workflow_pipeline(
        monkeypatch,
        workflow_chunks=[_make_chunk(status="completed")],
        summary_status=None,  # Row doesn't exist
    )

    db = MagicMock()
    db.execute = AsyncMock(side_effect=execute_fn)
    trigger = WorkflowTrigger(db, ecosystem_id=42)

    result = await trigger.trigger_document_summarization(
        content_id=1234,
        content_title="test.md",
        content_type="text/markdown",
        chunk_count=3,
        collection_name="test-coll",
    )

    assert result["success"] is False
    assert result.get("soft_failure") is True
    assert "missing" in (result.get("error") or "").lower()


@pytest.mark.asyncio
async def test_document_workflow_chunk_failure_still_reports_hard_failure(monkeypatch):
    """The existing hard-failure path (last_chunk.status != 'completed')
    must still work — pinning we didn't accidentally reshape it."""
    from modules.conversations.workflow_trigger import WorkflowTrigger

    execute_fn = _patch_workflow_pipeline(
        monkeypatch,
        workflow_chunks=[_make_chunk(status="failed", error="boom")],
        summary_status="completed",  # irrelevant; never gets checked
    )

    db = MagicMock()
    db.execute = AsyncMock(side_effect=execute_fn)
    trigger = WorkflowTrigger(db, ecosystem_id=42)

    result = await trigger.trigger_document_summarization(
        content_id=1234,
        content_title="test.md",
        content_type="text/markdown",
        chunk_count=3,
        collection_name="test-coll",
    )

    assert result["success"] is False
    # Hard failure (not soft) — the chunk status itself was non-completed
    assert result.get("soft_failure") is not True
    assert "boom" in (result.get("error") or "")


@pytest.mark.asyncio
async def test_conversation_analysis_same_soft_failure_contract(monkeypatch):
    """trigger_conversation_analysis shares the same shape — pin the
    parallel regression."""
    from modules.conversations.workflow_trigger import WorkflowTrigger

    execute_fn = _patch_workflow_pipeline(
        monkeypatch,
        workflow_chunks=[_make_chunk(status="completed")],
        summary_status="draft",
    )

    db = MagicMock()
    db.execute = AsyncMock(side_effect=execute_fn)
    trigger = WorkflowTrigger(db, ecosystem_id=42)

    result = await trigger.trigger_conversation_analysis(
        conversation_id=789,
    )

    assert result["success"] is False, result
    assert result.get("soft_failure") is True
    assert result.get("workflow_execution_id") == 42
