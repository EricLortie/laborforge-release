"""Unit tests for capability-availability gating of the agent tool surface.

A model-backed tool (e.g. generate_image) must only be surfaced when its engine
is actually configured/reachable — "make it work or don't offer it". The filter
is a no-op (and skips the resolver check) when no gated capability is present.
"""

from __future__ import annotations

from modules.mcp.tool_discovery import _filter_by_capability_availability


def _tool(name, caps):
    return {"name": name, "capabilities": caps}


def test_no_gated_capability_is_noop(monkeypatch):
    # With no gated capability present, the (DB) engine check must NOT run.
    def _boom(*a, **k):
        raise AssertionError("image_engine_available must not be called when no gated cap present")

    monkeypatch.setattr("modules.tasks.generation_gate.capability_engine_available", _boom)
    tools = [_tool("get_stats", ["admin.diagnostics"]), _tool("web_search", ["knowledge.web_search"])]
    assert _filter_by_capability_availability(tools, 1) == tools


def test_image_tool_kept_when_engine_available(monkeypatch):
    monkeypatch.setattr("modules.tasks.generation_gate.capability_engine_available", lambda cap, eco: True)
    tools = [_tool("generate_image", ["media.generate_image"]), _tool("get_stats", ["admin.diagnostics"])]
    assert _filter_by_capability_availability(tools, 1) == tools


def test_image_tool_dropped_when_engine_unavailable(monkeypatch):
    monkeypatch.setattr("modules.tasks.generation_gate.capability_engine_available", lambda cap, eco: False)
    tools = [_tool("generate_image", ["media.generate_image"]), _tool("get_stats", ["admin.diagnostics"])]
    out = _filter_by_capability_availability(tools, 1)
    names = [t["name"] for t in out]
    assert "generate_image" not in names
    assert "get_stats" in names
