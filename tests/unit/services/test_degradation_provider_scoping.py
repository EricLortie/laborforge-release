"""
Provider-scoped degradation gating tests.

The platform's degradation system has per-provider circuit breakers, but the
`get_degradation_summary` function used to flatten ALL open breakers into a
single ecosystem-wide "active=True, all background blocked" verdict. That
broke any failover scenario: an ecosystem with openrouter quota exhausted
but text_generation routed to ollama would still see autonomous_tasks /
agent_to_agent / mcp_tool_calls all blocked, even though the actual call
path was healthy.

These tests exercise the helpers introduced to make degradation
provider-aware:

  1. `_provider_issues_affecting_routing` — drop CB issues from providers
     the ecosystem isn't currently routing to.
  2. `_blocked_operations_for_provider_issues` — compute the blocked
     operation set from (failing providers ∩ active routing) rather than
     from a flat all-background-blocked list.

Together they implement the user-facing rule: "openrouter being down only
brings the stack down if it's the only provider."
"""
from __future__ import annotations

from modules.services.degradation_message_service import (
    _provider_issues_affecting_routing,
    _blocked_operations_for_provider_issues,
)


# ---------------------------------------------------------------------------
# _provider_issues_affecting_routing
# ---------------------------------------------------------------------------

def test_filter_drops_issue_for_provider_not_in_active_routing():
    # Local-mode shape: ecosystem now routes text+vision to ollama, embedding
    # disabled. Openrouter has an open CB but isn't in the routing.
    active_routing = {"ollama": {"text_generation", "vision_analysis"}}
    issues = [
        {"provider": "openrouter", "model": "qwen/qwen3-embedding-8b", "state": "open"},
    ]
    assert _provider_issues_affecting_routing(issues, active_routing) == []


def test_filter_keeps_issue_for_provider_in_active_routing():
    # Cloud-mode shape: ecosystem still routes through openrouter, openrouter trips.
    active_routing = {"openrouter": {"text_generation", "embedding"}}
    issues = [
        {"provider": "openrouter", "model": "deepseek/deepseek-v4-flash", "state": "open"},
    ]
    out = _provider_issues_affecting_routing(issues, active_routing)
    assert out == issues


def test_filter_handles_mixed_routing_drops_irrelevant_only():
    # Hybrid: text on ollama (healthy), embedding on openrouter (down).
    active_routing = {
        "ollama": {"text_generation"},
        "openrouter": {"embedding"},
    }
    issues = [
        {"provider": "openrouter", "model": "qwen/qwen3-embedding-8b", "state": "open"},
        {"provider": "anthropic", "model": "claude-x", "state": "open"},  # not used
    ]
    out = _provider_issues_affecting_routing(issues, active_routing)
    assert len(out) == 1
    assert out[0]["provider"] == "openrouter"


def test_filter_returns_input_unchanged_when_routing_is_none():
    # Platform-wide context (no ecosystem to filter against): pass everything.
    issues = [{"provider": "openrouter", "state": "open"}]
    assert _provider_issues_affecting_routing(issues, None) == issues


def test_filter_returns_empty_when_routing_is_empty_dict():
    # Ecosystem exists but has no recognizable routing config — no provider
    # trip can possibly affect it.
    issues = [{"provider": "openrouter", "state": "open"}]
    assert _provider_issues_affecting_routing(issues, {}) == []


# ---------------------------------------------------------------------------
# _blocked_operations_for_provider_issues
# ---------------------------------------------------------------------------

def test_only_failing_providers_capabilities_block_operations():
    # openrouter only serves embedding for this ecosystem; text is on ollama.
    # When openrouter trips, vectorization should be blocked, but autonomous_tasks
    # / agent_to_agent / mcp_tool_calls should NOT be (they need text_generation).
    active_routing = {
        "ollama": {"text_generation"},
        "openrouter": {"embedding"},
    }
    issues = [{"provider": "openrouter", "state": "open"}]
    blocked = _blocked_operations_for_provider_issues(issues, active_routing)
    assert "vectorization" in blocked
    assert "memory_extraction" in blocked  # depends on embedding
    assert "autonomous_tasks" not in blocked
    assert "agent_to_agent" not in blocked
    assert "mcp_tool_calls" not in blocked


def test_text_provider_failure_blocks_all_text_operations():
    # ollama serves text+vision, openrouter serves embedding. ollama trips.
    active_routing = {
        "ollama": {"text_generation", "vision_analysis"},
        "openrouter": {"embedding"},
    }
    issues = [{"provider": "ollama", "state": "open"}]
    blocked = set(_blocked_operations_for_provider_issues(issues, active_routing))
    assert {
        "autonomous_tasks",
        "agent_to_agent",
        "inbound_email",
        "mcp_tool_calls",
        "summaries",
        "memory_extraction",
        "curator_artifacts",
    }.issubset(blocked)
    assert "vectorization" not in blocked  # embedding still on healthy openrouter


def test_no_failing_providers_returns_empty():
    active_routing = {"ollama": {"text_generation"}}
    assert _blocked_operations_for_provider_issues([], active_routing) == []


def test_failing_provider_with_no_active_routing_role_returns_empty():
    # Defensive: this should already be filtered by
    # _provider_issues_affecting_routing, but verify we don't blow up if a
    # caller passes through unfiltered issues.
    active_routing = {"ollama": {"text_generation"}}
    issues = [{"provider": "openrouter", "state": "open"}]
    assert _blocked_operations_for_provider_issues(issues, active_routing) == []


def test_no_routing_context_falls_back_to_full_block_list():
    # Platform-wide context — caller has no routing info, so we can't be
    # granular. Behaviour matches the pre-fix "any provider down → block all
    # background ops" so we don't silently shrink degradation impact in
    # contexts that depend on the conservative answer.
    issues = [{"provider": "openrouter", "state": "open"}]
    blocked = _blocked_operations_for_provider_issues(issues, None)
    assert "autonomous_tasks" in blocked
    assert "vectorization" in blocked


def test_local_mode_scenario_no_relevant_issues_no_blocks():
    # The end-to-end shape that motivated this fix: local-models reset has
    # rerouted everything to ollama (or disabled), openrouter CB stays open
    # because of a stale probe. Combined helpers should report zero blocked
    # operations and zero relevant issues for this ecosystem.
    active_routing = {"ollama": {"text_generation", "vision_analysis"}}
    raw_issues = [
        {"provider": "openrouter", "model": "deepseek/deepseek-v4-flash", "state": "open"},
        {"provider": "openrouter", "model": "qwen/qwen3-embedding-8b", "state": "open"},
    ]
    relevant = _provider_issues_affecting_routing(raw_issues, active_routing)
    assert relevant == []
    assert _blocked_operations_for_provider_issues(relevant, active_routing) == []
