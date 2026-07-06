"""
Tests for MCP Elicitation.

Tests the MCP 2025-11-25 Elicitation feature for user input collection.
"""

import pytest
from datetime import datetime, timedelta

from modules.mcp.elicitation.models import (
    ElicitationMode,
    ElicitationState,
    ElicitationRequest,
    ElicitationResult,
    ElicitationInfo,
    validate_form_schema,
)
from modules.mcp.elicitation.manager import ElicitationManager


class TestElicitationModels:
    """Tests for elicitation models."""

    def test_elicitation_request_form(self):
        """Test form-mode elicitation request."""
        request = ElicitationRequest(
            elicitation_id="elicit-123",
            session_id="session-456",
            mode=ElicitationMode.FORM,
            schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                }
            },
            title="Enter name",
        )

        assert request.elicitation_id == "elicit-123"
        assert request.mode == ElicitationMode.FORM
        assert request.state == ElicitationState.PENDING

    def test_elicitation_request_url(self):
        """Test URL-mode elicitation request."""
        request = ElicitationRequest(
            elicitation_id="elicit-123",
            mode=ElicitationMode.URL,
            url="https://auth.example.com/oauth",
            title="Sign in",
        )

        assert request.mode == ElicitationMode.URL
        assert request.url == "https://auth.example.com/oauth"

    def test_elicitation_to_mcp_request_form(self):
        """Test form request conversion to MCP format."""
        request = ElicitationRequest(
            elicitation_id="elicit-123",
            mode=ElicitationMode.FORM,
            schema={"type": "object", "properties": {}},
            title="Test Form",
            description="A test form",
        )
        result = request.to_mcp_request()

        assert result["elicitationId"] == "elicit-123"
        assert result["mode"] == "form"
        assert result["title"] == "Test Form"
        assert result["schema"] == {"type": "object", "properties": {}}

    def test_elicitation_to_mcp_request_url(self):
        """Test URL request conversion to MCP format."""
        request = ElicitationRequest(
            elicitation_id="elicit-123",
            mode=ElicitationMode.URL,
            url="https://example.com/auth",
            title="Sign In",
        )
        result = request.to_mcp_request()

        assert result["mode"] == "url"
        assert result["url"] == "https://example.com/auth"

    def test_elicitation_result(self):
        """Test elicitation result."""
        result = ElicitationResult(
            elicitation_id="elicit-123",
            state=ElicitationState.COMPLETED,
            data={"name": "John", "email": "john@example.com"},
        )

        assert result.state == ElicitationState.COMPLETED
        assert result.data["name"] == "John"

    def test_elicitation_result_notification(self):
        """Test result notification format."""
        result = ElicitationResult(
            elicitation_id="elicit-123",
            state=ElicitationState.COMPLETED,
            data={"value": 42},
        )
        notification = result.to_notification()

        assert notification["method"] == "notifications/elicitation/complete"
        assert notification["params"]["elicitationId"] == "elicit-123"
        assert notification["params"]["status"] == "completed"
        assert notification["params"]["data"]["value"] == 42


class TestValidateFormSchema:
    """Tests for form schema validation."""

    def test_valid_simple_schema(self):
        """Test valid simple schema."""
        schema = {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "age": {"type": "integer"},
            }
        }
        valid, error = validate_form_schema(schema)
        assert valid is True
        assert error is None

    def test_valid_schema_with_constraints(self):
        """Test schema with string constraints."""
        schema = {
            "type": "object",
            "properties": {
                "email": {
                    "type": "string",
                    "format": "email",
                    "minLength": 5,
                },
                "count": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 100,
                }
            }
        }
        valid, error = validate_form_schema(schema)
        assert valid is True

    def test_invalid_root_type(self):
        """Test invalid root type."""
        schema = {"type": "string"}
        valid, error = validate_form_schema(schema)
        assert valid is False
        assert "object" in error

    def test_invalid_format(self):
        """Test invalid string format."""
        schema = {
            "type": "object",
            "properties": {
                "field": {
                    "type": "string",
                    "format": "invalid-format",
                }
            }
        }
        valid, error = validate_form_schema(schema)
        assert valid is False

    def test_empty_schema(self):
        """Test empty schema is invalid."""
        valid, error = validate_form_schema({})
        assert valid is False


class TestElicitationManager:
    """Tests for ElicitationManager."""

    @pytest.fixture
    def manager(self):
        """Create an elicitation manager without Redis."""
        return ElicitationManager(redis_client=None)

    @pytest.mark.asyncio
    async def test_create_form_elicitation(self, manager):
        """Test creating a form elicitation."""
        request = await manager.create_form_elicitation(
            session_id="session-123",
            schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                }
            },
            title="Enter Name",
        )

        assert request.elicitation_id is not None
        assert request.mode == ElicitationMode.FORM
        assert request.state == ElicitationState.PENDING

    @pytest.mark.asyncio
    async def test_create_url_elicitation(self, manager):
        """Test creating a URL elicitation."""
        request = await manager.create_url_elicitation(
            session_id="session-123",
            url="https://auth.example.com/oauth",
            title="Sign In",
        )

        assert request.elicitation_id is not None
        assert request.mode == ElicitationMode.URL
        assert request.url == "https://auth.example.com/oauth"

    @pytest.mark.asyncio
    async def test_get_elicitation(self, manager):
        """Test retrieving an elicitation."""
        request = await manager.create_form_elicitation(
            session_id="session-123",
            schema={"type": "object", "properties": {}},
        )

        info = await manager.get_elicitation(request.elicitation_id)

        assert info is not None
        assert info.request.elicitation_id == request.elicitation_id

    @pytest.mark.asyncio
    async def test_complete_elicitation(self, manager):
        """Test completing an elicitation."""
        request = await manager.create_form_elicitation(
            session_id="session-123",
            schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                }
            },
        )

        result = await manager.complete_elicitation(
            request.elicitation_id,
            data={"name": "John"},
        )

        assert result is not None
        assert result.state == ElicitationState.COMPLETED
        assert result.data["name"] == "John"

        # Verify state updated
        info = await manager.get_elicitation(request.elicitation_id)
        assert info.request.state == ElicitationState.COMPLETED

    @pytest.mark.asyncio
    async def test_cancel_elicitation(self, manager):
        """Test cancelling an elicitation."""
        request = await manager.create_form_elicitation(
            session_id="session-123",
            schema={"type": "object", "properties": {}},
        )

        cancelled = await manager.cancel_elicitation(request.elicitation_id)
        assert cancelled is True

        info = await manager.get_elicitation(request.elicitation_id)
        assert info.request.state == ElicitationState.CANCELLED

    @pytest.mark.asyncio
    async def test_list_pending(self, manager):
        """Test listing pending elicitations."""
        await manager.create_form_elicitation(
            session_id="session-1",
            schema={"type": "object", "properties": {}},
        )
        await manager.create_form_elicitation(
            session_id="session-2",
            schema={"type": "object", "properties": {}},
        )

        # List all pending
        pending = await manager.list_pending()
        assert len(pending) == 2

        # Filter by session
        pending = await manager.list_pending(session_id="session-1")
        assert len(pending) == 1

    @pytest.mark.asyncio
    async def test_invalid_schema_rejected(self, manager):
        """Test that invalid schemas are rejected."""
        with pytest.raises(ValueError) as exc_info:
            await manager.create_form_elicitation(
                session_id="session-123",
                schema={"type": "string"},  # Invalid root type
            )

        assert "Invalid form schema" in str(exc_info.value)
