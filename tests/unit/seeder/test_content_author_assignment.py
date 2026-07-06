"""
Tests for content author assignment during seeding.

Verifies that ecosystem-level documents are assigned to the primary agent
as the author when seeded.
"""

import pytest
from unittest.mock import MagicMock


class TestContentAuthorAssignment:
    """Tests for content author assignment."""

    def test_content_model_supports_agent_id(self):
        """Content model should have agent_id field for author tracking."""
        from modules.models import Content

        # Verify the model has the agent_id attribute
        assert hasattr(Content, 'agent_id'), "Content model must have agent_id field"

    def test_public_content_api_includes_author(self):
        """Public content API should include author_agent when agent_id is set."""
        from modules.api.public import _public_chat_author_from_content
        from modules.models import Content, Agent, Ecosystem

        # Create mock content with agent_id
        mock_content = MagicMock(spec=Content)
        mock_content.agent_id = 10
        mock_content.created_by_agent_id = None

        # Create mock agent
        mock_agent = MagicMock(spec=Agent)
        mock_agent.id = 10
        mock_agent.slug = "test-agent"
        mock_agent.name = "Test Agent"
        mock_agent.display_name = "Test Agent Display"
        mock_agent.avatar_url = "/api/images/avatar.png"
        mock_agent.chat_policy = "rate_limited"
        mock_agent.chat_rate_limits = {"per_hour": 10}
        mock_agent.listed = True
        mock_agent.enabled = True

        # Create mock ecosystem (for access check)
        mock_ecosystem = MagicMock(spec=Ecosystem)
        mock_ecosystem.id = 1
        mock_ecosystem.access_level = "public"

        # Mock the database
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = mock_agent

        # Mock request for IP extraction
        mock_request = MagicMock()
        mock_request.client.host = "127.0.0.1"
        mock_request.headers = {}

        # Mock AccessPolicyChecker
        with pytest.MonkeyPatch().context() as m:
            mock_perms = MagicMock()
            mock_perms.view = True
            mock_perms.interact = True

            mock_checker = MagicMock()
            mock_checker.can_access.return_value = mock_perms
            mock_checker.build_public_agent_payload.return_value = {
                "id": 10,
                "slug": "test-agent",
                "name": "Test Agent",
                "display_name": "Test Agent Display",
                "avatar_url": "/api/images/avatar.png",
                "chat_policy": "rate_limited",
                "chat_rate_limits": {"per_hour": 10},
                "chat_enabled": True,
                "can_chat": True,
                "chat_unavailable_reason": None,
            }

            m.setattr(
                "modules.api.public.content.AccessPolicyChecker",
                lambda db: mock_checker,
            )
            m.setattr(
                "modules.api.public.utils.get_client_ip",
                lambda req: "127.0.0.1",
            )

            result = _public_chat_author_from_content(
                content=mock_content,
                db=mock_db,
                viewer=None,
                request=mock_request
            )

        # Verify author data is returned
        assert result is not None
        assert result["id"] == 10
        assert result["slug"] == "test-agent"
        assert result["name"] == "Test Agent"
        assert result["avatar_url"] == "/api/images/avatar.png"

    def test_content_without_agent_returns_none(self):
        """Content without agent_id should return None for author."""
        from modules.api.public import _public_chat_author_from_content
        from modules.models import Content

        mock_content = MagicMock(spec=Content)
        mock_content.agent_id = None
        mock_content.created_by_agent_id = None

        mock_db = MagicMock()
        mock_request = MagicMock()

        result = _public_chat_author_from_content(
            content=mock_content,
            db=mock_db,
            viewer=None,
            request=mock_request
        )

        assert result is None, "Content without agent_id should have no author"
