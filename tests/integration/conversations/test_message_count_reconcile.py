"""Integration tests for Conversation.message_count reconciliation.

The after_insert/after_delete listener
(``modules/models/__init__.py:_register_conversation_counter_events``) keeps
``Conversation.message_count`` equal to the count of *real* messages on every
ORM Message write. ``reconcile_message_counts`` is the safety net that repairs
drift introduced by paths the listener can't see (bulk/Core inserts, legacy
rows, regressions).

These tests simulate drift with a Core UPDATE (which bypasses the ORM event,
exactly like a bulk insert would) and assert the reconciler restores the honest
count — never the raw row count — and is idempotent and grace-window aware.
"""
import pytest
from sqlalchemy import update

from modules.models import Conversation, Message
from modules.tasks.conversation_maintenance_tasks import reconcile_message_counts


def _mk_conv(db, eco_id):
    conv = Conversation(
        ecosystem_id=eco_id,
        title="__msgcount_reconcile_test__",
        message_count=0,
        status="active",
        conversation_type="test",
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


def _add_msg(db, cid, content="hi", meta=None):
    m = Message(
        conversation_id=cid,
        role="user",
        sender="user",
        sender_type="user",
        content=content,
        message_metadata=meta,
    )
    db.add(m)
    db.commit()
    return m


def _force_drift(db, cid, value):
    """Set message_count behind the listener's back — a Core UPDATE fires no
    ORM after_insert/after_update event, so this models bulk/legacy drift."""
    db.execute(update(Conversation).where(Conversation.id == cid).values(message_count=value))
    db.commit()


def _cleanup(db, cid):
    db.query(Message).filter(Message.conversation_id == cid).delete(synchronize_session=False)
    db.query(Conversation).filter(Conversation.id == cid).delete(synchronize_session=False)
    db.commit()


@pytest.mark.integration
def test_reconcile_fixes_overcount_and_is_idempotent(database_session, test_ecosystem):
    db = database_session
    conv = _mk_conv(db, test_ecosystem.id)
    try:
        _add_msg(db, conv.id, "one")
        _add_msg(db, conv.id, "two")
        db.refresh(conv)
        assert conv.message_count == 2  # listener maintained it

        _force_drift(db, conv.id, 99)  # inflate, as a hand-increment regression would
        db.refresh(conv)
        assert conv.message_count == 99

        res = reconcile_message_counts(db, conversation_ids=[conv.id])
        assert res["updated"] == 1
        db.refresh(conv)
        assert conv.message_count == 2  # honest count restored

        # Idempotent: a second pass finds nothing to fix.
        res2 = reconcile_message_counts(db, conversation_ids=[conv.id])
        assert res2["updated"] == 0
        db.refresh(conv)
        assert conv.message_count == 2
    finally:
        _cleanup(db, conv.id)


@pytest.mark.integration
def test_reconcile_targets_real_count_not_raw(database_session, test_ecosystem):
    db = database_session
    conv = _mk_conv(db, test_ecosystem.id)
    try:
        _add_msg(db, conv.id, "a real message")
        _add_msg(db, conv.id, "   ")  # debris: empty/whitespace content
        _add_msg(db, conv.id, "x", meta={"failure_intercepted": True})  # debris: failure marker
        db.refresh(conv)
        assert conv.message_count == 1  # listener counts only the real one
        assert db.query(Message).filter(Message.conversation_id == conv.id).count() == 3

        _force_drift(db, conv.id, 3)  # someone set it to the raw row count
        res = reconcile_message_counts(db, conversation_ids=[conv.id])
        assert res["updated"] == 1
        db.refresh(conv)
        # Must land on the REAL count (1), NOT the raw count (3) — otherwise it
        # would re-introduce debris and re-drift on the next listener fire.
        assert conv.message_count == 1
    finally:
        _cleanup(db, conv.id)


@pytest.mark.integration
def test_reconcile_grace_window_skips_fresh_rows(database_session, test_ecosystem):
    db = database_session
    conv = _mk_conv(db, test_ecosystem.id)
    try:
        _add_msg(db, conv.id, "one")
        _force_drift(db, conv.id, 50)

        # Freshly-written row (updated_at ~= now) is excluded by a 1h grace
        # window — the sweep must not race a possibly-in-flight conversation.
        res = reconcile_message_counts(
            db, limit=500, older_than_seconds=3600, conversation_ids=[conv.id]
        )
        assert res["updated"] == 0
        db.refresh(conv)
        assert conv.message_count == 50  # left alone

        # With no grace window it is repaired.
        res2 = reconcile_message_counts(db, conversation_ids=[conv.id])
        assert res2["updated"] == 1
        db.refresh(conv)
        assert conv.message_count == 1
    finally:
        _cleanup(db, conv.id)
