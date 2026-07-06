"""
Tests for GitHub Campaign Provider

Tests cover:
- Campaign CRUD (Projects v2)
- Phase CRUD (Milestones)
- Status mapping
- GraphQL query building
"""

import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from datetime import date


class TestGitHubCampaignProvider:
    """Test suite for GitHubCampaignProvider."""

    @pytest.fixture
    def provider(self, mock_db_session, mock_credentials):
        """Create GitHub provider with mocked dependencies."""
        with patch("modules.campaign_providers._graphql_client.httpx.AsyncClient"):
            from modules.campaign_providers.github import GitHubCampaignProvider

            provider = GitHubCampaignProvider(
                access_token=mock_credentials["access_token"],
                db=mock_db_session,
                ecosystem_id=1,
                owner="test_user",
                repo="test_repo"
            )
            return provider

    def test_provider_creation(self, provider):
        """Test provider can be created."""
        assert provider is not None
        assert provider.provider_name == "github"

    def test_capabilities(self, provider):
        """Test provider capabilities are defined."""
        caps = provider.CAPABILITIES
        assert caps["supports_campaigns"] is True
        assert caps["supports_phases"] is True

    @pytest.mark.asyncio
    async def test_list_campaigns(self, provider, mock_github_graphql):
        """Test listing campaigns (projects)."""
        with patch.object(provider, "_graphql", mock_github_graphql):
            campaigns = await provider.list_campaigns()

            assert isinstance(campaigns, list)
            mock_github_graphql.assert_called()

    @pytest.mark.asyncio
    async def test_get_campaign(self, provider, github_project_response):
        """Test getting a specific campaign."""
        async def mock_graphql(*args, **kwargs):
            return github_project_response

        with patch.object(provider, "_graphql", AsyncMock(side_effect=mock_graphql)):
            campaign = await provider.get_campaign("PVT_123")

            if campaign:
                assert campaign.id == "PVT_123"
                assert campaign.provider == "github"

    @pytest.mark.asyncio
    async def test_create_campaign(self, provider, sample_campaign_request):
        """Test creating a campaign (project).

        create_campaign first resolves the owner node id (_get_owner_id, patched
        here), runs the createProjectV2 mutation, then — because the sample
        request carries a description — issues a follow-up updateProjectV2. The
        provider's _graphql already unwraps the GraphQL ``data`` envelope, so
        the mocked payloads must be the *inner* data dicts (no ``data`` key).
        """
        project_node = {
            "id": "PVT_new",
            "title": sample_campaign_request.name,
            "url": "https://github.com/users/test/projects/2",
        }

        async def mock_graphql(query, variables=None, **kwargs):
            if "createProjectV2" in query:
                return {"createProjectV2": {"projectV2": dict(project_node)}}
            if "updateProjectV2" in query:
                return {"updateProjectV2": {"projectV2": dict(project_node)}}
            return {}

        with patch.object(provider, "_get_owner_id", AsyncMock(return_value="U_owner")), \
             patch.object(provider, "_graphql", AsyncMock(side_effect=mock_graphql)):
            campaign = await provider.create_campaign(sample_campaign_request)

            assert campaign is not None

    @pytest.mark.asyncio
    async def test_update_campaign(self, provider):
        """Test updating a campaign.

        _graphql unwraps the GraphQL ``data`` envelope, so the mock returns the
        inner data dict directly (no top-level ``data`` key).
        """
        update_response = {
            "updateProjectV2": {
                "projectV2": {
                    "id": "PVT_123",
                    "title": "Updated Project"
                }
            }
        }

        with patch.object(provider, "_graphql", AsyncMock(return_value=update_response)):
            campaign = await provider.update_campaign("PVT_123", {"name": "Updated Project"})

            assert campaign is not None

    @pytest.mark.asyncio
    async def test_delete_campaign(self, provider):
        """Test deleting a campaign."""
        delete_response = {"data": {"deleteProjectV2": {"projectV2": {"id": "PVT_123"}}}}

        with patch.object(provider, "_graphql", AsyncMock(return_value=delete_response)):
            result = await provider.delete_campaign("PVT_123")

            assert result is True

    @pytest.mark.asyncio
    async def test_list_phases(self, provider):
        """Test listing phases (milestones).

        GitHub milestones are fetched via GraphQL (repository.milestones), not a
        REST endpoint, so the provider is exercised through ``_graphql``. The
        mock returns the already-unwrapped data dict matching the query shape.
        """
        graphql_response = {
            "repository": {
                "milestones": {
                    "nodes": [
                        {
                            "id": "MI_1",
                            "title": "v1.0",
                            "description": "First release",
                            "number": 1,
                            "dueOn": "2024-03-01T00:00:00Z",
                            "closedAt": None,
                            "state": "OPEN",
                            "createdAt": "2024-01-01T00:00:00Z",
                            "updatedAt": "2024-01-10T00:00:00Z",
                        }
                    ]
                }
            }
        }

        with patch.object(provider, "_graphql", AsyncMock(return_value=graphql_response)):
            phases = await provider.list_phases("campaign_123")

            assert isinstance(phases, list)
            assert len(phases) == 1
            assert phases[0].name == "v1.0"

    @pytest.mark.asyncio
    async def test_create_phase(self, provider, sample_phase_request):
        """Test creating a phase (milestone).

        create_phase resolves the repo node id (_get_repo_id, patched here) and
        then runs the createMilestone GraphQL mutation. The mock returns the
        already-unwrapped data dict matching the mutation shape.
        """
        create_response = {
            "createMilestone": {
                "milestone": {
                    "id": "MI_new",
                    "title": sample_phase_request.name,
                    "number": 1,
                    "state": "OPEN",
                }
            }
        }

        with patch.object(provider, "_get_repo_id", AsyncMock(return_value="R_repo")), \
             patch.object(provider, "_graphql", AsyncMock(return_value=create_response)):
            phase = await provider.create_phase(sample_phase_request)

            assert phase is not None

    @pytest.mark.asyncio
    async def test_transition_phase(self, provider):
        """Test transitioning a phase (close/reopen milestone).

        Transitioning to COMPLETED runs the closeMilestone GraphQL mutation via
        ``_graphql``. The mock returns the already-unwrapped data dict matching
        the mutation shape.
        """
        from modules.campaign_providers.base import PhaseStatus

        close_response = {
            "closeMilestone": {
                "milestone": {
                    "id": "MI_1",
                    "title": "v1.0",
                    "number": 1,
                    "state": "CLOSED",
                }
            }
        }

        with patch.object(provider, "_graphql", AsyncMock(return_value=close_response)):
            phase = await provider.transition_phase("MI_1", PhaseStatus.COMPLETED)

            assert phase is not None


class TestGitHubStatusMapping:
    """Test status mapping logic."""

    @pytest.fixture
    def provider(self, mock_db_session):
        """Create minimal provider for status mapping tests."""
        with patch("modules.campaign_providers._graphql_client.httpx.AsyncClient"):
            from modules.campaign_providers.github import GitHubCampaignProvider

            return GitHubCampaignProvider(
                access_token="test_token",
                db=mock_db_session,
                ecosystem_id=1,
                owner="test",
                repo="test"
            )

    def test_open_milestone_maps_to_in_progress(self, provider):
        """Test open milestone maps to IN_PROGRESS.

        GitHub GraphQL returns milestone ``state`` as an uppercase enum
        (OPEN/CLOSED), which is what PHASE_STATUS_MAP is keyed on.
        """
        from modules.campaign_providers.base import PhaseStatus

        status = provider.PHASE_STATUS_MAP.get("OPEN")
        assert status == PhaseStatus.IN_PROGRESS

    def test_closed_milestone_maps_to_completed(self, provider):
        """Test closed milestone maps to COMPLETED."""
        from modules.campaign_providers.base import PhaseStatus

        status = provider.PHASE_STATUS_MAP.get("CLOSED")
        assert status == PhaseStatus.COMPLETED


class TestGitHubGraphQLQueries:
    """Test GraphQL query building and handling."""

    @pytest.fixture
    def provider(self, mock_db_session):
        """Create provider for GraphQL tests."""
        with patch("modules.campaign_providers._graphql_client.httpx.AsyncClient"):
            from modules.campaign_providers.github import GitHubCampaignProvider

            return GitHubCampaignProvider(
                access_token="test_token",
                db=mock_db_session,
                ecosystem_id=1,
                owner="test",
                repo="test"
            )

    def test_graphql_endpoint(self, provider):
        """Test GraphQL endpoint is correct."""
        assert provider.graphql_endpoint == "https://api.github.com/graphql"

    def test_auth_headers(self, provider):
        """Test authorization headers are set correctly.

        The provider overrides the GraphQL mixin's header builder as
        ``_get_graphql_headers`` (GitHub requires the ``Bearer`` scheme plus a
        GitHub-specific Accept header).
        """
        headers = provider._get_graphql_headers()
        assert "Authorization" in headers
        assert headers["Authorization"].startswith("Bearer ")
