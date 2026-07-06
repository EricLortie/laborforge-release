"""Unit tests for incident lockdown of operating modes — Capability A / C-3."""
from types import SimpleNamespace
from unittest.mock import MagicMock

from modules.conversations.mode_lockdown import (
    LOCKDOWN_MODE,
    locked_down_policy,
    lifted_policy,
    is_locked_down,
    lockdown_agent_mode,
    lift_agent_lockdown,
)


# --- locked_down_policy / lifted_policy (pure) ---

def test_lock_from_no_policy():
    p = locked_down_policy(None)
    assert p["default"] == LOCKDOWN_MODE
    assert p["pinned"] == [LOCKDOWN_MODE]
    assert p["_lockdown"] == {"prior_default": None, "prior_pinned": None}


def test_lock_preserves_allowlist():
    p = locked_down_policy({"allowlist": ["respond", "investigate"]})
    assert p["allowlist"] == ["respond", "investigate"]  # preserved
    assert p["default"] == LOCKDOWN_MODE and p["pinned"] == [LOCKDOWN_MODE]


def test_lock_snapshots_prior_default_boot():
    p = locked_down_policy({"default": "respond", "pinned": ["respond"]})
    assert p["_lockdown"] == {"prior_default": "respond", "prior_pinned": ["respond"]}
    assert p["default"] == LOCKDOWN_MODE
    assert p["pinned"] == ["respond", LOCKDOWN_MODE]  # union, prior order preserved


def test_lock_is_idempotent():
    once = locked_down_policy({"default": "respond", "pinned": ["respond"]})
    assert locked_down_policy(once) == once


def test_lift_restores_prior_default_boot():
    locked = locked_down_policy({"default": "respond", "pinned": ["respond"]})
    assert lifted_policy(locked) == {"default": "respond", "pinned": ["respond"]}


def test_lift_restores_allowlist_only():
    assert lifted_policy(locked_down_policy({"allowlist": ["respond"]})) == {"allowlist": ["respond"]}


def test_lift_clears_when_empty():
    assert lifted_policy(locked_down_policy(None)) is None


def test_lift_noop_when_not_locked():
    assert lifted_policy({"default": "respond"}) == {"default": "respond"}
    assert lifted_policy(None) is None


def test_round_trip_restores_original():
    for original in (None, {"allowlist": ["respond"]}, {"default": "respond", "pinned": ["respond"]}):
        assert lifted_policy(locked_down_policy(original)) == (original or None)


# --- is_locked_down ---

def test_is_locked_down():
    locked = SimpleNamespace(settings={"mode_policy": locked_down_policy({"default": "respond"})})
    free = SimpleNamespace(settings={"mode_policy": {"default": "respond"}})
    assert is_locked_down(locked) is True
    assert is_locked_down(free) is False
    assert is_locked_down(SimpleNamespace(settings={})) is False


# --- DB helpers (mock agent + db) ---

def _agent(settings=None):
    return SimpleNamespace(id=3, ecosystem_id=1, settings=settings if settings is not None else {})


def test_lockdown_then_lift_round_trip():
    agent = _agent({"mode_policy": {"default": "respond", "pinned": ["respond"]}, "other": 1})
    db = MagicMock()
    res = lockdown_agent_mode(db, agent, reason="provider outage")
    assert res["success"] and res["mode"] == LOCKDOWN_MODE
    mp = agent.settings["mode_policy"]
    assert mp["default"] == LOCKDOWN_MODE and LOCKDOWN_MODE in mp["pinned"]
    assert agent.settings["other"] == 1  # other settings untouched
    assert agent.settings["mode_lockdown"]["reason"] == "provider outage"
    assert is_locked_down(agent)

    res2 = lift_agent_lockdown(db, agent)
    assert res2["success"] and res2["was_locked"] is True
    assert agent.settings["mode_policy"] == {"default": "respond", "pinned": ["respond"]}
    assert "mode_lockdown" not in agent.settings
    assert not is_locked_down(agent)


def test_lift_db_noop_when_not_locked():
    agent = _agent({"mode_policy": {"default": "respond"}})
    res = lift_agent_lockdown(MagicMock(), agent)
    assert res["success"] and res["was_locked"] is False
