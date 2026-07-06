"""0-token deterministic plumbing workflows (e.g. incident_update comms) flooded
the Public Square with thousands of "Workflow N completed" lines when a
degradation flapped. _fmt_workflow_completed now suppresses completions that did
no LLM work (no human-facing signal) while still posting real, token-bearing
workflow deliverables. The full record stays in workflow execution history.
"""
from __future__ import annotations

from types import SimpleNamespace

from modules.services.platform_chat.bridge import _fmt_workflow_completed


def _ev(data, ecosystem_id=1):
    return SimpleNamespace(data=data, ecosystem_id=ecosystem_id, event_type=None)


def test_zero_token_completion_is_suppressed():
    ev = _ev({"workflow_id": 36, "execution_id": 5067,
              "total_input_tokens": 0, "total_output_tokens": 0})
    assert _fmt_workflow_completed(ev) is None


def test_missing_token_fields_are_suppressed():
    # Defensive: absent counts are treated as 0 (deterministic) -> suppressed.
    ev = _ev({"workflow_id": 36, "execution_id": 1})
    assert _fmt_workflow_completed(ev) is None


def test_token_bearing_completion_is_posted():
    ev = _ev({"workflow_id": 7, "execution_id": 9,
              "total_input_tokens": 100, "total_output_tokens": 50})
    out = _fmt_workflow_completed(ev)
    assert out is not None
    content, meta = out
    assert "Workflow 7 completed" in content
    assert meta["workflow_id"] == 7


def test_output_only_tokens_still_posts():
    ev = _ev({"workflow_id": 8, "execution_id": 2,
              "total_input_tokens": 0, "total_output_tokens": 25})
    assert _fmt_workflow_completed(ev) is not None
