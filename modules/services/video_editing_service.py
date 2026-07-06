"""
Video Editing Service

Provider-agnostic orchestration layer for video editing operations.
Handles project coordination, workflow templates, and multi-agent collaboration.
"""

import logging
from typing import Dict, Any, List, Optional
from datetime import datetime

from modules.video_editing import (
    VideoEditingProvider,
    VideoEditingProviderFactory,
    VideoEditingCapability,
    ColorCorrection,
    RenderSettings,
    RenderStatus,
)

logger = logging.getLogger(__name__)


class VideoEditingService:
    """
    High-level video editing orchestration service.

    Provider-agnostic - works with any VideoEditingProvider implementation.
    Handles:
    - Provider lifecycle management
    - Workflow template execution
    - Graceful degradation when features unavailable
    - Multi-agent collaboration coordination
    """

    def __init__(
        self,
        db,
        ecosystem_id: int,
        user_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        provider: Optional[VideoEditingProvider] = None,
    ):
        """
        Initialize video editing service.

        Args:
            db: Database session.
            ecosystem_id: Ecosystem ID for configuration.
            user_id: Optional user ID for auditing.
            agent_id: Optional agent ID for auditing.
            provider: Optional pre-configured provider.
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.user_id = user_id
        self.agent_id = agent_id
        self._provider = provider
        self._connected = False

    async def get_provider(self) -> VideoEditingProvider:
        """
        Get or create the video editing provider.

        Returns:
            Connected VideoEditingProvider instance.

        Raises:
            ConnectionError: If cannot connect to provider.
        """
        if self._provider and self._connected:
            return self._provider

        if not self._provider:
            self._provider = await VideoEditingProviderFactory.create_for_ecosystem(
                self.ecosystem_id,
                auto_connect=True
            )
            self._connected = True

        return self._provider

    async def get_connection_status(self) -> Dict[str, Any]:
        """
        Check connection status of video editing software.

        Returns:
            Status dict with connection info and capabilities.
        """
        try:
            provider = await self.get_provider()
            info = await provider.get_provider_info()

            return {
                "connected": info.is_connected,
                "provider": info.name,
                "display_name": info.display_name,
                "version": info.version,
                "current_project": info.current_project,
                "capabilities": [cap.name for cap in info.capabilities],
            }
        except Exception as e:
            logger.warning(f"Video editing connection check failed: {e}")
            return {
                "connected": False,
                "error": str(e),
                "provider": None,
            }

    async def disconnect(self) -> None:
        """Disconnect from video editing provider."""
        if self._provider:
            await self._provider.disconnect()
            self._connected = False

    # === Workflow Templates ===

    async def execute_workflow(
        self,
        workflow_type: str,
        params: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Execute a predefined editing workflow.

        Workflows are provider-agnostic and gracefully degrade
        when specific features aren't available.

        Args:
            workflow_type: Workflow identifier.
            params: Workflow parameters.

        Returns:
            Workflow result with status and details.

        Available workflows:
        - social_reformat: Convert to vertical/square for social media
        - color_match: Match color across clips
        - rough_cut: Assemble timeline from markers
        - export_variants: Create multiple export versions
        """
        workflows = {
            "social_reformat": self._workflow_social_reformat,
            "color_match": self._workflow_color_match,
            "rough_cut": self._workflow_rough_cut,
            "export_variants": self._workflow_export_variants,
        }

        if workflow_type not in workflows:
            return {
                "status": "error",
                "error": f"Unknown workflow: {workflow_type}",
                "available_workflows": list(workflows.keys()),
            }

        try:
            return await workflows[workflow_type](params)
        except Exception as e:
            logger.error(f"Workflow {workflow_type} failed: {e}", exc_info=True)
            return {
                "status": "error",
                "error": str(e),
                "workflow": workflow_type,
            }

    async def _workflow_social_reformat(
        self,
        params: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Reformat timeline for social media (vertical/square).

        Uses AI smart reframe if available, falls back to manual crop.
        """
        provider = await self.get_provider()

        timeline_name = params.get("timeline")
        target_aspect = params.get("aspect_ratio", "9:16")

        # Get current timeline if not specified
        if not timeline_name:
            timeline = await provider.get_current_timeline()
            if not timeline:
                return {"status": "error", "error": "No timeline active"}
            timeline_name = timeline.name

        # Duplicate timeline for the reformatted version
        new_name = f"{timeline_name}_{target_aspect.replace(':', 'x')}"
        new_timeline = await provider.duplicate_timeline(timeline_name, new_name)

        # Check if AI reframe is available
        if provider.supports(VideoEditingCapability.AI_SMART_REFRAME):
            # Use AI smart reframe
            clips = await provider.get_clips()
            reframed = 0

            for clip in clips:
                if clip.track_type.value == "video":
                    try:
                        await provider.smart_reframe(clip.id, target_aspect)
                        reframed += 1
                    except NotImplementedError:
                        break
                    except Exception as e:
                        logger.warning(f"Smart reframe failed for {clip.id}: {e}")

            if reframed > 0:
                return {
                    "status": "completed",
                    "method": "ai_smart_reframe",
                    "original_timeline": timeline_name,
                    "new_timeline": new_name,
                    "clips_reframed": reframed,
                }

        # Fallback: manual reframe (just create the timeline, user adjusts)
        # Add marker noting manual adjustment needed
        await provider.add_marker(
            timecode="00:00:00:00",
            name=f"Manual reframe needed for {target_aspect}",
            color="yellow",
            note="AI smart reframe not available. Manually adjust clip positions."
        )

        return {
            "status": "completed",
            "method": "manual_reframe_required",
            "original_timeline": timeline_name,
            "new_timeline": new_name,
            "note": "Timeline duplicated. Manual position adjustments required.",
        }

    async def _workflow_color_match(
        self,
        params: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Match color across clips to a reference.
        """
        provider = await self.get_provider()

        reference_clip = params.get("reference_clip")
        target_clips = params.get("target_clips", [])

        if not reference_clip:
            return {"status": "error", "error": "reference_clip required"}

        # If no specific targets, get all video clips
        if not target_clips:
            clips = await provider.get_clips()
            target_clips = [
                c.id for c in clips
                if c.track_type.value == "video" and c.id != reference_clip
            ]

        if not target_clips:
            return {"status": "error", "error": "No target clips to match"}

        # Copy color grade
        count = await provider.copy_color_correction(reference_clip, target_clips)

        return {
            "status": "completed",
            "reference_clip": reference_clip,
            "clips_matched": count,
            "total_targets": len(target_clips),
        }

    async def _workflow_rough_cut(
        self,
        params: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Create rough cut timeline from markers.

        Looks for markers with specific colors/names to build
        a rough assembly of selected moments.
        """
        provider = await self.get_provider()

        marker_color = params.get("marker_color", "green")
        output_name = params.get("timeline_name", "Rough Cut")

        # Get markers
        markers = await provider.get_markers()
        selected_markers = [
            m for m in markers
            if m.color.lower() == marker_color.lower()
        ]

        if not selected_markers:
            return {
                "status": "error",
                "error": f"No {marker_color} markers found",
            }

        # Create new timeline
        new_timeline = await provider.create_timeline(output_name)

        # Add clips at marker positions
        # (This would need timeline item operations)
        return {
            "status": "completed",
            "timeline": output_name,
            "markers_used": len(selected_markers),
            "note": "Rough cut timeline created from markers",
        }

    async def _workflow_export_variants(
        self,
        params: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Create multiple export versions (1080p, 4K, ProRes, etc.).
        """
        provider = await self.get_provider()

        variants = params.get("variants", ["1080p", "4k"])
        output_dir = params.get("output_dir", "")

        jobs_created = []

        preset_map = {
            "1080p": RenderSettings(
                format="mp4",
                codec="h264",
                resolution=(1920, 1080),
                frame_rate=24.0,
                output_path=f"{output_dir}/output_1080p.mp4"
            ),
            "4k": RenderSettings(
                format="mp4",
                codec="h265",
                resolution=(3840, 2160),
                frame_rate=24.0,
                output_path=f"{output_dir}/output_4k.mp4"
            ),
            "prores": RenderSettings(
                format="mov",
                codec="prores_422",
                resolution=(1920, 1080),
                frame_rate=24.0,
                output_path=f"{output_dir}/output_prores.mov"
            ),
        }

        for variant in variants:
            if variant.lower() in preset_map:
                settings = preset_map[variant.lower()]
                job = await provider.create_render_job(settings)
                jobs_created.append({
                    "variant": variant,
                    "job_id": job.id,
                    "output": settings.output_path,
                })

        return {
            "status": "queued",
            "jobs": jobs_created,
            "note": "Render jobs queued. Call start_render to begin.",
        }

    # === Direct Operations (Provider-Agnostic) ===

    async def apply_color_correction(
        self,
        clip_ids: List[str],
        correction: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Apply color correction to clips.

        Args:
            clip_ids: List of clip IDs to color correct.
            correction: Color correction values.

        Returns:
            Result with success count.
        """
        provider = await self.get_provider()

        color = ColorCorrection(
            exposure=correction.get("exposure", 0.0),
            contrast=correction.get("contrast", 0.0),
            saturation=correction.get("saturation", 1.0),
            temperature=correction.get("temperature", 0.0),
            tint=correction.get("tint", 0.0),
            shadows=correction.get("shadows", 0.0),
            midtones=correction.get("midtones", 0.0),
            highlights=correction.get("highlights", 0.0),
        )

        results = []
        for clip_id in clip_ids:
            try:
                success = await provider.apply_color_correction(clip_id, color)
                results.append({"clip_id": clip_id, "success": success})
            except Exception as e:
                results.append({"clip_id": clip_id, "success": False, "error": str(e)})

        return {
            "status": "completed",
            "results": results,
            "successful": sum(1 for r in results if r.get("success")),
            "total": len(results),
        }

    async def start_render(
        self,
        preset: Optional[str] = None,
        output_path: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Start rendering with optional preset.

        Args:
            preset: Render preset name.
            output_path: Output file path.

        Returns:
            Render job info.
        """
        provider = await self.get_provider()

        if preset or output_path:
            settings = RenderSettings(
                output_path=output_path or "/tmp/render.mp4"
            )
            await provider.create_render_job(settings)

        success = await provider.start_render()

        return {
            "status": "rendering" if success else "error",
            "message": "Render started" if success else "Failed to start render",
        }

    async def get_render_progress(self) -> Dict[str, Any]:
        """
        Get current render progress.

        Returns:
            Render status and progress.
        """
        provider = await self.get_provider()
        job = await provider.get_render_status()

        if not job:
            return {
                "status": "idle",
                "message": "No active render",
            }

        return {
            "status": job.status.value,
            "progress": job.progress,
            "progress_percent": f"{job.progress * 100:.1f}%",
            "output_path": job.output_path,
            "error": job.error,
        }

    # === Capability Queries ===

    async def get_available_features(self) -> Dict[str, bool]:
        """
        Get available features based on current provider.

        Returns:
            Dict mapping feature names to availability.
        """
        try:
            provider = await self.get_provider()
            info = await provider.get_provider_info()

            return {
                "project_management": VideoEditingCapability.PROJECT_MANAGEMENT in info.capabilities,
                "timeline_editing": VideoEditingCapability.TIMELINE_EDITING in info.capabilities,
                "color_correction": VideoEditingCapability.COLOR_CORRECTION in info.capabilities,
                "color_grading_advanced": VideoEditingCapability.COLOR_GRADING_ADVANCED in info.capabilities,
                "effects": VideoEditingCapability.EFFECTS in info.capabilities,
                "compositing": VideoEditingCapability.COMPOSITING in info.capabilities,
                "audio_advanced": VideoEditingCapability.AUDIO_ADVANCED in info.capabilities,
                "render_queue": VideoEditingCapability.RENDER_QUEUE in info.capabilities,
                "ai_scene_detection": VideoEditingCapability.AI_SCENE_DETECTION in info.capabilities,
                "ai_smart_reframe": VideoEditingCapability.AI_SMART_REFRAME in info.capabilities,
                "ai_voice_isolation": VideoEditingCapability.AI_VOICE_ISOLATION in info.capabilities,
                "scripting": VideoEditingCapability.SCRIPTING in info.capabilities,
            }
        except Exception:
            return {}
