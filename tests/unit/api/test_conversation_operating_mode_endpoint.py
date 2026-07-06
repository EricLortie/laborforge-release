"""Unit tests for PUT /conversations/{slug}/operating-mode (Capability A / A9 Phase 1).

Exercises the endpoint function directly with the heavy deps patched: the conversation
lookup, the write gate, and the A6 set/clear helpers. Runs in CI/container (importing
modules.api.conversations pulls the full backend).
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

import modules.api.conversations as conv
from modules.api.conversations import (
    set_conversation_operating_mode,
    OperatingModeSetRequest,
)


async def _noop_async(*a, **k):
    return None


def _call(mode_slug, *, can_continue=True, agent="__agent__", set_result=None, clear_result=None):
    conversation = SimpleNamespace(id=1, agent_id=7, conversation_metadata={})
    agent_obj = SimpleNamespace(id=7, ecosystem_id=1, settings={}) if agent == "__agent__" else agent
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = agent_obj
    user = SimpleNamespace(id=1, is_superuser=True)
    req = OperatingModeSetRequest(mode_slug=mode_slug)
    with patch.object(conv, "_get_conversation_by_slug", return_value=conversation), \
         patch.object(conv, "can_user_continue_conversation", return_value=can_continue), \
         patch("modules.conversations.mode_activation.set_operating_mode",
               return_value=set_result or {"success": True, "mode_slug": "investigate", "message": "ok"}), \
         patch("modules.conversations.mode_activation.clear_operating_mode",
               return_value=clear_result or {"success": True, "previous_mode": "investigate", "message": "cleared"}), \
         patch("modules.conversations.mode_activation.instrument_mode_transition", new=_noop_async):
        return asyncio.run(
            set_conversation_operating_mode(
                slug="x", mode_request=req, db=db, ecosystem_id=1, user=user
            )
        )


def test_set_dispatch_returns_mode():
    resp = _call("investigate")
    assert resp.success is True
    assert resp.mode_slug == "investigate"


def test_clear_dispatch_succeeds():
    resp = _call(None)
    assert resp.success is True


def test_write_gate_denied_403():
    with pytest.raises(HTTPException) as ei:
        _call("investigate", can_continue=False)
    assert ei.value.status_code == 403


def test_agent_missing_404():
    with pytest.raises(HTTPException) as ei:
        _call("investigate", agent=None)
    assert ei.value.status_code == 404


def test_helper_failure_maps_to_400():
    with pytest.raises(HTTPException) as ei:
        _call("investigate", set_result={"success": False, "error": "mode not permitted"})
    assert ei.value.status_code == 400
    assert "not permitted" in ei.value.detail
