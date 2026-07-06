"""
Tests for Wireframe Face Archetypes

Tests the face archetype system including configuration, head shapes,
and face generation with different archetypes.
"""

import pytest
from modules.avatar.archetypes import (
    FaceArchetype,
    ArchetypeConfig,
    ARCHETYPE_CONFIGS,
    get_archetype_config,
    get_available_archetypes,
)


class TestFaceArchetypeEnum:
    """Tests for FaceArchetype enum."""

    def test_all_archetypes_defined(self):
        """All expected archetypes should be defined."""
        expected = [
            "human",
            "geometric",
            "abstract",
            "robotic",
            "ethereal",
            "alien",
            "crystalline",
            "void",
        ]
        actual = [a.value for a in FaceArchetype]
        assert sorted(actual) == sorted(expected)

    def test_archetype_is_string_enum(self):
        """Archetypes should be string enums."""
        for archetype in FaceArchetype:
            assert isinstance(archetype.value, str)
            assert archetype.value == archetype.name.lower()


class TestArchetypeConfig:
    """Tests for ArchetypeConfig dataclass."""

    def test_default_config_values(self):
        """Default config should have sensible defaults."""
        config = ArchetypeConfig()
        assert config.head_width_scale == 1.0
        assert config.head_height_scale == 1.0
        assert config.head_shape == "ellipse"
        assert config.eye_scale == 1.0
        assert config.eye_count == 2
        assert config.symmetry == "bilateral"
        assert config.idle_animation == "subtle"
        assert config.audio_reactivity == "standard"

    def test_custom_config_values(self):
        """Custom config should override defaults."""
        config = ArchetypeConfig(
            head_shape="hexagon",
            eye_scale=1.5,
            eye_count=4,
            vertex_jitter=0.1,
            idle_animation="glitching",
        )
        assert config.head_shape == "hexagon"
        assert config.eye_scale == 1.5
        assert config.eye_count == 4
        assert config.vertex_jitter == 0.1
        assert config.idle_animation == "glitching"

    def test_config_has_style_hints(self):
        """Config should include visual style hints."""
        config = ArchetypeConfig()
        assert hasattr(config, "suggested_primary_color")
        assert hasattr(config, "suggested_glow_color")
        assert hasattr(config, "suggested_glow_intensity")
        assert hasattr(config, "line_style")


class TestArchetypeConfigs:
    """Tests for predefined archetype configurations."""

    def test_all_archetypes_have_configs(self):
        """Every archetype enum should have a corresponding config."""
        for archetype in FaceArchetype:
            assert archetype in ARCHETYPE_CONFIGS
            assert isinstance(ARCHETYPE_CONFIGS[archetype], ArchetypeConfig)

    def test_human_archetype_config(self):
        """Human archetype should have standard proportions."""
        config = ARCHETYPE_CONFIGS[FaceArchetype.HUMAN]
        assert config.head_shape == "ellipse"
        assert config.vertex_jitter == 0.03
        assert config.edge_style == "smooth"
        assert config.idle_animation == "subtle"

    def test_geometric_archetype_config(self):
        """Geometric archetype should have angular features."""
        config = ARCHETYPE_CONFIGS[FaceArchetype.GEOMETRIC]
        assert config.head_shape == "hexagon"
        assert config.vertex_jitter == 0.0  # No jitter for precise geometry
        assert config.edge_style == "angular"
        assert "facet_lines" in config.extra_features

    def test_robotic_archetype_config(self):
        """Robotic archetype should have mechanical features."""
        config = ARCHETYPE_CONFIGS[FaceArchetype.ROBOTIC]
        assert config.head_shape == "octagon"
        assert config.vertex_jitter == 0.0
        assert config.edge_style == "segmented"
        assert config.idle_animation == "glitching"
        assert "circuit_lines" in config.extra_features

    def test_ethereal_archetype_config(self):
        """Ethereal archetype should have flowing features."""
        config = ARCHETYPE_CONFIGS[FaceArchetype.ETHEREAL]
        assert config.head_shape == "organic"
        assert config.edge_style == "flowing"
        assert config.idle_animation == "breathing"
        assert config.suggested_glow_intensity == 0.7

    def test_alien_archetype_config(self):
        """Alien archetype should have unusual proportions."""
        config = ARCHETYPE_CONFIGS[FaceArchetype.ALIEN]
        assert config.head_height_scale == 1.4  # Taller head
        assert config.eye_scale == 1.5  # Larger eyes
        assert config.nose_style == "none"
        assert config.mouth_scale == 0.6  # Smaller mouth

    def test_crystalline_archetype_config(self):
        """Crystalline archetype should have faceted features."""
        config = ARCHETYPE_CONFIGS[FaceArchetype.CRYSTALLINE]
        assert config.head_shape == "diamond"
        assert config.symmetry == "radial"
        assert "facets" in config.extra_features
        assert config.suggested_glow_intensity == 0.8

    def test_void_archetype_config(self):
        """Void archetype should be minimalist."""
        config = ARCHETYPE_CONFIGS[FaceArchetype.VOID]
        assert config.eye_scale == 0.7
        assert config.mouth_scale == 0.5
        assert config.nose_style == "none"
        assert config.idle_animation == "none"
        assert "hollow_eyes" in config.extra_features


class TestGetArchetypeConfig:
    """Tests for get_archetype_config function."""

    def test_get_config_by_enum(self):
        """Should return config for enum value."""
        config = get_archetype_config(FaceArchetype.GEOMETRIC)
        assert config.head_shape == "hexagon"

    def test_get_config_by_string(self):
        """Should return config for string value."""
        config = get_archetype_config("robotic")
        assert config.head_shape == "octagon"

    def test_get_config_case_insensitive(self):
        """String lookup should be case insensitive."""
        config1 = get_archetype_config("ALIEN")
        config2 = get_archetype_config("alien")
        config3 = get_archetype_config("Alien")
        assert config1 == config2 == config3

    def test_invalid_archetype_returns_human(self):
        """Invalid archetype should fall back to human."""
        config = get_archetype_config("invalid_type")
        human_config = ARCHETYPE_CONFIGS[FaceArchetype.HUMAN]
        assert config == human_config

    def test_empty_string_returns_human(self):
        """Empty string should fall back to human."""
        config = get_archetype_config("")
        human_config = ARCHETYPE_CONFIGS[FaceArchetype.HUMAN]
        assert config == human_config


class TestGetAvailableArchetypes:
    """Tests for get_available_archetypes function."""

    def test_returns_list_of_dicts(self):
        """Should return a list of dictionaries."""
        archetypes = get_available_archetypes()
        assert isinstance(archetypes, list)
        assert len(archetypes) == len(FaceArchetype)
        for arch in archetypes:
            assert isinstance(arch, dict)

    def test_archetype_dict_structure(self):
        """Each archetype dict should have required fields."""
        archetypes = get_available_archetypes()
        for arch in archetypes:
            assert "id" in arch
            assert "name" in arch
            assert "description" in arch
            assert "config" in arch

    def test_archetype_config_contains_style_info(self):
        """Config in dict should include style information."""
        archetypes = get_available_archetypes()
        for arch in archetypes:
            config = arch["config"]
            assert "head_shape" in config
            assert "symmetry" in config
            assert "suggested_colors" in config
            assert "primary" in config["suggested_colors"]
            assert "glow" in config["suggested_colors"]

    def test_descriptions_are_not_empty(self):
        """All archetypes should have non-empty descriptions."""
        archetypes = get_available_archetypes()
        for arch in archetypes:
            assert arch["description"]
            assert len(arch["description"]) > 10


class TestArchetypeHeadShapes:
    """Tests for head shape configurations across archetypes."""

    def test_all_head_shapes_are_valid(self):
        """All head shapes should be valid options."""
        valid_shapes = {"ellipse", "diamond", "hexagon", "octagon", "organic", "angular"}
        for archetype in FaceArchetype:
            config = ARCHETYPE_CONFIGS[archetype]
            assert config.head_shape in valid_shapes

    def test_geometric_uses_angular_shapes(self):
        """Geometric archetypes should use angular head shapes."""
        angular_shapes = {"diamond", "hexagon", "octagon", "angular"}
        geometric_types = [FaceArchetype.GEOMETRIC, FaceArchetype.CRYSTALLINE, FaceArchetype.ROBOTIC]
        for arch_type in geometric_types:
            config = ARCHETYPE_CONFIGS[arch_type]
            assert config.head_shape in angular_shapes

    def test_organic_archetypes_use_curved_shapes(self):
        """Organic archetypes should use curved head shapes."""
        curved_shapes = {"ellipse", "organic"}
        organic_types = [FaceArchetype.HUMAN, FaceArchetype.ETHEREAL, FaceArchetype.ALIEN]
        for arch_type in organic_types:
            config = ARCHETYPE_CONFIGS[arch_type]
            assert config.head_shape in curved_shapes


class TestArchetypeAnimationHints:
    """Tests for animation hints in archetype configurations."""

    def test_all_idle_animations_are_valid(self):
        """All idle animation hints should be valid options."""
        valid_animations = {"none", "subtle", "breathing", "pulsing", "glitching"}
        for archetype in FaceArchetype:
            config = ARCHETYPE_CONFIGS[archetype]
            assert config.idle_animation in valid_animations

    def test_all_audio_reactivity_levels_are_valid(self):
        """All audio reactivity hints should be valid options."""
        valid_levels = {"none", "minimal", "standard", "intense", "chaotic"}
        for archetype in FaceArchetype:
            config = ARCHETYPE_CONFIGS[archetype]
            assert config.audio_reactivity in valid_levels

    def test_void_has_no_idle_animation(self):
        """Void archetype should have no idle animation."""
        config = ARCHETYPE_CONFIGS[FaceArchetype.VOID]
        assert config.idle_animation == "none"

    def test_abstract_has_intense_audio_reactivity(self):
        """Abstract archetype should have intense audio reactivity."""
        config = ARCHETYPE_CONFIGS[FaceArchetype.ABSTRACT]
        assert config.audio_reactivity == "intense"
