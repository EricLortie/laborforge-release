"""Regression: the three observability-counter blocks in
``ConversationGraphExecutor._execute_turn_impl`` must PERSIST their running
totals on every turn, not just the first.

``Conversation.conversation_metadata`` is JSONB wrapped in
``MutableDict.as_mutable`` (see ``modules/_models_core.py``, PR #848). The
wrapper tracks **top-level** key mutations, but NOT **nested** ones. The three
counter blocks all share this shape::

    if conversation.conversation_metadata is None:
        conversation.conversation_metadata = {}
    if "history_repairs" not in conversation.conversation_metadata:
        conversation.conversation_metadata["history_repairs"] = {...}   # top-level
    block = conversation.conversation_metadata["history_repairs"]
    block["total_repairs"] = block.get("total_repairs", 0) + n          # NESTED
    ...
    self.db.commit()

On the FIRST turn the top-level ``[...] = {...}`` set marks the column dirty, so
the whole value (including the nested increments that follow) flushes. On every
SUBSEQUENT turn the key already exists, so only nested writes happen — the
column is never marked dirty and ``commit()`` emits no UPDATE. The running
totals (``total_repairs``, ``total_caps_applied``, the bounded ``*_history``
lists, ...) silently freeze at their first-turn values.

These tests can't drive the real ``_execute_turn_impl`` (a ~2,400-line
LLM-driven method), so each block's exact mutation sequence is replicated
verbatim below behind a ``flag_modified`` toggle. The ``*_persists_*`` tests
prove the fix (the second turn's increment survives a real DB round-trip); the
``*_regression_*`` tests pin the pre-fix data-loss shape so the replication is
provably non-vacuous — ``flag_modified`` is load-bearing, not decorative. This
mirrors the dual structure of
``tests/unit/models/test_conversation_metadata_mutation_tracking.py::
test_nested_mutation_alone_is_not_tracked_but_flag_modified_persists``.

If the production blocks ever change shape, update the replicas here to match.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy.orm.attributes import flag_modified

from modules.models import Conversation, Ecosystem


@pytest.fixture
def db(db_session):
    return db_session


def _make_conv(db, metadata=None):
    """Create + commit a Conversation, returned freshly so its
    ``conversation_metadata`` is the MutableDict-coerced value (mirrors the
    production path: load row, mutate, commit)."""
    eco = Ecosystem(
        name=f"GEC-{uuid4().hex[:6]}",
        slug=f"gec-{uuid4().hex[:6]}",
        is_active=True,
        settings={},
    )
    db.add(eco)
    db.flush()

    conv = Conversation(
        slug=f"gec-{uuid4().hex[:8]}",
        ecosystem_id=eco.id,
        conversation_type="user-agent",
        status="active",
        conversation_metadata=metadata,
    )
    db.add(conv)
    db.commit()  # expire_on_commit -> next attribute access reloads from DB
    return conv


# ---------------------------------------------------------------------------
# Verbatim replicas of the three counter blocks (graph_executor.py). Each
# performs the nested mutation and commits; ``fix`` toggles the flag_modified
# call that the production fix adds immediately before the commit.
# ---------------------------------------------------------------------------

def _run_history_repair_counter(db, conversation, repair_metadata, sanitize_mode, *, fix):
    if conversation.conversation_metadata is None:
        conversation.conversation_metadata = {}

    if "history_repairs" not in conversation.conversation_metadata:
        conversation.conversation_metadata["history_repairs"] = {
            "total_repairs": 0,
            "total_collapses": 0,
            "total_boundary_fixes": 0,
            "repair_history": [],
        }

    history_repairs = conversation.conversation_metadata["history_repairs"]
    history_repairs["total_repairs"] = history_repairs.get("total_repairs", 0) + repair_metadata.get("repair_count", 0)
    history_repairs["total_collapses"] = history_repairs.get("total_collapses", 0) + repair_metadata.get("collapse_count", 0)
    history_repairs["total_boundary_fixes"] = history_repairs.get("total_boundary_fixes", 0) + repair_metadata.get("boundary_fixes", 0)

    repair_event = {
        "timestamp": repair_metadata.get("last_repair"),
        "repair_count": repair_metadata.get("repair_count", 0),
        "collapse_count": repair_metadata.get("collapse_count", 0),
        "boundary_fixes": repair_metadata.get("boundary_fixes", 0),
        "orphaned_results_dropped": repair_metadata.get("orphaned_results_dropped", 0),
        "mode": sanitize_mode,
    }
    repair_history = history_repairs.get("repair_history", [])
    repair_history.append(repair_event)
    history_repairs["repair_history"] = repair_history[-50:]
    history_repairs["last_repair"] = repair_metadata.get("last_repair")

    if fix:
        flag_modified(conversation, "conversation_metadata")
    db.commit()


def _run_scratchpad_cap_counter(db, conversation, cap_metadata, *, fix):
    if conversation.conversation_metadata is None:
        conversation.conversation_metadata = {}

    if "scratchpad_caps" not in conversation.conversation_metadata:
        conversation.conversation_metadata["scratchpad_caps"] = {
            "total_caps_applied": 0,
            "total_deduplications": 0,
            "total_signatures_stripped": 0,
            "cap_history": [],
        }

    scratchpad_caps = conversation.conversation_metadata["scratchpad_caps"]
    scratchpad_caps["total_caps_applied"] = scratchpad_caps.get("total_caps_applied", 0) + (
        1 if cap_metadata.get("size_capped") or cap_metadata.get("entries_capped") else 0
    )
    scratchpad_caps["total_deduplications"] = scratchpad_caps.get("total_deduplications", 0) + cap_metadata.get("deduplicated_entries", 0)
    scratchpad_caps["total_signatures_stripped"] = scratchpad_caps.get("total_signatures_stripped", 0) + cap_metadata.get("signatures_stripped", 0)

    cap_event = {
        "timestamp": cap_metadata.get("last_cap"),
        "deduplicated_entries": cap_metadata.get("deduplicated_entries", 0),
        "signatures_stripped": cap_metadata.get("signatures_stripped", 0),
        "size_capped": cap_metadata.get("size_capped", False),
        "entries_capped": cap_metadata.get("entries_capped", False),
    }
    cap_history = scratchpad_caps.get("cap_history", [])
    cap_history.append(cap_event)
    scratchpad_caps["cap_history"] = cap_history[-50:]
    scratchpad_caps["last_cap"] = cap_metadata.get("last_cap")

    if fix:
        flag_modified(conversation, "conversation_metadata")
    db.commit()


def _run_todo_cap_counter(db, conversation, todo_cap_metadata, *, fix):
    if conversation.conversation_metadata is None:
        conversation.conversation_metadata = {}

    if "todo_caps" not in conversation.conversation_metadata:
        conversation.conversation_metadata["todo_caps"] = {
            "total_caps_applied": 0,
            "total_deduplications": 0,
            "cap_history": [],
        }

    todo_caps = conversation.conversation_metadata["todo_caps"]
    todo_caps["total_caps_applied"] = todo_caps.get("total_caps_applied", 0) + (
        1 if todo_cap_metadata.get("entries_capped") or todo_cap_metadata.get("size_capped") else 0
    )
    todo_caps["total_deduplications"] = todo_caps.get("total_deduplications", 0) + todo_cap_metadata.get("deduplicated_entries", 0)

    cap_event = {
        "timestamp": todo_cap_metadata.get("last_cap"),
        "deduplicated_entries": todo_cap_metadata.get("deduplicated_entries", 0),
        "invalid_dropped": todo_cap_metadata.get("invalid_dropped", 0),
        "size_capped": todo_cap_metadata.get("size_capped", False),
        "entries_capped": todo_cap_metadata.get("entries_capped", False),
    }
    cap_history = todo_caps.get("cap_history", [])
    cap_history.append(cap_event)
    todo_caps["cap_history"] = cap_history[-50:]
    todo_caps["last_cap"] = todo_cap_metadata.get("last_cap")

    if fix:
        flag_modified(conversation, "conversation_metadata")
    db.commit()


# ---------------------------------------------------------------------------
# history_repairs
# ---------------------------------------------------------------------------

def test_history_repair_counter_persists_across_turns(db):
    """Two turns -> totals accumulate. The second turn's increment must survive
    a real DB round-trip (the fix)."""
    conv = _make_conv(db, None)
    meta = {"repair_count": 2, "collapse_count": 1, "boundary_fixes": 3, "last_repair": "t1"}

    _run_history_repair_counter(db, conv, meta, "collapse", fix=True)
    _run_history_repair_counter(db, conv, meta, "collapse", fix=True)

    db.expire_all()
    reloaded = db.query(Conversation).get(conv.id)
    hr = reloaded.conversation_metadata["history_repairs"]
    assert hr["total_repairs"] == 4, hr           # 2 + 2
    assert hr["total_collapses"] == 2, hr
    assert hr["total_boundary_fixes"] == 6, hr
    assert len(hr["repair_history"]) == 2, hr     # both turns recorded


def test_history_repair_counter_regression_without_flag_modified_loses_turn(db):
    """Pre-fix shape: the nested-only second turn never flushes, so the totals
    freeze at the first turn's value. Documents the bug the fix closes."""
    conv = _make_conv(db, None)
    meta = {"repair_count": 2, "collapse_count": 1, "boundary_fixes": 3, "last_repair": "t1"}

    _run_history_repair_counter(db, conv, meta, "collapse", fix=False)
    _run_history_repair_counter(db, conv, meta, "collapse", fix=False)

    db.expire_all()
    reloaded = db.query(Conversation).get(conv.id)
    hr = reloaded.conversation_metadata["history_repairs"]
    assert hr["total_repairs"] == 2, hr           # only the first turn persisted
    assert len(hr["repair_history"]) == 1, hr


# ---------------------------------------------------------------------------
# scratchpad_caps
# ---------------------------------------------------------------------------

def test_scratchpad_cap_counter_persists_across_turns(db):
    conv = _make_conv(db, None)
    meta = {"size_capped": True, "deduplicated_entries": 4, "signatures_stripped": 1, "last_cap": "t1"}

    _run_scratchpad_cap_counter(db, conv, meta, fix=True)
    _run_scratchpad_cap_counter(db, conv, meta, fix=True)

    db.expire_all()
    reloaded = db.query(Conversation).get(conv.id)
    sc = reloaded.conversation_metadata["scratchpad_caps"]
    assert sc["total_caps_applied"] == 2, sc      # 1 + 1
    assert sc["total_deduplications"] == 8, sc     # 4 + 4
    assert sc["total_signatures_stripped"] == 2, sc
    assert len(sc["cap_history"]) == 2, sc


def test_scratchpad_cap_counter_regression_without_flag_modified_loses_turn(db):
    conv = _make_conv(db, None)
    meta = {"size_capped": True, "deduplicated_entries": 4, "signatures_stripped": 1, "last_cap": "t1"}

    _run_scratchpad_cap_counter(db, conv, meta, fix=False)
    _run_scratchpad_cap_counter(db, conv, meta, fix=False)

    db.expire_all()
    reloaded = db.query(Conversation).get(conv.id)
    sc = reloaded.conversation_metadata["scratchpad_caps"]
    assert sc["total_caps_applied"] == 1, sc       # frozen at first turn
    assert sc["total_deduplications"] == 4, sc
    assert len(sc["cap_history"]) == 1, sc


# ---------------------------------------------------------------------------
# todo_caps
# ---------------------------------------------------------------------------

def test_todo_cap_counter_persists_across_turns(db):
    conv = _make_conv(db, None)
    meta = {"entries_capped": True, "deduplicated_entries": 5, "invalid_dropped": 2, "last_cap": "t1"}

    _run_todo_cap_counter(db, conv, meta, fix=True)
    _run_todo_cap_counter(db, conv, meta, fix=True)

    db.expire_all()
    reloaded = db.query(Conversation).get(conv.id)
    tc = reloaded.conversation_metadata["todo_caps"]
    assert tc["total_caps_applied"] == 2, tc       # 1 + 1
    assert tc["total_deduplications"] == 10, tc     # 5 + 5
    assert len(tc["cap_history"]) == 2, tc


def test_todo_cap_counter_regression_without_flag_modified_loses_turn(db):
    conv = _make_conv(db, None)
    meta = {"entries_capped": True, "deduplicated_entries": 5, "invalid_dropped": 2, "last_cap": "t1"}

    _run_todo_cap_counter(db, conv, meta, fix=False)
    _run_todo_cap_counter(db, conv, meta, fix=False)

    db.expire_all()
    reloaded = db.query(Conversation).get(conv.id)
    tc = reloaded.conversation_metadata["todo_caps"]
    assert tc["total_caps_applied"] == 1, tc       # frozen at first turn
    assert tc["total_deduplications"] == 5, tc
    assert len(tc["cap_history"]) == 1, tc
