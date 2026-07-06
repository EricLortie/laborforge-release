"""Unit tests for the operating-mode escalation ladder — Capability A / C-2.

Covers the pure helpers `request_mode_escalation` (agent side) and
`resolve_mode_escalation` (operator approve/deny). The graph_factory
`request_mode_change` tool and the REST endpoint are thin wrappers exercised by
the stack integration test.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import modules.conversations.mode_activation as ma
from modules.conversations.mode_activation import (
    request_mode_escalation,
    resolve_mode_escalation,
)


def _agent(policy="__unset__"):
    settings = {} if policy == "__unset__" else {"mode_policy": policy}
    return SimpleNamespace(id=7, ecosystem_id=1, settings=settings)


class _Conv:
    def __init__(self, meta=None):
        self.conversation_metadata = dict(meta or {})


def _mode(slug="plan"):
    return SimpleNamespace(slug=slug, display_name=slug.title(), enforcement="strict")


# --- request_mode_escalation (agent asks for a wider mode) ---

def _request(agent, conv, target, reason="need to act", allowed=True, found=True):
    with patch.object(ma, "_lookup_mode", return_value=(_mode(target) if found else None)), patch(
        "modules.conversations.operating_mode_resolver.is_mode_allowed_for_agent", return_value=allowed
    ):
        return ma.request_mode_escalation(MagicMock(), agent, conv, target, reason)


def test_request_records_pending_escalation_without_changing_mode():
    conv = _Conv({"operating_mode": "investigate", "operating_mode_pinned": True})
    res = _request(_agent(), conv, "plan")
    assert res["success"] and res["target_mode"] == "plan"
    assert conv.conversation_metadata["mode_escalation"] == {
        "target_mode": "plan", "reason": "need to act", "status": "pending",
        "from_mode": "investigate", "requested_by_agent_id": 7,
    }
    # the active (pinned) mode is untouched — only a REQUEST is recorded
    assert conv.conversation_metadata["operating_mode"] == "investigate"
    assert conv.conversation_metadata["operating_mode_pinned"] is True


def test_request_refused_when_mode_not_permitted():
    conv = _Conv({"operating_mode": "investigate"})
    res = _request(_agent(), conv, "maintain", allowed=False)
    assert res["success"] is False and "not permitted" in res["error"]
    assert "mode_escalation" not in conv.conversation_metadata


def test_request_refused_for_unknown_mode():
    res = _request(_agent(), _Conv(), "nope", found=False)
    assert res["success"] is False and "not found" in res["error"]


def test_request_refused_when_already_in_target():
    res = _request(_agent(), _Conv({"operating_mode": "plan"}), "plan")
    assert res["success"] is False and "already in" in res["error"]


def test_request_requires_target():
    assert _request(_agent(), _Conv(), "")["success"] is False


# --- resolve_mode_escalation (operator approve / deny) ---

def _pending(target="plan"):
    return _Conv({
        "operating_mode": "investigate", "operating_mode_pinned": True,
        "mode_escalation": {"target_mode": target, "status": "pending", "from_mode": "investigate"},
    })


def test_approve_sets_mode_keeps_pin_and_clears_request():
    conv = _pending("plan")
    with patch.object(ma, "_lookup_mode", return_value=_mode("plan")), patch(
        "modules.conversations.operating_mode_resolver.is_mode_allowed_for_agent", return_value=True
    ):
        res = resolve_mode_escalation(MagicMock(), _agent(), conv, "approve", pinned=True)
    assert res["success"] and res["escalation"] == "approved"
    assert res["mode_slug"] == "plan" and res["pinned"] is True
    assert conv.conversation_metadata["operating_mode"] == "plan"
    assert conv.conversation_metadata["operating_mode_pinned"] is True
    assert "mode_escalation" not in conv.conversation_metadata


def test_deny_clears_request_without_changing_mode():
    conv = _pending("plan")
    res = resolve_mode_escalation(MagicMock(), _agent(), conv, "deny")
    assert res["success"] and res["escalation"] == "denied"
    assert conv.conversation_metadata["operating_mode"] == "investigate"  # unchanged
    assert "mode_escalation" not in conv.conversation_metadata


def test_resolve_is_noop_when_no_pending_request():
    conv = _Conv({"operating_mode": "investigate"})
    res = resolve_mode_escalation(MagicMock(), _agent(), conv, "approve")
    assert res["success"] is False and "No pending" in res["error"]
