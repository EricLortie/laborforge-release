"""
DaVinci Resolve Provider

Implementation of VideoEditingProvider for DaVinci Resolve.
Communicates via external MCP server (stdio transport).
"""

import logging
from typing import Dict, Any, List, Optional

from modules.video_editing.base import VideoEditingProvider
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
    RenderStatus,
    TrackType,
)

logger = logging.getLogger(__name__)


class DaVinciResolveProvider(VideoEditingProvider):
    """
    DaVinci Resolve implementation via MCP server.

    Maps generic video editing concepts to DaVinci-specific operations:
    - ColorCorrection → Color nodes on Color page
    - Effect → Resolve FX / OpenFX plugins
    - Compositing → Fusion page
    - Audio → Fairlight page

    Requirements:
    - DaVinci Resolve Studio installed and running
    - davinci-resolve-mcp server installed and configured
    - MCP server registered in platform

    Communication flow:
    1. Generic method called (e.g., apply_color_correction)
    2. Method maps to DaVinci concepts (add_color_node, set_node_parameters)
    3. Calls external MCP server
    4. MCP server calls DaVinci's Python API
    """

    _capabilities = [
        # Core
        VideoEditingCapability.PROJECT_MANAGEMENT,
        VideoEditingCapability.TIMELINE_EDITING,
        VideoEditingCapability.MULTI_TRACK,
        VideoEditingCapability.MARKERS,
        # Effects & Color
        VideoEditingCapability.COLOR_CORRECTION,
        VideoEditingCapability.COLOR_GRADING_ADVANCED,
        VideoEditingCapability.EFFECTS,
        VideoEditingCapability.TRANSITIONS,
        # Graphics
        VideoEditingCapability.TITLES,
        VideoEditingCapability.COMPOSITING,
        VideoEditingCapability.MOTION_GRAPHICS,
        # Audio
        VideoEditingCapability.AUDIO_MIXING,
        VideoEditingCapability.AUDIO_ADVANCED,
        # Rendering
        VideoEditingCapability.RENDER_QUEUE,
        VideoEditingCapability.RENDER_BACKGROUND,
        # AI (Neural Engine)
        VideoEditingCapability.AI_SCENE_DETECTION,
        VideoEditingCapability.AI_SMART_REFRAME,
        VideoEditingCapability.AI_VOICE_ISOLATION,
        VideoEditingCapability.AI_OBJECT_TRACKING,
        VideoEditingCapability.AI_FACE_RECOGNITION,
        # Advanced
        VideoEditingCapability.SCRIPTING,
        VideoEditingCapability.REMOTE_GRADING,
        VideoEditingCapability.COLLABORATION,
    ]

    def __init__(
        self,
        mcp_server: str = "davinci-resolve",
        ecosystem_id: int = 1,
        **kwargs
    ):
        """
        Initialize DaVinci Resolve provider.

        Args:
            mcp_server: Name of the MCP server definition.
            ecosystem_id: Ecosystem ID for looking up server instance.
        """
        self.mcp_server_name = mcp_server
        self.ecosystem_id = ecosystem_id
        self._mcp_client = None
        self._server_id: Optional[int] = None
        self._connected = False
        self._resolve_version: Optional[str] = None

    async def _get_mcp_client(self):
        """Get MCP client manager (lazy load)."""
        if self._mcp_client is None:
            from modules.mcp.client_manager import get_mcp_client_manager
            self._mcp_client = get_mcp_client_manager()
        return self._mcp_client

    async def _lookup_server_id(self) -> Optional[int]:
        """Look up the MCP server instance ID by name."""
        if self._server_id is not None:
            return self._server_id

        try:
            from modules.database import SessionLocal
            from modules.models import MCPServerInstance, MCPServerDefinition

            db = SessionLocal()
            try:
                instance = (
                    db.query(MCPServerInstance)
                    .join(MCPServerDefinition)
                    .filter(
                        MCPServerDefinition.name == self.mcp_server_name,
                        MCPServerInstance.ecosystem_id == self.ecosystem_id,
                        MCPServerInstance.enabled == True
                    )
                    .first()
                )
                if instance:
                    self._server_id = instance.id
                    logger.debug(
                        f"Found MCP server instance: {self.mcp_server_name} -> ID {self._server_id}"
                    )
                    return self._server_id
                else:
                    logger.warning(
                        f"No enabled MCP server instance found for: {self.mcp_server_name} "
                        f"in ecosystem {self.ecosystem_id}"
                    )
                    return None
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error looking up MCP server: {e}")
            return None

    async def _read_resource(self, uri: str) -> Any:
        """
        Read a resource from the DaVinci Resolve MCP server.

        Args:
            uri: Resource URI (e.g., "resolve://current-project")

        Returns:
            Resource content (parsed if possible).
        """
        server_id = await self._lookup_server_id()
        if not server_id:
            raise ConnectionError(
                f"No MCP server instance found for: {self.mcp_server_name}"
            )

        client = await self._get_mcp_client()

        try:
            result = await client.read_resource(
                server_id=server_id,
                uri=uri
            )

            # Parse the resource result
            if isinstance(result, dict):
                content = result.get("contents", []) or result.get("content", [])
                if content and isinstance(content, list):
                    for item in content:
                        if isinstance(item, dict):
                            text = item.get("text", "")
                            if text:
                                # Try to parse as JSON
                                import json
                                try:
                                    return json.loads(text)
                                except json.JSONDecodeError:
                                    return text
                        elif isinstance(item, str):
                            import json
                            try:
                                return json.loads(item)
                            except json.JSONDecodeError:
                                return item
                elif isinstance(content, str):
                    import json
                    try:
                        return json.loads(content)
                    except json.JSONDecodeError:
                        return content

            return result

        except Exception as e:
            logger.error(f"Failed to read DaVinci resource {uri}: {e}")
            raise RuntimeError(f"Failed to read resource: {e}") from e

    async def _call(
        self,
        tool: str,
        args: Optional[Dict] = None,
        timeout: int = 30
    ) -> Dict[str, Any]:
        """
        Call DaVinci Resolve MCP server via platform's MCP client manager.

        The client manager handles transport (stdio/SSE/HTTP) automatically
        based on the server's connection_config.

        Args:
            tool: Tool name.
            args: Tool arguments.
            timeout: Timeout in seconds.

        Returns:
            Tool result.

        Raises:
            ConnectionError: If not connected.
            RuntimeError: If tool call fails.
        """
        if not self._connected:
            raise ConnectionError("Not connected to DaVinci Resolve")

        server_id = await self._lookup_server_id()
        if not server_id:
            raise ConnectionError(
                f"No MCP server instance found for: {self.mcp_server_name}"
            )

        client = await self._get_mcp_client()

        try:
            result = await client.call_tool(
                server_id=server_id,
                tool_name=tool,
                arguments=args or {},
                ecosystem_id=self.ecosystem_id
            )
            return result
        except Exception as e:
            logger.error(f"DaVinci MCP call failed: {tool} - {e}")
            raise RuntimeError(f"DaVinci Resolve operation failed: {e}") from e

    # === Connection ===

    async def connect(self) -> bool:
        """Connect to DaVinci Resolve via MCP server."""
        try:
            # First ensure we can find the server
            server_id = await self._lookup_server_id()
            if not server_id:
                logger.error(
                    f"Cannot connect: no MCP server instance found for {self.mcp_server_name}"
                )
                return False

            client = await self._get_mcp_client()

            # Check if server is available and Resolve is running by reading the version resource
            # The samuelgursky/davinci-resolve-mcp server exposes resolve://version
            result = await client.read_resource(
                server_id=server_id,
                uri="resolve://version"
            )

            # Parse the resource result
            version_text = None
            if isinstance(result, dict):
                # The resource returns version string directly or an error
                content = result.get("contents", []) or result.get("content", [])
                if content and isinstance(content, list):
                    for item in content:
                        if isinstance(item, dict):
                            text = item.get("text", "")
                            if text:
                                version_text = text
                                break
                        elif isinstance(item, str):
                            version_text = item
                            break
                elif isinstance(content, str):
                    version_text = content
            elif isinstance(result, str):
                version_text = result

            # Check if we got a valid version (not an error message)
            if version_text and not version_text.startswith("Error:"):
                self._connected = True
                self._resolve_version = version_text
                logger.info(
                    f"Connected to DaVinci Resolve: {self._resolve_version}"
                )
                return True
            else:
                logger.warning(
                    f"DaVinci Resolve not running or not connected: {version_text or result}"
                )
                return False

        except Exception as e:
            logger.error(f"Failed to connect to DaVinci Resolve: {e}")
            self._connected = False
            return False

    async def disconnect(self) -> None:
        """Disconnect from DaVinci Resolve."""
        self._connected = False
        self._mcp_client = None
        self._server_id = None
        logger.info("Disconnected from DaVinci Resolve")

    async def get_provider_info(self) -> ProviderInfo:
        """Get DaVinci Resolve provider information."""
        current_project = None
        if self._connected:
            try:
                # Use resource instead of tool
                project = await self.get_current_project()
                if project:
                    current_project = project.name
            except Exception:
                pass

        return ProviderInfo(
            name="davinci_resolve",
            display_name="DaVinci Resolve",
            version=self._resolve_version or "unknown",
            capabilities=self._capabilities,
            connection_type="mcp",
            platform="local",
            is_connected=self._connected,
            current_project=current_project,
            metadata={
                "mcp_server": self.mcp_server_name,
                "supports_studio_features": True,
            }
        )

    # === Project Management ===

    async def list_projects(self) -> List[Project]:
        """List available DaVinci Resolve projects."""
        # Use resource instead of tool
        result = await self._read_resource("resolve://projects")

        projects = []

        # Resource returns a list of project names
        if isinstance(result, list):
            for i, name in enumerate(result):
                if name and not name.startswith("Error:"):
                    projects.append(Project(
                        id=str(i + 1),
                        name=name,
                        frame_rate=24.0,  # Default, actual rate unknown without opening
                        resolution=(1920, 1080),  # Default
                    ))
        elif isinstance(result, dict):
            # Fallback for dict format
            for p in result.get("projects", []):
                projects.append(Project(
                    id=str(p.get("index", p.get("name"))),
                    name=p.get("name", "Untitled"),
                    frame_rate=p.get("frame_rate", 24.0),
                    resolution=(
                        p.get("width", 1920),
                        p.get("height", 1080)
                    ),
                ))

        return projects

    async def get_current_project(self) -> Optional[Project]:
        """Get currently open project."""
        # Use resource instead of tool
        result = await self._read_resource("resolve://current-project")

        # Resource returns just the project name string
        if isinstance(result, str):
            if result.startswith("Error:") or result == "No project currently open":
                return None
            return Project(
                id=result,
                name=result,
                frame_rate=24.0,  # Default, need project settings for actual
                resolution=(1920, 1080),  # Default
            )
        elif isinstance(result, dict):
            if not result.get("name") and "error" not in result:
                return None
            if "error" in result:
                return None
            return Project(
                id=result.get("name"),
                name=result.get("name"),
                frame_rate=result.get("frame_rate", 24.0),
                resolution=(
                    result.get("width", 1920),
                    result.get("height", 1080)
                ),
                timeline_count=result.get("timeline_count", 0),
            )

        return None

    async def open_project(self, name: str) -> Project:
        """Open a DaVinci Resolve project by name."""
        # samuelgursky server uses "open_project" not "load_project"
        result = await self._call("open_project", {"name": name})

        # Result is a string message
        if isinstance(result, str):
            if result.startswith("Error:") or result.startswith("Failed"):
                raise ValueError(f"Failed to open project: {result}")
        elif isinstance(result, dict) and not result.get("success", True):
            raise ValueError(f"Failed to open project: {result.get('error', name)}")

        return await self.get_current_project()

    async def create_project(
        self,
        name: str,
        frame_rate: float = 24.0,
        resolution: tuple = (1920, 1080),
        color_space: Optional[str] = None,
    ) -> Project:
        """Create a new DaVinci Resolve project."""
        args = {"name": name}

        # DaVinci project settings via API
        if frame_rate:
            args["frame_rate"] = frame_rate
        if resolution:
            args["width"] = resolution[0]
            args["height"] = resolution[1]

        result = await self._call("create_project", args)

        if not result.get("success", True):
            raise RuntimeError(f"Failed to create project: {result.get('error')}")

        return await self.get_current_project()

    async def save_project(self) -> bool:
        """Save current DaVinci Resolve project."""
        result = await self._call("save_project", {})
        return result.get("success", True)

    # === Timeline Operations ===

    async def list_timelines(self) -> List[Timeline]:
        """List all timelines in current project."""
        result = await self._call("list_timelines", {})

        timelines = []
        for t in result.get("timelines", []):
            timelines.append(Timeline(
                id=str(t.get("index", t.get("name"))),
                name=t.get("name", "Untitled"),
                duration_frames=t.get("duration_frames", 0),
                duration_timecode=t.get("duration", "00:00:00:00"),
                frame_rate=t.get("frame_rate", 24.0),
                video_tracks=t.get("video_tracks", 1),
                audio_tracks=t.get("audio_tracks", 2),
            ))
        return timelines

    async def get_current_timeline(self) -> Optional[Timeline]:
        """Get active timeline."""
        result = await self._call("get_current_timeline", {})

        if not result.get("name"):
            return None

        return Timeline(
            id=result.get("name"),
            name=result.get("name"),
            duration_frames=result.get("duration_frames", 0),
            duration_timecode=result.get("duration", "00:00:00:00"),
            frame_rate=result.get("frame_rate", 24.0),
            video_tracks=result.get("video_tracks", 1),
            audio_tracks=result.get("audio_tracks", 2),
            start_timecode=result.get("start_timecode", "00:00:00:00"),
        )

    async def create_timeline(
        self,
        name: str,
        video_tracks: int = 1,
        audio_tracks: int = 2,
        frame_rate: Optional[float] = None,
        resolution: Optional[tuple] = None,
    ) -> Timeline:
        """Create a new timeline."""
        args = {"name": name}

        result = await self._call("create_empty_timeline", args)

        if not result.get("success", True):
            raise RuntimeError(f"Failed to create timeline: {result.get('error')}")

        # Add tracks if needed
        for _ in range(video_tracks - 1):
            await self._call("add_track", {"track_type": "video"})
        for _ in range(audio_tracks - 2):  # DaVinci creates 2 audio tracks by default
            await self._call("add_track", {"track_type": "audio"})

        return await self.get_current_timeline()

    async def set_current_timeline(self, timeline_id: str) -> bool:
        """Switch to a timeline by index or name."""
        # Try by index first
        try:
            index = int(timeline_id)
            result = await self._call("set_current_timeline", {"index": index})
        except ValueError:
            # Try by name
            result = await self._call(
                "set_current_timeline_by_name",
                {"name": timeline_id}
            )

        return result.get("success", True)

    async def duplicate_timeline(
        self,
        timeline_id: str,
        new_name: str
    ) -> Timeline:
        """Duplicate a timeline."""
        try:
            index = int(timeline_id)
        except ValueError:
            # Find index by name
            timelines = await self.list_timelines()
            index = next(
                (i for i, t in enumerate(timelines, 1) if t.name == timeline_id),
                1
            )

        result = await self._call("duplicate_timeline", {
            "index": index,
            "name": new_name
        })

        if not result.get("success", True):
            raise RuntimeError(f"Failed to duplicate timeline: {result.get('error')}")

        # Switch to and return the new timeline
        await self.set_current_timeline(new_name)
        return await self.get_current_timeline()

    # === Media Management ===

    async def import_media(
        self,
        file_paths: List[str],
        folder: Optional[str] = None
    ) -> List[MediaItem]:
        """Import media files to media pool."""
        result = await self._call("import_media", {"file_paths": file_paths})

        media_items = []
        for item in result.get("imported", []):
            media_items.append(MediaItem(
                id=str(item.get("index", item.get("name"))),
                name=item.get("name", "Unknown"),
                file_path=item.get("path", ""),
                media_type=item.get("type", "video"),
                duration_frames=item.get("duration_frames"),
                frame_rate=item.get("frame_rate"),
                resolution=(
                    item.get("width"),
                    item.get("height")
                ) if item.get("width") else None,
            ))
        return media_items

    async def list_media(
        self,
        folder: Optional[str] = None
    ) -> List[MediaItem]:
        """List media in media pool."""
        result = await self._call("list_media_pool_clips", {})

        media_items = []
        for item in result.get("clips", []):
            media_items.append(MediaItem(
                id=str(item.get("index", item.get("name"))),
                name=item.get("name", "Unknown"),
                file_path=item.get("path", ""),
                media_type=item.get("type", "video"),
                duration_frames=item.get("duration_frames"),
            ))
        return media_items

    # === Clip Operations ===

    async def get_clips(
        self,
        timeline_id: Optional[str] = None,
        track_type: Optional[TrackType] = None,
        track_index: Optional[int] = None
    ) -> List[Clip]:
        """Get clips from timeline."""
        args = {}
        if track_type:
            args["track_type"] = track_type.value
        if track_index:
            args["track_index"] = track_index

        result = await self._call("get_timeline_items", args)

        clips = []
        for item in result.get("items", []):
            clips.append(Clip(
                id=str(item.get("index", "")),
                name=item.get("name", "Clip"),
                track_type=TrackType(item.get("track_type", "video")),
                track_index=item.get("track_index", 1),
                start_frame=item.get("start_frame", 0),
                end_frame=item.get("end_frame", 0),
                duration_frames=item.get("duration", 0),
                source_path=item.get("source_path"),
            ))
        return clips

    async def add_clip_to_timeline(
        self,
        media_id: str,
        track_index: int,
        start_frame: int,
        track_type: TrackType = TrackType.VIDEO,
        duration_frames: Optional[int] = None,
    ) -> Clip:
        """Add a clip to timeline."""
        args = {
            "clip_indices": [int(media_id)],
            "track_index": track_index,
            "start_frame": start_frame,
        }

        result = await self._call("append_clips_to_timeline", args)

        if not result.get("success", True):
            raise RuntimeError(f"Failed to add clip: {result.get('error')}")

        # Return basic clip info
        return Clip(
            id=media_id,
            name=result.get("clip_name", "Clip"),
            track_type=track_type,
            track_index=track_index,
            start_frame=start_frame,
            end_frame=start_frame + (duration_frames or 0),
        )

    async def remove_clip(self, clip_id: str) -> bool:
        """Remove clip from timeline."""
        result = await self._call("delete_clips", {"clip_indices": [int(clip_id)]})
        return result.get("success", True)

    # === Color Correction ===

    async def apply_color_correction(
        self,
        clip_id: str,
        correction: ColorCorrection
    ) -> bool:
        """
        Apply color correction to clip.

        Maps generic ColorCorrection to DaVinci's node-based system.
        Creates/updates a primary correction node.
        """
        # Map generic values to DaVinci parameters
        davinci_params = {}

        # Basic primaries
        if correction.exposure != 0:
            davinci_params["exposure"] = correction.exposure
        if correction.contrast != 0:
            davinci_params["contrast"] = 1 + (correction.contrast / 100)
        if correction.saturation != 1.0:
            davinci_params["saturation"] = correction.saturation
        if correction.temperature != 0:
            davinci_params["colorTemp"] = correction.temperature
        if correction.tint != 0:
            davinci_params["tint"] = correction.tint

        # Lift/Gamma/Gain (color wheels)
        if correction.lift:
            davinci_params["lift"] = {
                "red": correction.lift[0],
                "green": correction.lift[1],
                "blue": correction.lift[2],
            }
        if correction.gamma:
            davinci_params["gamma"] = {
                "red": correction.gamma[0],
                "green": correction.gamma[1],
                "blue": correction.gamma[2],
            }
        if correction.gain:
            davinci_params["gain"] = {
                "red": correction.gain[0],
                "green": correction.gain[1],
                "blue": correction.gain[2],
            }

        # Add a correction node (or use existing)
        await self._call("add_color_node", {"clip_id": clip_id})

        # Set node parameters
        result = await self._call("set_node_parameters", {
            "clip_id": clip_id,
            "node_index": -1,  # Last node
            "parameters": davinci_params
        })

        return result.get("success", True)

    async def get_color_correction(
        self,
        clip_id: str
    ) -> Optional[ColorCorrection]:
        """Get current color correction on clip."""
        result = await self._call("get_color_nodes", {"clip_id": clip_id})

        nodes = result.get("nodes", [])
        if not nodes:
            return None

        # Get parameters from first/primary node
        primary = nodes[0] if nodes else {}
        params = primary.get("parameters", {})

        return ColorCorrection(
            exposure=params.get("exposure", 0.0),
            contrast=(params.get("contrast", 1.0) - 1) * 100,
            saturation=params.get("saturation", 1.0),
            temperature=params.get("colorTemp", 0.0),
            tint=params.get("tint", 0.0),
        )

    async def copy_color_correction(
        self,
        source_clip_id: str,
        target_clip_ids: List[str]
    ) -> int:
        """Copy color grade from source to target clips."""
        # Save still from source
        await self._call("save_still", {"clip_id": source_clip_id})

        # Apply to targets
        count = 0
        for target_id in target_clip_ids:
            try:
                result = await self._call("apply_still", {
                    "clip_id": target_id,
                    "still_index": -1  # Most recent
                })
                if result.get("success", True):
                    count += 1
            except Exception as e:
                logger.warning(f"Failed to copy grade to {target_id}: {e}")

        return count

    # === Markers ===

    async def add_marker(
        self,
        timecode: str,
        name: str,
        color: str = "blue",
        note: Optional[str] = None,
        duration_frames: int = 1
    ) -> Marker:
        """Add marker to timeline."""
        result = await self._call("add_marker", {
            "timecode": timecode,
            "color": color,
            "name": name,
            "note": note or "",
            "duration": duration_frames,
        })

        return Marker(
            id=result.get("marker_id", timecode),
            timecode=timecode,
            frame=result.get("frame", 0),
            name=name,
            color=color,
            note=note,
            duration_frames=duration_frames,
        )

    async def get_markers(
        self,
        timeline_id: Optional[str] = None
    ) -> List[Marker]:
        """Get all markers from timeline."""
        result = await self._call("get_markers", {})

        markers = []
        for m in result.get("markers", []):
            markers.append(Marker(
                id=str(m.get("id", m.get("timecode"))),
                timecode=m.get("timecode", "00:00:00:00"),
                frame=m.get("frame", 0),
                name=m.get("name", ""),
                color=m.get("color", "blue"),
                note=m.get("note"),
                duration_frames=m.get("duration", 1),
            ))
        return markers

    async def delete_marker(self, marker_id: str) -> bool:
        """Delete a marker."""
        result = await self._call("delete_marker", {"marker_id": marker_id})
        return result.get("success", True)

    # === Playback ===

    async def get_playhead_position(self) -> str:
        """Get current playhead timecode."""
        result = await self._call("get_playhead_position", {})
        return result.get("timecode", "00:00:00:00")

    async def set_playhead_position(self, timecode: str) -> bool:
        """Set playhead position."""
        result = await self._call("set_playhead_position", {"timecode": timecode})
        return result.get("success", True)

    async def play(self) -> bool:
        """Start playback."""
        result = await self._call("start_playback", {})
        return result.get("success", True)

    async def stop(self) -> bool:
        """Stop playback."""
        result = await self._call("stop_playback", {})
        return result.get("success", True)

    # === Rendering ===

    async def list_render_presets(self) -> List[Dict]:
        """List available render presets."""
        result = await self._call("get_render_presets", {})
        return result.get("presets", [])

    async def create_render_job(
        self,
        settings: RenderSettings,
        timeline_id: Optional[str] = None
    ) -> RenderJob:
        """Create a render job."""
        # Map generic settings to DaVinci render settings
        args = {
            "preset": self._map_to_davinci_preset(settings),
            "output_path": settings.output_path,
        }
        if settings.filename:
            args["filename"] = settings.filename

        result = await self._call("create_render_job", args)

        return RenderJob(
            id=result.get("job_id", "1"),
            status=RenderStatus.QUEUED,
            progress=0.0,
            output_path=settings.output_path,
            settings=settings,
        )

    async def start_render(self) -> bool:
        """Start render queue."""
        result = await self._call("start_render", {})
        return result.get("success", True)

    async def get_render_status(
        self,
        job_id: Optional[str] = None
    ) -> Optional[RenderJob]:
        """Get render progress."""
        result = await self._call("get_render_status", {})

        if not result.get("rendering") and not result.get("completed"):
            return None

        status = RenderStatus.RENDERING
        if result.get("completed"):
            status = RenderStatus.COMPLETED
        elif result.get("failed"):
            status = RenderStatus.FAILED

        return RenderJob(
            id=result.get("job_id", "1"),
            status=status,
            progress=result.get("progress", 0.0),
            output_path=result.get("output_path", ""),
            error=result.get("error"),
        )

    async def cancel_render(self, job_id: Optional[str] = None) -> bool:
        """Cancel render job."""
        result = await self._call("cancel_render", {})
        return result.get("success", True)

    # === AI Features (Neural Engine) ===

    async def detect_scenes(
        self,
        media_id: str,
        threshold: float = 0.5
    ) -> List[Dict]:
        """AI scene cut detection."""
        result = await self._call("detect_scene_cuts", {
            "clip_id": media_id,
            "threshold": threshold
        })
        return result.get("cuts", [])

    async def smart_reframe(
        self,
        clip_id: str,
        target_aspect: str
    ) -> bool:
        """AI smart reframe."""
        # DaVinci's Smart Reframe via scripting
        result = await self._call("execute_python", {
            "code": f"""
clip = resolve.GetProjectManager().GetCurrentProject().GetCurrentTimeline().GetItemListInTrack('video', 1)[{clip_id}]
clip.SmartReframe('{target_aspect}')
"""
        })
        return result.get("success", True)

    async def isolate_voice(
        self,
        clip_id: str,
        strength: float = 1.0
    ) -> bool:
        """AI voice isolation."""
        result = await self._call("execute_python", {
            "code": f"""
# Voice Isolation is applied in Fairlight
# This requires navigating to the clip and applying the effect
clip = resolve.GetProjectManager().GetCurrentProject().GetCurrentTimeline().GetItemListInTrack('audio', 1)[{clip_id}]
# Apply voice isolation effect
clip.SetProperty('VoiceIsolation', {strength})
"""
        })
        return result.get("success", True)

    # === Navigation ===

    async def open_page(self, page: str) -> bool:
        """Switch to a DaVinci Resolve page."""
        page_map = {
            "media": "media",
            "cut": "cut",
            "edit": "edit",
            "fusion": "fusion",
            "color": "color",
            "fairlight": "fairlight",
            "audio": "fairlight",
            "deliver": "deliver",
            "export": "deliver",
        }
        davinci_page = page_map.get(page.lower(), page)
        # samuelgursky server uses "switch_page" not "open_page"
        result = await self._call("switch_page", {"page": davinci_page})

        # Result is a string message
        if isinstance(result, str):
            return not result.startswith("Error:")
        return result.get("success", True)

    # === Scripting ===

    async def execute_script(
        self,
        script: str,
        language: str = "python"
    ) -> Dict:
        """Execute Python or Lua script in DaVinci Resolve."""
        tool = "execute_python" if language == "python" else "execute_lua"
        result = await self._call(tool, {"code": script})
        return result

    # === Helper Methods ===

    def _map_to_davinci_preset(self, settings: RenderSettings) -> str:
        """Map generic render settings to DaVinci preset name."""
        # Common preset mappings
        if settings.codec == "h264" and settings.resolution == (1920, 1080):
            return "YouTube - 1080p"
        elif settings.codec == "h265" and settings.resolution == (3840, 2160):
            return "YouTube - 2160p 4K"
        elif settings.codec.startswith("prores"):
            if "4444" in settings.codec:
                return "ProRes 4444"
            elif "422_hq" in settings.codec:
                return "ProRes 422 HQ"
            else:
                return "ProRes 422"
        elif settings.format == "mp4":
            return "H.264 Master"
        else:
            return "Custom"
