"""
API Routing Error Tests

Validates that the API returns proper HTTP status codes for:
- Unknown routes (404)
- Invalid path parameters (422)
- Missing resources (404)

These are sanity checks for FastAPI routing behavior.
"""

import pytest


class TestUnknownRoutes:
    """Test 404 responses for non-existent endpoints."""

    def test_completely_unknown_route(self, client):
        """Non-existent API paths should return 404."""
        response = client.get("/api/nonexistent")
        assert response.status_code == 404

    def test_unknown_nested_route(self, client):
        """Unknown nested paths should return 404."""
        response = client.delete("/api/unknown/1")
        assert response.status_code == 404

    def test_unknown_deeply_nested_route(self, client):
        """Deeply nested unknown paths should return 404."""
        response = client.get("/api/foo/bar/baz/qux")
        assert response.status_code == 404


class TestInvalidPathParameters:
    """Test 422 responses for invalid path parameter types."""

    def test_invalid_agent_id_type(self, client):
        """Non-integer agent ID should return 422 validation error."""
        response = client.get("/api/agents/doesnotexist")
        assert response.status_code == 422

    def test_invalid_conversation_id_type(self, client):
        """Non-integer conversation ID should return 422."""
        response = client.get("/api/conversations/notanumber")
        assert response.status_code == 422


class TestMissingResources:
    """Test 404 responses for valid routes with non-existent resource IDs."""

    def test_nonexistent_agent(self, client):
        """Valid integer ID for non-existent agent should return 404."""
        response = client.get("/api/agents/999999")
        assert response.status_code == 404

    def test_nonexistent_conversation(self, client):
        """Valid integer ID for non-existent conversation should return 404."""
        response = client.get("/api/conversations/999999")
        assert response.status_code == 404
