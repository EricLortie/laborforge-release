"""Unit tests for ``BaseMCPServer.call_tool``'s capability gate (B-12 fix).

Before the fix, ``@mcp_tool(required_scopes=..., any_scope=...)`` metadata
was captured into descriptor attributes but never read at dispatch time:
``BaseMCPServer.call_tool`` did not check ``validate_tool_access`` against
the calling context. Tools could declare scope requirements but anyone
authenticated (or even unauthenticated, for tools without explicit
gating) could call them.

Documented in ``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md`` §"Bugs and
slop" → **B-12**. Phase 1 of the agent-self-integration work needs this
gate to be the structural enforcement point for the new
``integration_self`` tools.

These tests pin the gate against a synthetic ``BaseMCPServer`` subclass
so they exercise the dispatch path without depending on any concrete
server, DB, or HTTP layer.
"""

from __future__ import annotations

from typing import Any, Dict

import pytest

from modules.mcp_servers._framework import mcp_tool
from modules.mcp_servers._framework.base_server import BaseMCPServer
from modules.mcp_servers._framework.models import MCPContext


# ---------------------------------------------------------------------------
# Synthetic server with tools at each scope-gating shape
# ---------------------------------------------------------------------------


class _GatedTestServer(BaseMCPServer):
    """Minimal server exposing tools at every relevant scope-gating shape."""

    SERVER_NAME = "gated-test-mcp-server"
    SERVER_VERSION = "0.0.1"
    SERVER_DESCRIPTION = "Synthetic server for capability-gate tests"

    @mcp_tool(name="open_tool", description="No scope required")
    async def _open_tool(self, **kwargs) -> Dict[str, Any]:
        return {"status": "success", "ran": "open"}

    @mcp_tool(
        name="needs_read",
        description="Requires 'data.read' scope",
        required_scopes=["data.read"],
    )
    async def _needs_read(self, **kwargs) -> Dict[str, Any]:
        return {"status": "success", "ran": "needs_read"}

    @mcp_tool(
        name="needs_all",
        description="Requires 'data.read' AND 'data.write'",
        required_scopes=["data.read", "data.write"],
    )
    async def _needs_all(self, **kwargs) -> Dict[str, Any]:
        return {"status": "success", "ran": "needs_all"}

    @mcp_tool(
        name="needs_any",
        description="Requires 'data.read' OR 'data.admin'",
        any_scope=["data.read", "data.admin"],
    )
    async def _needs_any(self, **kwargs) -> Dict[str, Any]:
        return {"status": "success", "ran": "needs_any"}

    @mcp_tool(
        name="public_tool",
        description="Open to everyone, even anonymous",
        public=True,
    )
    async def _public_tool(self, **kwargs) -> Dict[str, Any]:
        return {"status": "success", "ran": "public"}


# ---------------------------------------------------------------------------
# Context helpers
# ---------------------------------------------------------------------------


def _internal_ctx(**overrides) -> MCPContext:
    """Context as built for an internal LaborForge subsystem (no agent yet)."""
    base = dict(
        ecosystem_id=1,
        agent_id=None,
        client_type="internal",
        scopes=frozenset(),
        is_authenticated=True,
    )
    base.update(overrides)
    return MCPContext(**base)


def _external_ctx(scopes=frozenset(), authenticated: bool = True, **overrides) -> MCPContext:
    """Context as built for an external OAuth/API-key caller."""
    base = dict(
        ecosystem_id=1,
        agent_id=None,
        client_type="external",
        scopes=frozenset(scopes),
        is_authenticated=authenticated,
    )
    base.update(overrides)
    return MCPContext(**base)


def _public_ctx() -> MCPContext:
    """Context for unauthenticated discovery."""
    return MCPContext(
        ecosystem_id=None,
        client_type="public",
        scopes=frozenset(),
        is_authenticated=False,
    )


# ---------------------------------------------------------------------------
# No-context path: backward-compat trust for in-process invocation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_no_ctx_dispatches_without_gate_check():
    """Calling without a context bypasses the gate — preserves in-process /
    test-harness use where MCP servers are invoked directly."""
    server = _GatedTestServer()
    result = await server.call_tool("needs_read")  # no ctx kwarg
    assert result["status"] == "success"
    assert result.get("ran") == "needs_read"


# ---------------------------------------------------------------------------
# No-scope-requirement tools
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_open_tool_internal_ctx_succeeds():
    server = _GatedTestServer()
    result = await server.call_tool("open_tool", ctx=_internal_ctx())
    assert result["status"] == "success"


@pytest.mark.asyncio
async def test_open_tool_external_authenticated_ctx_succeeds():
    server = _GatedTestServer()
    result = await server.call_tool("open_tool", ctx=_external_ctx())
    assert result["status"] == "success"


@pytest.mark.asyncio
async def test_open_tool_unauthenticated_ctx_denied_no_scope_gate():
    """Without ``public=True``, an unauthenticated caller is rejected even
    for tools with no scope requirements — fail-closed against anonymous
    discovery hitting mutating endpoints."""
    server = _GatedTestServer()
    result = await server.call_tool("open_tool", ctx=_public_ctx())
    assert result["status"] == "error"
    assert result.get("error_code") == "capability_missing"


# ---------------------------------------------------------------------------
# Public tools are universally accessible
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_public_tool_anonymous_succeeds():
    server = _GatedTestServer()
    result = await server.call_tool("public_tool", ctx=_public_ctx())
    assert result["status"] == "success"
    assert result.get("ran") == "public"


@pytest.mark.asyncio
async def test_framework_health_check_is_public():
    """The auto-registered ``<server>_health`` tool must be callable
    without auth so discovery / monitoring probes work."""
    server = _GatedTestServer()
    # Server name -> health tool name; _GatedTestServer.SERVER_NAME is
    # "gated-test-mcp-server" → prefix "gated_test"
    result = await server.call_tool("gated_test_health", ctx=_public_ctx())
    assert result["status"] == "healthy"


# ---------------------------------------------------------------------------
# Required-scope (AND) enforcement
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_required_scope_external_with_matching_scope_succeeds():
    server = _GatedTestServer()
    ctx = _external_ctx(scopes={"data.read"})
    result = await server.call_tool("needs_read", ctx=ctx)
    assert result["status"] == "success"


@pytest.mark.asyncio
async def test_required_scope_external_without_scope_denied():
    server = _GatedTestServer()
    ctx = _external_ctx(scopes={"data.write"})
    result = await server.call_tool("needs_read", ctx=ctx)
    assert result["status"] == "error"
    assert result.get("error_code") == "capability_missing"
    assert "data.read" in result.get("error", "")


@pytest.mark.asyncio
async def test_required_scopes_external_all_present_succeeds():
    server = _GatedTestServer()
    ctx = _external_ctx(scopes={"data.read", "data.write"})
    result = await server.call_tool("needs_all", ctx=ctx)
    assert result["status"] == "success"


@pytest.mark.asyncio
async def test_required_scopes_external_partial_denied():
    server = _GatedTestServer()
    ctx = _external_ctx(scopes={"data.read"})  # missing data.write
    result = await server.call_tool("needs_all", ctx=ctx)
    assert result["status"] == "error"
    assert result.get("error_code") == "capability_missing"
    assert "data.write" in result.get("error", "")


# ---------------------------------------------------------------------------
# any_scope (OR) enforcement
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_any_scope_external_with_one_match_succeeds():
    server = _GatedTestServer()
    ctx = _external_ctx(scopes={"data.admin"})
    result = await server.call_tool("needs_any", ctx=ctx)
    assert result["status"] == "success"


@pytest.mark.asyncio
async def test_any_scope_external_with_no_match_denied():
    server = _GatedTestServer()
    ctx = _external_ctx(scopes={"unrelated.scope"})
    result = await server.call_tool("needs_any", ctx=ctx)
    assert result["status"] == "error"
    assert result.get("error_code") == "capability_missing"


# ---------------------------------------------------------------------------
# Internal-client bypass (current behavior preserved)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_internal_ctx_bypasses_required_scope_gate():
    """Internal callers (``client_type="internal"``, set by HTTP ingress
    when ``X-Agent-ID`` is present) bypass scope checks today. Phase 1 of
    the agent-self-integration plan tightens this once ``ctx.scopes`` is
    populated from agent capabilities — the bypass currently applies to
    every internal caller regardless of agent identity."""
    server = _GatedTestServer()
    # Internal context with no scopes whatsoever
    ctx = _internal_ctx(scopes=frozenset())
    result = await server.call_tool("needs_all", ctx=ctx)
    assert result["status"] == "success"


# ---------------------------------------------------------------------------
# Unknown-tool path unchanged
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_unknown_tool_returns_existing_error_shape():
    """Unknown-tool path runs before the gate and is unchanged."""
    server = _GatedTestServer()
    result = await server.call_tool("nonexistent_tool", ctx=_external_ctx())
    assert result["status"] == "error"
    assert "Unknown tool" in result["error"]
    # The 'capability_missing' error_code only fires for gate denials,
    # not for unknown tools.
    assert result.get("error_code") != "capability_missing"


# ---------------------------------------------------------------------------
# Unauthenticated external (e.g., bad token) denied
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_unauthenticated_external_denied_for_non_public():
    server = _GatedTestServer()
    ctx = _external_ctx(scopes=frozenset(), authenticated=False)
    result = await server.call_tool("open_tool", ctx=ctx)
    assert result["status"] == "error"
    assert result.get("error_code") == "capability_missing"
