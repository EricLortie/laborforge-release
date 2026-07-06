"""
Unit tests for video editing provider factory.

Tests cover:
- Provider registration
- Provider instantiation
- Factory error handling
"""

import pytest
from unittest.mock import Mock, patch, AsyncMock

from modules.video_editing.factory import VideoEditingProviderFactory
from modules.video_editing.base import VideoEditingProvider
from modules.video_editing.types import VideoEditingCapability, ProviderInfo


class MockProvider(VideoEditingProvider):
    """Mock provider for testing."""

    async def connect(self) -> bool:
        return True

    async def disconnect(self) -> None:
        pass

    async def get_provider_info(self) -> ProviderInfo:
        return ProviderInfo(
            name="mock",
            display_name="Mock Provider",
            version="1.0.0",
            is_connected=True,
            capabilities=[VideoEditingCapability.PROJECT_MANAGEMENT],
        )

    async def list_projects(self):
        return []

    async def get_current_project(self):
        return None

    async def open_project(self, name: str):
        return None

    async def save_project(self) -> bool:
        return True

    async def list_timelines(self):
        return []

    async def get_current_timeline(self):
        return None

    async def create_timeline(self, name: str):
        return None

    async def duplicate_timeline(self, name: str, new_name: str):
        return None

    async def list_media(self):
        return []

    async def import_media(self, file_paths):
        return []

    async def get_clips(self):
        return []

    async def apply_effect(self, clip_id: str, effect):
        return True

    async def apply_color_correction(self, clip_id: str, correction):
        return True

    async def copy_color_correction(self, source_clip_id: str, target_clip_ids):
        return 0

    async def get_markers(self):
        return []

    async def add_marker(self, timecode: str, name: str, **kwargs):
        return None

    async def create_render_job(self, settings):
        return None

    async def start_render(self) -> bool:
        return True

    async def get_render_status(self):
        return None


class TestVideoEditingProviderFactory:
    """Test VideoEditingProviderFactory."""

    def test_register_provider(self):
        """Test registering a new provider."""
        # Clear registry for clean test
        original_registry = VideoEditingProviderFactory._PROVIDER_REGISTRY.copy()

        try:
            VideoEditingProviderFactory.register("mock", MockProvider)
            assert "mock" in VideoEditingProviderFactory._PROVIDER_REGISTRY
        finally:
            VideoEditingProviderFactory._PROVIDER_REGISTRY = original_registry

    def test_create_known_provider(self):
        """Test creating a registered provider."""
        original_registry = VideoEditingProviderFactory._PROVIDER_REGISTRY.copy()

        try:
            VideoEditingProviderFactory.register("mock", MockProvider)
            provider = VideoEditingProviderFactory.create("mock")

            assert provider is not None
            assert isinstance(provider, MockProvider)
        finally:
            VideoEditingProviderFactory._PROVIDER_REGISTRY = original_registry

    def test_create_unknown_provider_raises(self):
        """Test that creating unknown provider raises ValueError."""
        with pytest.raises(ValueError) as exc_info:
            VideoEditingProviderFactory.create("nonexistent_provider")

        assert "Unknown video editing provider" in str(exc_info.value)

    def test_create_with_config(self):
        """Test creating provider with configuration."""
        original_registry = VideoEditingProviderFactory._PROVIDER_REGISTRY.copy()

        try:
            VideoEditingProviderFactory.register("mock", MockProvider)
            config = {"option": "value"}
            provider = VideoEditingProviderFactory.create("mock", config=config)

            assert provider is not None
        finally:
            VideoEditingProviderFactory._PROVIDER_REGISTRY = original_registry

    def test_list_available_providers(self):
        """Test listing available providers."""
        original_registry = VideoEditingProviderFactory._PROVIDER_REGISTRY.copy()

        try:
            VideoEditingProviderFactory.register("mock1", MockProvider)
            VideoEditingProviderFactory.register("mock2", MockProvider)

            providers = VideoEditingProviderFactory.list_available_providers()

            assert "mock1" in providers
            assert "mock2" in providers
        finally:
            VideoEditingProviderFactory._PROVIDER_REGISTRY = original_registry

    def test_davinci_provider_registered(self):
        """Test that DaVinci Resolve provider is registered by default."""
        # This tests the actual registration in factory.py
        assert "davinci_resolve" in VideoEditingProviderFactory._PROVIDER_REGISTRY


class TestVideoEditingProviderFactoryAsync:
    """Async tests for factory."""

    @pytest.mark.asyncio
    async def test_create_for_ecosystem_fallback(self):
        """Test ecosystem creation with fallback to default provider."""
        original_registry = VideoEditingProviderFactory._PROVIDER_REGISTRY.copy()

        try:
            VideoEditingProviderFactory.register("mock", MockProvider)

            # Mock the ecosystem config lookup to return mock provider
            with patch.object(
                VideoEditingProviderFactory,
                "_load_ecosystem_config",
                return_value={"default_provider": "mock"},
            ):
                provider = await VideoEditingProviderFactory.create_for_ecosystem(
                    ecosystem_id=1,
                    auto_connect=False,
                )

                assert provider is not None
        finally:
            VideoEditingProviderFactory._PROVIDER_REGISTRY = original_registry
