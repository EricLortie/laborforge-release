"""
Tests for Visualizer Preset Seeder

Tests YAML loading and seeding functionality.
"""

import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch

from modules.visualizer_seeder import (
    load_visualizer_presets_yaml,
    slugify,
    seed_visualizer_presets,
    get_default_preset_config,
    list_preset_categories,
)


class TestSlugify:
    """Test slug generation."""

    def test_basic_slugify(self):
        """Test basic text slugification."""
        assert slugify("Hello World") == "hello-world"
        assert slugify("Neon Equalizer") == "neon-equalizer"

    def test_special_characters(self):
        """Test handling of special characters."""
        assert slugify("Hello! World?") == "hello-world"
        assert slugify("Test (Copy)") == "test-copy"
        assert slugify("Fire & Ice") == "fire-ice"

    def test_multiple_spaces(self):
        """Test handling of multiple spaces."""
        assert slugify("Hello   World") == "hello-world"
        assert slugify("  Test  ") == "test"

    def test_truncation(self):
        """Test slug truncation at 100 chars."""
        long_text = "a" * 150
        slug = slugify(long_text)
        assert len(slug) == 100


class TestLoadYaml:
    """Test YAML loading."""

    def test_load_yaml_file(self):
        """Test loading visualizer presets YAML."""
        data = load_visualizer_presets_yaml()

        # Should have presets and categories
        assert "presets" in data
        assert "categories" in data

        # Should have multiple presets
        assert len(data["presets"]) > 0

        # Each preset should have required fields
        for preset in data["presets"]:
            assert "name" in preset
            assert "visualizer_type" in preset
            assert "config" in preset

    def test_preset_config_structure(self):
        """Test preset config has valid structure."""
        data = load_visualizer_presets_yaml()

        for preset in data["presets"]:
            config = preset["config"]
            assert "type" in config
            assert "colors" in config
            assert config["type"] == preset["visualizer_type"]


class TestSeedVisualizerPresets:
    """Test seeding functionality."""

    def test_seed_creates_presets(self, db_session):
        """Test that seeding creates presets."""
        from modules.models import VisualizerPreset

        # Initial count
        initial_count = db_session.query(VisualizerPreset).count()

        # Run seeder
        stats = seed_visualizer_presets(db_session)

        # Should have created presets
        assert stats["created"] > 0 or stats["skipped"] > 0
        assert stats["errors"] == 0

        # Check database
        final_count = db_session.query(VisualizerPreset).count()
        assert final_count >= initial_count

    def test_seed_is_idempotent(self, db_session):
        """Test that seeding twice doesn't duplicate."""
        from modules.models import VisualizerPreset

        # First seed
        stats1 = seed_visualizer_presets(db_session)
        count1 = db_session.query(VisualizerPreset).count()

        # Second seed
        stats2 = seed_visualizer_presets(db_session, force=False)
        count2 = db_session.query(VisualizerPreset).count()

        # Should not create more
        assert count1 == count2
        assert stats2["created"] == 0

    def test_seed_force_updates(self, db_session):
        """Test that force flag updates existing presets."""
        from modules.models import VisualizerPreset

        # First seed
        seed_visualizer_presets(db_session)

        # Second seed with force
        stats = seed_visualizer_presets(db_session, force=True)

        # Should have updated (not created)
        assert stats["updated"] > 0

    def test_system_presets_created(self, db_session):
        """Test that system presets have correct flags."""
        from modules.models import VisualizerPreset

        seed_visualizer_presets(db_session)

        # Get a system preset
        preset = (
            db_session.query(VisualizerPreset)
            .filter(VisualizerPreset.is_system == True)
            .first()
        )

        assert preset is not None
        assert preset.ecosystem_id is None
        assert preset.is_system is True


class TestGetDefaultPresetConfig:
    """Test getting default preset configs."""

    def test_get_bars_default(self):
        """Test getting default bars config."""
        config = get_default_preset_config("bars")
        assert config is not None
        assert config["type"] == "bars"

    def test_get_waveform_default(self):
        """Test getting default waveform config."""
        config = get_default_preset_config("waveform")
        assert config is not None
        assert config["type"] == "waveform"

    def test_get_unknown_type(self):
        """Test getting config for unknown type."""
        config = get_default_preset_config("nonexistent")
        # Should return None or fallback
        assert config is None


class TestListPresetCategories:
    """Test category listing."""

    def test_list_categories(self):
        """Test listing preset categories."""
        categories = list_preset_categories()

        assert isinstance(categories, dict)
        # Should have some categories defined
        assert len(categories) > 0

        # Check expected categories
        expected = ["classic", "waveform", "circular", "voice", "ai", "ambient"]
        for cat in expected:
            assert cat in categories


# Fixture for database session
@pytest.fixture
def db_session():
    """Create a test database session."""
    from modules.database import SessionLocal

    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
