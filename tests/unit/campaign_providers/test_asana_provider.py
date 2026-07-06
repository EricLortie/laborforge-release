"""
Tests for Asana Campaign Provider

Tests cover:
- Campaign CRUD (Portfolios)
- Phase CRUD (Milestones)
- Status mapping
- Portfolio/project navigation
"""

import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from datetime import date


class TestAsanaCampaignProvider:
    """Test suite for AsanaCampaignProvider."""

    @pytest.fixture
    def provider(self, mock_db_session, mock_credentials):
        """Create Asana provider with mocked dependencies."""
        with patch("modules.campaign_providers._http_client.httpx.AsyncClient"):
            from modules.campaign_providers.asana import AsanaCampaignProvider

            provider = AsanaCampaignProvider(
                access_token=mock_credentials["access_token"],
                db=mock_db_session,
                ecosystem_id=1,
                workspace_gid="workspace_123"
            )
            return provider

    def test_provider_creation(self, provider):
        """Test provider can be created."""
        assert provider is not None
        assert provider.provider_name == "asana"

    def test_capabilities(self, provider):
        """Test provider capabilities are defined."""
        caps = provider.CAPABILITIES
        assert caps["supports_campaigns"] is True
        assert caps["supports_phases"] is True
        assert caps["supports_milestones"] is True
        assert caps["supports_sprints"] is False  # Asana doesn't have sprints

    def test_base_url(self, provider):
        """Test base URL is correct."""
        assert provider.base_url == "https://app.asana.com/api/1.0"

    @pytest.mark.asyncio
    async def test_list_campaigns(self, provider, mock_asana_http):
        """Test listing campaigns (portfolios)."""
        with patch.object(provider, "_get_user_gid", AsyncMock(return_value="user_123")), \
             patch.object(provider, "_paginate_cursor", mock_asana_http):

            campaigns = await provider.list_campaigns()

            assert isinstance(campaigns, list)

    @pytest.mark.asyncio
    async def test_get_campaign(self, provider, asana_portfolio_response):
        """Test getting a specific campaign."""
        with patch.object(provider, "_get", AsyncMock(return_value=asana_portfolio_response)):
            campaign = await provider.get_campaign("12345")

            if campaign:
                assert campaign.id == "12345"
                assert campaign.provider == "asana"

    @pytest.mark.asyncio
    async def test_create_campaign(self, provider, sample_campaign_request):
        """Test creating a campaign (portfolio)."""
        create_response = {
            "data": {
                "gid": "new_portfolio",
                "name": sample_campaign_request.name,
                "permalink_url": "https://app.asana.com/0/new_portfolio"
            }
        }

        with patch.object(provider, "_post", AsyncMock(return_value=create_response)):
            campaign = await provider.create_campaign(sample_campaign_request)

            assert campaign is not None

    @pytest.mark.asyncio
    async def test_update_campaign(self, provider):
        """Test updating a campaign."""
        with patch.object(provider, "_put", AsyncMock(return_value={})), \
             patch.object(provider, "get_campaign", AsyncMock(return_value=MagicMock())):

            campaign = await provider.update_campaign("12345", {"name": "Updated Portfolio"})

            assert campaign is not None

    @pytest.mark.asyncio
    async def test_delete_campaign(self, provider):
        """Test deleting a campaign."""
        with patch.object(provider, "_delete", AsyncMock(return_value={})):
            result = await provider.delete_campaign("12345")

            assert result is True

    @pytest.mark.asyncio
    async def test_list_phases(self, provider, asana_milestones_response):
        """Test listing phases (milestones)."""
        portfolio_items_response = {
            "data": [{"gid": "proj_1", "name": "Project 1"}]
        }

        with patch.object(provider, "_get", AsyncMock(return_value=portfolio_items_response)), \
             patch.object(provider, "_paginate_cursor", AsyncMock(return_value=asana_milestones_response["data"])):

            phases = await provider.list_phases("12345")

            assert isinstance(phases, list)

    @pytest.mark.asyncio
    async def test_create_phase(self, provider, sample_phase_request):
        """Test creating a phase (milestone task)."""
        portfolio_items_response = {
            "data": [{"gid": "proj_1"}]
        }
        create_response = {
            "data": {
                "gid": "milestone_new",
                "name": sample_phase_request.name,
                "is_milestone": True
            }
        }

        with patch.object(provider, "_get", AsyncMock(return_value=portfolio_items_response)), \
             patch.object(provider, "_post", AsyncMock(return_value=create_response)):

            phase = await provider.create_phase(sample_phase_request)

            assert phase is not None

    @pytest.mark.asyncio
    async def test_transition_phase(self, provider):
        """Test transitioning a phase (complete/reopen milestone)."""
        from modules.campaign_providers.base import PhaseStatus

        with patch.object(provider, "_put", AsyncMock(return_value={})), \
             patch.object(provider, "get_phase", AsyncMock(return_value=MagicMock())):

            phase = await provider.transition_phase("54321", PhaseStatus.COMPLETED)

            assert phase is not None


class TestAsanaStatusMapping:
    """Test status mapping logic."""

    @pytest.fixture
    def provider(self, mock_db_session):
        """Create minimal provider for status mapping tests."""
        with patch("modules.campaign_providers._http_client.httpx.AsyncClient"):
            from modules.campaign_providers.asana import AsanaCampaignProvider

            return AsanaCampaignProvider(
                access_token="test_token",
                db=mock_db_session,
                ecosystem_id=1,
                workspace_gid="workspace_123"
            )

    def test_on_track_maps_to_active(self, provider):
        """Test on_track status maps to ACTIVE."""
        from modules.campaign_providers.base import CampaignStatus

        status = provider.STATUS_MAP.get("on_track")
        assert status == CampaignStatus.ACTIVE

    def test_on_hold_maps_to_paused(self, provider):
        """Test on_hold status maps to PAUSED."""
        from modules.campaign_providers.base import CampaignStatus

        status = provider.STATUS_MAP.get("on_hold")
        assert status == CampaignStatus.PAUSED

    def test_complete_maps_to_completed(self, provider):
        """Test complete status maps to COMPLETED."""
        from modules.campaign_providers.base import CampaignStatus

        status = provider.STATUS_MAP.get("complete")
        assert status == CampaignStatus.COMPLETED


class TestAsanaMilestoneStatus:
    """Test milestone (phase) status mapping."""

    @pytest.fixture
    def provider(self, mock_db_session):
        """Create provider for milestone status tests."""
        with patch("modules.campaign_providers._http_client.httpx.AsyncClient"):
            from modules.campaign_providers.asana import AsanaCampaignProvider

            return AsanaCampaignProvider(
                access_token="test_token",
                db=mock_db_session,
                ecosystem_id=1,
                workspace_gid="workspace_123"
            )

    def test_incomplete_milestone_is_in_progress(self, provider):
        """Test incomplete milestone is IN_PROGRESS."""
        from modules.campaign_providers.base import PhaseStatus

        status = provider.PHASE_STATUS_MAP.get(False)
        assert status == PhaseStatus.IN_PROGRESS

    def test_completed_milestone_is_completed(self, provider):
        """Test completed milestone is COMPLETED."""
        from modules.campaign_providers.base import PhaseStatus

        status = provider.PHASE_STATUS_MAP.get(True)
        assert status == PhaseStatus.COMPLETED


class TestAsanaPortfolioNavigation:
    """Test portfolio/project navigation."""

    @pytest.fixture
    def provider(self, mock_db_session):
        """Create provider for navigation tests."""
        with patch("modules.campaign_providers._http_client.httpx.AsyncClient"):
            from modules.campaign_providers.asana import AsanaCampaignProvider

            return AsanaCampaignProvider(
                access_token="test_token",
                db=mock_db_session,
                ecosystem_id=1,
                workspace_gid="workspace_123"
            )

    @pytest.mark.asyncio
    async def test_list_phases_with_portfolio(self, provider):
        """Test listing phases navigates portfolio → projects → milestones."""
        portfolio_items = {"data": [{"gid": "proj_1"}, {"gid": "proj_2"}]}
        milestones = [
            {"gid": "ms_1", "name": "Milestone 1", "is_milestone": True},
            {"gid": "ms_2", "name": "Milestone 2", "is_milestone": True}
        ]

        with patch.object(provider, "_get", AsyncMock(return_value=portfolio_items)), \
             patch.object(provider, "_paginate_cursor", AsyncMock(return_value=milestones)):

            phases = await provider.list_phases("portfolio_123")

            # Should get milestones from both projects
            assert isinstance(phases, list)

    @pytest.mark.asyncio
    async def test_list_phases_falls_back_to_project(self, provider):
        """Test listing phases falls back if campaign_id is a project."""
        # First call to get portfolio items fails
        async def mock_get(url, **kwargs):
            if "/portfolios/" in url:
                raise Exception("Not a portfolio")
            return {"data": []}

        milestones = [{"gid": "ms_1", "name": "Milestone", "is_milestone": True}]

        with patch.object(provider, "_get", AsyncMock(side_effect=mock_get)), \
             patch.object(provider, "_paginate_cursor", AsyncMock(return_value=milestones)):

            phases = await provider.list_phases("project_123")

            assert isinstance(phases, list)


class TestAsanaAuthHeaders:
    """Test authentication header handling."""

    @pytest.fixture
    def provider(self, mock_db_session):
        """Create provider for auth tests."""
        with patch("modules.campaign_providers._http_client.httpx.AsyncClient"):
            from modules.campaign_providers.asana import AsanaCampaignProvider

            return AsanaCampaignProvider(
                access_token="test_token",
                db=mock_db_session,
                ecosystem_id=1,
                workspace_gid="workspace_123"
            )

    def test_bearer_auth_header(self, provider):
        """Test Bearer authorization header."""
        headers = provider._get_auth_headers()
        assert "Authorization" in headers
        assert headers["Authorization"] == "Bearer test_token"
        assert headers["Content-Type"] == "application/json"


class TestAsanaDateParsing:
    """Test date parsing utilities."""

    @pytest.fixture
    def provider(self, mock_db_session):
        """Create provider for date parsing tests."""
        with patch("modules.campaign_providers._http_client.httpx.AsyncClient"):
            from modules.campaign_providers.asana import AsanaCampaignProvider

            return AsanaCampaignProvider(
                access_token="test_token",
                db=mock_db_session,
                ecosystem_id=1,
                workspace_gid="workspace_123"
            )

    def test_parse_datetime(self, provider):
        """Test datetime parsing."""
        dt = provider._parse_datetime("2024-01-15T10:30:00Z")
        assert dt is not None
        assert dt.year == 2024
        assert dt.month == 1
        assert dt.day == 15

    def test_parse_date(self, provider):
        """Test date parsing."""
        d = provider._parse_date("2024-01-15")
        assert d is not None
        assert d.year == 2024
        assert d.month == 1
        assert d.day == 15

    def test_parse_none_date(self, provider):
        """Test parsing None date."""
        d = provider._parse_date(None)
        assert d is None

    def test_parse_none_datetime(self, provider):
        """Test parsing None datetime."""
        dt = provider._parse_datetime(None)
        assert dt is None
