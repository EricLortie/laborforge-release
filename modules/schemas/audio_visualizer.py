"""
Audio Visualizer Schemas

Pydantic schemas for audio visualization configuration.
Supports multiple visualizer types with customizable parameters.
"""

from enum import Enum
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field


class VisualizerType(str, Enum):
    """Available visualizer types."""
    BARS = "bars"  # Classic equalizer bars
    WAVEFORM = "waveform"  # Oscilloscope-style waveform
    RADIAL = "radial"  # Circular/radial bars
    PARTICLES = "particles"  # Reactive particle system
    ORB = "orb"  # Pulsing energy orb
    NEURAL = "neural"  # AI-themed node network
    SPECTRUM = "spectrum"  # Gradient spectrum display
    BLOCKS = "blocks"  # Grid of reactive blocks


class VisualizerColorScheme(str, Enum):
    """Predefined color schemes."""
    NEON_GREEN = "neon_green"
    CYBERPUNK = "cyberpunk"
    SUNSET = "sunset"
    OCEAN = "ocean"
    MONOCHROME = "monochrome"
    RAINBOW = "rainbow"
    FIRE = "fire"
    ICE = "ice"
    CUSTOM = "custom"


class VisualizerReactivity(str, Enum):
    """Reactivity sensitivity levels."""
    SUBTLE = "subtle"
    NORMAL = "normal"
    INTENSE = "intense"
    CHAOTIC = "chaotic"


class VisualizerColorConfig(BaseModel):
    """Color configuration for visualizers."""
    scheme: VisualizerColorScheme = VisualizerColorScheme.NEON_GREEN
    primary: str = Field(default="#00ff00", description="Primary color (hex)")
    secondary: str = Field(default="#00ff88", description="Secondary color (hex)")
    accent: str = Field(default="#00ffcc", description="Accent color (hex)")
    background: str = Field(default="#000000", description="Background color (hex)")
    glow_color: str = Field(default="#00ff88", description="Glow effect color (hex)")
    glow_intensity: float = Field(default=0.5, ge=0, le=1, description="Glow intensity 0-1")
    gradient_stops: Optional[List[str]] = Field(
        default=None,
        description="Custom gradient color stops for spectrum visualizers"
    )


class BarsConfig(BaseModel):
    """Configuration specific to bars visualizer."""
    bar_count: int = Field(default=32, ge=4, le=128, description="Number of bars")
    bar_width: float = Field(default=0.8, ge=0.1, le=1, description="Bar width ratio")
    bar_spacing: float = Field(default=0.2, ge=0, le=0.5, description="Spacing between bars")
    bar_radius: float = Field(default=0, ge=0, le=1, description="Bar corner radius")
    mirror: bool = Field(default=False, description="Mirror bars vertically")
    symmetrical: bool = Field(default=False, description="Symmetrical left/right")
    smoothing: float = Field(default=0.7, ge=0, le=1, description="Animation smoothing")
    min_height: float = Field(default=0.02, ge=0, le=0.5, description="Minimum bar height")


class WaveformConfig(BaseModel):
    """Configuration specific to waveform visualizer."""
    line_width: float = Field(default=2, ge=0.5, le=10, description="Line width in pixels")
    samples: int = Field(default=128, ge=32, le=512, description="Number of samples to display")
    fill: bool = Field(default=True, description="Fill under the waveform")
    fill_opacity: float = Field(default=0.3, ge=0, le=1, description="Fill opacity")
    smoothing: float = Field(default=0.5, ge=0, le=1, description="Line smoothing")
    centered: bool = Field(default=True, description="Center waveform vertically")


class RadialConfig(BaseModel):
    """Configuration specific to radial visualizer."""
    bar_count: int = Field(default=64, ge=8, le=256, description="Number of radial bars")
    inner_radius: float = Field(default=0.3, ge=0.1, le=0.9, description="Inner circle radius ratio")
    outer_radius: float = Field(default=0.9, ge=0.2, le=1, description="Max outer radius ratio")
    rotation_speed: float = Field(default=0, ge=-2, le=2, description="Rotation speed (rad/s)")
    mirror: bool = Field(default=True, description="Mirror bars inward/outward")
    glow: bool = Field(default=True, description="Add glow effect")


class ParticlesConfig(BaseModel):
    """Configuration specific to particles visualizer."""
    particle_count: int = Field(default=100, ge=10, le=500, description="Number of particles")
    min_size: float = Field(default=2, ge=1, le=10, description="Minimum particle size")
    max_size: float = Field(default=8, ge=2, le=20, description="Maximum particle size")
    speed_factor: float = Field(default=1, ge=0.1, le=5, description="Movement speed multiplier")
    spawn_rate: float = Field(default=0.5, ge=0, le=1, description="New particle spawn rate")
    gravity: float = Field(default=0, ge=-1, le=1, description="Gravity effect")
    trail_length: int = Field(default=0, ge=0, le=20, description="Particle trail length")
    connection_distance: float = Field(default=0, ge=0, le=200, description="Draw lines between nearby particles")


class OrbConfig(BaseModel):
    """Configuration specific to orb visualizer."""
    base_radius: float = Field(default=0.3, ge=0.1, le=0.8, description="Base orb radius ratio")
    pulse_intensity: float = Field(default=0.3, ge=0, le=1, description="Pulse expansion amount")
    distortion: float = Field(default=0.5, ge=0, le=1, description="Surface distortion amount")
    layers: int = Field(default=3, ge=1, le=10, description="Number of concentric layers")
    inner_glow: bool = Field(default=True, description="Inner glow effect")
    outer_rings: bool = Field(default=True, description="Animated outer rings")
    noise_scale: float = Field(default=1, ge=0.1, le=5, description="Perlin noise scale")


class NeuralConfig(BaseModel):
    """Configuration specific to neural visualizer."""
    node_count: int = Field(default=20, ge=5, le=100, description="Number of nodes")
    min_connections: int = Field(default=2, ge=1, le=5, description="Min connections per node")
    max_connections: int = Field(default=5, ge=2, le=10, description="Max connections per node")
    node_size: float = Field(default=8, ge=2, le=20, description="Node size in pixels")
    pulse_nodes: bool = Field(default=True, description="Nodes pulse with audio")
    pulse_connections: bool = Field(default=True, description="Connections pulse with audio")
    flow_particles: bool = Field(default=True, description="Particles flow along connections")
    layout: str = Field(default="force", description="Layout algorithm: force, circular, grid")


class SpectrumConfig(BaseModel):
    """Configuration specific to spectrum visualizer."""
    segments: int = Field(default=64, ge=8, le=256, description="Number of frequency segments")
    height: float = Field(default=1, ge=0.1, le=1, description="Display height ratio")
    peaks_enabled: bool = Field(default=True, description="Show falling peaks")
    peak_fall_speed: float = Field(default=0.02, ge=0.001, le=0.1, description="Peak fall speed")
    peak_hold_time: int = Field(default=30, ge=0, le=120, description="Frames to hold peak")
    gradient: bool = Field(default=True, description="Use gradient coloring")


class BlocksConfig(BaseModel):
    """Configuration specific to blocks visualizer."""
    grid_cols: int = Field(default=16, ge=4, le=64, description="Number of columns")
    grid_rows: int = Field(default=8, ge=2, le=32, description="Number of rows")
    gap: float = Field(default=2, ge=0, le=10, description="Gap between blocks in pixels")
    block_radius: float = Field(default=2, ge=0, le=10, description="Block corner radius")
    mode: str = Field(default="frequency", description="Mode: frequency, amplitude, random")
    wave_effect: bool = Field(default=True, description="Ripple wave effect")


class VisualizerConfig(BaseModel):
    """Complete visualizer configuration."""
    id: Optional[str] = Field(default=None, description="Unique identifier")
    name: str = Field(default="Default Visualizer", description="Display name")
    type: VisualizerType = Field(default=VisualizerType.BARS, description="Visualizer type")
    enabled: bool = Field(default=True, description="Whether visualizer is enabled")

    # General settings
    width: int = Field(default=400, ge=100, le=1920, description="Canvas width")
    height: int = Field(default=200, ge=50, le=1080, description="Canvas height")
    fps: int = Field(default=60, ge=15, le=120, description="Target frame rate")
    reactivity: VisualizerReactivity = Field(
        default=VisualizerReactivity.NORMAL,
        description="Audio reactivity level"
    )

    # Audio processing
    fft_size: int = Field(default=256, ge=32, le=2048, description="FFT size for frequency analysis")
    smoothing_time: float = Field(default=0.8, ge=0, le=1, description="Frequency data smoothing")
    min_decibels: float = Field(default=-90, ge=-100, le=-30, description="Min decibel range")
    max_decibels: float = Field(default=-10, ge=-30, le=0, description="Max decibel range")

    # Visual settings
    colors: VisualizerColorConfig = Field(default_factory=VisualizerColorConfig)

    # Type-specific configurations
    bars: Optional[BarsConfig] = None
    waveform: Optional[WaveformConfig] = None
    radial: Optional[RadialConfig] = None
    particles: Optional[ParticlesConfig] = None
    orb: Optional[OrbConfig] = None
    neural: Optional[NeuralConfig] = None
    spectrum: Optional[SpectrumConfig] = None
    blocks: Optional[BlocksConfig] = None

    # Metadata
    description: Optional[str] = None
    tags: List[str] = Field(default_factory=list)

    class Config:
        use_enum_values = True


class VisualizerPreset(BaseModel):
    """A named visualizer preset."""
    id: str
    name: str
    description: str
    category: str = Field(default="general", description="Preset category")
    config: VisualizerConfig
    thumbnail_url: Optional[str] = None
    is_default: bool = False
    is_system: bool = True  # System presets can't be deleted


class VisualizerPresetList(BaseModel):
    """List of visualizer presets."""
    presets: List[VisualizerPreset]
    total: int


# Predefined color schemes
COLOR_SCHEMES: Dict[str, VisualizerColorConfig] = {
    "neon_green": VisualizerColorConfig(
        scheme=VisualizerColorScheme.NEON_GREEN,
        primary="#00ff00",
        secondary="#00ff88",
        accent="#00ffcc",
        background="#0a0a0a",
        glow_color="#00ff44",
        glow_intensity=0.6,
    ),
    "cyberpunk": VisualizerColorConfig(
        scheme=VisualizerColorScheme.CYBERPUNK,
        primary="#ff00ff",
        secondary="#00ffff",
        accent="#ffff00",
        background="#0a0012",
        glow_color="#ff00ff",
        glow_intensity=0.7,
    ),
    "sunset": VisualizerColorConfig(
        scheme=VisualizerColorScheme.SUNSET,
        primary="#ff6b35",
        secondary="#f7931e",
        accent="#ffcc00",
        background="#1a0a05",
        glow_color="#ff6b35",
        glow_intensity=0.5,
    ),
    "ocean": VisualizerColorConfig(
        scheme=VisualizerColorScheme.OCEAN,
        primary="#00b4d8",
        secondary="#0077b6",
        accent="#90e0ef",
        background="#03045e",
        glow_color="#00b4d8",
        glow_intensity=0.5,
    ),
    "monochrome": VisualizerColorConfig(
        scheme=VisualizerColorScheme.MONOCHROME,
        primary="#ffffff",
        secondary="#cccccc",
        accent="#888888",
        background="#000000",
        glow_color="#ffffff",
        glow_intensity=0.4,
    ),
    "fire": VisualizerColorConfig(
        scheme=VisualizerColorScheme.FIRE,
        primary="#ff4500",
        secondary="#ff8c00",
        accent="#ffd700",
        background="#1a0500",
        glow_color="#ff4500",
        glow_intensity=0.7,
        gradient_stops=["#ff0000", "#ff4500", "#ff8c00", "#ffd700"],
    ),
    "ice": VisualizerColorConfig(
        scheme=VisualizerColorScheme.ICE,
        primary="#a0d2eb",
        secondary="#e5e5e5",
        accent="#ffffff",
        background="#0a1628",
        glow_color="#a0d2eb",
        glow_intensity=0.6,
        gradient_stops=["#0077b6", "#00b4d8", "#90e0ef", "#caf0f8"],
    ),
}


# Reactivity multipliers
REACTIVITY_MULTIPLIERS: Dict[str, float] = {
    "subtle": 0.5,
    "normal": 1.0,
    "intense": 1.8,
    "chaotic": 3.0,
}
