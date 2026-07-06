"""Unit tests: reporting of "what is blocked" must agree with the enforcement gate.

Regression guard for the long-standing mode/block-map inconsistency: an
``activity_control`` with a populated ``block`` map but ``mode: active`` is inert
(the gate never consults it), yet the reporting readers used to surface it as
"blocked" — so the audit/Console said "autonomous work blocked" while the gate
was letting everything through. ``blocked_categories`` is the single mode-gated
source of truth those readers now share.
"""

from modules.activity_control.control import blocked_categories


def test_active_mode_reports_nothing_even_with_full_block_map():
    # The exact shape the admin seed used to produce (mode active + all-true block).
    ac = {
        "mode": "active",
        "block": {
            "interactive_chat": True,
            "autonomous_tasks": True,
            "agent_to_agent": True,
            "inbound_email": True,
            "mcp_tool_calls": True,
        },
    }
    assert blocked_categories(ac) == []


def test_paused_mode_reports_the_true_categories():
    ac = {
        "mode": "paused",
        "block": {"autonomous_tasks": True, "interactive_chat": False, "inbound_email": True},
    }
    assert set(blocked_categories(ac)) == {"autonomous_tasks", "inbound_email"}


def test_missing_mode_defaults_to_active_and_reports_nothing():
    assert blocked_categories({"block": {"autonomous_tasks": True}}) == []


def test_empty_or_malformed_input_is_safe():
    assert blocked_categories(None) == []
    assert blocked_categories({}) == []
    assert blocked_categories({"mode": "paused"}) == []
    assert blocked_categories({"mode": "paused", "block": "nonsense"}) == []
