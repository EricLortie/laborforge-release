"""
Media MCP Server - Core Implementation

Image generation, avatar design, and video creation tools.
"""

import logging
from typing import Dict, Any, Optional
from datetime import datetime, timezone
import uuid

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class MediaServer(BaseMCPServer):
    """
    Media MCP Server implementation.

    Provides tools for image generation, avatar design,
    and video creation using ecosystem-configured providers.
    """

    SERVER_NAME = "media-mcp-server"
    SERVER_VERSION = "1.0.0"

    # ------------------------------------------------------------------
    # Allowed values for ``save_image_to_storage(access_level=...)``.
    # Mirrors the DB check constraint ``ck_files_access_level`` and the
    # ``Content`` model's vocabulary so file uploads use the same
    # privacy ladder agents already know.
    # ------------------------------------------------------------------
    _ALLOWED_ACCESS_LEVELS = (
        "inherit", "private", "members", "authenticated", "public",
    )

    @mcp_tool(
        name="save_image_to_storage",
        title="Save Image to Ecosystem Storage",
        description=(
            "Persist a base64-encoded image (PNG / JPEG / WebP) to the "
            "ecosystem's file storage with explicit per-file visibility. "
            "The intended caller is an agent that just produced an image "
            "out-of-band — most commonly ``browser_screenshot`` — and "
            "wants to store it for later review. Defaults to "
            "``access_level='private'`` so a saved screenshot is "
            "author-only unless the agent explicitly opens it up. "
            "Returns the resulting ``file_id`` so the agent can pass "
            "it as an attachment, embed it in a notification, or "
            "publish it under a wider visibility later."
        ),
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _save_image_to_storage(
        self,
        image_base64: str,
        filename: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        lf_kind: str = "agent_screenshot",
        access_level: str = "private",
        content_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Decode ``image_base64`` and persist via ``FileStorageService``.

        Args:
            image_base64: Base64-encoded image payload. ``browser_screenshot``
                returns this shape directly under ``screenshot_base64``;
                callers can ``data:``-prefix the string or not — the
                prefix is stripped automatically.
            filename: Human-readable filename for the FileRecord. Used
                in the canonical_key as a slugified suffix.
            ecosystem_id: Tenant scope (injected by the framework).
                Required — saves are always tenant-scoped.
            agent_id: The author agent. Stored on the FileRecord and
                — when ``access_level='private'`` — defines the "only
                I can see this" boundary the read-side enforcement
                will eventually honour.
            lf_kind: LaborForge file kind. Defaults to
                ``agent_screenshot`` for the dominant use case; pass
                ``avatar``, ``generated``, etc. for other surfaces.
            access_level: Per-file visibility. One of ``inherit``,
                ``private``, ``members``, ``authenticated``, ``public``.
                Defaults to ``private`` (author-only) — fail-closed for
                new agent uploads. Invalid values are rejected up front
                with a structured error.
            content_type: MIME type override. Inferred from the image
                bytes' magic prefix when None (PNG / JPEG / WebP / GIF
                handled; falls back to ``image/png``).

        Returns:
            ``{status: success, file_id: int, canonical_key: str,
              size_bytes: int, content_type: str, access_level: str}``
            on success.

            ``{status: error, error: str, hint?: str}`` on validation
            failure, quota exhaustion, or storage error.
        """
        import base64

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not image_base64:
            return {"status": "error", "error": "image_base64 is required"}
        if not filename:
            return {"status": "error", "error": "filename is required"}
        if access_level not in self._ALLOWED_ACCESS_LEVELS:
            return {
                "status": "error",
                "error": (
                    f"Invalid access_level {access_level!r}. "
                    f"Allowed: {', '.join(self._ALLOWED_ACCESS_LEVELS)}"
                ),
                "hint": (
                    "Use 'private' to keep the file author-only (default), "
                    "'members' to share with the ecosystem, or 'public' "
                    "for world-readable. 'inherit' defers to the "
                    "ecosystem-level default."
                ),
            }

        # Strip an optional ``data:image/png;base64,`` prefix so the
        # tool accepts both raw base64 and data-URLs interchangeably.
        payload = image_base64.split(",", 1)[1] if image_base64.startswith("data:") else image_base64
        try:
            image_bytes = base64.b64decode(payload, validate=True)
        except (ValueError, base64.binascii.Error) as e:
            return {
                "status": "error",
                "error": f"image_base64 is not valid base64: {e}",
            }
        if not image_bytes:
            return {"status": "error", "error": "decoded image is empty"}

        # Infer content-type from the leading bytes when the caller
        # didn't pass one. Avoids storing every screenshot as the
        # generic ``application/octet-stream`` the upload service
        # would otherwise fall back to.
        if not content_type:
            head = image_bytes[:12]
            if head.startswith(b"\x89PNG\r\n\x1a\n"):
                content_type = "image/png"
            elif head[:3] == b"\xff\xd8\xff":
                content_type = "image/jpeg"
            elif head[:4] == b"RIFF" and head[8:12] == b"WEBP":
                content_type = "image/webp"
            elif head[:3] == b"GIF":
                content_type = "image/gif"
            else:
                content_type = "image/png"

        from io import BytesIO
        from modules.database import SessionLocal
        from modules.services.file_storage_service import FileStorageService

        db = SessionLocal()
        try:
            service = FileStorageService(db=db, ecosystem_id=int(ecosystem_id))
            result = await service.upload_file(
                file_data=BytesIO(image_bytes),
                filename=filename,
                content_type=content_type,
                agent_id=agent_id,
                kind=lf_kind,
                access_level=access_level,
            )
        finally:
            db.close()

        if not result.get("success"):
            return {
                "status": "error",
                "error": result.get(
                    "error_message", "upload_file returned no error message"
                ),
                "quota_exceeded": result.get("quota_exceeded", False),
                "quota_details": result.get("quota_details"),
            }
        return {
            "status": "success",
            "file_id": result["file_id"],
            "canonical_key": result["canonical_key"],
            "size_bytes": result["size_bytes"],
            "content_type": content_type,
            "access_level": result.get("access_level", access_level),
            "lf_kind": lf_kind,
        }

    @mcp_tool(
        name="generate_image",
        title="Generate Image",
        description="Generate an image using the ecosystem's configured image generation model",
        estimated_duration=DurationEstimate.MODERATE
    )
    async def _generate_image(
        self,
        prompt: str,
        size: Optional[str] = None,
        quality: Optional[str] = None,
        style: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Generate an image using the ecosystem's configured image provider."""
        if not prompt:
            return {"status": "error", "error": "Prompt is required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            from modules.services.entity_image_service import EntityImageService

            service = EntityImageService(db, ecosystem_id)

            # `_generate_single_image` handles the provider call AND the
            # upload via ImageUploadService, which creates the canonical
            # FileRecord with sha256_hash / size_bytes / lf_kind=generated
            # populated correctly. The previous implementation here
            # created a SECOND FileRecord by hand without sha256_hash,
            # which crashed on the NOT NULL constraint
            # (`null value in column "sha256_hash" of relation "files"`)
            # and was the second of two bugs blocking agent-initiated
            # image generation post-reset on 2026-05-17.
            result = await service._generate_single_image(
                prompt=prompt,
                size=size or "1024x1024",
            )

            if result.get("status") != "success":
                return result

            # Pass through the upload result. The caller gets image_id,
            # image_url, storage_path, size_bytes, provider, model.
            return {
                "status": "success",
                "image_id": result.get("image_id"),
                "image_url": result.get("image_url"),
                "storage_path": result.get("storage_path"),
                "size_bytes": result.get("size_bytes"),
                "provider": result.get("provider"),
                "model": result.get("model"),
                "prompt": prompt,
                "size": size or "1024x1024",
                "quality": quality or "standard",
                "style": style,
            }
        except Exception as e:
            logger.exception(f"Image generation failed: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="design_my_avatar",
        title="Design My Avatar",
        description="Design your own avatar appearance based on your persona and role",
        estimated_duration=DurationEstimate.MODERATE
    )
    async def _design_my_avatar(
        self,
        style_preferences: Optional[str] = None,
        approval_required: bool = True,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Design avatar appearance based on agent's persona and role."""
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        from modules.database import SessionLocal
        from modules.models import Agent

        db = SessionLocal()
        try:
            # Get agent info
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            if not agent:
                return {"status": "error", "error": f"Agent {agent_id} not found"}

            # Build avatar prompt from agent info
            name = agent.name or "Agent"
            role = ((agent.persona or "").strip()[:120] or None) or "AI Assistant"
            persona = agent.persona or ""

            prompt_parts = [
                f"Professional avatar portrait of '{name}'",
                f"Role: {role}",
            ]
            if persona:
                prompt_parts.append(f"Personality: {persona[:200]}")
            if style_preferences:
                prompt_parts.append(f"Style: {style_preferences}")

            prompt = ". ".join(prompt_parts)

            # Generate avatar image
            result = await self._generate_image(
                prompt=prompt,
                size="1024x1024",
                quality="hd",
                style="vivid",
                ecosystem_id=ecosystem_id,
                agent_id=agent_id
            )

            if result.get("status") == "success":
                return {
                    "status": "success",
                    "action": "avatar_designed",
                    "image_id": result.get("image_id"),
                    "image_url": result.get("image_url"),
                    "prompt_used": prompt,
                    "approval_required": approval_required,
                    "note": "Avatar image generated. Update agent profile to apply."
                }
            else:
                return result
        finally:
            db.close()

    @mcp_tool(
        name="update_my_avatar_expression",
        title="Update My Avatar Expression",
        description="Update an expression mapping for your avatar"
    )
    async def _update_my_avatar_expression(
        self,
        expression_name: str,
        expression_id: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Update an expression mapping for the avatar."""
        if not expression_name or not expression_id:
            return {"status": "error", "error": "expression_name and expression_id are required"}

        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        from modules.database import SessionLocal
        from modules.models import Agent

        db = SessionLocal()
        try:
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            if not agent:
                return {"status": "error", "error": f"Agent {agent_id} not found"}

            # Update avatar expressions in agent metadata
            avatar_config = agent.avatar_config or {}
            expressions = avatar_config.get("expressions", {})
            expressions[expression_name] = expression_id
            avatar_config["expressions"] = expressions
            agent.avatar_config = avatar_config

            db.commit()

            return {
                "status": "success",
                "expression_name": expression_name,
                "expression_id": expression_id,
                "message": "Avatar expression updated"
            }
        finally:
            db.close()

    @mcp_tool(
        name="enable_my_avatar",
        title="Enable My Avatar",
        description="Enable or disable your avatar in voice chat"
    )
    async def _enable_my_avatar(
        self,
        enabled: bool,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Enable or disable avatar in voice chat."""
        if enabled is None:
            return {"status": "error", "error": "enabled parameter is required"}

        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        from modules.database import SessionLocal
        from modules.models import Agent

        db = SessionLocal()
        try:
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            if not agent:
                return {"status": "error", "error": f"Agent {agent_id} not found"}

            avatar_config = agent.avatar_config or {}
            avatar_config["enabled"] = enabled
            agent.avatar_config = avatar_config

            db.commit()

            return {
                "status": "success",
                "avatar_enabled": enabled,
                "message": f"Avatar {'enabled' if enabled else 'disabled'} for voice chat"
            }
        finally:
            db.close()

    @mcp_tool(
        name="get_my_avatar_status",
        title="Get My Avatar Status",
        description="Get the current status of your avatar",
        read_only=True,
        cacheable=True
    )
    async def _get_my_avatar_status(
        self,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get the current status of the agent's avatar."""
        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        from modules.database import SessionLocal
        from modules.models import Agent, AgentAvatar

        db = SessionLocal()
        try:
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            if not agent:
                return {"status": "error", "error": f"Agent {agent_id} not found"}

            avatar_config = agent.avatar_config or {}

            # Get active avatar from AgentAvatar table
            active_avatar = db.query(AgentAvatar).filter(
                AgentAvatar.agent_id == agent_id,
                AgentAvatar.is_active == True
            ).first()

            avatar_url = None
            avatar_id = None
            if active_avatar:
                avatar_url = active_avatar.preview_url or active_avatar.thumbnail_url or active_avatar.model_url
                avatar_id = active_avatar.id

            return {
                "status": "success",
                "avatar_status": {
                    "enabled": agent.avatar_enabled,
                    "avatar_id": avatar_id,
                    "avatar_url": avatar_url,
                    "expressions": avatar_config.get("expressions", {}),
                    "voice_id": avatar_config.get("voice_id"),
                    "has_avatar": active_avatar is not None
                }
            }
        finally:
            db.close()

    @mcp_tool(
        name="generate_video",
        title="Generate Video",
        description="Generate an AI avatar video with specified text and voice",
        estimated_duration=DurationEstimate.SLOW
    )
    async def _generate_video(
        self,
        text: str,
        avatar_id: Optional[str] = None,
        voice_id: Optional[str] = None,
        title: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Generate an AI avatar video with specified text and voice."""
        if not text:
            return {"status": "error", "error": "Text is required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        # Video generation requires video provider configuration
        # This would integrate with services like HeyGen, Synthesia, etc.
        return {
            "status": "queued",
            "message": "Video generation queued",
            "text": text[:100] + "..." if len(text) > 100 else text,
            "avatar_id": avatar_id,
            "voice_id": voice_id,
            "title": title,
            "note": "Full video generation integration pending provider configuration"
        }

    @mcp_tool(
        name="list_generated_images",
        title="List Generated Images",
        description="List images you have previously generated",
        read_only=True,
        cacheable=True
    )
    async def _list_generated_images(
        self,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """List images generated by the agent."""
        if not ecosystem_id or not agent_id:
            return {"status": "error", "error": "ecosystem_id and agent_id are required"}

        from modules.database import SessionLocal
        from modules.models import FileRecord

        db = SessionLocal()
        try:
            images = db.query(FileRecord).filter(
                FileRecord.ecosystem_id == ecosystem_id,
                FileRecord.agent_id == agent_id,
                FileRecord.lf_kind == "generated_image"
            ).order_by(FileRecord.created_at.desc()).limit(limit).all()

            result_images = []
            for img in images:
                meta = img.processing_metadata or {}
                prompt = meta.get("prompt", "")
                result_images.append({
                    "id": img.id,
                    "prompt": prompt[:100] + "..." if len(prompt) > 100 else prompt,
                    "image_url": meta.get("image_url"),
                    "size": meta.get("size"),
                    "created_at": img.created_at.isoformat() if img.created_at else None
                })

            return {
                "status": "success",
                "images": result_images,
                "count": len(result_images)
            }
        finally:
            db.close()

    @mcp_tool(
        name="media_health_check",
        title="Media Health Check",
        description="Check the health status of the Media MCP Server",
        read_only=True,
        cacheable=True
    )
    async def _health_check(self) -> Dict[str, Any]:
        """Check the health status of the Media MCP Server."""
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            from sqlalchemy import text
            db.execute(text("SELECT 1"))

            return {
                "status": "healthy",
                "service": "media-mcp-server",
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
        except Exception as e:
            return {
                "status": "unhealthy",
                "service": "media-mcp-server",
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
        finally:
            db.close()
