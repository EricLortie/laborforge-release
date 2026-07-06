"""
MCP control-plane smoke contract via external agent integration.

This verifies that the canonical MCP health contract is surfaced through the
same external execution path used by local coding agents.
"""

import asyncio
import json
import os
from typing import Any, Dict

from tests._smoke_harness import bootstrap_platform_client, parse_mcp_result


def _assert(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


async def run_smoke_test() -> bool:
    from modules.database import SessionLocal
    from modules.mcp.background_sync import get_background_sync
    from modules.mcp.state import evaluate_mcp_state
    from modules.mcp.tenancy import get_runtime_probe_url
    from modules.mcp.validation import check_server_health
    from modules.models import MCPDiscoveredTool, MCPServerDefinition, MCPServerInstance

    ecosystem_id = int(
        os.getenv("MCP_SMOKE_ECOSYSTEM_ID")
        or os.getenv("SMOKE_ECOSYSTEM_ID")
        or "1"
    )
    client = bootstrap_platform_client(timeout=45)

    print("=== MCP Control Plane Smoke Contract ===")
    print(f"Target ecosystem: {ecosystem_id}")

    try:
        tools = await client.list_available_tools()
        tool_names = {tool.get("name") for tool in tools}
        print(f"Available tools: {len(tools)}")

        db = SessionLocal()
        try:
            target_instance = (
                db.query(MCPServerInstance)
                .filter(
                    MCPServerInstance.enabled == True,  # noqa: E712
                    (MCPServerInstance.ecosystem_id == ecosystem_id)
                    | (MCPServerInstance.ecosystem_id.is_(None)),
                )
                .order_by(MCPServerInstance.ecosystem_id.is_(None).desc(), MCPServerInstance.id.asc())
                .first()
            )
            _assert(target_instance is not None, "no enabled MCP instance found for smoke test")
            definition = (
                db.query(MCPServerDefinition)
                .filter(MCPServerDefinition.id == target_instance.definition_id)
                .first()
            )
            _assert(definition is not None, "target MCP instance has no definition")
            tool_count = (
                db.query(MCPDiscoveredTool)
                .filter(
                    MCPDiscoveredTool.server_instance_id == target_instance.id,
                    MCPDiscoveredTool.enabled == True,  # noqa: E712
                )
                .count()
            )
        finally:
            db.close()

        print(f"Target instance: {target_instance.id} ({definition.name})")
        probe_url = get_runtime_probe_url(definition=definition, runtime_instance=target_instance)
        probe_success = None
        probe_error = None
        if probe_url:
            probe_success, _, probe_error = await check_server_health(probe_url)

        db = SessionLocal()
        try:
            state = evaluate_mcp_state(
                db,
                target_instance,
                definition=definition,
                ecosystem_id=ecosystem_id,
                probe_success=probe_success,
                probe_error=probe_error,
                tool_count=tool_count,
            )
        finally:
            db.close()

        _assert(state.runtime_health.value in {"healthy", "warming", "external"}, state.to_dict())
        _assert(state.tenant_readiness.value in {"ready", "not_required", "unknown"}, state.to_dict())
        _assert(state.catalog_state.value in {"ready", "stale", "warming"}, state.to_dict())

        control_plane = get_background_sync().snapshot()
        _assert("status" in control_plane or "phase" in control_plane, "control plane warmup state missing")
        print(f"Canonical state: {json.dumps(state.to_dict(), indent=2)}")
        print(f"Control plane: {json.dumps(control_plane, indent=2)}")

        preferred_external_tools = ["health_check", "get_platform_health", "admin_health"]
        external_tool = next((name for name in preferred_external_tools if name in tool_names), None)
        _assert(external_tool is not None, "no allowlisted external validation tool available")

        params: Dict[str, Any] = {}
        if external_tool == "mcp_health_check":
            params = {"ecosystem_id": ecosystem_id, "instance_id": target_instance.id}

        result = await client.execute_tool(
            external_tool,
            params,
            context={"reason": "mcp_smoke_contract_external_execution"},
        )
        _assert(result.success, f"{external_tool} failed: {result.error}")
        parsed = parse_mcp_result(result.result)
        _assert(parsed is not None, f"{external_tool} returned no payload")
        print(f"External execution tool: {external_tool}")
        print(f"External payload type: {type(parsed).__name__}")
        print("MCP smoke contract passed")
        return True
    finally:
        await client.close()


if __name__ == "__main__":
    ok = asyncio.run(run_smoke_test())
    raise SystemExit(0 if ok else 1)
