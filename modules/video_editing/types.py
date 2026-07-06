"""
Video Editing Types

Generic data classes that map across all video editing providers.
These abstractions allow the service layer to work with any NLE.
"""

from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Dict, Any, List, Optional, Tuple


class VideoEditingCapability(Enum):
    """
    Capabilities that video editing providers may support.

    Used for:
    - Capability-based tool surfacing (agents get tools for what's available)
    - Graceful degradation (fallback when feature unavailable)
    - Provider comparison
    """
    # Core editing
    PROJECT_MANAGEMENT = auto()
    TIMELINE_EDITING = auto()
    MULTI_TRACK = auto()
    MARKERS = auto()

    # Effects & color
    COLOR_CORRECTION = auto()
    COLOR_GRADING_ADVANCED = auto()  # Node-based, scopes, etc.
    EFFECTS = auto()
    TRANSITIONS = auto()

    # Graphics & compositing
    TITLES = auto()
    COMPOSITING = auto()  # Fusion, Motion, After Effects
    MOTION_GRAPHICS = auto()

    # Audio
    AUDIO_MIXING = auto()
    AUDIO_ADVANCED = auto()  # Fairlight, Audition-level

    # Rendering
    RENDER_QUEUE = auto()
    RENDER_BACKGROUND = auto()

    # AI features (DaVinci Neural Engine, FCP ML, etc.)
    AI_SCENE_DETECTION = auto()
    AI_SMART_REFRAME = auto()
    AI_VOICE_ISOLATION = auto()
    AI_OBJECT_TRACKING = auto()
    AI_FACE_RECOGNITION = auto()
    AI_TRANSCRIPTION = auto()

    # Advanced
    SCRIPTING = auto()  # Python/Lua/ExtendScript
    REMOTE_GRADING = auto()
    COLLABORATION = auto()


class TrackType(Enum):
    """Track types in timeline."""
    VIDEO = "video"
    AUDIO = "audio"
    SUBTITLE = "subtitle"


class MarkerColor(Enum):
    """Standard marker colors."""
    BLUE = "blue"
    CYAN = "cyan"
    GREEN = "green"
    YELLOW = "yellow"
    RED = "red"
    PINK = "pink"
    PURPLE = "purple"
    FUCHSIA = "fuchsia"
    ROSE = "rose"
    LAVENDER = "lavender"
    SKY = "sky"
    MINT = "mint"
    LEMON = "lemon"
    SAND = "sand"
    COCOA = "cocoa"
    CREAM = "cream"


class RenderStatus(Enum):
    """Render job status."""
    QUEUED = "queued"
    RENDERING = "rendering"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class ProviderInfo:
    """Information about a video editing provider."""
    name: str
    display_name: str
    version: str
    capabilities: List[VideoEditingCapability]
    connection_type: str  # "mcp", "api", "applescript", "cep"
    platform: str  # "windows", "macos", "linux", "web"
    is_connected: bool = False
    current_project: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Project:
    """Generic video editing project."""
    id: str
    name: str
    path: Optional[str] = None
    frame_rate: float = 24.0
    resolution: Tuple[int, int] = (1920, 1080)
    color_space: Optional[str] = None
    timeline_count: int = 0
    created_at: Optional[str] = None
    modified_at: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Timeline:
    """Generic timeline/sequence."""
    id: str
    name: str
    duration_frames: int = 0
    duration_timecode: str = "00:00:00:00"
    frame_rate: float = 24.0
    resolution: Tuple[int, int] = (1920, 1080)
    video_tracks: int = 1
    audio_tracks: int = 2
    start_timecode: str = "00:00:00:00"
    markers: List['Marker'] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Clip:
    """Generic clip on timeline."""
    id: str
    name: str
    track_type: TrackType
    track_index: int
    start_frame: int
    end_frame: int
    duration_frames: int = 0
    source_start_frame: int = 0
    source_end_frame: int = 0
    source_path: Optional[str] = None
    effects: List['Effect'] = field(default_factory=list)
    color_correction: Optional['ColorCorrection'] = None
    enabled: bool = True
    locked: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if self.duration_frames == 0:
            self.duration_frames = self.end_frame - self.start_frame


@dataclass
class MediaItem:
    """Media item in pool/bin."""
    id: str
    name: str
    file_path: str
    media_type: str  # "video", "audio", "image", "compound"
    duration_frames: Optional[int] = None
    frame_rate: Optional[float] = None
    resolution: Optional[Tuple[int, int]] = None
    codec: Optional[str] = None
    audio_channels: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Effect:
    """Generic effect/filter applied to clip."""
    id: str
    name: str
    category: str  # "color", "blur", "distort", "stylize", "generate", etc.
    parameters: Dict[str, Any] = field(default_factory=dict)
    enabled: bool = True
    order: int = 0  # Position in effect stack


@dataclass
class ColorCorrection:
    """
    Generic color correction settings.

    These values map to any NLE's color tools:
    - DaVinci: Color wheels, primaries
    - Premiere: Lumetri Color
    - FCP: Color Board / Color Wheels
    """
    # Exposure/contrast
    exposure: float = 0.0  # -4.0 to +4.0 stops
    contrast: float = 0.0  # -100 to +100

    # Color balance
    temperature: float = 0.0  # -100 to +100 (or Kelvin offset)
    tint: float = 0.0  # -100 to +100

    # Saturation
    saturation: float = 1.0  # 0.0 to 2.0 (1.0 = neutral)
    vibrance: float = 0.0  # -100 to +100

    # Tone curve
    shadows: float = 0.0  # -100 to +100
    midtones: float = 0.0  # -100 to +100
    highlights: float = 0.0  # -100 to +100
    blacks: float = 0.0  # -100 to +100
    whites: float = 0.0  # -100 to +100

    # Color wheels (RGB tuples, 0.0-1.0 centered at 0.5)
    lift: Optional[Tuple[float, float, float]] = None  # Shadows RGB
    gamma: Optional[Tuple[float, float, float]] = None  # Midtones RGB
    gain: Optional[Tuple[float, float, float]] = None  # Highlights RGB
    offset: Optional[Tuple[float, float, float]] = None  # Global RGB

    # Advanced
    hue_shift: float = 0.0  # -180 to +180 degrees

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "exposure": self.exposure,
            "contrast": self.contrast,
            "temperature": self.temperature,
            "tint": self.tint,
            "saturation": self.saturation,
            "vibrance": self.vibrance,
            "shadows": self.shadows,
            "midtones": self.midtones,
            "highlights": self.highlights,
            "blacks": self.blacks,
            "whites": self.whites,
            "lift": self.lift,
            "gamma": self.gamma,
            "gain": self.gain,
            "offset": self.offset,
            "hue_shift": self.hue_shift,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'ColorCorrection':
        """Create from dictionary."""
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class Marker:
    """Generic timeline/clip marker."""
    id: str
    timecode: str
    frame: int
    name: str
    color: str = "blue"
    note: Optional[str] = None
    duration_frames: int = 1
    marker_type: str = "standard"  # "standard", "chapter", "todo", etc.
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Transition:
    """Transition between clips."""
    id: str
    name: str
    transition_type: str  # "cross_dissolve", "dip_to_black", "wipe", etc.
    duration_frames: int
    position: str = "center"  # "center", "start", "end"
    parameters: Dict[str, Any] = field(default_factory=dict)


@dataclass
class RenderSettings:
    """Generic render/export settings."""
    # Format
    format: str = "mp4"  # "mp4", "mov", "prores", "dnxhd", etc.
    codec: str = "h264"  # "h264", "h265", "prores_422", "dnxhd", etc.

    # Video
    resolution: Tuple[int, int] = (1920, 1080)
    frame_rate: float = 24.0
    bitrate: Optional[str] = None  # "20Mbps", "50Mbps", etc.
    quality: Optional[int] = None  # 0-100 for quality-based encoding

    # Audio
    audio_codec: str = "aac"
    audio_bitrate: str = "320kbps"
    audio_sample_rate: int = 48000

    # Output
    output_path: str = ""
    filename: Optional[str] = None

    # Options
    render_audio: bool = True
    render_video: bool = True
    use_proxy: bool = False

    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class RenderPreset:
    """Predefined render preset."""
    id: str
    name: str
    description: Optional[str] = None
    settings: RenderSettings = field(default_factory=RenderSettings)
    category: str = "custom"  # "social", "broadcast", "archive", "custom"


@dataclass
class RenderJob:
    """Render job in queue."""
    id: str
    status: RenderStatus
    progress: float = 0.0  # 0.0 to 1.0
    output_path: str = ""
    settings: Optional[RenderSettings] = None
    timeline_id: Optional[str] = None
    timeline_name: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    error: Optional[str] = None
    estimated_time_remaining: Optional[int] = None  # seconds

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "id": self.id,
            "status": self.status.value,
            "progress": self.progress,
            "output_path": self.output_path,
            "timeline_name": self.timeline_name,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "error": self.error,
            "estimated_time_remaining": self.estimated_time_remaining,
        }
