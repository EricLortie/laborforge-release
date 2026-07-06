"""Unit tests for pinned (enforced) operating modes — Capability A / B-1.

Covers the pure pin decision (``is_mode_pinned``) and the activation-helper
threading (``set_operating_mode`` pin flag + ``clear_operating_mode``). The
graph_factory gating (``_build_operating_mode_tools`` returns ``[]`` when pinned)
is a thin guard over ``is_mode_pinned`` and is exercised end-to-end by the stack
integration test.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import modules.conversations.mode_activation as ma
from modules.conversations.mode_activation import clear_operating_mode
from modules.conversations.operating_mode_resolver import is_mode_pinned


def _agent(mode_policy="__unset__"):
    settings = {} if mode_policy == "__unset__" else {"mode_policy": mode_policy}
    return SimpleNamespace(id=1, ecosystem_id=1, settings=settings)


class _Conv:
    def __init__(self, meta=None):
        self.conversation_metadata = dict(meta or {})


# --- is_mode_pinned: the pure decision ---

def test_cooperative_by_default():
    assert is_mode_pinned(_agent(), {"operating_mode": "investigate"}, "investigate") is False


def test_no_active_slug_is_never_pinned():
    assert is_mode_pinned(_agent(), {"operating_mode_pinned": True}, None) is False
    assert is_mode_pinned(_agent(), {"operating_mode_pinned": True}, "") is False


def test_per_conversation_pin():
    assert is_mode_pinned(_agent(), {"operating_mode_pinned": True}, "respond") is True


def test_pin_flag_must_be_exactly_true():
    # only the boolean True pins — a truthy string / False must not
    assert is_mode_pinned(_agent(), {"operating_mode_pinned": False}, "respond") is False
    assert is_mode_pinned(_agent(), {"operating_mode_pinned": "yes"}, "respond") is False


def test_policy_pin_list():
    agent = _agent({"pinned": ["respond", "triage"]})
    assert is_mode_pinned(agent, {}, "respond") is True
    assert is_mode_pinned(agent, {}, "triage") is True
    assert is_mode_pinned(agent, {}, "investigate") is False


def test_policy_pin_must_be_a_list():
    assert is_mode_pinned(_agent({"pinned": "respond"}), {}, "respond") is False


def test_either_source_pins():
    assert is_mode_pinned(_agent({"pinned": []}), {"operating_mode_pinned": True}, "x") is True


def test_none_metadata_is_safe():
    assert is_mode_pinned(_agent(), None, "respond") is False


# --- set_operating_mode / clear_operating_mode: pin threading ---

def _set(agent, conv, slug, pinned):
    db = MagicMock()
    mode = SimpleNamespace(enforcement="strict", display_name=slug.title())
    with patch.object(ma, "_lookup_mode", return_value=mode), patch(
        "modules.conversations.operating_mode_resolver.is_mode_allowed_for_agent",
        return_value=True,
    ):
        return ma.set_operating_mode(db, agent, conv, slug, pinned=pinned)


def test_set_pinned_writes_flag_and_locks_message():
    conv = _Conv()
    res = _set(_agent(), conv, "respond", pinned=True)
    assert res["success"] and res["pinned"] is True
    assert conv.conversation_metadata["operating_mode"] == "respond"
    assert conv.conversation_metadata["operating_mode_pinned"] is True
    assert "cannot exit this mode yourself" in res["message"]


def test_set_cooperative_clears_stale_pin():
    conv = _Conv({"operating_mode_pinned": True})
    res = _set(_agent(), conv, "investigate", pinned=False)
    assert res["pinned"] is False
    assert "operating_mode_pinned" not in conv.conversation_metadata
    assert "Call exit_mode" in res["message"]


def test_clear_pops_mode_and_pin():
    conv = _Conv({"operating_mode": "respond", "operating_mode_pinned": True})
    res = clear_operating_mode(MagicMock(), conv)
    assert res["success"] is True
    assert "operating_mode" not in conv.conversation_metadata
    assert "operating_mode_pinned" not in conv.conversation_metadata
