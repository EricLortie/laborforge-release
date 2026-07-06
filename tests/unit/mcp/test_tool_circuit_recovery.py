"""Circuit-recovery trap fix + fail-fast helper.

Root cause (2026-06-13): open tool circuits were filtered from agent discovery
via a raw state=='open' query, but the open->half_open recovery only fires when a
tool is *attempted* — and a filtered tool is never attempted. So a transient MCP
outage permanently disabled tools (create_summary stayed dead after mcp-content
recovered). These tests pin the fix: the filter itself drives recovery, and the
fail-fast helper lets callers skip a doomed LLM run.
"""

from unittest.mock import MagicMock

from modules.mcp.tool_circuit_breaker import ToolCircuitBreakerService


def _circuit(tool, *, inst=8, eco=None, recoverable=False):
    c = MagicMock()
    c.tool_name = tool
    c.mcp_instance_id = inst
    c.ecosystem_id = eco
    c.state = "open"
    c.should_attempt_recovery.return_value = recoverable

    def _probe():
        c.state = "half_open"

    c.attempt_recovery_probe.side_effect = _probe
    return c


def _svc(circuits):
    svc = ToolCircuitBreakerService()
    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = circuits
    svc.db = db
    svc._owns_db = False  # don't close our mock
    return svc, db


def test_filter_recovers_open_circuit_past_cooldown():
    # create_summary cooldown elapsed -> should be offered (half-open), NOT filtered.
    # get_summary still cooling down -> filtered.
    cs = _circuit("create_summary", recoverable=True)
    gs = _circuit("get_summary", recoverable=False)
    svc, db = _svc([cs, gs])
    tools = [
        {"server_id": 8, "name": "create_summary"},
        {"server_id": 8, "name": "get_summary"},
        {"server_id": 8, "name": "list_summaries"},
    ]
    available, filtered = svc.filter_available_tools(tools, ecosystem_id=1)
    avail_names = {t["name"] for t in available}
    filt_names = {t["name"] for t in filtered}
    assert "create_summary" in avail_names  # recovered -> offered for probe
    assert "list_summaries" in avail_names  # never open
    assert filt_names == {"get_summary"}  # still in cooldown
    cs.attempt_recovery_probe.assert_called_once()  # transitioned open->half_open
    gs.attempt_recovery_probe.assert_not_called()


def test_filter_blocks_open_circuit_in_cooldown():
    cs = _circuit("create_summary", recoverable=False)
    svc, db = _svc([cs])
    available, filtered = svc.filter_available_tools(
        [{"server_id": 8, "name": "create_summary"}], ecosystem_id=1
    )
    assert filtered and filtered[0]["name"] == "create_summary"
    assert not available


def test_is_tool_blocked_true_when_in_cooldown():
    svc, db = _svc([_circuit("create_summary", recoverable=False)])
    assert svc.is_tool_blocked("create_summary", ecosystem_id=1) is True


def test_is_tool_blocked_false_and_recovers_past_cooldown():
    cs = _circuit("create_summary", recoverable=True)
    svc, db = _svc([cs])
    assert svc.is_tool_blocked("create_summary", ecosystem_id=1) is False
    cs.attempt_recovery_probe.assert_called_once()  # drove recovery


def test_is_tool_blocked_false_when_no_open_circuit():
    svc, db = _svc([])
    assert svc.is_tool_blocked("create_summary", ecosystem_id=1) is False
