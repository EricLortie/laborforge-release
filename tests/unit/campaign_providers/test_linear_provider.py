"""
Tests for Linear Campaign Provider

Tests cover:
- Campaign CRUD (Projects)
- Phase CRUD (Cycles)
- Status mapping
- GraphQL query building
"""

import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from datetime import date, datetime


class TestLinearCampaignProvider:
    """Test suite for LinearCampaignProvider."""

    @pytest.fixture
    def provider(self, mock_db_session, mock_credentials):
        """Create Linear provider with mocked dependencies."""
        with patch("modules.campaign_providers._http_client.httpx.AsyncClient"):
            from modules.campaign_providers.linear import LinearCampaignProvider

            provider = LinearCampaignProvider(
                access_token=mock_credentials["access_token"],
                db=mock_db_session,
                ecosystem_id=1,
                team_id="team_123"
            )
            return provider

    def test_provider_creation(self, provider):
        """Test provider can be created."""
        assert provider is not None
        assert provider.provider_name == "linear"

    def test_capabilities(self, provider):
        """Test provider capabilities are defined."""
        caps = provider.CAPABILITIES
        assert caps["supports_campaigns"] is True
        assert caps["supports_phases"] is True
        assert caps["supports_sprints"] is True

    @pytest.mark.asyncio
    async def test_list_campaigns(self, provider, mock_linear_graphql):
        """Test listing campaigns (projects)."""
        with patch.object(provider, "_graphql", mock_linear_graphql):
            campaigns = await provider.list_campaigns()

            assert isinstance(campaigns, list)
            mock_linear_graphql.assert_called()

    @pytest.mark.asyncio
    async def test_get_campaign(self, provider, linear_project_response):
        """Test getting a specific campaign."""
        async def mock_graphql(*args, **kwargs):
            return {
                "data": {
                    "project": linear_project_response["data"]["projects"]["nodes"][0]
                }
            }

        with patch.object(provider, "_graphql", AsyncMock(side_effect=mock_graphql)):
            campaign = await provider.get_campaign("proj_123")

            if campaign:
                assert campaign.id == "proj_123"
                assert campaign.provider == "linear"

    @pytest.mark.asyncio
    async def test_create_campaign(self, provider, sample_campaign_request):
        """Test creating a campaign (project).

        create_campaign first resolves the team id (_get_team_id, patched here)
        and then runs the projectCreate mutation. The provider's _graphql already
        unwraps the GraphQL ``data`` envelope, so the mocked return value is the
        inner data dict (no top-level ``data`` key) and must carry ``success``.
        """
        create_response = {
            "projectCreate": {
                "success": True,
                "project": {
                    "id": "proj_new",
                    "name": sample_campaign_request.name,
                    "url": "https://linear.app/team/project/test"
                }
            }
        }

        with patch.object(provider, "_get_team_id", AsyncMock(return_value="team_123")), \
             patch.object(provider, "_graphql", AsyncMock(return_value=create_response)):
            campaign = await provider.create_campaign(sample_campaign_request)

            assert campaign is not None

    @pytest.mark.asyncio
    async def test_update_campaign(self, provider):
        """Test updating a campaign.

        _graphql unwraps the GraphQL ``data`` envelope, so the mock returns the
        inner data dict directly (no top-level ``data`` key).
        """
        update_response = {
            "projectUpdate": {
                "success": True,
                "project": {
                    "id": "proj_123",
                    "name": "Updated Project"
                }
            }
        }

        with patch.object(provider, "_graphql", AsyncMock(return_value=update_response)):
            campaign = await provider.update_campaign("proj_123", {"name": "Updated Project"})

            assert campaign is not None

    @pytest.mark.asyncio
    async def test_delete_campaign(self, provider):
        """Test deleting a campaign.

        Linear archives rather than hard-deletes; delete_campaign reads the
        ``projectArchive.success`` flag from the (already-unwrapped) data dict.
        """
        delete_response = {"projectArchive": {"success": True}}

        with patch.object(provider, "_graphql", AsyncMock(return_value=delete_response)):
            result = await provider.delete_campaign("proj_123")

            assert result is True

    @pytest.mark.asyncio
    async def test_list_phases(self, provider, linear_cycles_response):
        """Test listing phases (cycles)."""
        async def mock_graphql(*args, **kwargs):
            return linear_cycles_response

        with patch.object(provider, "_graphql", AsyncMock(side_effect=mock_graphql)):
            phases = await provider.list_phases("proj_123")

            assert isinstance(phases, list)

    @pytest.mark.asyncio
    async def test_create_phase(self, provider, sample_phase_request):
        """Test creating a phase (cycle).

        create_phase resolves the team id (_get_team_id, patched here) and then
        runs the cycleCreate mutation. The mock returns the already-unwrapped
        data dict and must carry ``success``.
        """
        create_response = {
            "cycleCreate": {
                "success": True,
                "cycle": {
                    "id": "cycle_new",
                    "number": 2,
                    "name": sample_phase_request.name
                }
            }
        }

        with patch.object(provider, "_get_team_id", AsyncMock(return_value="team_123")), \
             patch.object(provider, "_graphql", AsyncMock(return_value=create_response)):
            phase = await provider.create_phase(sample_phase_request)

            assert phase is not None


class TestLinearStatusMapping:
    """Test status mapping logic."""

    @pytest.fixture
    def provider(self, mock_db_session):
        """Create minimal provider for status mapping tests."""
        with patch("modules.campaign_providers._http_client.httpx.AsyncClient"):
            from modules.campaign_providers.linear import LinearCampaignProvider

            return LinearCampaignProvider(
                access_token="test_token",
                db=mock_db_session,
                ecosystem_id=1
            )

    def test_started_project_maps_to_active(self, provider):
        """Test started project maps to ACTIVE."""
        from modules.campaign_providers.base import CampaignStatus

        status = provider.STATUS_MAP.get("started")
        assert status == CampaignStatus.ACTIVE

    def test_completed_project_maps_to_completed(self, provider):
        """Test completed project maps to COMPLETED."""
        from modules.campaign_providers.base import CampaignStatus

        status = provider.STATUS_MAP.get("completed")
        assert status == CampaignStatus.COMPLETED

    def test_planned_project_maps_to_scheduled(self, provider):
        """Test planned project maps to SCHEDULED.

        Linear distinguishes ``backlog`` (untriaged → DRAFT) from ``planned``
        (committed but not started → SCHEDULED); this asserts the latter.
        """
        from modules.campaign_providers.base import CampaignStatus

        status = provider.STATUS_MAP.get("planned")
        assert status == CampaignStatus.SCHEDULED

    def test_backlog_project_maps_to_draft(self, provider):
        """Test backlog project maps to DRAFT."""
        from modules.campaign_providers.base import CampaignStatus

        status = provider.STATUS_MAP.get("backlog")
        assert status == CampaignStatus.DRAFT


class TestLinearCycleStatus:
    """Test cycle status determination based on dates."""

    @pytest.fixture
    def provider(self, mock_db_session):
        """Create provider for cycle status tests."""
        with patch("modules.campaign_providers._http_client.httpx.AsyncClient"):
            from modules.campaign_providers.linear import LinearCampaignProvider

            return LinearCampaignProvider(
                access_token="test_token",
                db=mock_db_session,
                ecosystem_id=1
            )

    def test_future_cycle_is_pending(self, provider):
        """Test future cycle is PENDING."""
        from modules.campaign_providers.base import PhaseStatus

        cycle = {
            "startsAt": "2099-01-01T00:00:00Z",
            "endsAt": "2099-01-14T00:00:00Z",
            "completedAt": None
        }

        status = provider._get_cycle_status(cycle)
        assert status == PhaseStatus.PENDING

    def test_completed_cycle_is_completed(self, provider):
        """Test completed cycle is COMPLETED."""
        from modules.campaign_providers.base import PhaseStatus

        cycle = {
            "startsAt": "2024-01-01T00:00:00Z",
            "endsAt": "2024-01-14T00:00:00Z",
            "completedAt": "2024-01-14T00:00:00Z"
        }

        status = provider._get_cycle_status(cycle)
        assert status == PhaseStatus.COMPLETED


class TestLinearGraphQLQueries:
    """Test GraphQL query building and handling."""

    @pytest.fixture
    def provider(self, mock_db_session):
        """Create provider for GraphQL tests."""
        with patch("modules.campaign_providers._http_client.httpx.AsyncClient"):
            from modules.campaign_providers.linear import LinearCampaignProvider

            return LinearCampaignProvider(
                access_token="test_token",
                db=mock_db_session,
                ecosystem_id=1
            )

    def test_graphql_endpoint(self, provider):
        """Test GraphQL endpoint is correct."""
        assert provider.graphql_endpoint == "https://api.linear.app/graphql"

    def test_auth_headers(self, provider):
        """Test authorization headers are set correctly.

        The provider overrides the GraphQL mixin's header builder as
        ``_get_graphql_headers``. Linear's API expects the raw token as the
        ``Authorization`` value (no ``Bearer`` prefix), unlike GitHub.
        """
        headers = provider._get_graphql_headers()
        assert "Authorization" in headers
        assert headers["Authorization"] == "test_token"
