"""Regression tests for the ``context`` tool-parameter name collision.

A tool parameter named ``context`` was treated as the reserved MCPContext
injection alias and silently stripped from both the advertised ``input_schema``
*and* the dynamic dispatch wrapper. A *required* ``context`` param then made the
tool uncallable ("missing required positional argument: 'context'"); an
*optional* one was invisible/unpassable to external agents. The framework only
ever injects the context object as ``ctx`` — so ``context`` is a normal user
payload and must not be reserved. See ``modules/mcp/constants.py``.
"""

from typing import Any, Dict, Optional

from modules.mcp.constants import CONTEXT_PARAMETERS
from modules.mcp_servers._framework.decorators import (
    _generate_input_schema,
    mcp_tool,
)


def test_context_is_not_reserved_but_ctx_still_is():
    assert "context" not in CONTEXT_PARAMETERS
    # The genuine injection alias and the identity params stay reserved.
    assert "ctx" in CONTEXT_PARAMETERS
    assert "ecosystem_id" in CONTEXT_PARAMETERS
    assert "agent_id" in CONTEXT_PARAMETERS


def test_required_context_param_is_present_and_required():
    @mcp_tool(name="needs_context")
    async def _needs_context(self, reason: str, context: Dict[str, Any]):
        return {}

    schema = _needs_context._mcp_input_schema
    assert "context" in schema["properties"], "required context param must be advertised"
    assert schema["properties"]["context"]["type"] == "object"
    # No default -> required.
    assert "context" in schema["required"]
    assert "reason" in schema["required"]


def test_optional_context_param_is_present_but_not_required():
    @mcp_tool(name="optional_context")
    async def _optional_context(self, context: Optional[Dict[str, Any]] = None):
        return {}

    schema = _optional_context._mcp_input_schema
    assert "context" in schema["properties"]
    assert schema["properties"]["context"]["type"] == "object"
    # Has a default -> not required.
    assert "context" not in schema["required"]


def test_identity_context_params_still_stripped():
    # The security contract for *identity* params is unchanged: a tool that
    # declares ecosystem_id / agent_id never exposes them to the LLM.
    @mcp_tool(name="identity_tool")
    async def _identity_tool(self, query: str, ecosystem_id: int = 1, agent_id: int = 1):
        return {}

    schema = _identity_tool._mcp_input_schema
    assert "query" in schema["properties"]
    assert "ecosystem_id" not in schema["properties"]
    assert "agent_id" not in schema["properties"]


def test_generate_input_schema_directly_keeps_context():
    # Exercise the generator directly (independent of the decorator plumbing).
    async def handler(self, context: Dict[str, Any], note: str = "x"):
        return {}

    schema = _generate_input_schema(handler)
    assert "context" in schema["properties"]
    assert schema["properties"]["context"]["type"] == "object"
    assert "context" in schema["required"]
    assert "note" not in schema["required"]


def test_real_escalate_issue_advertises_context():
    from modules.mcp_servers.org_structure.server import OrgStructureServer

    schema = OrgStructureServer.escalate_issue._mcp_input_schema
    assert "context" in schema["properties"], (
        "escalate_issue's context payload must appear in the advertised schema"
    )
    assert schema["properties"]["context"]["type"] == "object"
    assert "reason" in schema["properties"]
