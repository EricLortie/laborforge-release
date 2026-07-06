"""Per-site regression tests for the ``Conversation.conversation_metadata``
in-place-mutation persistence bug (see
``tests/unit/models/test_conversation_metadata_mutation_tracking.py`` for the
column-level mechanism and ``modules/_models_core.py`` for the MutableDict fix).

Each test drives a *real* production write site that used the buggy
"``m = conv.conversation_metadata or {}; m[k] = v; conv.conversation_metadata =
m``" shape, then forces a DB reload (``expire_all``) to prove the write
persists. They fail against a bare JSONB column and pass with MutableDict.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from modules.models import Conversation, Ecosystem


@pytest.fixture
def db(db_session):
    return db_session


def _make_conv(db, metadata, **extra):
    eco = Ecosystem(
        name=f"CM-{uuid4().hex[:6]}",
        slug=f"cm-{uuid4().hex[:6]}",
        is_active=True,
        settings={},
    )
    db.add(eco)
    db.flush()

    conv = Conversation(
        slug=f"cm-{uuid4().hex[:8]}",
        ecosystem_id=eco.id,
        conversation_type="user-agent",
        status="active",
        conversation_metadata=metadata,
        **extra,
    )
    db.add(conv)
    db.commit()
    return conv


def test_summarization_session_update_activity_persists(db):
    """summarization_session_service.py:~253 — increment items_processed."""
    from modules.services.summarization_session_service import SummarizationSessionService

    conv = _make_conv(db, {"items_processed": 5}, session_type="summarization")

    SummarizationSessionService(db).update_session_activity(conv.id, increment_items=True)

    db.expire_all()
    reloaded = db.query(Conversation).get(conv.id)
    assert reloaded.conversation_metadata.get("items_processed") == 6
    assert "last_item_at" in reloaded.conversation_metadata


def test_summarization_session_close_session_persists(db):
    """summarization_session_service.py:~301 — record close reason in metadata."""
    from modules.services.summarization_session_service import SummarizationSessionService

    conv = _make_conv(db, {"items_processed": 2}, session_type="summarization")

    SummarizationSessionService(db).close_session(conv.id, reason="test-reason")

    db.expire_all()
    reloaded = db.query(Conversation).get(conv.id)
    assert reloaded.status == "archived"
    assert reloaded.conversation_metadata.get("close_reason") == "test-reason"
    assert "closed_at" in reloaded.conversation_metadata


def test_internal_summaries_update_metadata_persists(db):
    """internal_summaries.py:~339 — mark summarization completed."""
    from modules.api.internal_summaries import _update_conversation_summarization_metadata

    conv = _make_conv(db, {"purpose": "x", "summarization": {"status": "stale"}})
    summary = SimpleNamespace(id=42, version=3, updated_at=None)

    _update_conversation_summarization_metadata(db, conv.id, summary)

    db.expire_all()
    reloaded = db.query(Conversation).get(conv.id)
    assert reloaded.conversation_metadata["summarization"]["status"] == "completed"
    assert reloaded.conversation_metadata["summarization"]["summary_id"] == 42
    # Unrelated top-level keys must survive the merge.
    assert reloaded.conversation_metadata["purpose"] == "x"


def test_external_agent_router_persist_session_id_persists(db):
    """external_agent_router.py:~1131 — persist the A2A session id."""
    from modules.conversations.external_agent_router import ExternalAgentRouter

    conv = _make_conv(db, {"existing": "keep"})

    ExternalAgentRouter(db)._persist_session_id(conv, "sess-abc", "openclaw")

    db.expire_all()
    reloaded = db.query(Conversation).get(conv.id)
    assert reloaded.conversation_metadata.get("a2a_context_id") == "sess-abc"
    assert reloaded.conversation_metadata.get("a2a_provider") == "openclaw"
    assert reloaded.conversation_metadata.get("existing") == "keep"
