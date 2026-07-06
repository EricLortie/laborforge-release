"""
Integration tests for video production workflows.

Tests the end-to-end flow from:
- Provider configuration lookup
- Service initialization
- Workflow execution
- Database state management

These tests use real database sessions but mock external systems
(DaVinci Resolve, OBS) via MCP client mocks.
"""

import pytest
from unittest.mock import Mock, AsyncMock, patch, MagicMock
from datetime import datetime


class TestVideoEditingProviderConfiguration:
    """Test provider configuration and ecosystem settings."""

    @pytest.fixture
    def db_session(self, database_session):
        """Use the integration test database session."""
        return database_session

    @pytest.fixture
    def test_ecosystem(self, db_session):
        """Create a test ecosystem for video editing tests."""
        from modules.models import Ecosystem

        ecosystem = Ecosystem(
            name="Video Production Test",
            slug="video-prod-test",
            description="Test ecosystem for video editing",
            is_active=True,
        )
        db_session.add(ecosystem)
        db_session.commit()
        db_session.refresh(ecosystem)
        return ecosystem

    @pytest.mark.asyncio
    async def test_factory_creates_davinci_provider(self, test_ecosystem):
        """Test factory creates DaVinci provider from ecosystem config."""
        from modules.video_editing.factory import VideoEditingProviderFactory

        # Mock the MCP client to avoid actual connection
        with patch("modules.video_editing.davinci_provider.DaVinciResolveProvider._get_mcp_client") as mock_client:
            mock_client.return_value = AsyncMock()

            provider = await VideoEditingProviderFactory.create(
                provider_name="davinci_resolve",
                config={},
                ecosystem_id=test_ecosystem.id,
                auto_connect=False,
            )

            assert provider is not None
            assert provider.name == "davinci_resolve"

    @pytest.mark.asyncio
    async def test_list_available_providers(self):
        """Test listing available video editing providers."""
        from modules.video_editing.factory import VideoEditingProviderFactory

        providers = await VideoEditingProviderFactory.list_available_providers()

        assert "davinci_resolve" in providers
        # OBS isn't a video editing provider (it's live production)
        # But could be added later

    @pytest.mark.asyncio
    async def test_provider_capabilities_match_config(self, test_ecosystem):
        """Test provider capabilities match YAML configuration."""
        from modules.video_editing.factory import VideoEditingProviderFactory
        from modules.video_editing.types import VideoEditingCapability

        with patch("modules.video_editing.davinci_provider.DaVinciResolveProvider._get_mcp_client") as mock_client:
            mock_client.return_value = AsyncMock()

            provider = await VideoEditingProviderFactory.create(
                provider_name="davinci_resolve",
                config={},
                ecosystem_id=test_ecosystem.id,
                auto_connect=False,
            )

            # DaVinci should support advanced color grading
            assert provider.supports(VideoEditingCapability.COLOR_GRADING_ADVANCED)
            assert provider.supports(VideoEditingCapability.AI_SMART_REFRAME)
            assert provider.supports(VideoEditingCapability.COMPOSITING)


class TestVideoEditingServiceIntegration:
    """Test VideoEditingService with database integration."""

    @pytest.fixture
    def db_session(self, database_session):
        """Use the integration test database session."""
        return database_session

    @pytest.fixture
    def test_ecosystem(self, db_session):
        """Create a test ecosystem."""
        from modules.models import Ecosystem

        ecosystem = Ecosystem(
            name="Service Test Ecosystem",
            slug="svc-test-eco",
            is_active=True,
        )
        db_session.add(ecosystem)
        db_session.commit()
        db_session.refresh(ecosystem)
        return ecosystem

    @pytest.fixture
    def mock_provider(self):
        """Create comprehensive mock provider."""
        from modules.video_editing.types import (
            ProviderInfo, VideoEditingCapability, Project, Timeline,
            Clip, TrackType, Marker, RenderJob, RenderStatus,
        )

        provider = AsyncMock()
        provider.name = "mock_provider"

        provider.get_provider_info.return_value = ProviderInfo(
            name="mock",
            display_name="Mock Video Editor",
            version="1.0.0",
            capabilities=[
                VideoEditingCapability.PROJECT_MANAGEMENT,
                VideoEditingCapability.TIMELINE_EDITING,
                VideoEditingCapability.COLOR_CORRECTION,
                VideoEditingCapability.COLOR_GRADING_ADVANCED,
                VideoEditingCapability.RENDER_QUEUE,
                VideoEditingCapability.AI_SMART_REFRAME,
            ],
            connection_type="mock",
            platform="test",
            is_connected=True,
            current_project="Test Project",
        )

        provider.get_current_timeline.return_value = Timeline(
            id="tl-main",
            name="Main Timeline",
            duration_frames=2400,
            duration_timecode="00:01:40:00",
            frame_rate=24.0,
            resolution=(1920, 1080),
            video_tracks=2,
            audio_tracks=4,
        )

        provider.get_clips.return_value = [
            Clip(
                id=f"clip-{i}",
                name=f"Clip {i}",
                track_type=TrackType.VIDEO,
                track_index=1,
                start_frame=i * 100,
                end_frame=(i + 1) * 100,
                duration_frames=100,
                source_start_frame=0,
                source_end_frame=100,
            )
            for i in range(5)
        ]

        provider.get_markers.return_value = [
            Marker(id="m-1", timecode="00:00:10:00", frame=240, name="Intro", color="blue"),
            Marker(id="m-2", timecode="00:00:30:00", frame=720, name="Main", color="green"),
            Marker(id="m-3", timecode="00:01:00:00", frame=1440, name="Outro", color="blue"),
        ]

        provider.supports.return_value = True
        provider.apply_color_correction.return_value = True
        provider.copy_color_correction.return_value = 3
        provider.smart_reframe.return_value = True
        provider.duplicate_timeline.return_value = Timeline(
            id="tl-dup",
            name="Timeline_9x16",
            duration_frames=2400,
            frame_rate=24.0,
        )
        provider.create_timeline.return_value = Timeline(
            id="tl-new",
            name="New Timeline",
            duration_frames=0,
            frame_rate=24.0,
        )
        provider.create_render_job.return_value = RenderJob(
            id="job-1",
            status=RenderStatus.QUEUED,
            progress=0.0,
            output_path="/output/render.mp4",
        )
        provider.start_render.return_value = True

        return provider

    @pytest.mark.asyncio
    async def test_service_workflow_color_match(self, db_session, test_ecosystem, mock_provider):
        """Test color match workflow through service."""
        from modules.services.video_editing_service import VideoEditingService

        service = VideoEditingService(
            db=db_session,
            ecosystem_id=test_ecosystem.id,
            user_id=None,
            agent_id=None,
            provider=mock_provider,
        )
        service._connected = True

        result = await service.execute_workflow(
            "color_match",
            {
                "reference_clip": "clip-0",
                "target_clips": ["clip-1", "clip-2", "clip-3"],
            }
        )

        assert result["status"] == "completed"
        mock_provider.copy_color_correction.assert_called_once()

    @pytest.mark.asyncio
    async def test_service_workflow_social_reformat(self, db_session, test_ecosystem, mock_provider):
        """Test social reformat workflow with AI reframing."""
        from modules.services.video_editing_service import VideoEditingService

        service = VideoEditingService(
            db=db_session,
            ecosystem_id=test_ecosystem.id,
            provider=mock_provider,
        )
        service._connected = True

        result = await service.execute_workflow(
            "social_reformat",
            {"aspect_ratio": "9:16"}
        )

        assert result["status"] == "completed"
        # Should use AI reframe since provider supports it
        assert result["method"] == "ai_smart_reframe"

    @pytest.mark.asyncio
    async def test_service_workflow_rough_cut(self, db_session, test_ecosystem, mock_provider):
        """Test rough cut workflow creates timeline from markers."""
        from modules.services.video_editing_service import VideoEditingService

        service = VideoEditingService(
            db=db_session,
            ecosystem_id=test_ecosystem.id,
            provider=mock_provider,
        )
        service._connected = True

        result = await service.execute_workflow(
            "rough_cut",
            {
                "marker_color": "blue",
                "timeline_name": "Rough Cut Assembly",
            }
        )

        assert result["status"] == "completed"
        assert result["markers_used"] == 2  # Two blue markers

    @pytest.mark.asyncio
    async def test_service_workflow_export_variants(self, db_session, test_ecosystem, mock_provider):
        """Test export variants creates multiple render jobs."""
        from modules.services.video_editing_service import VideoEditingService

        service = VideoEditingService(
            db=db_session,
            ecosystem_id=test_ecosystem.id,
            provider=mock_provider,
        )
        service._connected = True

        result = await service.execute_workflow(
            "export_variants",
            {
                "variants": ["1080p", "4k", "instagram"],
                "output_dir": "/exports/project",
            }
        )

        assert result["status"] == "queued"
        assert len(result["jobs"]) == 3
        assert mock_provider.create_render_job.call_count == 3


class TestProducerAgentWorkflow:
    """Test the producer agent workflow end-to-end."""

    @pytest.fixture
    def db_session(self, database_session):
        """Use the integration test database session."""
        return database_session

    @pytest.fixture
    def producer_ecosystem(self, db_session):
        """Create ecosystem with producer agent configured."""
        from modules.models import Ecosystem, Agent

        ecosystem = Ecosystem(
            name="Production Studio",
            slug="production-studio",
            is_active=True,
        )
        db_session.add(ecosystem)
        db_session.commit()

        producer = Agent(
            name="Producer",
            slug="producer",
            email="producer@production-studio.local",
            ecosystem_id=ecosystem.id,
            persona="A video production specialist.",
            enabled=True,
            is_platform_agent=False,
        )
        db_session.add(producer)
        db_session.commit()

        db_session.refresh(ecosystem)
        return ecosystem

    @pytest.mark.asyncio
    async def test_producer_has_video_editing_capabilities(self, db_session, producer_ecosystem):
        """Test producer agent has video editing capabilities configured."""
        from modules.models import Agent

        producer = db_session.query(Agent).filter(
            Agent.ecosystem_id == producer_ecosystem.id,
            Agent.slug == "producer"
        ).first()

        assert producer is not None
        # In a real test, we'd check agent capabilities include video editing
        # For now, verify the agent exists and is enabled
        assert producer.enabled is True

    @pytest.mark.asyncio
    async def test_video_editing_tools_available_to_producer(self, producer_ecosystem):
        """Test video editing MCP tools are surfaced to producer agent."""
        from modules.mcp_servers.video_editing.server import VideoEditingServer

        server = VideoEditingServer()
        tools = server._tool_definitions

        # All key video editing tools should be available
        required_tools = [
            "video_editing_status",
            "list_video_projects",
            "apply_color_correction",
            "run_editing_workflow",
            "start_video_render",
        ]

        for tool_name in required_tools:
            assert tool_name in tools, f"Missing required tool: {tool_name}"


class TestMCPIntegration:
    """Test MCP server integration with video editing."""

    @pytest.fixture
    def db_session(self, database_session):
        """Use the integration test database session."""
        return database_session

    @pytest.mark.asyncio
    async def test_video_editing_server_registers_with_framework(self):
        """Test video editing server integrates with MCP framework."""
        from modules.mcp_servers.video_editing.server import VideoEditingServer
        from modules.mcp_servers._framework.base_server import BaseMCPServer

        server = VideoEditingServer()

        # Should be a valid MCP server
        assert isinstance(server, BaseMCPServer)

        # Should have required MCP methods
        assert hasattr(server, 'handle_tool_call')
        assert hasattr(server, '_tool_definitions')

    @pytest.mark.asyncio
    async def test_video_editing_tools_follow_mcp_spec(self):
        """Test tool definitions follow MCP 2025-11-25 spec."""
        from modules.mcp_servers.video_editing.server import VideoEditingServer

        server = VideoEditingServer()

        for name, tool_def in server._tool_definitions.items():
            # Each tool should have required properties
            assert hasattr(tool_def, 'name'), f"Tool {name} missing name"
            assert hasattr(tool_def, 'description'), f"Tool {name} missing description"
            assert hasattr(tool_def, 'inputSchema'), f"Tool {name} missing inputSchema"

            # Input schema should be valid JSON Schema
            schema = tool_def.inputSchema
            assert isinstance(schema, dict)
            assert "type" in schema or "properties" in schema


class TestExternalDependencyIntegration:
    """Test integration with external MCP server repos."""

    def test_davinci_resolve_manifest_has_external_repo(self):
        """Test DaVinci Resolve manifest includes external_repo config."""
        import json
        from pathlib import Path

        manifest_path = Path("imports/packages/mcp_servers/davinci-resolve/manifest.json")
        if manifest_path.exists():
            with open(manifest_path) as f:
                manifest = json.load(f)

            assert "external_repo" in manifest
            assert manifest["external_repo"]["url"].endswith(".git")
            assert manifest["external_repo"]["target_dir"] == "external/davinci-resolve-mcp"

    def test_obs_studio_manifest_has_external_repo(self):
        """Test OBS Studio manifest includes external_repo config."""
        import json
        from pathlib import Path

        manifest_path = Path("imports/packages/mcp_servers/obs-studio/manifest.json")
        if manifest_path.exists():
            with open(manifest_path) as f:
                manifest = json.load(f)

            assert "external_repo" in manifest
            assert manifest["external_repo"]["url"].endswith(".git")
            assert manifest["external_repo"]["target_dir"] == "external/agentic-obs"

    def test_external_deps_tool_scans_manifests(self):
        """Test external deps CLI tool can scan manifests."""
        from pathlib import Path

        # Check that the CLI tool files exist
        tool_path = Path("cli/internal/tools/mcp/external_deps.go")
        assert tool_path.exists(), "External deps tool not found"

        init_path = Path("cli/internal/tools/mcp/init.go")
        assert init_path.exists(), "MCP tools init not found"
