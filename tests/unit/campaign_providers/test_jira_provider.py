"""
Tests for Jira Campaign Provider

Tests cover:
- Campaign CRUD (Epics)
- Phase CRUD (Sprints)
- Status mapping
- JQL query building
- Epic transitions
"""

import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from datetime import date


class TestJiraCampaignProvider:
    """Test suite for JiraCampaignProvider."""

    @pytest.fixture
    def provider(self, mock_db_session, mock_credentials):
        """Create Jira provider with mocked dependencies."""
        with patch("modules.campaign_providers._http_client.httpx.AsyncClient"):
            from modules.campaign_providers.jira import JiraCampaignProvider

            provider = JiraCampaignProvider(
                access_token=mock_credentials["access_token"],
                db=mock_db_session,
                ecosystem_id=1,
                cloud_id="test_cloud_id",
                project_key="PROJ",
                board_id="123"
            )
            return provider

    def test_provider_creation(self, provider):
        """Test provider can be created."""
        assert provider is not None
        assert provider.provider_name == "jira"

    def test_capabilities(self, provider):
        """Test provider capabilities are defined."""
        caps = provider.CAPABILITIES
        assert caps["supports_campaigns"] is True
        assert caps["supports_phases"] is True
        assert caps["supports_sprints"] is True

    def test_base_url(self, provider):
        """Test base URL is constructed correctly."""
        assert "test_cloud_id" in provider.base_url
        assert "atlassian.com" in provider.base_url

    @pytest.mark.asyncio
    async def test_list_campaigns(self, provider, mock_jira_http):
        """Test listing campaigns (epics)."""
        with patch.object(provider, "_get", mock_jira_http):
            campaigns = await provider.list_campaigns()

            assert isinstance(campaigns, list)
            mock_jira_http.assert_called()

    @pytest.mark.asyncio
    async def test_get_campaign(self, provider, jira_epic_response):
        """Test getting a specific campaign."""
        with patch.object(provider, "_get", AsyncMock(return_value=jira_epic_response)):
            campaign = await provider.get_campaign("10001")

            if campaign:
                assert campaign.id == "10001"
                assert campaign.provider == "jira"

    @pytest.mark.asyncio
    async def test_create_campaign(self, provider, sample_campaign_request):
        """Test creating a campaign (epic)."""
        # Mock getting project ID and epic type ID
        with patch.object(provider, "_get_project_id", AsyncMock(return_value="10000")), \
             patch.object(provider, "_get_epic_type_id", AsyncMock(return_value="10001")), \
             patch.object(provider, "_post", AsyncMock(return_value={"id": "10002", "key": "PROJ-2"})), \
             patch.object(provider, "get_campaign", AsyncMock(return_value=MagicMock())):

            campaign = await provider.create_campaign(sample_campaign_request)

            assert campaign is not None

    @pytest.mark.asyncio
    async def test_update_campaign(self, provider):
        """Test updating a campaign."""
        with patch.object(provider, "_put", AsyncMock(return_value={})), \
             patch.object(provider, "get_campaign", AsyncMock(return_value=MagicMock())):

            campaign = await provider.update_campaign("10001", {"name": "Updated Epic"})

            assert campaign is not None

    @pytest.mark.asyncio
    async def test_delete_campaign(self, provider):
        """Test deleting a campaign."""
        with patch.object(provider, "_delete", AsyncMock(return_value={})):
            result = await provider.delete_campaign("10001")

            assert result is True

    @pytest.mark.asyncio
    async def test_list_phases(self, provider, jira_sprint_response):
        """Test listing phases (sprints)."""
        with patch.object(provider, "_paginate", AsyncMock(return_value=jira_sprint_response["values"])):
            phases = await provider.list_phases("campaign_123")

            assert isinstance(phases, list)

    @pytest.mark.asyncio
    async def test_create_phase(self, provider, sample_phase_request):
        """Test creating a phase (sprint)."""
        create_response = {
            "id": 2,
            "name": sample_phase_request.name,
            "state": "future"
        }

        with patch.object(provider, "_post", AsyncMock(return_value=create_response)):
            phase = await provider.create_phase(sample_phase_request)

            assert phase is not None

    @pytest.mark.asyncio
    async def test_transition_phase(self, provider):
        """Test transitioning a phase (start/close sprint)."""
        from modules.campaign_providers.base import PhaseStatus

        with patch.object(provider, "_post", AsyncMock(return_value={})), \
             patch.object(provider, "get_phase", AsyncMock(return_value=MagicMock())):

            phase = await provider.transition_phase("1", PhaseStatus.IN_PROGRESS)

            assert phase is not None


class TestJiraStatusMapping:
    """Test status mapping logic."""

    @pytest.fixture
    def provider(self, mock_db_session):
        """Create minimal provider for status mapping tests."""
        with patch("modules.campaign_providers._http_client.httpx.AsyncClient"):
            from modules.campaign_providers.jira import JiraCampaignProvider

            return JiraCampaignProvider(
                access_token="test_token",
                db=mock_db_session,
                ecosystem_id=1,
                cloud_id="test",
                project_key="TEST"
            )

    def test_in_progress_maps_to_active(self, provider):
        """Test In Progress status maps to ACTIVE."""
        from modules.campaign_providers.base import CampaignStatus

        status = provider.STATUS_MAP.get("In Progress")
        assert status == CampaignStatus.ACTIVE

    def test_done_maps_to_completed(self, provider):
        """Test Done status maps to COMPLETED."""
        from modules.campaign_providers.base import CampaignStatus

        status = provider.STATUS_MAP.get("Done")
        assert status == CampaignStatus.COMPLETED

    def test_to_do_maps_to_draft(self, provider):
        """Test To Do status maps to DRAFT."""
        from modules.campaign_providers.base import CampaignStatus

        status = provider.STATUS_MAP.get("To Do")
        assert status == CampaignStatus.DRAFT


class TestJiraSprintStatus:
    """Test sprint status mapping."""

    @pytest.fixture
    def provider(self, mock_db_session):
        """Create provider for sprint status tests."""
        with patch("modules.campaign_providers._http_client.httpx.AsyncClient"):
            from modules.campaign_providers.jira import JiraCampaignProvider

            return JiraCampaignProvider(
                access_token="test_token",
                db=mock_db_session,
                ecosystem_id=1,
                cloud_id="test",
                project_key="TEST"
            )

    def test_future_sprint_is_pending(self, provider):
        """Test future sprint is PENDING."""
        from modules.campaign_providers.base import PhaseStatus

        status = provider.PHASE_STATUS_MAP.get("future")
        assert status == PhaseStatus.PENDING

    def test_active_sprint_is_in_progress(self, provider):
        """Test active sprint is IN_PROGRESS."""
        from modules.campaign_providers.base import PhaseStatus

        status = provider.PHASE_STATUS_MAP.get("active")
        assert status == PhaseStatus.IN_PROGRESS

    def test_closed_sprint_is_completed(self, provider):
        """Test closed sprint is COMPLETED."""
        from modules.campaign_providers.base import PhaseStatus

        status = provider.PHASE_STATUS_MAP.get("closed")
        assert status == PhaseStatus.COMPLETED


class TestJiraEpicTransitions:
    """Test epic transition logic."""

    @pytest.fixture
    def provider(self, mock_db_session):
        """Create provider for transition tests."""
        with patch("modules.campaign_providers._http_client.httpx.AsyncClient"):
            from modules.campaign_providers.jira import JiraCampaignProvider

            return JiraCampaignProvider(
                access_token="test_token",
                db=mock_db_session,
                ecosystem_id=1,
                cloud_id="test",
                project_key="TEST"
            )

    @pytest.mark.asyncio
    async def test_transition_to_active(self, provider):
        """Test transitioning epic to active."""
        from modules.campaign_providers.base import CampaignStatus

        transitions_response = {
            "transitions": [
                {"id": "21", "name": "In Progress"},
                {"id": "31", "name": "Done"}
            ]
        }

        with patch.object(provider, "_get", AsyncMock(return_value=transitions_response)), \
             patch.object(provider, "_post", AsyncMock(return_value={})):

            await provider._transition_epic("10001", CampaignStatus.ACTIVE)

    @pytest.mark.asyncio
    async def test_transition_to_completed(self, provider):
        """Test transitioning epic to completed."""
        from modules.campaign_providers.base import CampaignStatus

        transitions_response = {
            "transitions": [
                {"id": "21", "name": "In Progress"},
                {"id": "31", "name": "Done"}
            ]
        }

        with patch.object(provider, "_get", AsyncMock(return_value=transitions_response)), \
             patch.object(provider, "_post", AsyncMock(return_value={})):

            await provider._transition_epic("10001", CampaignStatus.COMPLETED)


class TestJiraAuthHeaders:
    """Test authentication header handling."""

    @pytest.fixture
    def provider(self, mock_db_session):
        """Create provider for auth tests."""
        with patch("modules.campaign_providers._http_client.httpx.AsyncClient"):
            from modules.campaign_providers.jira import JiraCampaignProvider

            return JiraCampaignProvider(
                access_token="test_token",
                db=mock_db_session,
                ecosystem_id=1,
                cloud_id="test",
                project_key="TEST"
            )

    def test_bearer_auth_header(self, provider):
        """Test Bearer authorization header."""
        headers = provider._get_auth_headers()
        assert "Authorization" in headers
        assert headers["Authorization"] == "Bearer test_token"
        assert headers["Content-Type"] == "application/json"
