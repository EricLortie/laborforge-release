"""Regression: ``Conversation.conversation_metadata`` must persist in-place
top-level key mutations.

The column is JSONB wrapped in ``MutableDict.as_mutable`` (see
``modules/_models_core.py``). Before the wrapper it was a *bare* JSONB, so
SQLAlchemy only flushed the attribute when it was reassigned to a **different**
object. The ubiquitous production pattern

    m = conv.conversation_metadata or {}   # same ref when already a dict
    m["k"] = v                             # in-place mutate
    conv.conversation_metadata = m         # reassign the SAME ref
    db.commit()                            # -> no UPDATE emitted, write lost

silently dropped the write. It froze the agent-onboarding ``stage`` at
'welcome' for entire flows on prod (PR #840) and lurked in ~10 other write
sites (summarization metadata, A2A session ids, scheduler context, agent-agent
participant tracking, federated-visibility audit log, ...).

Each test below commits, ``expire_all()``s, and re-reads from the DB so it
proves a real UPDATE was emitted — not just that the in-memory object looks
right. Tests 1-3 fail against a bare JSONB column and pass with MutableDict.
The last test pins the *boundary* of the fix: nested mutation is NOT tracked
and still needs ``flag_modified`` / a fresh-dict reassignment.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from modules.models import Conversation, Ecosystem


@pytest.fixture
def db(db_session):
    return db_session


def _make_conv(db, metadata):
    """Create + commit a Conversation, then return it freshly loaded so its
    ``conversation_metadata`` is the MutableDict-coerced value (mirrors the
    production path: load row, mutate, commit)."""
    eco = Ecosystem(
        name=f"MD-{uuid4().hex[:6]}",
        slug=f"md-{uuid4().hex[:6]}",
        is_active=True,
        settings={},
    )
    db.add(eco)
    db.flush()

    conv = Conversation(
        slug=f"md-{uuid4().hex[:8]}",
        ecosystem_id=eco.id,
        conversation_type="user-agent",
        status="active",
        conversation_metadata=metadata,
    )
    db.add(conv)
    db.commit()  # expire_on_commit -> next attribute access reloads from DB
    return conv


def test_inplace_mutate_then_reassign_same_ref_persists(db):
    """The exact bug shape: mutate the existing dict, reassign the same ref."""
    conv = _make_conv(db, {"purpose": "agent_onboarding", "stage": "welcome"})

    meta = conv.conversation_metadata or {}      # same ref
    meta["stage"] = "ecosystem_context"          # in-place top-level mutate
    conv.conversation_metadata = meta            # reassign SAME ref
    db.commit()

    db.expire_all()
    reloaded = db.query(Conversation).get(conv.id)
    assert reloaded.conversation_metadata.get("stage") == "ecosystem_context", \
        reloaded.conversation_metadata
    # Sibling keys must survive (the reassignment must not clobber the dict).
    assert reloaded.conversation_metadata.get("purpose") == "agent_onboarding"


def test_pure_inplace_setitem_without_reassignment_persists(db):
    """Strongest MutableDict proof: a bare __setitem__ with no reassignment."""
    conv = _make_conv(db, {"a": 1})

    conv.conversation_metadata["b"] = 2          # no reassignment at all
    db.commit()

    db.expire_all()
    reloaded = db.query(Conversation).get(conv.id)
    assert reloaded.conversation_metadata == {"a": 1, "b": 2}


def test_update_method_persists(db):
    """``.update({...})`` (the conversation_upgrade.py shape) is top-level
    and must be tracked even though it never reassigns the attribute."""
    conv = _make_conv(db, {"a": 1})

    conv.conversation_metadata.update({"b": 2, "c": 3})
    db.commit()

    db.expire_all()
    reloaded = db.query(Conversation).get(conv.id)
    assert reloaded.conversation_metadata == {"a": 1, "b": 2, "c": 3}


def test_none_metadata_then_assign_persists(db):
    """The ``col or {}`` path when the column starts NULL: a fresh dict is
    built, mutated, then assigned. MutableDict must coerce the plain dict."""
    conv = _make_conv(db, None)

    meta = conv.conversation_metadata or {}      # None -> fresh {}
    meta["k"] = "v"
    conv.conversation_metadata = meta            # coerced + marked dirty
    db.commit()

    db.expire_all()
    reloaded = db.query(Conversation).get(conv.id)
    assert reloaded.conversation_metadata == {"k": "v"}


def test_isinstance_dict_still_true(db):
    """Lots of call sites guard on ``isinstance(meta, dict)``. MutableDict is a
    dict subclass, so that contract must still hold after the wrapper change."""
    conv = _make_conv(db, {"x": 1})
    assert isinstance(conv.conversation_metadata, dict)


def test_nested_mutation_alone_is_not_tracked_but_flag_modified_persists(db):
    """Pins the boundary of the fix: MutableDict tracks only TOP-LEVEL keys.

    A nested-only mutation (``meta["a"]["b"] = ...`` with no top-level set) is
    NOT auto-tracked; the call site must use ``flag_modified`` or a fresh-dict
    reassignment. ``context_reset.py`` already does the former — this test
    documents why that is required.
    """
    conv = _make_conv(db, {"summarization": {"status": "stale"}})

    # Nested-only mutation -> dropped.
    conv.conversation_metadata["summarization"]["status"] = "completed"
    db.commit()
    db.expire_all()
    reloaded = db.query(Conversation).get(conv.id)
    assert reloaded.conversation_metadata["summarization"]["status"] == "stale"

    # Escape hatch: flag_modified forces the column dirty.
    from sqlalchemy.orm.attributes import flag_modified
    reloaded.conversation_metadata["summarization"]["status"] = "completed"
    flag_modified(reloaded, "conversation_metadata")
    db.commit()
    db.expire_all()
    reloaded2 = db.query(Conversation).get(conv.id)
    assert reloaded2.conversation_metadata["summarization"]["status"] == "completed"
