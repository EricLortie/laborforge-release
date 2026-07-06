"""Validate the weekly coherence audit workflow YAML.

This is the seed YAML that wires Celery Beat -> WorkflowExecutor ->
Auditor agent for the recurring identity coherence audit. The workflow
runs unattended in prod; if the YAML is malformed or references stale
tools, the failure won't surface until the next Monday morning and
nothing gets audited that week. Pin the contract instead.

Specifically we check:

1. The YAML file exists at the expected path and parses.
2. Required workflow-loader fields are present.
3. ``schedule_cron`` is set (the workflow scheduler ignores workflows
   with ``schedule_cron=None``) AND parses as a valid cron expression.
4. The single agent_call node routes to the ``auditor`` agent.
5. The agent_call's tool list contains both coherence MCP tools — without
   them the Auditor can't perform the audit even if the prompt asks it to.
6. The prompt actually mentions the coherence tools (otherwise the LLM
   has no reason to call them).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import pytest
import yaml


_REPO = Path(__file__).resolve().parents[3]
_WORKFLOW_YAML = (
    _REPO
    / "imports"
    / "packages"
    / "platform"
    / "system"
    / "workflows"
    / "operations"
    / "weekly-coherence-audit.yaml"
)

_REQUIRED_TOOLS = (
    "survey_identity_coherence",
    "explain_identity_divergence",
)


def _load() -> Dict[str, Any]:
    assert _WORKFLOW_YAML.exists(), f"Missing workflow YAML: {_WORKFLOW_YAML}"
    with _WORKFLOW_YAML.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _agent_call_nodes(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    nodes = data.get("reactflow_definition", {}).get("nodes", [])
    return [n for n in nodes if n.get("type") == "agent_call"]


# ---------------------------------------------------------------------------
# Shape
# ---------------------------------------------------------------------------


def test_workflow_yaml_parses_and_has_required_fields():
    data = _load()
    for key in (
        "name",
        "slug",
        "description",
        "is_active",
        "is_system",
        "schedule_cron",
        "workflow_category",
        "reactflow_definition",
    ):
        assert key in data, f"Missing required field {key!r}"
    assert data["slug"] == "weekly-coherence-audit"
    assert data["is_active"] is True
    assert data["is_system"] is True


def test_workflow_category_is_operations():
    """Coherence audit is an operations workflow, not content/reporting.
    The category drives where it shows up in the UI."""
    data = _load()
    assert data["workflow_category"] == "operations"


# ---------------------------------------------------------------------------
# Scheduling — the whole point of this workflow
# ---------------------------------------------------------------------------


def test_schedule_cron_is_set():
    """The workflow scheduler only picks up workflows whose
    ``schedule_cron`` is not None — a missing cron silently disables
    the audit cadence."""
    data = _load()
    cron = data.get("schedule_cron")
    assert cron, f"schedule_cron must be set (got {cron!r})"
    assert isinstance(cron, str)


def test_schedule_cron_is_parseable():
    """A typo in the cron expression would silently fail at runtime —
    the scheduler logs a warning and skips. Validate at seed time."""
    croniter = pytest.importorskip("croniter")
    data = _load()
    cron = data["schedule_cron"]
    # Raises CroniterBadCronError on bad input.
    croniter.croniter(cron)


def test_schedule_cron_is_weekly_monday():
    """The intent is Monday morning. If someone edits this to daily or
    hourly without thinking, the audit will burn the LLM budget."""
    data = _load()
    # day-of-week field is the 5th (0-indexed 4); Monday is 1 in cron.
    parts = data["schedule_cron"].split()
    assert len(parts) == 5, f"cron has {len(parts)} fields, expected 5"
    assert parts[4] == "1", (
        f"day-of-week is {parts[4]!r}, expected '1' (Monday). "
        "If you intentionally changed the cadence, update this test."
    )


# ---------------------------------------------------------------------------
# Agent call — single node routing to Auditor
# ---------------------------------------------------------------------------


def test_has_exactly_one_agent_call_node():
    """Multiple agent_calls would mean multiple Auditor turns and double
    the LLM cost. The audit is meant to be one bounded pass."""
    calls = _agent_call_nodes(_load())
    assert len(calls) == 1, f"Expected 1 agent_call node, got {len(calls)}"


def test_agent_call_routes_to_auditor():
    call = _agent_call_nodes(_load())[0]
    config = call["data"]["config"]
    assert config["agent_slug"] == "auditor"


def test_agent_call_runs_in_admin_ecosystem():
    """Auditor crosses tenant boundaries; it runs out of the admin
    ecosystem (id=1) so RLS sees the platform-wide view."""
    call = _agent_call_nodes(_load())[0]
    assert call["data"]["config"]["ecosystem_id"] == 1


# ---------------------------------------------------------------------------
# Tools — the core invariant
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tool", _REQUIRED_TOOLS)
def test_agent_call_includes_coherence_tool(tool: str):
    """If the agent_call's tools list doesn't include the coherence
    tools, the Auditor can't perform the audit even though the prompt
    asks it to. The LLM will hallucinate or stall."""
    call = _agent_call_nodes(_load())[0]
    tools = set(call["data"]["config"].get("tools", []))
    assert tool in tools, (
        f"Coherence tool {tool!r} missing from agent_call.tools. "
        f"Got tools: {sorted(tools)}."
    )


def test_prompt_mentions_coherence_tools():
    """A tool in the allow-list that the prompt doesn't reference is
    dead weight. Both tools should appear by name in the prompt so the
    LLM knows to call them."""
    call = _agent_call_nodes(_load())[0]
    message = call["data"]["config"].get("message", "")
    for tool in _REQUIRED_TOOLS:
        assert tool in message, (
            f"Prompt doesn't reference {tool!r}. The LLM won't know to "
            f"call it without an explicit mention."
        )


def test_prompt_persists_baseline_to_memory():
    """The week-over-week comparison only works if each run persists
    a baseline. If save_agent_memory isn't in the prompt + the tool
    list, week 2 has nothing to diff against."""
    call = _agent_call_nodes(_load())[0]
    config = call["data"]["config"]
    tools = set(config.get("tools", []))
    message = config.get("message", "")
    assert "save_agent_memory" in tools
    assert "save_agent_memory" in message
    assert "coherence_baseline" in message, (
        "Prompt must instruct Auditor to write under a stable category "
        "('coherence_baseline') so next week's run can recall it."
    )


def test_prompt_writes_a_formal_report():
    """The audit's durable output is a report document. Without
    save_report in the tools + prompt, the audit findings vanish at
    end-of-turn."""
    call = _agent_call_nodes(_load())[0]
    config = call["data"]["config"]
    tools = set(config.get("tools", []))
    message = config.get("message", "")
    assert "save_report" in tools
    assert "save_report" in message
