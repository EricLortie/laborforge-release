# Video Editing Abstraction Layer

## Design Principles

1. **Provider-agnostic core** - Service layer never references DaVinci, Premiere, etc.
2. **Capability-based discovery** - Query what a provider supports, don't assume
3. **Graceful degradation** - If provider lacks a feature, fallback or skip
4. **Extension points** - Provider-specific features available but not required

---

## Generic Concepts

| Generic Concept | DaVinci Resolve | Premiere Pro | Final Cut Pro |
|-----------------|-----------------|--------------|---------------|
| Project | Project | Project | Library/Event |
| Timeline | Timeline | Sequence | Project |
| Track | Track | Track | Storyline/Lane |
| Clip | Timeline Item | Clip | Clip |
| Effect | OFX/Resolve FX | Effect | Effect |
| ColorCorrection | Color Page/Nodes | Lumetri Color | Color Board |
| Transition | Transition | Transition | Transition |
| Marker | Marker | Marker | Marker/Keyword |
| AudioMix | Fairlight | Essential Sound | Audio Inspector |
| Title | Text+ | Essential Graphics | Titles |
| Export | Deliver Page | Export/AME | Share |

---

## Abstract Interface

```python
from abc import ABC, abstractmethod
from typing import Dict, Any, List, Optional, Protocol
from dataclasses import dataclass
from enum import Enum, auto


class VideoEditingCapability(Enum):
    """Capabilities that providers may or may not support."""
    PROJECT_MANAGEMENT = auto()
    TIMELINE_EDITING = auto()
    MULTI_TRACK = auto()
    COLOR_CORRECTION = auto()
    COLOR_GRADING_ADVANCED = auto()  # Node-based, scopes, etc.
    EFFECTS = auto()
    TRANSITIONS = auto()
    TITLES = auto()
    COMPOSITING = auto()  # Fusion, Motion, After Effects
    AUDIO_MIXING = auto()
    AUDIO_ADVANCED = auto()  # Fairlight, Audition-level
    MARKERS = auto()
    RENDER_QUEUE = auto()
    RENDER_BACKGROUND = auto()
    AI_SCENE_DETECTION = auto()
    AI_SMART_REFRAME = auto()
    AI_VOICE_ISOLATION = auto()
    AI_OBJECT_TRACKING = auto()
    SCRIPTING = auto()  # Python/Lua/ExtendScript


@dataclass
class ProviderInfo:
    """Information about a video editing provider."""
    name: str
    version: str
    capabilities: List[VideoEditingCapability]
    connection_type: str  # "local", "cloud", "remote"
    platform: str  # "windows", "macos", "linux", "web"


@dataclass
class Project:
    """Generic project representation."""
    id: str
    name: str
    path: Optional[str]
    frame_rate: float
    resolution: tuple[int, int]
    color_space: Optional[str]
    metadata: Dict[str, Any]


@dataclass
class Timeline:
    """Generic timeline/sequence."""
    id: str
    name: str
    duration_frames: int
    frame_rate: float
    video_tracks: int
    audio_tracks: int
    markers: List['Marker']


@dataclass
class Clip:
    """Generic clip on timeline."""
    id: str
    name: str
    track_index: int
    track_type: str  # "video", "audio"
    start_frame: int
    end_frame: int
    source_start: int
    source_end: int
    effects: List['Effect']


@dataclass
class Effect:
    """Generic effect/filter."""
    id: str
    name: str
    category: str  # "color", "blur", "distort", "stylize", etc.
    parameters: Dict[str, Any]
    enabled: bool


@dataclass
class ColorCorrection:
    """Generic color correction settings."""
    # These map to any NLE's color tools
    exposure: float = 0.0  # -2.0 to +2.0
    contrast: float = 0.0  # -100 to +100
    saturation: float = 1.0  # 0.0 to 2.0
    temperature: float = 0.0  # Kelvin offset or -100 to +100
    tint: float = 0.0  # -100 to +100
    shadows: float = 0.0
    midtones: float = 0.0
    highlights: float = 0.0
    # Optional advanced
    lift: Optional[tuple] = None  # RGB
    gamma: Optional[tuple] = None
    gain: Optional[tuple] = None


@dataclass
class Marker:
    """Generic marker."""
    id: str
    timecode: str
    name: str
    color: str
    note: Optional[str]
    duration_frames: int = 1


@dataclass
class RenderSettings:
    """Generic render/export settings."""
    format: str  # "mp4", "mov", "prores", etc.
    codec: str  # "h264", "h265", "prores_422", etc.
    resolution: tuple[int, int]
    frame_rate: float
    bitrate: Optional[str]
    audio_codec: str = "aac"
    output_path: str


@dataclass
class RenderJob:
    """Generic render job."""
    id: str
    status: str  # "queued", "rendering", "completed", "failed"
    progress: float  # 0.0 to 1.0
    output_path: str
    settings: RenderSettings
    error: Optional[str] = None


class VideoEditingProvider(ABC):
    """
    Abstract base class for video editing software integration.

    Implementations:
    - DaVinciResolveProvider
    - PremiereProProvider
    - FinalCutProProvider
    - (future) CapCutProvider, etc.
    """

    @abstractmethod
    async def connect(self) -> bool:
        """Establish connection to editing software."""
        pass

    @abstractmethod
    async def disconnect(self) -> None:
        """Clean up connection."""
        pass

    @abstractmethod
    async def get_provider_info(self) -> ProviderInfo:
        """Get provider capabilities and version."""
        pass

    def supports(self, capability: VideoEditingCapability) -> bool:
        """Check if provider supports a capability."""
        # Subclasses can override for dynamic capability detection
        return capability in self._capabilities

    # === Project Management ===

    @abstractmethod
    async def list_projects(self) -> List[Project]:
        """List available projects."""
        pass

    @abstractmethod
    async def open_project(self, name: str) -> Project:
        """Open a project by name."""
        pass

    @abstractmethod
    async def create_project(
        self,
        name: str,
        frame_rate: float = 24.0,
        resolution: tuple[int, int] = (1920, 1080)
    ) -> Project:
        """Create a new project."""
        pass

    @abstractmethod
    async def save_project(self) -> bool:
        """Save current project."""
        pass

    @abstractmethod
    async def get_current_project(self) -> Optional[Project]:
        """Get currently open project."""
        pass

    # === Timeline Operations ===

    @abstractmethod
    async def list_timelines(self) -> List[Timeline]:
        """List all timelines in current project."""
        pass

    @abstractmethod
    async def get_current_timeline(self) -> Optional[Timeline]:
        """Get active timeline."""
        pass

    @abstractmethod
    async def create_timeline(
        self,
        name: str,
        video_tracks: int = 1,
        audio_tracks: int = 2
    ) -> Timeline:
        """Create a new timeline."""
        pass

    @abstractmethod
    async def set_current_timeline(self, timeline_id: str) -> bool:
        """Switch to a timeline."""
        pass

    @abstractmethod
    async def duplicate_timeline(
        self,
        timeline_id: str,
        new_name: str
    ) -> Timeline:
        """Duplicate a timeline."""
        pass

    # === Media Management ===

    @abstractmethod
    async def import_media(self, file_paths: List[str]) -> List[Dict]:
        """Import media files."""
        pass

    @abstractmethod
    async def list_media(self, folder: Optional[str] = None) -> List[Dict]:
        """List media in pool/bin."""
        pass

    # === Clip Operations ===

    @abstractmethod
    async def get_clips(
        self,
        timeline_id: Optional[str] = None,
        track_type: Optional[str] = None,
        track_index: Optional[int] = None
    ) -> List[Clip]:
        """Get clips from timeline."""
        pass

    @abstractmethod
    async def add_clip_to_timeline(
        self,
        media_id: str,
        track_index: int,
        start_frame: int,
        track_type: str = "video"
    ) -> Clip:
        """Add a clip to timeline."""
        pass

    @abstractmethod
    async def remove_clip(self, clip_id: str) -> bool:
        """Remove clip from timeline."""
        pass

    @abstractmethod
    async def split_clip(
        self,
        clip_id: str,
        frame: int
    ) -> tuple[Clip, Clip]:
        """Split clip at frame."""
        pass

    # === Effects ===

    @abstractmethod
    async def list_available_effects(
        self,
        category: Optional[str] = None
    ) -> List[Dict]:
        """List available effects/filters."""
        pass

    @abstractmethod
    async def apply_effect(
        self,
        clip_id: str,
        effect_name: str,
        parameters: Optional[Dict] = None
    ) -> Effect:
        """Apply effect to clip."""
        pass

    @abstractmethod
    async def remove_effect(self, clip_id: str, effect_id: str) -> bool:
        """Remove effect from clip."""
        pass

    # === Color Correction ===

    @abstractmethod
    async def apply_color_correction(
        self,
        clip_id: str,
        correction: ColorCorrection
    ) -> bool:
        """Apply color correction to clip."""
        pass

    @abstractmethod
    async def get_color_correction(
        self,
        clip_id: str
    ) -> Optional[ColorCorrection]:
        """Get current color correction on clip."""
        pass

    @abstractmethod
    async def copy_color_correction(
        self,
        source_clip_id: str,
        target_clip_ids: List[str]
    ) -> int:
        """Copy color from one clip to others. Returns count of clips updated."""
        pass

    # === Markers ===

    @abstractmethod
    async def add_marker(
        self,
        timecode: str,
        name: str,
        color: str = "blue",
        note: Optional[str] = None
    ) -> Marker:
        """Add marker to timeline."""
        pass

    @abstractmethod
    async def get_markers(
        self,
        timeline_id: Optional[str] = None
    ) -> List[Marker]:
        """Get all markers."""
        pass

    @abstractmethod
    async def delete_marker(self, marker_id: str) -> bool:
        """Delete a marker."""
        pass

    # === Playback/Transport ===

    @abstractmethod
    async def get_playhead_position(self) -> str:
        """Get current playhead timecode."""
        pass

    @abstractmethod
    async def set_playhead_position(self, timecode: str) -> bool:
        """Set playhead position."""
        pass

    @abstractmethod
    async def play(self) -> bool:
        """Start playback."""
        pass

    @abstractmethod
    async def stop(self) -> bool:
        """Stop playback."""
        pass

    # === Rendering ===

    @abstractmethod
    async def list_render_presets(self) -> List[Dict]:
        """List available render presets."""
        pass

    @abstractmethod
    async def create_render_job(
        self,
        settings: RenderSettings,
        timeline_id: Optional[str] = None
    ) -> RenderJob:
        """Create a render job."""
        pass

    @abstractmethod
    async def start_render(self) -> bool:
        """Start render queue."""
        pass

    @abstractmethod
    async def get_render_status(
        self,
        job_id: Optional[str] = None
    ) -> RenderJob:
        """Get render progress."""
        pass

    @abstractmethod
    async def cancel_render(self, job_id: Optional[str] = None) -> bool:
        """Cancel render job."""
        pass

    # === Optional: AI Features ===
    # These have default implementations that raise NotImplementedError
    # Providers override if they support the capability

    async def detect_scenes(
        self,
        media_id: str
    ) -> List[Dict]:
        """AI scene detection. Override if supported."""
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support scene detection"
        )

    async def smart_reframe(
        self,
        clip_id: str,
        target_aspect: str  # "9:16", "1:1", "4:5"
    ) -> bool:
        """AI smart reframe. Override if supported."""
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support smart reframe"
        )

    async def isolate_voice(self, clip_id: str) -> bool:
        """AI voice isolation. Override if supported."""
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support voice isolation"
        )

    # === Optional: Advanced Features ===

    async def execute_script(
        self,
        script: str,
        language: str = "python"
    ) -> Dict:
        """Execute native script. Override if supported."""
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support scripting"
        )
```

---

## Provider Adapters

### DaVinci Resolve Adapter

```python
class DaVinciResolveProvider(VideoEditingProvider):
    """
    DaVinci Resolve implementation.

    Maps generic concepts to DaVinci-specific:
    - ColorCorrection → Color nodes
    - Effect → Resolve FX / OFX
    - Compositing → Fusion page
    """

    _capabilities = [
        VideoEditingCapability.PROJECT_MANAGEMENT,
        VideoEditingCapability.TIMELINE_EDITING,
        VideoEditingCapability.MULTI_TRACK,
        VideoEditingCapability.COLOR_CORRECTION,
        VideoEditingCapability.COLOR_GRADING_ADVANCED,
        VideoEditingCapability.EFFECTS,
        VideoEditingCapability.TRANSITIONS,
        VideoEditingCapability.TITLES,
        VideoEditingCapability.COMPOSITING,
        VideoEditingCapability.AUDIO_MIXING,
        VideoEditingCapability.AUDIO_ADVANCED,
        VideoEditingCapability.MARKERS,
        VideoEditingCapability.RENDER_QUEUE,
        VideoEditingCapability.RENDER_BACKGROUND,
        VideoEditingCapability.AI_SCENE_DETECTION,
        VideoEditingCapability.AI_SMART_REFRAME,
        VideoEditingCapability.AI_VOICE_ISOLATION,
        VideoEditingCapability.AI_OBJECT_TRACKING,
        VideoEditingCapability.SCRIPTING,
    ]

    def __init__(self, mcp_server: str = "davinci-resolve"):
        self.mcp_server = mcp_server
        self.mcp_client = None

    async def connect(self) -> bool:
        from modules.mcp.client_manager import get_mcp_client_manager
        self.mcp_client = get_mcp_client_manager()
        result = await self._call("get_resolve_status", {})
        return result.get("connected", False)

    async def apply_color_correction(
        self,
        clip_id: str,
        correction: ColorCorrection
    ) -> bool:
        """
        Map generic ColorCorrection to DaVinci's node-based system.
        Creates a serial node with the correction values.
        """
        # DaVinci uses different parameter names
        davinci_params = {
            "lift": self._rgb_to_davinci(correction.lift),
            "gamma": self._rgb_to_davinci(correction.gamma),
            "gain": self._rgb_to_davinci(correction.gain),
            "contrast": correction.contrast / 100,  # DaVinci uses 0-2 range
            "saturation": correction.saturation,
            "colorTemp": correction.temperature,
        }

        # Add a correction node
        await self._call("add_color_node", {"clip_id": clip_id})

        # Set parameters
        await self._call("set_node_parameters", {
            "clip_id": clip_id,
            "node_index": -1,  # Last node
            "parameters": davinci_params
        })

        return True

    async def _call(self, tool: str, args: Dict) -> Dict:
        """Call DaVinci MCP server."""
        return await self.mcp_client.call_tool(
            self.mcp_server, tool, args
        )
```

### Premiere Pro Adapter (Future)

```python
class PremiereProProvider(VideoEditingProvider):
    """
    Adobe Premiere Pro implementation.

    Maps generic concepts to Premiere-specific:
    - ColorCorrection → Lumetri Color effect
    - Effect → Effects panel
    - Compositing → After Effects Dynamic Link

    Communication via:
    - CEP (Common Extensibility Platform) for older versions
    - UXP (Unified Extensibility Platform) for 2024+
    - ExtendScript for some operations
    """

    _capabilities = [
        VideoEditingCapability.PROJECT_MANAGEMENT,
        VideoEditingCapability.TIMELINE_EDITING,
        VideoEditingCapability.MULTI_TRACK,
        VideoEditingCapability.COLOR_CORRECTION,
        VideoEditingCapability.EFFECTS,
        VideoEditingCapability.TRANSITIONS,
        VideoEditingCapability.TITLES,
        VideoEditingCapability.AUDIO_MIXING,
        VideoEditingCapability.MARKERS,
        VideoEditingCapability.RENDER_QUEUE,  # Via Adobe Media Encoder
        # Note: No advanced color grading, compositing, or AI features
        # Those require After Effects or third-party plugins
    ]

    async def apply_color_correction(
        self,
        clip_id: str,
        correction: ColorCorrection
    ) -> bool:
        """
        Map to Lumetri Color effect in Premiere.
        """
        # Premiere uses Lumetri Color effect with different parameter structure
        lumetri_params = {
            "Basic Correction": {
                "Exposure": correction.exposure,
                "Contrast": correction.contrast,
                "Saturation": (correction.saturation - 1) * 100,
                "Temperature": correction.temperature,
                "Tint": correction.tint,
            },
            "Tone": {
                "Shadows": correction.shadows,
                "Highlights": correction.highlights,
            }
        }

        # Apply via ExtendScript or CEP
        await self._apply_effect(clip_id, "Lumetri Color", lumetri_params)
        return True
```

### Final Cut Pro Adapter (Future)

```python
class FinalCutProProvider(VideoEditingProvider):
    """
    Final Cut Pro implementation (macOS only).

    Maps generic concepts to FCP-specific:
    - Project → Library/Event/Project hierarchy
    - ColorCorrection → Color Board / Color Wheels
    - Timeline → Magnetic Timeline with Storylines

    Communication via:
    - AppleScript
    - Workflow Extensions API
    - FxPlug for effects
    """

    _capabilities = [
        VideoEditingCapability.PROJECT_MANAGEMENT,
        VideoEditingCapability.TIMELINE_EDITING,
        VideoEditingCapability.MULTI_TRACK,
        VideoEditingCapability.COLOR_CORRECTION,
        VideoEditingCapability.EFFECTS,
        VideoEditingCapability.TRANSITIONS,
        VideoEditingCapability.TITLES,
        VideoEditingCapability.AUDIO_MIXING,
        VideoEditingCapability.MARKERS,
        VideoEditingCapability.RENDER_BACKGROUND,
        VideoEditingCapability.AI_SCENE_DETECTION,
        VideoEditingCapability.AI_SMART_REFRAME,  # "Smart Conform"
        VideoEditingCapability.AI_VOICE_ISOLATION,
    ]

    # FCP has unique concepts like magnetic timeline, roles, etc.
    # The adapter maps generic operations to FCP equivalents
```

---

## Service Layer (Provider-Agnostic)

```python
class VideoEditingService:
    """
    Provider-agnostic video editing orchestration.

    Never references DaVinci, Premiere, or any specific NLE.
    Works through the abstract VideoEditingProvider interface.
    """

    def __init__(
        self,
        db,
        ecosystem_id: int,
        provider: Optional[VideoEditingProvider] = None
    ):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._provider = provider

    async def get_provider(self) -> VideoEditingProvider:
        """Get configured provider for this ecosystem."""
        if self._provider:
            return self._provider

        # Load from ecosystem config
        config = await self._get_ecosystem_video_config()
        provider_type = config.get("provider", "davinci_resolve")

        # Factory pattern
        self._provider = await VideoEditingProviderFactory.create(
            provider_type,
            config.get("connection", {})
        )
        return self._provider

    async def create_social_vertical(
        self,
        timeline_name: str,
        target_aspect: str = "9:16"
    ) -> Dict[str, Any]:
        """
        Create vertical version of timeline for social media.
        Works with any provider that supports the required capabilities.
        """
        provider = await self.get_provider()

        # Check capability
        if not provider.supports(VideoEditingCapability.AI_SMART_REFRAME):
            # Fallback: manual crop workflow
            return await self._manual_reframe_workflow(
                timeline_name, target_aspect
            )

        # Use AI reframe if available
        timeline = await provider.get_current_timeline()
        new_timeline = await provider.duplicate_timeline(
            timeline.id, f"{timeline_name}_vertical"
        )

        clips = await provider.get_clips(new_timeline.id, track_type="video")
        for clip in clips:
            await provider.smart_reframe(clip.id, target_aspect)

        return {
            "status": "completed",
            "original_timeline": timeline_name,
            "new_timeline": new_timeline.name,
            "method": "ai_smart_reframe"
        }

    async def _manual_reframe_workflow(
        self,
        timeline_name: str,
        target_aspect: str
    ) -> Dict:
        """Fallback for providers without AI reframe."""
        provider = await self.get_provider()

        # Create new timeline with vertical resolution
        aspect_map = {"9:16": (1080, 1920), "1:1": (1080, 1080)}
        resolution = aspect_map.get(target_aspect, (1080, 1920))

        # This works on any provider
        new_timeline = await provider.create_timeline(
            f"{timeline_name}_vertical",
            video_tracks=1,
            audio_tracks=2
        )

        # Add scale/position effect for manual adjustment
        return {
            "status": "completed",
            "original_timeline": timeline_name,
            "new_timeline": new_timeline.name,
            "method": "manual_reframe",
            "note": "Clips need manual position adjustment"
        }

    async def batch_color_match(
        self,
        reference_clip_id: str,
        target_clip_ids: List[str]
    ) -> Dict[str, Any]:
        """
        Match color across clips to reference.
        Works with any provider.
        """
        provider = await self.get_provider()

        # Get reference color
        ref_color = await provider.get_color_correction(reference_clip_id)
        if not ref_color:
            return {"status": "error", "message": "No color correction on reference"}

        # Copy to targets
        count = await provider.copy_color_correction(
            reference_clip_id,
            target_clip_ids
        )

        return {
            "status": "completed",
            "clips_matched": count,
            "reference": reference_clip_id
        }
```

---

## MCP Tools (Provider-Agnostic)

```python
@mcp_tool(
    name="video_apply_color",
    title="Apply Color Correction",
    description="Apply color correction to clips. Works with any video editor."
)
async def _apply_color(
    self,
    clip_ids: List[str],
    exposure: float = 0.0,
    contrast: float = 0.0,
    saturation: float = 1.0,
    temperature: float = 0.0,
    **kwargs
) -> Dict[str, Any]:
    """
    Generic color correction tool.
    The service layer handles provider translation.
    """
    service = VideoEditingService(db, ecosystem_id)

    correction = ColorCorrection(
        exposure=exposure,
        contrast=contrast,
        saturation=saturation,
        temperature=temperature
    )

    provider = await service.get_provider()
    results = []
    for clip_id in clip_ids:
        success = await provider.apply_color_correction(clip_id, correction)
        results.append({"clip_id": clip_id, "success": success})

    return {"status": "completed", "results": results}
```

---

## Configuration

```yaml
# imports/packages/platform/system/video_editing_providers.yaml

providers:
  davinci_resolve:
    display_name: "DaVinci Resolve"
    adapter_class: "modules.video_editing.davinci_provider.DaVinciResolveProvider"
    connection:
      type: mcp
      server: davinci-resolve
    platforms: [windows, macos]

  premiere_pro:
    display_name: "Adobe Premiere Pro"
    adapter_class: "modules.video_editing.premiere_provider.PremiereProProvider"
    connection:
      type: cep  # or uxp for 2024+
      extension_id: "com.laborforge.premiere"
    platforms: [windows, macos]

  final_cut_pro:
    display_name: "Final Cut Pro"
    adapter_class: "modules.video_editing.fcp_provider.FinalCutProProvider"
    connection:
      type: applescript
    platforms: [macos]

  # Future: cloud-based editors
  capcut:
    display_name: "CapCut"
    adapter_class: "modules.video_editing.capcut_provider.CapCutProvider"
    connection:
      type: api
      base_url: "https://api.capcut.com"
    platforms: [web]
```

---

## Capability-Based Tool Surfacing

Agents get tools based on what their configured provider supports:

```python
async def get_video_tools_for_agent(agent: Agent) -> List[str]:
    """
    Return video editing tools based on provider capabilities.
    """
    config = get_ecosystem_video_config(agent.ecosystem_id)
    provider = await VideoEditingProviderFactory.create(config["provider"])
    info = await provider.get_provider_info()

    tools = ["video_status", "video_list_projects", "video_open_project"]

    if VideoEditingCapability.TIMELINE_EDITING in info.capabilities:
        tools.extend(["video_create_timeline", "video_add_clip"])

    if VideoEditingCapability.COLOR_CORRECTION in info.capabilities:
        tools.extend(["video_apply_color", "video_copy_color"])

    if VideoEditingCapability.AI_SMART_REFRAME in info.capabilities:
        tools.append("video_smart_reframe")

    if VideoEditingCapability.RENDER_QUEUE in info.capabilities:
        tools.extend(["video_create_render", "video_start_render"])

    return tools
```

---

## Summary

| Layer | Responsibility |
|-------|----------------|
| **Abstract Interface** | Define generic concepts (Project, Timeline, Clip, ColorCorrection) |
| **Provider Adapters** | Map generic → provider-specific (ColorCorrection → Nodes vs Lumetri) |
| **Service Layer** | Orchestration using only generic interface |
| **MCP Tools** | Expose generic operations to agents |
| **Configuration** | Select provider per-ecosystem |

This architecture allows:
- Adding new providers without changing service/tool code
- Graceful degradation when features aren't supported
- Capability-based tool surfacing
- Provider-specific extensions where needed
