"""
Video Editing Provider Base

Abstract base class defining the interface for video editing providers.
Implementations handle provider-specific translation internally.
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, List, Optional
import logging

from modules.video_editing.types import (
    VideoEditingCapability,
    ProviderInfo,
    Project,
    Timeline,
    Clip,
    MediaItem,
    Effect,
    ColorCorrection,
    Marker,
    RenderSettings,
    RenderJob,
    TrackType,
)

logger = logging.getLogger(__name__)


class VideoEditingProvider(ABC):
    """
    Abstract base class for video editing software integration.

    Implementations:
    - DaVinciResolveProvider: MCP-based integration
    - PremiereProProvider: CEP/UXP integration (future)
    - FinalCutProProvider: AppleScript integration (future)

    The interface is designed to be provider-agnostic. Implementations
    map generic concepts to provider-specific operations internally.

    Example:
        provider = await VideoEditingProviderFactory.create("davinci_resolve")
        await provider.connect()

        projects = await provider.list_projects()
        await provider.open_project("My Project")

        timeline = await provider.create_timeline("Edit v1")
        await provider.import_media(["/path/to/video.mp4"])

        await provider.apply_color_correction(clip_id, ColorCorrection(
            exposure=0.5,
            contrast=10,
            saturation=1.1
        ))

        await provider.create_render_job(RenderSettings(
            format="mp4",
            codec="h264",
            output_path="/path/to/output.mp4"
        ))
        await provider.start_render()
    """

    # Subclasses define their supported capabilities
    _capabilities: List[VideoEditingCapability] = []

    # === Connection Management ===

    @abstractmethod
    async def connect(self) -> bool:
        """
        Establish connection to editing software.

        Returns:
            True if connected successfully, False otherwise.

        Raises:
            ConnectionError: If connection fails with details.
        """
        pass

    @abstractmethod
    async def disconnect(self) -> None:
        """Clean up connection and resources."""
        pass

    @abstractmethod
    async def get_provider_info(self) -> ProviderInfo:
        """
        Get provider information and capabilities.

        Returns:
            ProviderInfo with name, version, capabilities, etc.
        """
        pass

    def supports(self, capability: VideoEditingCapability) -> bool:
        """
        Check if provider supports a capability.

        Args:
            capability: The capability to check.

        Returns:
            True if supported, False otherwise.
        """
        return capability in self._capabilities

    def get_capabilities(self) -> List[VideoEditingCapability]:
        """Get list of supported capabilities."""
        return self._capabilities.copy()

    # === Project Management ===

    @abstractmethod
    async def list_projects(self) -> List[Project]:
        """
        List available projects.

        Returns:
            List of Project objects.
        """
        pass

    @abstractmethod
    async def get_current_project(self) -> Optional[Project]:
        """
        Get currently open project.

        Returns:
            Project if one is open, None otherwise.
        """
        pass

    @abstractmethod
    async def open_project(self, name: str) -> Project:
        """
        Open a project by name.

        Args:
            name: Project name.

        Returns:
            The opened Project.

        Raises:
            ValueError: If project not found.
        """
        pass

    @abstractmethod
    async def create_project(
        self,
        name: str,
        frame_rate: float = 24.0,
        resolution: tuple = (1920, 1080),
        color_space: Optional[str] = None,
    ) -> Project:
        """
        Create a new project.

        Args:
            name: Project name.
            frame_rate: Project frame rate.
            resolution: Project resolution (width, height).
            color_space: Color space (provider-specific).

        Returns:
            The created Project.
        """
        pass

    @abstractmethod
    async def save_project(self) -> bool:
        """
        Save current project.

        Returns:
            True if saved successfully.
        """
        pass

    async def close_project(self) -> bool:
        """
        Close current project.

        Default implementation saves then closes.
        Override for provider-specific behavior.
        """
        await self.save_project()
        return True

    # === Timeline Operations ===

    @abstractmethod
    async def list_timelines(self) -> List[Timeline]:
        """
        List all timelines in current project.

        Returns:
            List of Timeline objects.
        """
        pass

    @abstractmethod
    async def get_current_timeline(self) -> Optional[Timeline]:
        """
        Get active timeline.

        Returns:
            Timeline if one is active, None otherwise.
        """
        pass

    @abstractmethod
    async def create_timeline(
        self,
        name: str,
        video_tracks: int = 1,
        audio_tracks: int = 2,
        frame_rate: Optional[float] = None,
        resolution: Optional[tuple] = None,
    ) -> Timeline:
        """
        Create a new timeline.

        Args:
            name: Timeline name.
            video_tracks: Number of video tracks.
            audio_tracks: Number of audio tracks.
            frame_rate: Frame rate (defaults to project).
            resolution: Resolution (defaults to project).

        Returns:
            The created Timeline.
        """
        pass

    @abstractmethod
    async def set_current_timeline(self, timeline_id: str) -> bool:
        """
        Switch to a timeline.

        Args:
            timeline_id: Timeline ID or name.

        Returns:
            True if switched successfully.
        """
        pass

    @abstractmethod
    async def duplicate_timeline(
        self,
        timeline_id: str,
        new_name: str
    ) -> Timeline:
        """
        Duplicate a timeline.

        Args:
            timeline_id: Source timeline ID.
            new_name: Name for the duplicate.

        Returns:
            The duplicated Timeline.
        """
        pass

    async def delete_timeline(self, timeline_id: str) -> bool:
        """
        Delete a timeline.

        Args:
            timeline_id: Timeline ID to delete.

        Returns:
            True if deleted.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support timeline deletion"
        )

    # === Media Management ===

    @abstractmethod
    async def import_media(
        self,
        file_paths: List[str],
        folder: Optional[str] = None
    ) -> List[MediaItem]:
        """
        Import media files.

        Args:
            file_paths: List of file paths to import.
            folder: Target folder/bin (optional).

        Returns:
            List of imported MediaItem objects.
        """
        pass

    @abstractmethod
    async def list_media(
        self,
        folder: Optional[str] = None
    ) -> List[MediaItem]:
        """
        List media in pool/bin.

        Args:
            folder: Folder to list (None for current/root).

        Returns:
            List of MediaItem objects.
        """
        pass

    async def create_media_folder(self, name: str, parent: Optional[str] = None) -> str:
        """
        Create a media folder/bin.

        Args:
            name: Folder name.
            parent: Parent folder (optional).

        Returns:
            Folder ID or path.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support folder creation"
        )

    # === Clip Operations ===

    @abstractmethod
    async def get_clips(
        self,
        timeline_id: Optional[str] = None,
        track_type: Optional[TrackType] = None,
        track_index: Optional[int] = None
    ) -> List[Clip]:
        """
        Get clips from timeline.

        Args:
            timeline_id: Timeline ID (None for current).
            track_type: Filter by track type.
            track_index: Filter by track index.

        Returns:
            List of Clip objects.
        """
        pass

    @abstractmethod
    async def add_clip_to_timeline(
        self,
        media_id: str,
        track_index: int,
        start_frame: int,
        track_type: TrackType = TrackType.VIDEO,
        duration_frames: Optional[int] = None,
    ) -> Clip:
        """
        Add a clip to timeline.

        Args:
            media_id: Media item ID.
            track_index: Target track (1-indexed).
            start_frame: Start position in timeline.
            track_type: VIDEO or AUDIO.
            duration_frames: Clip duration (None for full).

        Returns:
            The created Clip.
        """
        pass

    @abstractmethod
    async def remove_clip(self, clip_id: str) -> bool:
        """
        Remove clip from timeline.

        Args:
            clip_id: Clip ID to remove.

        Returns:
            True if removed.
        """
        pass

    async def split_clip(
        self,
        clip_id: str,
        frame: int
    ) -> tuple:
        """
        Split clip at frame.

        Args:
            clip_id: Clip to split.
            frame: Frame position for split.

        Returns:
            Tuple of (left_clip, right_clip).
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support clip splitting"
        )

    async def move_clip(
        self,
        clip_id: str,
        new_start_frame: int,
        new_track_index: Optional[int] = None
    ) -> Clip:
        """
        Move clip to new position.

        Args:
            clip_id: Clip to move.
            new_start_frame: New start position.
            new_track_index: New track (optional).

        Returns:
            Updated Clip.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support clip moving"
        )

    # === Effects ===

    async def list_available_effects(
        self,
        category: Optional[str] = None
    ) -> List[Dict]:
        """
        List available effects/filters.

        Args:
            category: Filter by category.

        Returns:
            List of effect definitions.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support effect listing"
        )

    async def apply_effect(
        self,
        clip_id: str,
        effect_name: str,
        parameters: Optional[Dict] = None
    ) -> Effect:
        """
        Apply effect to clip.

        Args:
            clip_id: Target clip.
            effect_name: Effect name/ID.
            parameters: Effect parameters.

        Returns:
            The applied Effect.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support effects"
        )

    async def remove_effect(self, clip_id: str, effect_id: str) -> bool:
        """
        Remove effect from clip.

        Args:
            clip_id: Clip containing effect.
            effect_id: Effect to remove.

        Returns:
            True if removed.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support effect removal"
        )

    # === Color Correction ===

    @abstractmethod
    async def apply_color_correction(
        self,
        clip_id: str,
        correction: ColorCorrection
    ) -> bool:
        """
        Apply color correction to clip.

        The implementation maps the generic ColorCorrection
        to provider-specific color tools.

        Args:
            clip_id: Target clip.
            correction: Color correction settings.

        Returns:
            True if applied successfully.
        """
        pass

    @abstractmethod
    async def get_color_correction(
        self,
        clip_id: str
    ) -> Optional[ColorCorrection]:
        """
        Get current color correction on clip.

        Args:
            clip_id: Clip to query.

        Returns:
            ColorCorrection if present, None otherwise.
        """
        pass

    @abstractmethod
    async def copy_color_correction(
        self,
        source_clip_id: str,
        target_clip_ids: List[str]
    ) -> int:
        """
        Copy color from one clip to others.

        Args:
            source_clip_id: Source clip with grade.
            target_clip_ids: Target clips.

        Returns:
            Number of clips updated.
        """
        pass

    async def reset_color_correction(self, clip_id: str) -> bool:
        """
        Reset clip to no color correction.

        Args:
            clip_id: Clip to reset.

        Returns:
            True if reset.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support color reset"
        )

    # === Markers ===

    @abstractmethod
    async def add_marker(
        self,
        timecode: str,
        name: str,
        color: str = "blue",
        note: Optional[str] = None,
        duration_frames: int = 1
    ) -> Marker:
        """
        Add marker to timeline.

        Args:
            timecode: Position in timeline.
            name: Marker name.
            color: Marker color.
            note: Optional note text.
            duration_frames: Marker duration.

        Returns:
            The created Marker.
        """
        pass

    @abstractmethod
    async def get_markers(
        self,
        timeline_id: Optional[str] = None
    ) -> List[Marker]:
        """
        Get all markers.

        Args:
            timeline_id: Timeline to query (None for current).

        Returns:
            List of Marker objects.
        """
        pass

    @abstractmethod
    async def delete_marker(self, marker_id: str) -> bool:
        """
        Delete a marker.

        Args:
            marker_id: Marker to delete.

        Returns:
            True if deleted.
        """
        pass

    # === Playback/Transport ===

    @abstractmethod
    async def get_playhead_position(self) -> str:
        """
        Get current playhead timecode.

        Returns:
            Timecode string (HH:MM:SS:FF).
        """
        pass

    @abstractmethod
    async def set_playhead_position(self, timecode: str) -> bool:
        """
        Set playhead position.

        Args:
            timecode: Target timecode.

        Returns:
            True if moved.
        """
        pass

    async def play(self) -> bool:
        """Start playback."""
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support playback control"
        )

    async def stop(self) -> bool:
        """Stop playback."""
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support playback control"
        )

    # === Rendering ===

    @abstractmethod
    async def list_render_presets(self) -> List[Dict]:
        """
        List available render presets.

        Returns:
            List of preset definitions.
        """
        pass

    @abstractmethod
    async def create_render_job(
        self,
        settings: RenderSettings,
        timeline_id: Optional[str] = None
    ) -> RenderJob:
        """
        Create a render job.

        Args:
            settings: Render settings.
            timeline_id: Timeline to render (None for current).

        Returns:
            The created RenderJob.
        """
        pass

    @abstractmethod
    async def start_render(self) -> bool:
        """
        Start render queue.

        Returns:
            True if started.
        """
        pass

    @abstractmethod
    async def get_render_status(
        self,
        job_id: Optional[str] = None
    ) -> Optional[RenderJob]:
        """
        Get render progress.

        Args:
            job_id: Specific job (None for current/active).

        Returns:
            RenderJob with status, or None if no active render.
        """
        pass

    async def cancel_render(self, job_id: Optional[str] = None) -> bool:
        """
        Cancel render job.

        Args:
            job_id: Job to cancel (None for current).

        Returns:
            True if cancelled.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support render cancellation"
        )

    # === Optional: AI Features ===
    # These have default implementations that raise NotImplementedError
    # Providers override if they support the capability

    async def detect_scenes(
        self,
        media_id: str,
        threshold: float = 0.5
    ) -> List[Dict]:
        """
        AI scene detection.

        Args:
            media_id: Media to analyze.
            threshold: Detection sensitivity (0-1).

        Returns:
            List of scene cuts with timecodes.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support scene detection"
        )

    async def smart_reframe(
        self,
        clip_id: str,
        target_aspect: str  # "9:16", "1:1", "4:5"
    ) -> bool:
        """
        AI smart reframe for aspect ratio change.

        Args:
            clip_id: Clip to reframe.
            target_aspect: Target aspect ratio.

        Returns:
            True if applied.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support smart reframe"
        )

    async def isolate_voice(
        self,
        clip_id: str,
        strength: float = 1.0
    ) -> bool:
        """
        AI voice isolation.

        Args:
            clip_id: Audio clip.
            strength: Isolation strength (0-1).

        Returns:
            True if applied.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support voice isolation"
        )

    # === Optional: Scripting ===

    async def execute_script(
        self,
        script: str,
        language: str = "python"
    ) -> Dict:
        """
        Execute native script in the NLE.

        Args:
            script: Script code.
            language: "python", "lua", "extendscript", etc.

        Returns:
            Execution result.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support scripting"
        )

    # === Navigation ===

    async def open_page(self, page: str) -> bool:
        """
        Switch to a specific page/module.

        Args:
            page: Page name ("edit", "color", "audio", "deliver", etc.)

        Returns:
            True if switched.
        """
        raise NotImplementedError(
            f"{self.__class__.__name__} doesn't support page navigation"
        )
