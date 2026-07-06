import uuid

import pytest


@pytest.mark.unit
@pytest.mark.mcp
def test_mcp_tools_default_allow_and_exceptions():
    """
    Gold-standard MCP coverage (deterministic, no network):
    - Seeds MCPServerDefinition + MCPServerInstance (ecosystem-scoped)
    - Seeds MCPDiscoveredTool rows for that instance
    - Validates DEFAULT-ALLOW behavior for an agent in the same ecosystem
    - Validates exception rules via AgentMCPPermission:
      - enabled=False blocks entire server
      - allowed_tools restricts tool list
      - denied_tools excludes tools
    """
    from modules.database import SessionLocal
    from modules.models import (
        Ecosystem,
        Agent,
        MCPServerDefinition,
        MCPServerInstance,
        MCPDiscoveredTool,
        AgentMCPPermission,
    )
    from modules.mcp.tool_discovery import get_tool_discovery_service
    from modules.tools.tool_cache import ToolCache

    db = SessionLocal()
    try:
        eco = Ecosystem(name="MCP Test Ecosystem", slug=f"mcp-{uuid.uuid4().hex[:8]}", is_active=True)
        db.add(eco)
        db.commit()
        db.refresh(eco)

        agent = Agent(
            name="MCP Test Agent",
            slug=f"mcp-agent-{uuid.uuid4().hex[:8]}",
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
            description="MCP server used for tests",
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
            instance_name=f"mcp-test-{uuid.uuid4().hex[:8]}",
            status="active",
            connection_config={"url": "http://example.invalid/mcp", "transport": "sse"},
            enabled=True,
        )
        db.add(instance)
        db.commit()
        db.refresh(instance)

        tool_ping = MCPDiscoveredTool(
            server_instance_id=instance.id,
            tool_name="ping",
            description="Ping tool",
            input_schema={"type": "object", "properties": {}},
            enabled=True,
        )
        tool_echo = MCPDiscoveredTool(
            server_instance_id=instance.id,
            tool_name="echo",
            description="Echo tool",
            input_schema={"type": "object", "properties": {"text": {"type": "string"}}},
            enabled=True,
        )
        db.add_all([tool_ping, tool_echo])
        db.commit()
        db.refresh(tool_ping)
        db.refresh(tool_echo)

        # DEFAULT-ALLOW: should see both tools
        discovery = get_tool_discovery_service()
        tools = discovery.get_tools_for_agent(agent.id)
        names = {t["name"] for t in tools}
        assert names == {"ping", "echo"}

        # EXCEPTION: deny entire server
        db.add(AgentMCPPermission(agent_id=agent.id, mcp_instance_id=instance.id, enabled=False))
        db.commit()
        # Invalidate discovery cache (agent-scoped aggregate)
        ToolCache.invalidate_agent_mcp_tools(agent.id)
        tools2 = discovery.get_tools_for_agent(agent.id)
        assert tools2 == []

        # Clear denial; allow only "ping"
        db.query(AgentMCPPermission).filter_by(agent_id=agent.id, mcp_instance_id=instance.id).delete()
        db.add(
            AgentMCPPermission(
                agent_id=agent.id,
                mcp_instance_id=instance.id,
                enabled=True,
                allowed_tools=["ping"],
                denied_tools=[],
            )
        )
        db.commit()
        ToolCache.invalidate_agent_mcp_tools(agent.id)
        tools3 = discovery.get_tools_for_agent(agent.id)
        assert {t["name"] for t in tools3} == {"ping"}

        # Deny "ping" explicitly
        db.query(AgentMCPPermission).filter_by(agent_id=agent.id, mcp_instance_id=instance.id).delete()
        db.add(
            AgentMCPPermission(
                agent_id=agent.id,
                mcp_instance_id=instance.id,
                enabled=True,
                allowed_tools=None,
                denied_tools=["ping"],
            )
        )
        db.commit()
        ToolCache.invalidate_agent_mcp_tools(agent.id)
        tools4 = discovery.get_tools_for_agent(agent.id)
        assert {t["name"] for t in tools4} == {"echo"}
    finally:
        db.close()


@pytest.mark.unit
@pytest.mark.mcp
def test_mcp_tool_factory_wraps_discovered_tools_without_network():
    """
    Validates that MCPToolFactory produces LangChain-compatible wrappers with namespacing.
    This does NOT execute tools; it only verifies association and wrapper creation.
    """
    from unittest.mock import patch

    from modules.database import SessionLocal
    from modules.models import (
        Ecosystem,
        Agent,
        MCPServerDefinition,
        MCPServerInstance,
        MCPDiscoveredTool,
    )
    from modules.mcp.tool_execution import MCPToolFactory

    db = SessionLocal()
    try:
        eco = Ecosystem(name="MCP Factory Eco", slug=f"mcpf-{uuid.uuid4().hex[:8]}", is_active=True)
        db.add(eco)
        db.commit()
        db.refresh(eco)

        agent = Agent(
            name="MCP Factory Agent",
            slug=f"mcpf-agent-{uuid.uuid4().hex[:8]}",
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
            name="testserver",
            display_name="Test MCP Server",
            description="MCP server used for tests",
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
            instance_name=f"mcp-factory-{uuid.uuid4().hex[:8]}",
            status="active",
            connection_config={"url": "http://example.invalid/mcp", "transport": "sse"},
            enabled=True,
        )
        db.add(instance)
        db.commit()
        db.refresh(instance)

        db.add(
            MCPDiscoveredTool(
                server_instance_id=instance.id,
                tool_name="ping",
                description="Ping tool",
                input_schema={"type": "object", "properties": {}},
                enabled=True,
            )
        )
        db.commit()
        # Avoid DetachedInstanceError after closing session
        agent_id = agent.id
        ecosystem_id = eco.id
    finally:
        db.close()

    # Patch client manager so wrapper init doesn't attempt any real connections
    class DummyClientManager:
        pass

    with patch("modules.mcp.tool_execution.get_mcp_client_manager", return_value=DummyClientManager()):
        factory = MCPToolFactory()
        tools = factory.create_tools_for_agent(agent_id=agent_id, ecosystem_id=ecosystem_id)
        assert len(tools) == 1
        tool = tools[0]
        assert tool.tool_name == "ping"
        assert tool.name.startswith("mcp__testserver__ping")
        assert tool.agent_id == agent_id
        assert tool.ecosystem_id == ecosystem_id


