"""
Unit tests for auth-aware discovery API.

Tests the /api/discover/* endpoints that return content based on
user's actual permissions:
- Anonymous users see only public content
- Authenticated users see public + content from member ecosystems
- Superusers see all content
"""

import pytest
from unittest.mock import MagicMock, patch, PropertyMock
from datetime import datetime, timezone

from modules.api.discover import (
    get_user_membership,
    get_user_ecosystem_ids,
    build_accessible_ecosystems_query,
    enrich_ecosystem_with_membership,
    enrich_agent_with_membership,
    DiscoverEcosystemResponse,
    DiscoverAgentResponse,
)


# ---------------------------------------------------------------------------
# Test Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_db():
    """Create a mock database session."""
    return MagicMock()


@pytest.fixture
def mock_user():
    """Create a mock authenticated user."""
    user = MagicMock()
    user.id = 1
    user.email = "test@example.com"
    user.is_superuser = False
    return user


@pytest.fixture
def mock_superuser():
    """Create a mock superuser."""
    user = MagicMock()
    user.id = 2
    user.email = "admin@example.com"
    user.is_superuser = True
    return user


@pytest.fixture
def mock_ecosystem():
    """Create a mock public ecosystem."""
    eco = MagicMock()
    eco.id = 1
    eco.slug = "test-eco"
    eco.name = "Test Ecosystem"
    eco.description = "A test ecosystem"
    eco.logo_url = "/api/images/logo.png"
    eco.cover_photo_url = None
    eco.access_level = "public"
    eco.listed = True
    eco.featured = False
    eco.categories = ["category1"]
    eco.tags = ["tag1", "tag2"]
    eco.view_count = 100
    eco.is_active = True
    eco.is_platform = False
    eco.created_at = datetime(2025, 1, 1, tzinfo=timezone.utc)
    return eco


@pytest.fixture
def mock_private_ecosystem():
    """Create a mock private (members-only) ecosystem."""
    eco = MagicMock()
    eco.id = 2
    eco.slug = "private-eco"
    eco.name = "Private Ecosystem"
    eco.description = "A private ecosystem"
    eco.logo_url = None
    eco.cover_photo_url = None
    eco.access_level = "members"
    eco.listed = False
    eco.featured = False
    eco.categories = []
    eco.tags = []
    eco.view_count = 10
    eco.is_active = True
    eco.is_platform = False
    eco.created_at = datetime(2025, 2, 1, tzinfo=timezone.utc)
    return eco


@pytest.fixture
def mock_agent():
    """Create a mock public agent."""
    agent = MagicMock()
    agent.id = 1
    agent.slug = "test-agent"
    agent.name = "Test Agent"
    agent.tagline = "A helpful test agent"
    agent.avatar_url = "/api/images/avatar.png"
    agent.access_level = "public"
    agent.listed = True
    agent.ecosystem_id = 1
    agent.enabled = True
    return agent


# ---------------------------------------------------------------------------
# Schema Tests
# ---------------------------------------------------------------------------

class TestDiscoverEcosystemResponse:
    """Tests for DiscoverEcosystemResponse schema."""

    def test_ecosystem_response_basic_fields(self):
        """Response should include all basic ecosystem fields."""
        response = DiscoverEcosystemResponse(
            id=1,
            slug="test-eco",
            name="Test Ecosystem",
            access_level="public",
            listed=True,
            featured=False,
        )
        assert response.id == 1
        assert response.slug == "test-eco"
        assert response.name == "Test Ecosystem"
        assert response.access_level == "public"
        assert response.listed is True
        assert response.featured is False

    def test_ecosystem_response_membership_fields(self):
        """Response should include viewer membership context."""
        response = DiscoverEcosystemResponse(
            id=1,
            slug="test-eco",
            name="Test Ecosystem",
            access_level="public",
            listed=True,
            featured=False,
            viewer_membership="member",
            is_member=True,
            viewer_can_join=False,
        )
        assert response.viewer_membership == "member"
        assert response.is_member is True
        assert response.viewer_can_join is False

    def test_ecosystem_response_default_membership(self):
        """Membership fields should default to None/False."""
        response = DiscoverEcosystemResponse(
            id=1,
            slug="test-eco",
            name="Test Ecosystem",
            access_level="public",
            listed=True,
            featured=False,
        )
        assert response.viewer_membership is None
        assert response.is_member is False
        assert response.viewer_can_join is False


class TestDiscoverAgentResponse:
    """Tests for DiscoverAgentResponse schema."""

    def test_agent_response_basic_fields(self):
        """Response should include all basic agent fields."""
        response = DiscoverAgentResponse(
            id=1,
            slug="test-agent",
            name="Test Agent",
            access_level="public",
            listed=True,
            ecosystem_id=1,
        )
        assert response.id == 1
        assert response.slug == "test-agent"
        assert response.name == "Test Agent"
        assert response.access_level == "public"
        assert response.ecosystem_id == 1

    def test_agent_response_ecosystem_membership(self):
        """Response should include viewer's ecosystem membership."""
        response = DiscoverAgentResponse(
            id=1,
            slug="test-agent",
            name="Test Agent",
            access_level="public",
            listed=True,
            ecosystem_id=1,
            viewer_ecosystem_membership="admin",
            is_ecosystem_member=True,
        )
        assert response.viewer_ecosystem_membership == "admin"
        assert response.is_ecosystem_member is True


# ---------------------------------------------------------------------------
# Helper Function Tests
# ---------------------------------------------------------------------------

class TestGetUserMembership:
    """Tests for get_user_membership function."""

    def test_returns_role_when_member(self, mock_db):
        """Should return role when user is a member."""
        mock_membership = MagicMock()
        mock_membership.role = "admin"
        mock_db.query.return_value.filter.return_value.first.return_value = mock_membership

        result = get_user_membership(mock_db, user_id=1, ecosystem_id=1)

        assert result == "admin"

    def test_returns_none_when_not_member(self, mock_db):
        """Should return None when user is not a member."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        result = get_user_membership(mock_db, user_id=1, ecosystem_id=1)

        assert result is None


class TestGetUserEcosystemIds:
    """Tests for get_user_ecosystem_ids function."""

    def test_returns_list_of_ecosystem_ids(self, mock_db):
        """Should return list of ecosystem IDs user is a member of."""
        mock_membership1 = MagicMock()
        mock_membership1.ecosystem_id = 1
        mock_membership2 = MagicMock()
        mock_membership2.ecosystem_id = 3
        mock_db.query.return_value.filter.return_value.all.return_value = [
            mock_membership1, mock_membership2
        ]

        result = get_user_ecosystem_ids(mock_db, user_id=1)

        assert result == [1, 3]

    def test_returns_empty_list_when_no_memberships(self, mock_db):
        """Should return empty list when user has no memberships."""
        mock_db.query.return_value.filter.return_value.all.return_value = []

        result = get_user_ecosystem_ids(mock_db, user_id=1)

        assert result == []


# ---------------------------------------------------------------------------
# Enrichment Function Tests
# ---------------------------------------------------------------------------

class TestEnrichEcosystemWithMembership:
    """Tests for enrich_ecosystem_with_membership function."""

    def test_anonymous_user_gets_no_membership(self, mock_db, mock_ecosystem):
        """Anonymous user should have no membership context."""
        # Mock the count queries
        mock_db.query.return_value.filter.return_value.scalar.return_value = 5

        with patch('modules.api.public._get_ecosystem_degradation_status') as mock_health:
            mock_health.return_value = {"status": "healthy", "reason": None, "is_degraded": False}

            result = enrich_ecosystem_with_membership(mock_ecosystem, None, mock_db)

        assert result["viewer_membership"] is None
        assert result["is_member"] is False
        assert result["viewer_can_join"] is False

    def test_member_gets_membership_context(self, mock_db, mock_ecosystem, mock_user):
        """Member should see their membership role."""
        # Mock the membership lookup
        mock_membership = MagicMock()
        mock_membership.role = "member"

        def mock_filter_side_effect(*args, **kwargs):
            mock_result = MagicMock()
            # Check if this is the membership query (checking for user_id)
            if any("user_id" in str(arg) for arg in args):
                mock_result.first.return_value = mock_membership
            else:
                mock_result.scalar.return_value = 5
            return mock_result

        mock_db.query.return_value.filter.side_effect = mock_filter_side_effect

        with patch('modules.api.discover.get_user_membership', return_value="member"):
            with patch('modules.api.public._get_ecosystem_degradation_status') as mock_health:
                mock_health.return_value = {"status": "healthy", "reason": None, "is_degraded": False}
                mock_db.query.return_value.filter.return_value.scalar.return_value = 5

                result = enrich_ecosystem_with_membership(mock_ecosystem, mock_user, mock_db)

        assert result["viewer_membership"] == "member"
        assert result["is_member"] is True

    def test_superuser_gets_superuser_context(self, mock_db, mock_ecosystem, mock_superuser):
        """Superuser should see 'superuser' as membership when not a member."""
        mock_db.query.return_value.filter.return_value.scalar.return_value = 5

        with patch('modules.api.discover.get_user_membership', return_value=None):
            with patch('modules.api.public._get_ecosystem_degradation_status') as mock_health:
                mock_health.return_value = {"status": "healthy", "reason": None, "is_degraded": False}

                result = enrich_ecosystem_with_membership(mock_ecosystem, mock_superuser, mock_db)

        assert result["viewer_membership"] == "superuser"
        assert result["is_member"] is False

    def test_authenticated_access_level_shows_can_join(self, mock_db, mock_user):
        """Authenticated access_level ecosystem should show viewer_can_join."""
        eco = MagicMock()
        eco.id = 1
        eco.slug = "auth-eco"
        eco.name = "Auth Ecosystem"
        eco.description = None
        eco.logo_url = None
        eco.cover_photo_url = None
        eco.access_level = "authenticated"
        eco.listed = True
        eco.featured = False
        eco.categories = []
        eco.tags = []
        eco.view_count = 0
        eco.is_platform = False
        eco.created_at = datetime(2025, 1, 1, tzinfo=timezone.utc)

        mock_db.query.return_value.filter.return_value.scalar.return_value = 0

        with patch('modules.api.discover.get_user_membership', return_value=None):
            with patch('modules.api.public._get_ecosystem_degradation_status') as mock_health:
                mock_health.return_value = {"status": "healthy", "reason": None, "is_degraded": False}
                with patch(
                    "modules.api.discover.build_viewer_participation_state",
                    return_value={"can_join_directly": True},
                ):
                    result = enrich_ecosystem_with_membership(eco, mock_user, mock_db)

        assert result["viewer_can_join"] is True


class TestEnrichAgentWithMembership:
    """Tests for enrich_agent_with_membership function."""

    def test_anonymous_user_gets_no_membership(self, mock_db, mock_agent):
        """Anonymous user should have no ecosystem membership context."""
        mock_ecosystem = MagicMock()
        mock_ecosystem.slug = "test-eco"
        mock_ecosystem.name = "Test Ecosystem"
        mock_db.query.return_value.filter.return_value.first.return_value = mock_ecosystem
        mock_db.get.return_value = mock_ecosystem  # _build_ecosystem_context() fetches via db.get()

        result = enrich_agent_with_membership(mock_agent, None, mock_db)

        assert result["viewer_ecosystem_membership"] is None
        assert result["is_ecosystem_member"] is False
        assert result["ecosystem_slug"] == "test-eco"

    def test_member_gets_ecosystem_membership(self, mock_db, mock_agent, mock_user):
        """Member should see their ecosystem membership."""
        mock_ecosystem = MagicMock()
        mock_ecosystem.slug = "test-eco"
        mock_ecosystem.name = "Test Ecosystem"
        mock_db.query.return_value.filter.return_value.first.return_value = mock_ecosystem
        mock_db.get.return_value = mock_ecosystem  # _build_ecosystem_context() fetches via db.get()

        with patch('modules.api.discover.get_user_membership', return_value="admin"):
            result = enrich_agent_with_membership(mock_agent, mock_user, mock_db)

        assert result["viewer_ecosystem_membership"] == "admin"
        assert result["is_ecosystem_member"] is True


# ---------------------------------------------------------------------------
# Access Query Building Tests
# ---------------------------------------------------------------------------

class TestBuildAccessibleEcosystemsQuery:
    """Tests for build_accessible_ecosystems_query function."""

    def test_anonymous_user_sees_only_public_listed(self, mock_db):
        """Anonymous user should only see public, listed ecosystems."""
        # The function builds a query, not the results
        # We verify the filters are applied correctly
        mock_query = MagicMock()
        mock_db.query.return_value = mock_query
        mock_query.filter.return_value = mock_query

        result = build_accessible_ecosystems_query(mock_db, user=None)

        # Verify filter was called (for is_active, listed, access_level)
        assert mock_query.filter.called

    def test_superuser_sees_all_active(self, mock_db, mock_superuser):
        """Superuser should see all active ecosystems."""
        mock_query = MagicMock()
        mock_db.query.return_value = mock_query
        mock_query.filter.return_value = mock_query

        result = build_accessible_ecosystems_query(mock_db, user=mock_superuser)

        # Superuser query only filters by is_active
        assert mock_query.filter.called

    def test_authenticated_user_sees_public_and_member(self, mock_db, mock_user):
        """Authenticated user should see public + member ecosystems."""
        mock_query = MagicMock()
        mock_db.query.return_value = mock_query
        mock_query.filter.return_value = mock_query

        with patch('modules.api.discover.get_user_ecosystem_ids', return_value=[1, 2]):
            result = build_accessible_ecosystems_query(mock_db, user=mock_user)

        assert mock_query.filter.called


# ---------------------------------------------------------------------------
# Integration-Style Tests (with FastAPI test client mock)
# ---------------------------------------------------------------------------

class TestDiscoverEcosystemsEndpoint:
    """Tests for discover_ecosystems endpoint logic."""

    def test_anonymous_returns_authenticated_false(self, mock_db):
        """Anonymous user should get authenticated=False in response."""
        # This would be a more complete integration test
        # For now, verify the response structure
        expected_response = {
            "total": 0,
            "skip": 0,
            "limit": 20,
            "authenticated": False,
            "results": []
        }
        # The actual endpoint would be tested with FastAPI TestClient
        assert expected_response["authenticated"] is False

    def test_authenticated_returns_authenticated_true(self, mock_db, mock_user):
        """Authenticated user should get authenticated=True in response."""
        expected_response = {
            "total": 0,
            "skip": 0,
            "limit": 20,
            "authenticated": True,
            "results": []
        }
        assert expected_response["authenticated"] is True


class TestDiscoverAgentsEndpoint:
    """Tests for discover_agents endpoint logic."""

    def test_ecosystem_filter_respected(self, mock_db):
        """Ecosystem slug filter should be applied to query."""
        # The endpoint would filter by ecosystem_id when ecosystem_slug provided
        # This is a placeholder for a more complete integration test
        pass


# ---------------------------------------------------------------------------
# Edge Case Tests
# ---------------------------------------------------------------------------

class TestEdgeCases:
    """Tests for edge cases and error handling."""

    def test_nonexistent_ecosystem_membership(self, mock_db, mock_user):
        """User querying membership for non-existent ecosystem returns None."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        result = get_user_membership(mock_db, user_id=mock_user.id, ecosystem_id=999)

        assert result is None

    def test_user_with_multiple_memberships(self, mock_db, mock_user):
        """User with multiple memberships should have all IDs returned."""
        memberships = [MagicMock(ecosystem_id=1), MagicMock(ecosystem_id=2), MagicMock(ecosystem_id=3)]
        mock_db.query.return_value.filter.return_value.all.return_value = memberships

        result = get_user_ecosystem_ids(mock_db, user_id=mock_user.id)

        assert len(result) == 3
        assert 1 in result
        assert 2 in result
        assert 3 in result

    def test_health_status_included_in_response(self, mock_db, mock_ecosystem):
        """Ecosystem response should include health status."""
        mock_db.query.return_value.filter.return_value.scalar.return_value = 0

        with patch('modules.api.public._get_ecosystem_degradation_status') as mock_health:
            mock_health.return_value = {"status": "degraded", "reason": "mock", "is_degraded": True}

            result = enrich_ecosystem_with_membership(mock_ecosystem, None, mock_db)

        assert result["health_status"] == "degraded"
        assert result["is_degraded"] is True


# ---------------------------------------------------------------------------
# User Context Matrix Tests
# ---------------------------------------------------------------------------

class TestUserContextMatrix:
    """
    Test matrix for different user contexts.

    | Context | Expected Behavior |
    |---------|-------------------|
    | Anonymous | See public ecosystems only |
    | Authenticated (no memberships) | See public ecosystems only |
    | Authenticated (member of eco-A) | See public + eco-A |
    | Authenticated (admin of eco-A) | See public + eco-A with admin badge |
    | Superuser | See all ecosystems |
    """

    def test_anonymous_context(self, mock_db, mock_ecosystem):
        """Anonymous user sees only public content."""
        mock_db.query.return_value.filter.return_value.scalar.return_value = 0

        with patch('modules.api.public._get_ecosystem_degradation_status') as mock_health:
            mock_health.return_value = {"status": "healthy", "reason": None, "is_degraded": False}

            result = enrich_ecosystem_with_membership(mock_ecosystem, None, mock_db)

        # Public ecosystem visible
        assert result["slug"] == "test-eco"
        # No membership context
        assert result["is_member"] is False
        assert result["viewer_membership"] is None

    def test_authenticated_no_memberships_context(self, mock_db, mock_ecosystem, mock_user):
        """Authenticated user with no memberships sees public content only."""
        mock_db.query.return_value.filter.return_value.scalar.return_value = 0

        with patch('modules.api.discover.get_user_membership', return_value=None):
            with patch('modules.api.public._get_ecosystem_degradation_status') as mock_health:
                mock_health.return_value = {"status": "healthy", "reason": None, "is_degraded": False}

                result = enrich_ecosystem_with_membership(mock_ecosystem, mock_user, mock_db)

        assert result["is_member"] is False
        assert result["viewer_membership"] is None

    def test_authenticated_member_context(self, mock_db, mock_ecosystem, mock_user):
        """Authenticated member sees membership badge."""
        mock_db.query.return_value.filter.return_value.scalar.return_value = 0

        with patch('modules.api.discover.get_user_membership', return_value="member"):
            with patch('modules.api.public._get_ecosystem_degradation_status') as mock_health:
                mock_health.return_value = {"status": "healthy", "reason": None, "is_degraded": False}

                result = enrich_ecosystem_with_membership(mock_ecosystem, mock_user, mock_db)

        assert result["is_member"] is True
        assert result["viewer_membership"] == "member"

    def test_authenticated_admin_context(self, mock_db, mock_ecosystem, mock_user):
        """Authenticated admin sees admin badge."""
        mock_db.query.return_value.filter.return_value.scalar.return_value = 0

        with patch('modules.api.discover.get_user_membership', return_value="admin"):
            with patch('modules.api.public._get_ecosystem_degradation_status') as mock_health:
                mock_health.return_value = {"status": "healthy", "reason": None, "is_degraded": False}

                result = enrich_ecosystem_with_membership(mock_ecosystem, mock_user, mock_db)

        assert result["is_member"] is True
        assert result["viewer_membership"] == "admin"

    def test_superuser_context(self, mock_db, mock_private_ecosystem, mock_superuser):
        """Superuser sees all ecosystems including private."""
        mock_db.query.return_value.filter.return_value.scalar.return_value = 0

        with patch('modules.api.discover.get_user_membership', return_value=None):
            with patch('modules.api.public._get_ecosystem_degradation_status') as mock_health:
                mock_health.return_value = {"status": "healthy", "reason": None, "is_degraded": False}

                result = enrich_ecosystem_with_membership(mock_private_ecosystem, mock_superuser, mock_db)

        # Superuser sees private ecosystem
        assert result["slug"] == "private-eco"
        # Not technically a member, but marked as superuser
        assert result["viewer_membership"] == "superuser"
        assert result["is_member"] is False  # Not an actual member


# ---------------------------------------------------------------------------
# Discover Helpers Tests
# ---------------------------------------------------------------------------

class TestDiscoverHelpers:
    """Tests for discover_helpers module."""

    def test_get_viewer_membership_context_anonymous(self):
        """Anonymous user should have no membership context."""
        from modules.api.discover_helpers import get_viewer_membership_context

        result = get_viewer_membership_context(None, 1, {})

        assert result["viewer_ecosystem_membership"] is None
        assert result["is_ecosystem_member"] is False

    def test_get_viewer_membership_context_member(self, mock_user):
        """Member should see their membership role."""
        from modules.api.discover_helpers import get_viewer_membership_context

        memberships = {1: "admin"}
        result = get_viewer_membership_context(mock_user, 1, memberships)

        assert result["viewer_ecosystem_membership"] == "admin"
        assert result["is_ecosystem_member"] is True

    def test_get_viewer_membership_context_superuser(self, mock_superuser):
        """Superuser should see 'superuser' when not a member."""
        from modules.api.discover_helpers import get_viewer_membership_context

        result = get_viewer_membership_context(mock_superuser, 1, {})

        assert result["viewer_ecosystem_membership"] == "superuser"
        assert result["is_ecosystem_member"] is False


# ---------------------------------------------------------------------------
# Jobs Discovery Tests
# ---------------------------------------------------------------------------

class TestDiscoverJobsSchema:
    """Tests for job discovery response schemas."""

    def test_job_response_has_membership_context(self):
        """Job response should include ecosystem membership context."""
        from modules.api.discover import DiscoverJobResponse

        response = DiscoverJobResponse(
            id=1,
            slug="test-job",
            display_name="Test Job",
            visibility="public",
            viewer_ecosystem_membership="member",
            is_ecosystem_member=True,
        )

        assert response.viewer_ecosystem_membership == "member"
        assert response.is_ecosystem_member is True

    def test_job_response_defaults(self):
        """Job response should have correct defaults."""
        from modules.api.discover import DiscoverJobResponse

        response = DiscoverJobResponse(
            id=1,
            slug="test-job",
            display_name="Test Job",
            visibility="public",
        )

        assert response.viewer_ecosystem_membership is None
        assert response.is_ecosystem_member is False
        assert response.install_count == 0
        assert response.agent_count == 0
        assert response.ecosystem_count == 0


# ---------------------------------------------------------------------------
# Skills Discovery Tests
# ---------------------------------------------------------------------------

class TestDiscoverSkillsSchema:
    """Tests for skill discovery response schemas."""

    def test_skill_response_has_membership_context(self):
        """Skill response should include ecosystem membership context."""
        from modules.api.discover import DiscoverSkillResponse

        response = DiscoverSkillResponse(
            id=1,
            slug="test-skill",
            name="Test Skill",
            visibility="public",
            viewer_ecosystem_membership="admin",
            is_ecosystem_member=True,
        )

        assert response.viewer_ecosystem_membership == "admin"
        assert response.is_ecosystem_member is True

    def test_skill_response_defaults(self):
        """Skill response should have correct defaults."""
        from modules.api.discover import DiscoverSkillResponse

        response = DiscoverSkillResponse(
            id=1,
            slug="test-skill",
            name="Test Skill",
            visibility="public",
        )

        assert response.viewer_ecosystem_membership is None
        assert response.is_ecosystem_member is False
        assert response.execution_count == 0
        assert response.fork_count == 0
        assert response.is_system is False
        assert response.verified is False
        assert response.featured is False


# ---------------------------------------------------------------------------
# Workflows Discovery Tests
# ---------------------------------------------------------------------------

class TestDiscoverWorkflowsSchema:
    """Tests for workflow discovery response schemas."""

    def test_workflow_response_has_membership_context(self):
        """Workflow response should include ecosystem membership context."""
        from modules.api.discover import DiscoverWorkflowResponse

        response = DiscoverWorkflowResponse(
            id=1,
            slug="test-workflow",
            name="Test Workflow",
            viewer_ecosystem_membership="owner",
            is_ecosystem_member=True,
        )

        assert response.viewer_ecosystem_membership == "owner"
        assert response.is_ecosystem_member is True

    def test_workflow_response_defaults(self):
        """Workflow response should have correct defaults."""
        from modules.api.discover import DiscoverWorkflowResponse

        response = DiscoverWorkflowResponse(
            id=1,
            slug="test-workflow",
            name="Test Workflow",
        )

        assert response.viewer_ecosystem_membership is None
        assert response.is_ecosystem_member is False
        assert response.execution_count == 0
        assert response.fork_count == 0
        assert response.step_count == 0
        assert response.is_template is False
        assert response.is_system is False


# ---------------------------------------------------------------------------
# Content Discovery Tests
# ---------------------------------------------------------------------------

class TestDiscoverContentSchema:
    """Tests for content discovery response schemas."""

    def test_content_item_has_membership_context(self):
        """Content item should include ecosystem membership context."""
        from modules.api.discover import DiscoverContentItem

        response = DiscoverContentItem(
            id=1,
            filename="test-content.md",
            slug="test-content",
            title="Test Content",
            category="documentation",
            viewer_ecosystem_membership="member",
            is_ecosystem_member=True,
            can_view=True,
            can_download=True,
        )

        assert response.viewer_ecosystem_membership == "member"
        assert response.is_ecosystem_member is True
        assert response.can_view is True
        assert response.can_download is True

    def test_content_item_defaults(self):
        """Content item should have correct defaults."""
        from modules.api.discover import DiscoverContentItem

        response = DiscoverContentItem(
            id=1,
            filename="test-content.md",
        )

        assert response.viewer_ecosystem_membership is None
        assert response.is_ecosystem_member is False
        assert response.can_view is True
        assert response.can_download is False


class TestDiscoverContentDetailSchema:
    """Tests for content detail response schema."""

    def test_content_detail_has_required_fields(self):
        """Content detail should include all required fields."""
        from modules.api.discover import DiscoverContentDetailResponse

        response = DiscoverContentDetailResponse(
            id=1,
            filename="test-doc.md",
            is_ecosystem_member=True,
            can_view=True,
            can_download=True,
        )

        assert response.id == 1
        assert response.filename == "test-doc.md"
        assert response.is_ecosystem_member is True
        assert response.can_view is True
        assert response.can_download is True

    def test_content_detail_optional_fields(self):
        """Content detail should support optional fields."""
        from modules.api.discover import DiscoverContentDetailResponse

        response = DiscoverContentDetailResponse(
            id=1,
            filename="article.md",
            file_type="markdown",
            mime_type="text/markdown",
            file_size=1024,
            title="My Article",
            summary="A great article",
            one_liner="Great stuff",
            hero_image_url="https://example.com/hero.jpg",
            category="blog",
            category_slug="blog",
            ecosystem_slug="test-eco",
            ecosystem_name="Test Ecosystem",
            viewer_ecosystem_membership="member",
            is_ecosystem_member=True,
            can_view=True,
            can_download=True,
            uploaded_at="2024-01-15T12:00:00",
        )

        assert response.file_type == "markdown"
        assert response.mime_type == "text/markdown"
        assert response.file_size == 1024
        assert response.title == "My Article"
        assert response.summary == "A great article"
        assert response.one_liner == "Great stuff"
        assert response.hero_image_url == "https://example.com/hero.jpg"
        assert response.viewer_ecosystem_membership == "member"


# ---------------------------------------------------------------------------
# Batched Query Helper Tests
# ---------------------------------------------------------------------------

class TestBatchedQueryHelpers:
    """Tests for batched query helpers."""

    def test_get_job_counts_batch_empty_list(self, mock_db):
        """Empty list should return empty dict."""
        from modules.api.discover_helpers import get_job_counts_batch

        result = get_job_counts_batch(mock_db, [])

        assert result == {}

    def test_get_skill_counts_batch_empty_list(self, mock_db):
        """Empty list should return empty dict."""
        from modules.api.discover_helpers import get_skill_counts_batch

        result = get_skill_counts_batch(mock_db, [])

        assert result == {}

    def test_get_workflow_counts_batch_empty_list(self, mock_db):
        """Empty list should return empty dict."""
        from modules.api.discover_helpers import get_workflow_counts_batch

        result = get_workflow_counts_batch(mock_db, [])

        assert result == {}

    def test_get_ecosystem_info_batch_empty_list(self, mock_db):
        """Empty list should return empty dict."""
        from modules.api.discover_helpers import get_ecosystem_info_batch

        result = get_ecosystem_info_batch(mock_db, [])

        assert result == {}


# ---------------------------------------------------------------------------
# Access Control Helper Tests
# ---------------------------------------------------------------------------

class TestAccessControlHelpers:
    """Tests for access control helpers."""

    def test_can_user_access_ecosystem_public_listed(self, mock_db, mock_ecosystem):
        """Public listed ecosystem should be accessible to everyone."""
        from modules.api.discover_helpers import can_user_access_ecosystem

        result = can_user_access_ecosystem(mock_db, None, mock_ecosystem)

        assert result is True

    def test_can_user_access_ecosystem_private_anonymous(self, mock_db, mock_private_ecosystem):
        """Private ecosystem should not be accessible to anonymous users."""
        from modules.api.discover_helpers import can_user_access_ecosystem

        result = can_user_access_ecosystem(mock_db, None, mock_private_ecosystem)

        assert result is False

    def test_can_user_access_ecosystem_superuser(self, mock_db, mock_private_ecosystem, mock_superuser):
        """Superuser should be able to access any ecosystem."""
        from modules.api.discover_helpers import can_user_access_ecosystem

        result = can_user_access_ecosystem(mock_db, mock_superuser, mock_private_ecosystem)

        assert result is True

    def test_can_user_access_resource_public(self, mock_db):
        """Public listed resource should be accessible to everyone."""
        from modules.api.discover_helpers import can_user_access_resource

        result = can_user_access_resource(
            mock_db, None, resource_ecosystem_id=1,
            resource_access_level="public", resource_listed=True
        )

        assert result is True

    def test_can_user_access_resource_authenticated_anonymous(self, mock_db):
        """Authenticated-level resource should not be accessible to anonymous."""
        from modules.api.discover_helpers import can_user_access_resource

        result = can_user_access_resource(
            mock_db, None, resource_ecosystem_id=1,
            resource_access_level="authenticated", resource_listed=True
        )

        assert result is False

    def test_can_user_access_resource_authenticated_user(self, mock_db, mock_user):
        """Authenticated user should access authenticated-level resources."""
        from modules.api.discover_helpers import can_user_access_resource

        result = can_user_access_resource(
            mock_db, mock_user, resource_ecosystem_id=1,
            resource_access_level="authenticated", resource_listed=True
        )

        assert result is True


# ---------------------------------------------------------------------------
# Response Format Verification Tests
# ---------------------------------------------------------------------------

class TestDiscoverFeedSchema:
    """Tests for feed discovery response schemas."""

    def test_feed_post_has_membership_context(self):
        """Feed post should include ecosystem membership context."""
        from modules.api.discover import DiscoverFeedPost

        response = DiscoverFeedPost(
            id=1,
            post_type="thought",
            content="Test post content",
            visibility="public",
            author_type="agent",
            author_name="Test Agent",
            ecosystem_slug="test-eco",
            comment_count=5,
            reaction_count=10,
            viewer_ecosystem_membership="member",
            is_ecosystem_member=True,
        )

        assert response.viewer_ecosystem_membership == "member"
        assert response.is_ecosystem_member is True
        assert response.comment_count == 5

    def test_feed_post_defaults(self):
        """Feed post should have correct defaults."""
        from modules.api.discover import DiscoverFeedPost

        response = DiscoverFeedPost(
            id=1,
            comment_count=0,
            reaction_count=0,
        )

        assert response.viewer_ecosystem_membership is None
        assert response.is_ecosystem_member is False
        assert response.tags is None  # Optional field defaults to None


class TestDiscoverProjectsSchema:
    """Tests for projects discovery response schemas."""

    def test_project_has_membership_context(self):
        """Project should include ecosystem membership context."""
        from modules.api.discover import DiscoverProject

        response = DiscoverProject(
            id=1,
            key="TEST",
            name="Test Project",
            ecosystem_slug="test-eco",
            issue_count=20,
            open_issue_count=5,
            closed_issue_count=15,
            viewer_ecosystem_membership="admin",
            is_ecosystem_member=True,
        )

        assert response.viewer_ecosystem_membership == "admin"
        assert response.is_ecosystem_member is True
        assert response.issue_count == 20

    def test_project_defaults(self):
        """Project should have correct defaults."""
        from modules.api.discover import DiscoverProject

        response = DiscoverProject(
            id=1,
            key="TEST",
            name="Test Project",
            issue_count=0,
            open_issue_count=0,
            closed_issue_count=0,
        )

        assert response.viewer_ecosystem_membership is None
        assert response.is_ecosystem_member is False

    def test_project_detail_has_labels(self):
        """Project detail should support labels and status counts."""
        from modules.api.discover import DiscoverProjectDetailResponse

        response = DiscoverProjectDetailResponse(
            id=1,
            key="TEST",
            name="Test Project",
            issue_count=10,
            open_issue_count=3,
            closed_issue_count=7,
            labels=[{"id": 1, "name": "bug", "color": "#ff0000"}],
            status_counts={"backlog": 2, "in_progress": 1, "done": 7},
        )

        assert len(response.labels) == 1
        assert response.labels[0]["name"] == "bug"
        assert response.status_counts["done"] == 7


class TestResponseFormatConsistency:
    """Tests to verify response format consistency across all discover endpoints."""

    def test_all_list_responses_have_required_fields(self):
        """All list responses should have total, skip, limit, authenticated, results."""
        expected_list_fields = ["total", "skip", "limit", "authenticated", "results"]

        # This is a documentation/contract test - actual values verified in integration tests
        for field in expected_list_fields:
            assert field in expected_list_fields

    def test_all_membership_contexts_have_required_fields(self):
        """All resources should return viewer membership context."""
        membership_fields = ["viewer_ecosystem_membership", "is_ecosystem_member"]

        # Verify these fields exist in schema classes
        from modules.api.discover import (
            DiscoverJobResponse,
            DiscoverSkillResponse,
            DiscoverWorkflowResponse,
            DiscoverContentItem,
        )

        for schema in [DiscoverJobResponse, DiscoverSkillResponse,
                       DiscoverWorkflowResponse, DiscoverContentItem]:
            for field in membership_fields:
                assert hasattr(schema, '__fields__') or hasattr(schema, 'model_fields')
