"""
Unit tests for Custom Field MCP Tools.

Tests the custom field tools in the admin MCP server:
- set_my_custom_field
- get_my_custom_fields
- clear_my_custom_field
- get_entity_custom_fields
- set_entity_custom_field
- list_custom_field_definitions
- get_supported_entity_types_for_custom_fields
- generate_custom_field_form
- suggest_custom_fields_for_context

These tools enable agents to manage custom fields on entities.
"""

import pytest


class TestCustomFieldToolsImport:
    """Test that the custom field tools module can be imported."""

    def test_import_tools_module(self):
        """Tools module should be importable."""
        from modules.mcp_servers.admin.tools import custom_field_tools
        assert custom_field_tools is not None

    def test_mixin_class_exists(self):
        """CustomFieldToolsMixin should be defined."""
        from modules.mcp_servers.admin.tools.custom_field_tools import CustomFieldToolsMixin
        assert CustomFieldToolsMixin is not None

    def test_mixin_has_required_methods(self):
        """Mixin should have all required tool methods."""
        from modules.mcp_servers.admin.tools.custom_field_tools import CustomFieldToolsMixin

        required_methods = [
            "set_my_custom_field",
            "get_my_custom_fields",
            "clear_my_custom_field",
            "get_entity_custom_fields",
            "set_entity_custom_field",
            "list_custom_field_definitions",
            "get_supported_entity_types_for_custom_fields",
            "generate_custom_field_form",
            "suggest_custom_fields_for_context",
        ]

        for method_name in required_methods:
            assert hasattr(CustomFieldToolsMixin, method_name), f"Missing method: {method_name}"


class TestAdminServerToolRegistration:
    """Test that tools are properly registered with AdminServer."""

    @pytest.fixture
    def server(self):
        """Create an AdminServer instance."""
        from modules.mcp_servers.admin.server import AdminServer
        return AdminServer()

    def test_set_my_custom_field_registered(self, server):
        """set_my_custom_field should be registered."""
        assert "set_my_custom_field" in server._tool_definitions

    def test_get_my_custom_fields_registered(self, server):
        """get_my_custom_fields should be registered."""
        assert "get_my_custom_fields" in server._tool_definitions

    def test_clear_my_custom_field_registered(self, server):
        """clear_my_custom_field should be registered."""
        assert "clear_my_custom_field" in server._tool_definitions

    def test_get_entity_custom_fields_registered(self, server):
        """get_entity_custom_fields should be registered."""
        assert "get_entity_custom_fields" in server._tool_definitions

    def test_set_entity_custom_field_registered(self, server):
        """set_entity_custom_field should be registered."""
        assert "set_entity_custom_field" in server._tool_definitions

    def test_list_custom_field_definitions_registered(self, server):
        """list_custom_field_definitions should be registered."""
        assert "list_custom_field_definitions" in server._tool_definitions

    def test_get_supported_entity_types_registered(self, server):
        """get_supported_entity_types_for_custom_fields should be registered."""
        assert "get_supported_entity_types_for_custom_fields" in server._tool_definitions

    def test_generate_custom_field_form_registered(self, server):
        """generate_custom_field_form should be registered."""
        assert "generate_custom_field_form" in server._tool_definitions

    def test_suggest_custom_fields_for_context_registered(self, server):
        """suggest_custom_fields_for_context should be registered."""
        assert "suggest_custom_fields_for_context" in server._tool_definitions


class TestToolMetadata:
    """Test tool metadata (descriptions, input schemas)."""

    @pytest.fixture
    def server(self):
        """Create an AdminServer instance."""
        from modules.mcp_servers.admin.server import AdminServer
        return AdminServer()

    def test_set_my_custom_field_has_description(self, server):
        """set_my_custom_field should have a description."""
        tool_def = server._tool_definitions.get("set_my_custom_field")
        assert tool_def is not None
        assert tool_def.description is not None
        assert len(tool_def.description) > 10

    def test_set_my_custom_field_has_schema(self, server):
        """set_my_custom_field should have input schema."""
        tool_def = server._tool_definitions.get("set_my_custom_field")
        assert tool_def.input_schema is not None
        assert tool_def.input_schema.get("type") == "object"

        properties = tool_def.input_schema.get("properties", {})
        assert "field_name" in properties
        assert "value" in properties
        # agent_id may be injected by framework, so just check core params exist

    def test_get_my_custom_fields_has_schema(self, server):
        """get_my_custom_fields should have input schema."""
        tool_def = server._tool_definitions.get("get_my_custom_fields")
        assert tool_def.input_schema is not None
        # This tool may have empty properties if all params are injected by framework

    def test_list_custom_field_definitions_has_schema(self, server):
        """list_custom_field_definitions should have input schema."""
        tool_def = server._tool_definitions.get("list_custom_field_definitions")
        assert tool_def.input_schema is not None

        properties = tool_def.input_schema.get("properties", {})
        assert "entity_type" in properties

    def test_generate_custom_field_form_has_schema(self, server):
        """generate_custom_field_form should have input schema."""
        tool_def = server._tool_definitions.get("generate_custom_field_form")
        assert tool_def.input_schema is not None

        properties = tool_def.input_schema.get("properties", {})
        assert "entity_type" in properties
        # Optional fields
        assert "entity_id" in properties
        assert "context_message" in properties
        assert "title" in properties
        assert "field_names" in properties

    def test_suggest_custom_fields_for_context_has_schema(self, server):
        """suggest_custom_fields_for_context should have input schema."""
        tool_def = server._tool_definitions.get("suggest_custom_fields_for_context")
        assert tool_def.input_schema is not None

        properties = tool_def.input_schema.get("properties", {})
        assert "entity_type" in properties
        assert "entity_id" in properties
        assert "context_summary" in properties

    def test_get_entity_custom_fields_has_schema(self, server):
        """get_entity_custom_fields should have input schema."""
        tool_def = server._tool_definitions.get("get_entity_custom_fields")
        assert tool_def.input_schema is not None

        properties = tool_def.input_schema.get("properties", {})
        assert "entity_type" in properties
        assert "entity_id" in properties

    def test_set_entity_custom_field_has_schema(self, server):
        """set_entity_custom_field should have input schema."""
        tool_def = server._tool_definitions.get("set_entity_custom_field")
        assert tool_def.input_schema is not None

        properties = tool_def.input_schema.get("properties", {})
        assert "entity_type" in properties
        assert "entity_id" in properties
        assert "field_name" in properties
        assert "value" in properties


class TestGetSupportedEntityTypes:
    """Tests for get_supported_entity_types_for_custom_fields tool."""

    @pytest.fixture
    def server(self):
        """Create an AdminServer instance."""
        from modules.mcp_servers.admin.server import AdminServer
        return AdminServer()

    @pytest.mark.asyncio
    async def test_returns_entity_types(self, server):
        """Should return list of supported entity types."""
        # This tool takes no parameters
        result = await server.call_tool(
            "get_supported_entity_types_for_custom_fields"
        )

        assert result.get("success") is True
        assert "entity_types" in result
        entity_types = result["entity_types"]
        assert isinstance(entity_types, list)
        assert len(entity_types) > 0

    @pytest.mark.asyncio
    async def test_includes_common_entity_types(self, server):
        """Should include common entity types like agent, conversation."""
        result = await server.call_tool(
            "get_supported_entity_types_for_custom_fields"
        )

        assert result.get("success") is True
        entity_types = result["entity_types"]
        type_names = [et.get("type_name") for et in entity_types]

        # Should include common types
        assert "agent" in type_names or any("agent" in str(t) for t in type_names)

    @pytest.mark.asyncio
    async def test_entity_type_has_metadata(self, server):
        """Each entity type should have metadata."""
        result = await server.call_tool(
            "get_supported_entity_types_for_custom_fields"
        )

        assert result.get("success") is True
        entity_types = result["entity_types"]

        if len(entity_types) > 0:
            entity_type = entity_types[0]
            assert "type_name" in entity_type


class TestCustomFieldsModule:
    """Test the custom_fields module is properly set up."""

    def test_custom_fields_module_importable(self):
        """Custom fields module should be importable."""
        from modules import custom_fields
        assert custom_fields is not None

    def test_custom_field_service_importable(self):
        """CustomFieldService should be importable."""
        from modules.custom_fields import CustomFieldService
        assert CustomFieldService is not None

    def test_field_access_control_importable(self):
        """FieldAccessControl should be importable."""
        from modules.custom_fields import FieldAccessControl
        assert FieldAccessControl is not None

    def test_get_supported_entity_types_function(self):
        """get_supported_entity_types function should exist."""
        from modules.custom_fields import get_supported_entity_types

        entity_types = get_supported_entity_types()
        assert isinstance(entity_types, list)
        assert len(entity_types) > 0

        # Each entity type should have required keys
        for et in entity_types:
            assert "type_name" in et
