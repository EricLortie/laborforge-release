"""Unit tests for interactive operating-mode activation (Capability A / A6)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from modules.conversations.mode_activation import set_operating_mode, clear_operating_mode


def _agent(policy="__unset__", eco=1):
    settings = {} if policy == "__unset__" else {"mode_policy": policy}
    return SimpleNamespace(id=1, ecosystem_id=eco, settings=settings)


def _conv(meta=None):
    return SimpleNamespace(id=10, conversation_metadata=meta)


def _db_returning(mode):
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = mode
    return db


def test_set_requires_slug():
    r = set_operating_mode(_db_returning(None), _agent(), _conv(), "  ")
    assert r["success"] is False and "required" in r["error"]


def test_set_denied_by_policy_before_lookup():
    db = _db_returning(SimpleNamespace(slug="investigate"))
    r = set_operating_mode(db, _agent("deny"), _conv(), "investigate")
    assert r["success"] is False and "not permitted" in r["error"]
    db.query.assert_not_called()  # the mode_policy gate fires before any DB lookup


def test_set_allowlist_blocks_non_listed():
    db = _db_returning(SimpleNamespace(slug="x"))
    r = set_operating_mode(db, _agent({"allowlist": ["audit"]}), _conv(), "investigate")
    assert r["success"] is False
    db.query.assert_not_called()


def test_set_mode_not_found():
    r = set_operating_mode(_db_returning(None), _agent(), _conv(), "ghost")
    assert r["success"] is False and "not found" in r["error"]


def test_set_success_mutates_metadata_and_preserves_other_keys():
    mode = SimpleNamespace(slug="investigate", display_name="Investigate", enforcement="strict")
    db = _db_returning(mode)
    conv = _conv({"foo": "bar"})
    r = set_operating_mode(db, _agent(), conv, "investigate")
    assert r["success"] is True
    assert conv.conversation_metadata["operating_mode"] == "investigate"
    assert conv.conversation_metadata["foo"] == "bar"  # other metadata untouched
    assert "NEXT turn" in r["message"]
    db.commit.assert_called_once()


def test_set_advisory_message_differs():
    mode = SimpleNamespace(slug="x", display_name="X", enforcement="advisory")
    r = set_operating_mode(_db_returning(mode), _agent(), _conv(), "x")
    assert r["success"] is True and "advisory" in r["message"].lower()


def test_clear_returns_previous_and_preserves_other_keys():
    conv = _conv({"operating_mode": "audit", "keep": 1})
    db = MagicMock()
    r = clear_operating_mode(db, conv)
    assert r["success"] is True and r["previous_mode"] == "audit"
    assert "operating_mode" not in conv.conversation_metadata
    assert conv.conversation_metadata["keep"] == 1
    db.commit.assert_called_once()


def test_clear_idempotent_when_none_active():
    conv = _conv({})
    r = clear_operating_mode(MagicMock(), conv)
    assert r["success"] is True and r["previous_mode"] is None
