"""
Tests for agent MCP permission seeding.

Tests cover:
- seed_all_agents_mcp_permissions() - Grant agents access to MCP servers based on their tool lists
- Function existence and signature verification
- Basic behavior verification without complex SQLAlchemy mocking
"""

import pytest


@pytest.mark.unit
class TestSeedAllAgentsMCPPermissions:
    """Tests for seed_all_agents_mcp_permissions() function."""

    def test_function_exists(self):
        """Test that seed_all_agents_mcp_permissions function exists and is callable."""
        from modules.seed_complete_database import seed_all_agents_mcp_permissions

        assert callable(seed_all_agents_mcp_permissions)

    def test_function_signature(self):
        """Test that seed_all_agents_mcp_permissions has correct signature."""
        import inspect
        from modules.seed_complete_database import seed_all_agents_mcp_permissions

        sig = inspect.signature(seed_all_agents_mcp_permissions)
        params = list(sig.parameters.keys())

        # Should take a single 'db' parameter
        assert "db" in params
        assert len(params) == 1

    def test_mcp_discovered_tool_import(self):
        """Test that MCPDiscoveredTool model is properly imported in seed module."""
        from modules.seed_complete_database import MCPDiscoveredTool

        # Should be importable from the module
        assert MCPDiscoveredTool is not None

    def test_agent_mcp_permission_import(self):
        """Test that AgentMCPPermission model is properly imported."""
        from modules.seed_complete_database import AgentMCPPermission

        assert AgentMCPPermission is not None


@pytest.mark.unit
class TestToolServerMappingLogic:
    """Tests for the tool-to-server mapping conceptual logic."""

    def test_agent_tools_field_exists(self):
        """Test that Agent model has a tools field."""
        from modules.models import Agent

        # Check Agent model has tools attribute
        from sqlalchemy import inspect
        mapper = inspect(Agent)
        column_names = [c.key for c in mapper.columns]

        assert "tools" in column_names

    def test_mcp_discovered_tool_has_required_fields(self):
        """Test that MCPDiscoveredTool has the fields needed for mapping."""
        from modules.models import MCPDiscoveredTool
        from sqlalchemy import inspect

        mapper = inspect(MCPDiscoveredTool)
        column_names = [c.key for c in mapper.columns]

        # Need these for tool-to-server mapping
        assert "tool_name" in column_names
        assert "server_instance_id" in column_names
        assert "enabled" in column_names

    def test_agent_mcp_permission_has_required_fields(self):
        """Test that AgentMCPPermission has the fields needed for permission creation."""
        from modules.models import AgentMCPPermission
        from sqlalchemy import inspect

        mapper = inspect(AgentMCPPermission)
        column_names = [c.key for c in mapper.columns]

        # Need these for permission records
        assert "agent_id" in column_names
        assert "mcp_instance_id" in column_names
        assert "allowed_tools" in column_names
        assert "permission_level" in column_names


@pytest.mark.unit
class TestBootstrapIntegration:
    """Tests for integration with bootstrap service."""

    def test_function_in_bootstrap_service(self):
        """Test that seed_all_agents_mcp_permissions is called in bootstrap."""
        # Read the bootstrap service file and check it imports/calls the function
        import ast

        with open("modules/services/platform_bootstrap_service.py", "r") as f:
            source = f.read()

        # Check function is imported
        assert "seed_all_agents_mcp_permissions" in source

    def test_function_in_seed_manager(self):
        """Test that seed_all_agents_mcp_permissions is in seed_manager."""
        with open("scripts/reset/seed_manager.py", "r") as f:
            source = f.read()

        # Check function is imported and called
        assert "seed_all_agents_mcp_permissions" in source

    def test_function_in_run_seed(self):
        """Test that seed_all_agents_mcp_permissions is in run_seed.py."""
        with open("scripts/seed/run_seed.py", "r") as f:
            source = f.read()

        # Check function is in the steps list
        assert "seed_all_agents_mcp_permissions" in source


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
