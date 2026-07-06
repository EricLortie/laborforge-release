import uuid
import json

import pytest


@pytest.mark.unit
@pytest.mark.mcp
@pytest.mark.asyncio
async def test_mcp_tool_wrapper_writes_tool_call_log_row():
    """
    Deterministic verification:
    - MCPToolWrapper executes via a dummy client manager (no network)
    - The wrapper writes a MCPToolCallLog row in Postgres for auditing
    """
    from modules.database import SessionLocal
    from modules.models import (
        Ecosystem,
        Agent,
        MCPServerDefinition,
        MCPServerInstance,
        MCPToolCallLog,
    )
    from modules.mcp.tool_execution import MCPToolWrapper

    class DummyClientManager:
        async def call_tool(self, **kwargs):
            return {
                "success": True,
                "structured_content": {"ok": True, "echo": kwargs.get("arguments", {})},
                "content": [],
            }

    db = SessionLocal()
    try:
        eco = Ecosystem(name="MCP Log Eco", slug=f"mcp-log-{uuid.uuid4().hex[:8]}", is_active=True)
        db.add(eco)
        db.commit()
        db.refresh(eco)

        agent = Agent(
            name="MCP Log Agent",
            slug=f"mcp-log-agent-{uuid.uuid4().hex[:8]}",
            ecosystem_id=eco.id,
            enabled=True,
            is_platform_agent=False,
            provider=None,
            model=None,
            tools=[],
            capabilities=[],
        )
        db.add(agent)
        db.commit()
        db.refresh(agent)

        definition = MCPServerDefinition(
            name=f"testserver_{uuid.uuid4().hex[:6]}",
            display_name="Test MCP Server",
            description="MCP server used for tool call logging test",
            transport_type="sse",
            scope="ecosystem",
            is_official=False,
            is_internal=True,
        )
        db.add(definition)
        db.commit()
        db.refresh(definition)

        instance = MCPServerInstance(
            definition_id=definition.id,
            ecosystem_id=eco.id,
            instance_name=f"mcp-log-{uuid.uuid4().hex[:8]}",
            status="active",
            connection_config={"url": "http://example.invalid/mcp", "transport": "sse"},
            enabled=True,
        )
        db.add(instance)
        db.commit()
        db.refresh(instance)

        tool = MCPToolWrapper(
            name="mcp__testserver__ping",
            description="Ping tool",
            server_id=instance.id,
            tool_name="ping",
            mcp_input_schema={
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": [],
            },
            agent_id=agent.id,
            ecosystem_id=eco.id,
            conversation_id=None,
            user_id=None,
            client_manager=DummyClientManager(),
        )

        out = await tool._arun(text="hello")
        # Should be JSON (per structured_content formatting)
        parsed = json.loads(out)
        assert parsed["ok"] is True

        # Verify DB audit row
        row = (
            db.query(MCPToolCallLog)
            .filter(
                MCPToolCallLog.agent_id == agent.id,
                MCPToolCallLog.ecosystem_id == eco.id,
                MCPToolCallLog.mcp_instance_id == instance.id,
                MCPToolCallLog.tool_name == "ping",
                MCPToolCallLog.success == True,  # noqa: E712
            )
            .order_by(MCPToolCallLog.id.desc())
            .first()
        )
        assert row is not None
        assert row.arguments.get("text") == "hello"
        assert isinstance(row.result, dict)
        assert "content" in row.result
    finally:
        db.close()


