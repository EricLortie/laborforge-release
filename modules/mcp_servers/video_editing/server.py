"""
Video Editing MCP Server

Exposes video editing capabilities to AI agents via MCP protocol.
Provider-agnostic - works with any configured video editing software.
"""

import logging
from typing import Dict, Any, Optional, List

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class VideoEditingServer(BaseMCPServer):
    """
    Video Editing MCP Server implementation.

    Provides provider-agnostic video editing tools for AI agents.
    Currently supports DaVinci Resolve via external MCP server.
    Future: Premiere Pro, Final Cut Pro, cloud editors.

    Tool categories:
    - Connection & Status
    - Project Management
    - Timeline Operations
    - Color Correction
    - Workflow Templates
    - Rendering
    """

    SERVER_NAME = "video-editing-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Professional video editing via DaVinci Resolve and other NLEs"

    async def _get_provider(self, ecosystem_id: Optional[int]):
        """Get the configured video editing provider for an ecosystem."""
        if not ecosystem_id:
            raise ValueError("ecosystem_id required")

        from modules.database import SessionLocal
        from modules.services.video_editing_service import VideoEditingService

        db = SessionLocal()
        try:
            service = VideoEditingService(db, ecosystem_id)
            provider = await service.get_provider()
            return db, provider
        except Exception:
            db.close()
            raise

    @staticmethod
    async def _call_provider_tool(provider, tool_name: str, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Call a provider-native tool when the abstraction layer does not expose it yet."""
        handler = getattr(provider, "_call", None)
        if not callable(handler):
            raise NotImplementedError(f"Provider does not expose native tool {tool_name}")
        result = await handler(tool_name, args or {})
        return result if isinstance(result, dict) else {"result": result}

    # === Connection & Status ===

    @mcp_tool(
        name="video_editing_status",
        title="Check Video Editing Status",
        description="""Check if video editing software is running and connected.

Returns connection status, provider info, capabilities, and current project.
Use this before starting any editing operations.""",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _video_editing_status(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Check video editing connection status."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}

        from modules.database import SessionLocal
        from modules.services.video_editing_service import VideoEditingService

        db = SessionLocal()
        try:
            service = VideoEditingService(db, ecosystem_id, agent_id=agent_id)
            status = await service.get_connection_status()

            # Also get available features
            if status.get("connected"):
                features = await service.get_available_features()
                status["features"] = features

            return status
        except Exception as e:
            logger.error(f"Video editing status check failed: {e}")
            return {"connected": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="video_editing_features",
        title="Get Available Features",
        description="Get list of available video editing features based on current provider.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _video_editing_features(
        self,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Get available video editing features."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}

        from modules.database import SessionLocal
        from modules.services.video_editing_service import VideoEditingService

        db = SessionLocal()
        try:
            service = VideoEditingService(db, ecosystem_id)
            features = await service.get_available_features()
            return {"status": "success", "features": features}
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # === Project Management ===

    @mcp_tool(
        name="list_video_projects",
        title="List Video Projects",
        description="List all available video editing projects.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_projects(
        self,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """List available video editing projects."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}

        from modules.database import SessionLocal
        from modules.services.video_editing_service import VideoEditingService

        db = SessionLocal()
        try:
            service = VideoEditingService(db, ecosystem_id)
            provider = await service.get_provider()
            projects = await provider.list_projects()

            return {
                "status": "success",
                "projects": [
                    {
                        "id": p.id,
                        "name": p.name,
                        "frame_rate": p.frame_rate,
                        "resolution": p.resolution,
                    }
                    for p in projects
                ],
                "count": len(projects),
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="open_video_project",
        title="Open Video Project",
        description="Open a video editing project by name.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _open_project(
        self,
        project_name: str,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Open a video editing project."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}
        if not project_name:
            return {"status": "error", "error": "project_name required"}

        from modules.database import SessionLocal
        from modules.services.video_editing_service import VideoEditingService

        db = SessionLocal()
        try:
            service = VideoEditingService(db, ecosystem_id)
            provider = await service.get_provider()
            project = await provider.open_project(project_name)

            return {
                "status": "success",
                "project": {
                    "name": project.name,
                    "frame_rate": project.frame_rate,
                    "resolution": project.resolution,
                    "timeline_count": project.timeline_count,
                },
            }
        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_current_project",
        title="Get Current Project",
        description="Get information about the currently open project.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_current_project(
        self,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Get current project info."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}

        from modules.database import SessionLocal
        from modules.services.video_editing_service import VideoEditingService

        db = SessionLocal()
        try:
            service = VideoEditingService(db, ecosystem_id)
            provider = await service.get_provider()
            project = await provider.get_current_project()

            if not project:
                return {"status": "success", "project": None, "message": "No project open"}

            return {
                "status": "success",
                "project": {
                    "name": project.name,
                    "frame_rate": project.frame_rate,
                    "resolution": project.resolution,
                    "timeline_count": project.timeline_count,
                },
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="save_video_project",
        title="Save Video Project",
        description="Save the current video editing project.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _save_project(
        self,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Save current project."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}

        from modules.database import SessionLocal
        from modules.services.video_editing_service import VideoEditingService

        db = SessionLocal()
        try:
            service = VideoEditingService(db, ecosystem_id)
            provider = await service.get_provider()
            success = await provider.save_project()

            return {
                "status": "success" if success else "error",
                "message": "Project saved" if success else "Failed to save",
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # === Timeline Operations ===

    @mcp_tool(
        name="list_timelines",
        title="List Timelines",
        description="List all timelines in the current project.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_timelines(
        self,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """List timelines in current project."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}

        from modules.database import SessionLocal
        from modules.services.video_editing_service import VideoEditingService

        db = SessionLocal()
        try:
            service = VideoEditingService(db, ecosystem_id)
            provider = await service.get_provider()
            timelines = await provider.list_timelines()

            return {
                "status": "success",
                "timelines": [
                    {
                        "id": t.id,
                        "name": t.name,
                        "duration": t.duration_timecode,
                        "video_tracks": t.video_tracks,
                        "audio_tracks": t.audio_tracks,
                    }
                    for t in timelines
                ],
                "count": len(timelines),
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="create_timeline",
        title="Create Timeline",
        description="Create a new timeline in the current project.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _create_timeline(
        self,
        name: str,
        video_tracks: int = 1,
        audio_tracks: int = 2,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Create a new timeline."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}
        if not name:
            return {"status": "error", "error": "name required"}

        from modules.database import SessionLocal
        from modules.services.video_editing_service import VideoEditingService

        db = SessionLocal()
        try:
            service = VideoEditingService(db, ecosystem_id)
            provider = await service.get_provider()
            timeline = await provider.create_timeline(
                name,
                video_tracks=video_tracks,
                audio_tracks=audio_tracks
            )

            return {
                "status": "success",
                "timeline": {
                    "id": timeline.id,
                    "name": timeline.name,
                    "video_tracks": timeline.video_tracks,
                    "audio_tracks": timeline.audio_tracks,
                },
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="duplicate_timeline",
        title="Duplicate Timeline",
        description="Duplicate an existing timeline with a new name.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _duplicate_timeline(
        self,
        timeline_id: str,
        new_name: str,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Duplicate a timeline."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}
        if not timeline_id or not new_name:
            return {"status": "error", "error": "timeline_id and new_name required"}

        from modules.database import SessionLocal
        from modules.services.video_editing_service import VideoEditingService

        db = SessionLocal()
        try:
            service = VideoEditingService(db, ecosystem_id)
            provider = await service.get_provider()
            timeline = await provider.duplicate_timeline(timeline_id, new_name)

            return {
                "status": "success",
                "timeline": {
                    "id": timeline.id,
                    "name": timeline.name,
                },
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # === Color Correction ===

    @mcp_tool(
        name="apply_color_correction",
        title="Apply Color Correction",
        description="""Apply color correction to clips.

Parameters:
- clip_ids: List of clip IDs to color correct
- exposure: -4.0 to +4.0 stops
- contrast: -100 to +100
- saturation: 0.0 to 2.0 (1.0 = neutral)
- temperature: -100 to +100 (warm/cool)
- tint: -100 to +100 (green/magenta)
- shadows: -100 to +100
- highlights: -100 to +100""",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _apply_color_correction(
        self,
        clip_ids: List[str],
        exposure: float = 0.0,
        contrast: float = 0.0,
        saturation: float = 1.0,
        temperature: float = 0.0,
        tint: float = 0.0,
        shadows: float = 0.0,
        highlights: float = 0.0,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Apply color correction to clips."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}
        if not clip_ids:
            return {"status": "error", "error": "clip_ids required"}

        from modules.database import SessionLocal
        from modules.services.video_editing_service import VideoEditingService

        db = SessionLocal()
        try:
            service = VideoEditingService(db, ecosystem_id)
            result = await service.apply_color_correction(
                clip_ids,
                {
                    "exposure": exposure,
                    "contrast": contrast,
                    "saturation": saturation,
                    "temperature": temperature,
                    "tint": tint,
                    "shadows": shadows,
                    "highlights": highlights,
                }
            )
            return result
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="copy_color_grade",
        title="Copy Color Grade",
        description="Copy color grade from a reference clip to other clips.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _copy_color_grade(
        self,
        reference_clip_id: str,
        target_clip_ids: List[str],
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Copy color grade between clips."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}
        if not reference_clip_id or not target_clip_ids:
            return {"status": "error", "error": "reference_clip_id and target_clip_ids required"}

        from modules.database import SessionLocal
        from modules.services.video_editing_service import VideoEditingService

        db = SessionLocal()
        try:
            service = VideoEditingService(db, ecosystem_id)
            provider = await service.get_provider()
            count = await provider.copy_color_correction(reference_clip_id, target_clip_ids)

            return {
                "status": "success",
                "clips_matched": count,
                "total_targets": len(target_clip_ids),
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # === Workflow Templates ===

    @mcp_tool(
        name="run_editing_workflow",
        title="Run Editing Workflow",
        description="""Execute a predefined editing workflow.

Available workflows:
- social_reformat: Convert timeline to vertical (9:16) or square (1:1) for social media
  - Uses AI smart reframe if available, falls back to manual crop markers
  - params: {aspect_ratio: "9:16" | "1:1" | "4:5"}

- color_match: Match color across clips to a reference
  - params: {reference_clip: "clip_id", target_clips: ["id1", "id2"]}

- rough_cut: Create rough assembly from markers of a specific color
  - params: {marker_color: "green", timeline_name: "Rough Cut"}

- export_variants: Queue multiple render versions
  - params: {variants: ["1080p", "4k", "prores"], output_dir: "/path"}""",
        estimated_duration=DurationEstimate.SLOW,
    )
    async def _run_workflow(
        self,
        workflow_type: str,
        timeline: Optional[str] = None,
        aspect_ratio: Optional[str] = None,
        reference_clip: Optional[str] = None,
        target_clips: Optional[List[str]] = None,
        marker_color: Optional[str] = None,
        timeline_name: Optional[str] = None,
        variants: Optional[List[str]] = None,
        output_dir: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Execute an editing workflow."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}
        if not workflow_type:
            return {"status": "error", "error": "workflow_type required"}

        from modules.database import SessionLocal
        from modules.services.video_editing_service import VideoEditingService

        # Build params from arguments
        params = {
            "timeline": timeline,
            "aspect_ratio": aspect_ratio or "9:16",
            "reference_clip": reference_clip,
            "target_clips": target_clips,
            "marker_color": marker_color or "green",
            "timeline_name": timeline_name,
            "variants": variants or ["1080p"],
            "output_dir": output_dir or "/tmp",
        }

        db = SessionLocal()
        try:
            service = VideoEditingService(db, ecosystem_id)
            result = await service.execute_workflow(workflow_type, params)
            return result
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # === Rendering ===

    @mcp_tool(
        name="start_video_render",
        title="Start Video Render",
        description="""Start rendering the current timeline.

Optionally specify a preset and output path, or render with existing queue settings.""",
        estimated_duration=DurationEstimate.SLOW,
    )
    async def _start_render(
        self,
        preset: Optional[str] = None,
        output_path: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Start a render job."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}

        from modules.database import SessionLocal
        from modules.services.video_editing_service import VideoEditingService

        db = SessionLocal()
        try:
            service = VideoEditingService(db, ecosystem_id)
            result = await service.start_render(preset, output_path)
            return result
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_render_progress",
        title="Get Render Progress",
        description="Check the progress of the current render job.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_render_progress(
        self,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Get render job status."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}

        from modules.database import SessionLocal
        from modules.services.video_editing_service import VideoEditingService

        db = SessionLocal()
        try:
            service = VideoEditingService(db, ecosystem_id)
            result = await service.get_render_progress()
            return result
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # === Markers ===

    @mcp_tool(
        name="add_timeline_marker",
        title="Add Timeline Marker",
        description="Add a marker to the timeline at a specific timecode.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _add_marker(
        self,
        timecode: str,
        name: str,
        color: str = "blue",
        note: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Add a marker to timeline."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}
        if not timecode or not name:
            return {"status": "error", "error": "timecode and name required"}

        from modules.database import SessionLocal
        from modules.services.video_editing_service import VideoEditingService

        db = SessionLocal()
        try:
            service = VideoEditingService(db, ecosystem_id)
            provider = await service.get_provider()
            marker = await provider.add_marker(timecode, name, color, note)

            return {
                "status": "success",
                "marker": {
                    "id": marker.id,
                    "timecode": marker.timecode,
                    "name": marker.name,
                    "color": marker.color,
                },
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_timeline_markers",
        title="Get Timeline Markers",
        description="Get all markers from the current timeline.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_markers(
        self,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Get markers from timeline."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required"}

        from modules.database import SessionLocal
        from modules.services.video_editing_service import VideoEditingService

        db = SessionLocal()
        try:
            service = VideoEditingService(db, ecosystem_id)
            provider = await service.get_provider()
            markers = await provider.get_markers()

            return {
                "status": "success",
                "markers": [
                    {
                        "id": m.id,
                        "timecode": m.timecode,
                        "name": m.name,
                        "color": m.color,
                        "note": m.note,
                    }
                    for m in markers
                ],
                "count": len(markers),
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # === DaVinci Compatibility Layer ===

    @mcp_tool(
        name="switch_page",
        title="Switch Resolve Page",
        description="Switch the active DaVinci Resolve page.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _switch_page(
        self,
        page: str,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Switch active Resolve page via provider-native tool."""
        db = None
        try:
            db, provider = await self._get_provider(ecosystem_id)
            result = await self._call_provider_tool(provider, "switch_page", {"page": page})
            return {"status": "success", "result": result}
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            if db is not None:
                db.close()

    @mcp_tool(
        name="open_project",
        title="Open Project",
        description="Compatibility alias for opening a DaVinci Resolve project.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _open_project_alias(
        self,
        name: str,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Open a project using the legacy DaVinci tool name."""
        return await self._open_project(project_name=name, ecosystem_id=ecosystem_id, **kwargs)

    @mcp_tool(
        name="create_project",
        title="Create Project",
        description="Create a DaVinci Resolve project.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _create_project_alias(
        self,
        name: str,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Create a project via the DaVinci provider."""
        db = None
        try:
            db, provider = await self._get_provider(ecosystem_id)
            project = await provider.create_project(name)
            return {
                "status": "success",
                "project": {
                    "name": project.name,
                    "frame_rate": project.frame_rate,
                    "resolution": project.resolution,
                    "timeline_count": project.timeline_count,
                },
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            if db is not None:
                db.close()

    @mcp_tool(
        name="save_project",
        title="Save Project",
        description="Compatibility alias for saving the current project.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _save_project_alias(
        self,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Save the current project using the legacy tool name."""
        return await self._save_project(ecosystem_id=ecosystem_id, **kwargs)

    @mcp_tool(
        name="set_current_timeline",
        title="Set Current Timeline",
        description="Switch to a specific DaVinci Resolve timeline.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _set_current_timeline_alias(
        self,
        timeline_id: str,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Switch current timeline."""
        db = None
        try:
            db, provider = await self._get_provider(ecosystem_id)
            success = await provider.set_current_timeline(timeline_id)
            return {"status": "success" if success else "error", "timeline_id": timeline_id}
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            if db is not None:
                db.close()

    @mcp_tool(
        name="import_media",
        title="Import Media",
        description="Import media files into the active DaVinci Resolve project.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _import_media_alias(
        self,
        file_paths: List[str],
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Import media files."""
        db = None
        try:
            db, provider = await self._get_provider(ecosystem_id)
            items = await provider.import_media(file_paths)
            return {
                "status": "success",
                "imported": [
                    {"id": item.id, "name": item.name, "file_path": item.file_path}
                    for item in items
                ],
                "count": len(items),
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            if db is not None:
                db.close()

    @mcp_tool(
        name="add_clip_to_timeline",
        title="Add Clip To Timeline",
        description="Add an imported media clip to the active timeline.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _add_clip_to_timeline_alias(
        self,
        clip_name: Optional[str] = None,
        media_id: Optional[str] = None,
        track_index: int = 1,
        start_frame: int = 0,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Append a media clip to the active timeline."""
        db = None
        try:
            db, provider = await self._get_provider(ecosystem_id)
            resolved_media_id = media_id
            if not resolved_media_id and clip_name:
                media_items = await provider.list_media()
                match = next((item for item in media_items if item.name == clip_name), None)
                if not match:
                    return {"status": "error", "error": f"Clip not found: {clip_name}"}
                resolved_media_id = match.id
            if not resolved_media_id:
                return {"status": "error", "error": "media_id or clip_name is required"}
            clip = await provider.add_clip_to_timeline(
                media_id=str(resolved_media_id),
                track_index=track_index,
                start_frame=start_frame,
            )
            return {
                "status": "success",
                "clip": {
                    "id": clip.id,
                    "name": clip.name,
                    "track_index": clip.track_index,
                    "start_frame": clip.start_frame,
                },
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            if db is not None:
                db.close()

    @mcp_tool(
        name="add_marker",
        title="Add Marker",
        description="Compatibility alias for adding a timeline marker.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _add_marker_alias(
        self,
        timecode: str,
        name: str = "",
        color: str = "blue",
        note: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Add a marker using the legacy DaVinci tool name."""
        marker_name = name or note or "Marker"
        return await self._add_marker(
            timecode=timecode,
            name=marker_name,
            color=color,
            note=note,
            ecosystem_id=ecosystem_id,
            **kwargs,
        )

    @mcp_tool(
        name="apply_lut",
        title="Apply LUT",
        description="Apply a LUT using the provider-native DaVinci tool.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _apply_lut_alias(
        self,
        lut_path: str,
        node_index: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Apply a LUT to the active clip/node."""
        db = None
        try:
            db, provider = await self._get_provider(ecosystem_id)
            result = await self._call_provider_tool(
                provider,
                "apply_lut",
                {"lut_path": lut_path, "node_index": node_index},
            )
            return {"status": "success", "result": result}
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            if db is not None:
                db.close()

    @mcp_tool(
        name="set_color_wheel_param",
        title="Set Color Wheel Param",
        description="Set a DaVinci Resolve color wheel parameter.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _set_color_wheel_param_alias(
        self,
        wheel: str,
        param: str,
        value: float,
        node_index: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Call the provider-native color wheel parameter tool."""
        db = None
        try:
            db, provider = await self._get_provider(ecosystem_id)
            result = await self._call_provider_tool(
                provider,
                "set_color_wheel_param",
                {"wheel": wheel, "param": param, "value": value, "node_index": node_index},
            )
            return {"status": "success", "result": result}
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            if db is not None:
                db.close()

    @mcp_tool(
        name="add_node",
        title="Add Color Node",
        description="Add a DaVinci Resolve color correction node.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _add_node_alias(
        self,
        node_type: Optional[str] = None,
        label: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Add a color node using the provider-native tool."""
        db = None
        try:
            db, provider = await self._get_provider(ecosystem_id)
            result = await self._call_provider_tool(
                provider,
                "add_node",
                {"node_type": node_type, "label": label},
            )
            return {"status": "success", "result": result}
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            if db is not None:
                db.close()

    @mcp_tool(
        name="copy_grade",
        title="Copy Grade",
        description="Compatibility alias for copying a color grade between clips.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _copy_grade_alias(
        self,
        source_clip_name: str,
        target_clip_name: str,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Copy grade between clips by clip identifier."""
        return await self._copy_color_grade(
            reference_clip_id=source_clip_name,
            target_clip_ids=[target_clip_name],
            ecosystem_id=ecosystem_id,
            **kwargs,
        )

    @mcp_tool(
        name="save_color_preset",
        title="Save Color Preset",
        description="Save a DaVinci Resolve color preset.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _save_color_preset_alias(
        self,
        clip_name: Optional[str] = None,
        preset_name: Optional[str] = None,
        album_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Save a color preset via the provider-native tool."""
        db = None
        try:
            db, provider = await self._get_provider(ecosystem_id)
            result = await self._call_provider_tool(
                provider,
                "save_color_preset",
                {"clip_name": clip_name, "preset_name": preset_name, "album_name": album_name},
            )
            return {"status": "success", "result": result}
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            if db is not None:
                db.close()

    @mcp_tool(
        name="apply_color_preset",
        title="Apply Color Preset",
        description="Apply a DaVinci Resolve color preset.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _apply_color_preset_alias(
        self,
        preset_id: Optional[str] = None,
        preset_name: Optional[str] = None,
        clip_name: Optional[str] = None,
        album_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Apply a color preset via the provider-native tool."""
        db = None
        try:
            db, provider = await self._get_provider(ecosystem_id)
            result = await self._call_provider_tool(
                provider,
                "apply_color_preset",
                {
                    "preset_id": preset_id,
                    "preset_name": preset_name,
                    "clip_name": clip_name,
                    "album_name": album_name,
                },
            )
            return {"status": "success", "result": result}
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            if db is not None:
                db.close()

    @mcp_tool(
        name="add_to_render_queue",
        title="Add To Render Queue",
        description="Create a render job using the current project/timeline settings.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _add_to_render_queue_alias(
        self,
        preset: Optional[str] = None,
        output_path: Optional[str] = None,
        filename: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Create a render job without starting it immediately."""
        db = None
        try:
            db, provider = await self._get_provider(ecosystem_id)
            from modules.video_editing.types import RenderSettings

            settings = RenderSettings(
                output_path=output_path or "",
                filename=filename,
                preset=preset,
            )
            job = await provider.create_render_job(settings)
            return {
                "status": "success",
                "render_job": {
                    "id": job.id,
                    "status": job.status.value,
                    "output_path": job.output_path,
                },
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            if db is not None:
                db.close()

    @mcp_tool(
        name="start_render",
        title="Start Render",
        description="Compatibility alias for starting the render queue.",
        estimated_duration=DurationEstimate.SLOW,
    )
    async def _start_render_alias(
        self,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """Start a render using the legacy DaVinci tool name."""
        db = None
        try:
            db, provider = await self._get_provider(ecosystem_id)
            success = await provider.start_render()
            return {"status": "success" if success else "error"}
        except Exception as e:
            return {"status": "error", "error": str(e)}
        finally:
            if db is not None:
                db.close()
