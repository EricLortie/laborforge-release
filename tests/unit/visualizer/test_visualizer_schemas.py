"""
Tests for Audio Visualizer Schemas

Tests Pydantic schema validation and configuration handling.
"""

import pytest
from pydantic import ValidationError

from modules.schemas.audio_visualizer import (
    VisualizerType,
    VisualizerColorScheme,
    VisualizerReactivity,
    VisualizerColorConfig,
    BarsConfig,
    WaveformConfig,
    RadialConfig,
    ParticlesConfig,
    OrbConfig,
    NeuralConfig,
    SpectrumConfig,
    BlocksConfig,
    VisualizerConfig,
    VisualizerPreset,
    COLOR_SCHEMES,
    REACTIVITY_MULTIPLIERS,
)


class TestVisualizerEnums:
    """Test enum definitions."""

    def test_visualizer_types(self):
        """Test all visualizer types are defined."""
        types = list(VisualizerType)
        assert len(types) == 8
        assert VisualizerType.BARS in types
        assert VisualizerType.WAVEFORM in types
        assert VisualizerType.RADIAL in types
        assert VisualizerType.PARTICLES in types
        assert VisualizerType.ORB in types
        assert VisualizerType.NEURAL in types
        assert VisualizerType.SPECTRUM in types
        assert VisualizerType.BLOCKS in types

    def test_color_schemes(self):
        """Test color scheme definitions."""
        schemes = list(VisualizerColorScheme)
        assert len(schemes) == 9
        assert VisualizerColorScheme.NEON_GREEN in schemes
        assert VisualizerColorScheme.CYBERPUNK in schemes
        assert VisualizerColorScheme.CUSTOM in schemes

    def test_reactivity_levels(self):
        """Test reactivity level definitions."""
        levels = list(VisualizerReactivity)
        assert len(levels) == 4
        assert VisualizerReactivity.SUBTLE in levels
        assert VisualizerReactivity.NORMAL in levels
        assert VisualizerReactivity.INTENSE in levels
        assert VisualizerReactivity.CHAOTIC in levels


class TestColorConfig:
    """Test color configuration schema."""

    def test_default_values(self):
        """Test default color config values."""
        config = VisualizerColorConfig()
        assert config.scheme == VisualizerColorScheme.NEON_GREEN
        assert config.primary == "#00ff00"
        assert config.glow_intensity == 0.5

    def test_custom_values(self):
        """Test custom color config values."""
        config = VisualizerColorConfig(
            scheme=VisualizerColorScheme.CYBERPUNK,
            primary="#ff00ff",
            secondary="#00ffff",
            accent="#ffff00",
            background="#0a0012",
            glow_color="#ff00ff",
            glow_intensity=0.8,
        )
        assert config.scheme == VisualizerColorScheme.CYBERPUNK
        assert config.primary == "#ff00ff"
        assert config.glow_intensity == 0.8

    def test_glow_intensity_validation(self):
        """Test glow intensity bounds."""
        # Valid range
        config = VisualizerColorConfig(glow_intensity=0.0)
        assert config.glow_intensity == 0.0

        config = VisualizerColorConfig(glow_intensity=1.0)
        assert config.glow_intensity == 1.0

        # Invalid range
        with pytest.raises(ValidationError):
            VisualizerColorConfig(glow_intensity=-0.1)

        with pytest.raises(ValidationError):
            VisualizerColorConfig(glow_intensity=1.5)

    def test_gradient_stops(self):
        """Test gradient stops configuration."""
        config = VisualizerColorConfig(
            gradient_stops=["#ff0000", "#00ff00", "#0000ff"]
        )
        assert len(config.gradient_stops) == 3


class TestBarsConfig:
    """Test bars visualizer configuration."""

    def test_default_values(self):
        """Test default bars config."""
        config = BarsConfig()
        assert config.bar_count == 32
        assert config.bar_width == 0.8
        assert config.smoothing == 0.7
        assert config.mirror is False

    def test_bar_count_validation(self):
        """Test bar count bounds."""
        # Valid
        config = BarsConfig(bar_count=4)
        assert config.bar_count == 4

        config = BarsConfig(bar_count=128)
        assert config.bar_count == 128

        # Invalid
        with pytest.raises(ValidationError):
            BarsConfig(bar_count=3)  # Below minimum

        with pytest.raises(ValidationError):
            BarsConfig(bar_count=200)  # Above maximum


class TestVisualizerConfig:
    """Test complete visualizer configuration."""

    def test_default_config(self):
        """Test creating a config with defaults."""
        config = VisualizerConfig()
        assert config.name == "Default Visualizer"
        assert config.type == VisualizerType.BARS
        assert config.enabled is True
        assert config.width == 400
        assert config.height == 200
        assert config.fps == 60
        assert config.reactivity == VisualizerReactivity.NORMAL

    def test_bars_type_config(self):
        """Test bars-specific configuration."""
        config = VisualizerConfig(
            name="Test Bars",
            type=VisualizerType.BARS,
            bars=BarsConfig(bar_count=64, mirror=True),
        )
        assert config.type == VisualizerType.BARS
        assert config.bars is not None
        assert config.bars.bar_count == 64
        assert config.bars.mirror is True

    def test_waveform_type_config(self):
        """Test waveform-specific configuration."""
        config = VisualizerConfig(
            name="Test Waveform",
            type=VisualizerType.WAVEFORM,
            waveform=WaveformConfig(samples=256, fill=True),
        )
        assert config.type == VisualizerType.WAVEFORM
        assert config.waveform is not None
        assert config.waveform.samples == 256

    def test_orb_type_config(self):
        """Test orb-specific configuration."""
        config = VisualizerConfig(
            name="Test Orb",
            type=VisualizerType.ORB,
            orb=OrbConfig(layers=5, inner_glow=True),
        )
        assert config.type == VisualizerType.ORB
        assert config.orb is not None
        assert config.orb.layers == 5

    def test_neural_type_config(self):
        """Test neural-specific configuration."""
        config = VisualizerConfig(
            name="Test Neural",
            type=VisualizerType.NEURAL,
            neural=NeuralConfig(node_count=30, layout="circular"),
        )
        assert config.type == VisualizerType.NEURAL
        assert config.neural is not None
        assert config.neural.node_count == 30
        assert config.neural.layout == "circular"

    def test_fft_size_validation(self):
        """Test FFT size bounds."""
        # Valid
        config = VisualizerConfig(fft_size=32)
        assert config.fft_size == 32

        config = VisualizerConfig(fft_size=2048)
        assert config.fft_size == 2048

        # Invalid
        with pytest.raises(ValidationError):
            VisualizerConfig(fft_size=16)  # Too small

        with pytest.raises(ValidationError):
            VisualizerConfig(fft_size=4096)  # Too large

    def test_fps_validation(self):
        """Test FPS bounds."""
        config = VisualizerConfig(fps=15)
        assert config.fps == 15

        config = VisualizerConfig(fps=120)
        assert config.fps == 120

        with pytest.raises(ValidationError):
            VisualizerConfig(fps=10)

        with pytest.raises(ValidationError):
            VisualizerConfig(fps=200)

    def test_config_serialization(self):
        """Test config can be serialized to dict."""
        config = VisualizerConfig(
            name="Test",
            type=VisualizerType.BARS,
            bars=BarsConfig(bar_count=32),
        )
        data = config.model_dump()
        assert isinstance(data, dict)
        assert data["name"] == "Test"
        assert data["type"] == "bars"
        assert data["bars"]["bar_count"] == 32


class TestVisualizerPreset:
    """Test visualizer preset schema."""

    def test_preset_creation(self):
        """Test creating a preset."""
        config = VisualizerConfig(
            name="Neon Bars",
            type=VisualizerType.BARS,
        )
        preset = VisualizerPreset(
            id="neon-bars",
            name="Neon Bars",
            description="Classic neon equalizer",
            category="classic",
            config=config,
            is_default=True,
            is_system=True,
        )
        assert preset.id == "neon-bars"
        assert preset.is_default is True
        assert preset.config.type == VisualizerType.BARS


class TestColorSchemesConstant:
    """Test predefined color schemes."""

    def test_all_schemes_defined(self):
        """Test all color schemes are defined."""
        assert "neon_green" in COLOR_SCHEMES
        assert "cyberpunk" in COLOR_SCHEMES
        assert "sunset" in COLOR_SCHEMES
        assert "ocean" in COLOR_SCHEMES
        assert "monochrome" in COLOR_SCHEMES
        assert "fire" in COLOR_SCHEMES
        assert "ice" in COLOR_SCHEMES

    def test_scheme_structure(self):
        """Test color scheme structure."""
        for name, scheme in COLOR_SCHEMES.items():
            assert isinstance(scheme, VisualizerColorConfig)
            assert scheme.primary.startswith("#")
            assert scheme.secondary.startswith("#")
            assert scheme.accent.startswith("#")
            assert scheme.background.startswith("#")
            assert 0 <= scheme.glow_intensity <= 1


class TestReactivityMultipliers:
    """Test reactivity multiplier constants."""

    def test_all_levels_defined(self):
        """Test all reactivity levels have multipliers."""
        assert "subtle" in REACTIVITY_MULTIPLIERS
        assert "normal" in REACTIVITY_MULTIPLIERS
        assert "intense" in REACTIVITY_MULTIPLIERS
        assert "chaotic" in REACTIVITY_MULTIPLIERS

    def test_multiplier_order(self):
        """Test multipliers increase with intensity."""
        assert REACTIVITY_MULTIPLIERS["subtle"] < REACTIVITY_MULTIPLIERS["normal"]
        assert REACTIVITY_MULTIPLIERS["normal"] < REACTIVITY_MULTIPLIERS["intense"]
        assert REACTIVITY_MULTIPLIERS["intense"] < REACTIVITY_MULTIPLIERS["chaotic"]
