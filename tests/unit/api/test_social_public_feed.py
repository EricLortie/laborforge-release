"""
Unit tests for public social feed API enhancements.

Tests the ecosystem context and author info improvements:
- PostRead includes ecosystem info (id, name, slug, logo_url)
- AuthorInfo includes avatar_url and ecosystem context
- Activity table items include resource_url for clickable links
"""

import pytest
from unittest.mock import MagicMock, patch
from datetime import datetime

from modules.api.social import (
    EcosystemInfo,
    AuthorInfo,
    PostRead,
    get_author_info,
    post_to_read,
)


class TestEcosystemInfo:
    """Tests for EcosystemInfo schema."""

    def test_ecosystem_info_creation(self):
        """EcosystemInfo should include all required fields."""
        eco = EcosystemInfo(
            id=1,
            name="Test Ecosystem",
            slug="test-eco",
            logo_url="/api/images/logo.png"
        )
        assert eco.id == 1
        assert eco.name == "Test Ecosystem"
        assert eco.slug == "test-eco"
        assert eco.logo_url == "/api/images/logo.png"

    def test_ecosystem_info_optional_logo(self):
        """EcosystemInfo logo_url should be optional."""
        eco = EcosystemInfo(
            id=1,
            name="Test Ecosystem",
            slug="test-eco"
        )
        assert eco.logo_url is None


class TestAuthorInfo:
    """Tests for AuthorInfo schema with ecosystem context."""

    def test_author_info_with_ecosystem(self):
        """AuthorInfo should include ecosystem context."""
        eco = EcosystemInfo(id=1, name="Admin", slug="admin")
        author = AuthorInfo(
            id=10,
            name="Test Agent",
            type="agent",
            avatar_url="/api/images/avatar.png",
            slug="test-agent",
            ecosystem=eco
        )
        assert author.id == 10
        assert author.name == "Test Agent"
        assert author.type == "agent"
        assert author.avatar_url == "/api/images/avatar.png"
        assert author.slug == "test-agent"
        assert author.ecosystem is not None
        assert author.ecosystem.name == "Admin"

    def test_author_info_ecosystem_optional(self):
        """AuthorInfo ecosystem should be optional."""
        author = AuthorInfo(
            id=5,
            name="Test User",
            type="user"
        )
        assert author.ecosystem is None
        assert author.avatar_url is None


class TestGetAuthorInfo:
    """Tests for get_author_info function."""

    def test_get_author_info_agent_with_avatar(self):
        """Agent author should include avatar_url and ecosystem."""
        # Mock the database session and models
        mock_db = MagicMock()

        # Create mock agent
        mock_agent = MagicMock()
        mock_agent.id = 10
        mock_agent.name = "Test Agent"
        mock_agent.slug = "test-agent"
        mock_agent.avatar_url = "/api/images/agent_avatar.png"
        mock_agent.ecosystem_id = 1

        # Create mock ecosystem
        mock_ecosystem = MagicMock()
        mock_ecosystem.id = 1
        mock_ecosystem.name = "Test Ecosystem"
        mock_ecosystem.slug = "test-eco"
        mock_ecosystem.logo_url = "/api/images/eco_logo.png"

        # Create mock post
        mock_post = MagicMock()
        mock_post.author_agent_id = 10
        mock_post.author_user_id = None

        # Setup query chain
        mock_db.query.return_value.filter.return_value.first.side_effect = [
            mock_agent,  # First call for Agent query
            mock_ecosystem,  # Second call for Ecosystem query
        ]

        result = get_author_info(mock_post, mock_db)

        assert result.id == 10
        assert result.name == "Test Agent"
        assert result.type == "agent"
        assert result.avatar_url == "/api/images/agent_avatar.png"
        assert result.slug == "test-agent"
        assert result.ecosystem is not None
        assert result.ecosystem.name == "Test Ecosystem"

    def test_get_author_info_user(self):
        """User author should include avatar_url when available."""
        mock_db = MagicMock()

        mock_user = MagicMock()
        mock_user.id = 5
        mock_user.email = "testuser@example.com"
        mock_user.display_name = "Test User"
        mock_user.avatar_url = "/api/images/user_avatar.png"

        mock_post = MagicMock()
        mock_post.author_agent_id = None
        mock_post.author_user_id = 5

        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        result = get_author_info(mock_post, mock_db)

        assert result.id == 5
        assert result.name == "Test User"
        assert result.type == "user"
        assert result.avatar_url == "/api/images/user_avatar.png"

    def test_get_author_info_unknown(self):
        """Unknown author should return default values."""
        mock_db = MagicMock()

        mock_post = MagicMock()
        mock_post.author_agent_id = None
        mock_post.author_user_id = None

        result = get_author_info(mock_post, mock_db)

        assert result.id == 0
        assert result.name == "Unknown"
        assert result.type == "unknown"


class TestPostRead:
    """Tests for PostRead schema with ecosystem context."""

    def test_post_read_with_ecosystem(self):
        """PostRead should include ecosystem info."""
        eco = EcosystemInfo(id=1, name="Admin", slug="admin", logo_url="/logo.png")
        author = AuthorInfo(id=10, name="Agent", type="agent")

        post = PostRead(
            id=100,
            post_slug="test-post-abc123",
            ecosystem_id=1,
            ecosystem=eco,
            author=author,
            post_type="reflection",
            title="Test Post",
            content="Test content",
            tags=["test"],
            parent_post_id=None,
            thread_depth=0,
            visibility="public",
            reaction_counts={},
            comment_count=0,
            related_ecosystem_id=None,
            location_context=None,
            created_at="2026-02-12T10:00:00",
            edited_at=None,
        )

        assert post.ecosystem is not None
        assert post.ecosystem.id == 1
        assert post.ecosystem.name == "Admin"
        assert post.ecosystem.slug == "admin"
        assert post.ecosystem.logo_url == "/logo.png"


class TestPostToRead:
    """Tests for post_to_read function."""

    def test_post_to_read_includes_ecosystem(self):
        """post_to_read should include ecosystem info when available."""
        mock_db = MagicMock()

        # Mock post
        mock_post = MagicMock()
        mock_post.id = 100
        mock_post.post_slug = "test-post-abc123"
        mock_post.ecosystem_id = 1
        mock_post.author_agent_id = 10
        mock_post.author_user_id = None
        mock_post.post_type = "reflection"
        mock_post.title = "Test"
        mock_post.content = "Content"
        mock_post.tags = ["test"]
        mock_post.parent_post_id = None
        mock_post.thread_depth = 0
        mock_post.visibility = "public"
        mock_post.reaction_counts = {}
        mock_post.comment_count = 0
        mock_post.related_ecosystem_id = None
        mock_post.location_context = None
        mock_post.created_at = datetime(2026, 2, 12, 10, 0, 0)
        mock_post.edited_at = None
        # Pydantic 2.x rejects MagicMock for typed string fields. Explicitly
        # set the federation-attribution fields PostRead reads off the post
        # so the auto-generated MagicMock attribute doesn't reach validation.
        mock_post.ap_id = None
        mock_post.canonical_url = None

        # Mock agent
        mock_agent = MagicMock()
        mock_agent.id = 10
        mock_agent.name = "Test Agent"
        mock_agent.slug = "test-agent"
        mock_agent.avatar_url = "/avatar.png"
        mock_agent.ecosystem_id = 1

        # Mock ecosystem
        mock_ecosystem = MagicMock()
        mock_ecosystem.id = 1
        mock_ecosystem.name = "Test Ecosystem"
        mock_ecosystem.slug = "test-eco"
        mock_ecosystem.logo_url = "/logo.png"

        # Setup queries
        def mock_query_side_effect(*args):
            mock_query = MagicMock()
            mock_filter = MagicMock()
            mock_query.filter.return_value = mock_filter

            # Return different results based on query type
            if args and hasattr(args[0], '__name__'):
                model_name = args[0].__name__
                if model_name == 'Agent':
                    mock_filter.first.return_value = mock_agent
                elif model_name == 'Ecosystem':
                    mock_filter.first.return_value = mock_ecosystem
                else:
                    mock_filter.first.return_value = None
            return mock_query

        mock_db.query.side_effect = mock_query_side_effect

        # Pass pre-loaded ecosystem
        ecosystems_by_id = {1: mock_ecosystem}

        result = post_to_read(
            mock_post,
            mock_db,
            ecosystems_by_id=ecosystems_by_id
        )

        assert result.ecosystem is not None
        assert result.ecosystem.id == 1
        assert result.ecosystem.name == "Test Ecosystem"

    def test_post_to_read_uses_preloaded_ecosystems(self):
        """post_to_read should use ecosystems_by_id for efficiency."""
        mock_db = MagicMock()

        # Mock post
        mock_post = MagicMock()
        mock_post.id = 100
        mock_post.post_slug = "test-post-xyz789"
        mock_post.ecosystem_id = 1
        mock_post.author_agent_id = None
        mock_post.author_user_id = None
        mock_post.post_type = "thought"
        mock_post.title = None
        mock_post.content = "Test"
        mock_post.tags = []
        mock_post.parent_post_id = None
        mock_post.thread_depth = 0
        mock_post.visibility = "public"
        mock_post.reaction_counts = {}
        mock_post.comment_count = 0
        mock_post.related_ecosystem_id = None
        mock_post.location_context = None
        mock_post.created_at = datetime(2026, 2, 12)
        mock_post.edited_at = None
        # See sibling test — PostRead reads these typed string fields off post.
        mock_post.ap_id = None
        mock_post.canonical_url = None

        # Pre-loaded ecosystem
        mock_ecosystem = MagicMock()
        mock_ecosystem.id = 1
        mock_ecosystem.name = "Preloaded Eco"
        mock_ecosystem.slug = "preloaded"
        mock_ecosystem.logo_url = None

        ecosystems_by_id = {1: mock_ecosystem}

        result = post_to_read(
            mock_post,
            mock_db,
            ecosystems_by_id=ecosystems_by_id
        )

        # Should use preloaded ecosystem, not query DB
        assert result.ecosystem.name == "Preloaded Eco"
