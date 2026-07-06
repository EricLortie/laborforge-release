"""
Entity Image Service - Unified AI image generation for all entity types.

Single service for generating logos, covers, avatars, and hero images.
Handles prompt templating, generation, upload, and database updates consistently.

Usage:
    service = EntityImageService(db, ecosystem_id)
    result = await service.generate_image(
        entity_type="ecosystem",
        entity_id=123,
        image_type="logo",
    )
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from io import BytesIO
from typing import Any, Dict, Literal, Optional, Union

from fastapi import UploadFile
from sqlalchemy.orm import Session

from modules.models import Ecosystem, Agent, User, Content, Summary
from modules.services.image_upload_service import ImageUploadService
from modules.utils import safe_image_url

logger = logging.getLogger(__name__)
_seed_image_generation_block_reason: Optional[str] = None


def _seed_image_fail_fast_enabled() -> bool:
    """Enable fail-fast behavior for reset/seed image generation."""
    return os.getenv("LABORFORGE_SEED_FAIL_FAST_IMAGE_GENERATION", "").strip().lower() in (
        "1",
        "true",
        "yes",
    )


def _is_transient_generation_error(error: object) -> bool:
    """Best-effort detection for provider outages/throttling during seed."""
    message = str(error).strip().lower()
    transient_markers = (
        "rate limit",
        "too many requests",
        "temporarily unavailable",
        "service unavailable",
        "overloaded",
        "timeout",
        "timed out",
        "connection reset",
        "quota",
        "429",
        "503",
    )
    return any(marker in message for marker in transient_markers)

# Image type configurations
IMAGE_CONFIGS: Dict[str, Dict[str, Any]] = {
    "logo": {
        "size": "1024x1024",
        "template_key": "branding.logo",
        "entity_field": {"ecosystem": "logo_url"},
    },
    "cover_photo": {
        "size": "1792x1024",
        "template_key": "branding.header",
        "entity_field": {"ecosystem": "cover_photo_url"},
    },
    "avatar": {
        "size": "1024x1024",
        "template_key": "avatar.profile_image",
        "entity_field": {"agent": "avatar_url", "user": "avatar_url"},
    },
    "hero_image": {
        "size": "1792x1024",
        "template_key": "content.hero_image",
        "entity_field": {},  # Stored in extended_data
        "extended_data_key": "hero_image_url",
    },
}

ImageType = Literal["logo", "cover_photo", "avatar", "hero_image"]
EntityType = Literal["ecosystem", "agent", "user", "content", "summary"]


class EntityImageService:
    """
    Unified service for generating AI images for any entity type.

    Consolidates ecosystem branding, agent avatars, user avatars,
    and document hero images into a single consistent interface.
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        max_retries: int = 2,
        retry_delay_seconds: float = 2.0,
    ):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.max_retries = max_retries
        self.retry_delay_seconds = retry_delay_seconds
        self._upload_service: Optional[ImageUploadService] = None
        self._config_manager = None

    @property
    def upload_service(self) -> ImageUploadService:
        if self._upload_service is None:
            self._upload_service = ImageUploadService(self.db, self.ecosystem_id)
        return self._upload_service

    @property
    def config_manager(self):
        if self._config_manager is None:
            from modules.cascading_config import CascadingConfigManager
            self._config_manager = CascadingConfigManager(self.db)
        return self._config_manager

    async def generate_image(
        self,
        entity_type: EntityType,
        entity_id: int,
        image_type: ImageType,
        force: bool = False,
        prompt_override: Optional[str] = None,
        additional_context: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Generate an AI image for any entity.

        Args:
            entity_type: Type of entity (ecosystem, agent, user, content, summary)
            entity_id: ID of the entity
            image_type: Type of image (logo, cover_photo, avatar, hero_image)
            force: Regenerate even if image already exists
            prompt_override: Use this prompt instead of template lookup
            additional_context: Extra context to append to prompt

        Returns:
            {
                "success": bool,
                "skipped": bool,
                "reason": str,  # If skipped or failed
                "image_url": str,
                "field_name": str,
                "source": "generated" | "existing",
                "model": str,
                "provider": str,
                "error": str,  # If failed
            }
        """
        config = IMAGE_CONFIGS.get(image_type)
        if not config:
            return {
                "success": False,
                "error": f"Unknown image type: {image_type}",
                "entity_type": entity_type,
                "entity_id": entity_id,
            }

        # Get entity
        entity = self._get_entity(entity_type, entity_id)
        if not entity:
            return {
                "success": False,
                "skipped": True,
                "reason": f"{entity_type}_not_found",
                "entity_type": entity_type,
                "entity_id": entity_id,
            }

        # Check if image already exists
        existing_url = self._get_existing_url(entity, entity_type, image_type, config)
        if existing_url and not force:
            return {
                "success": True,
                "skipped": True,
                "reason": "already_exists",
                "image_url": existing_url,
                "source": "existing",
                "entity_type": entity_type,
                "entity_id": entity_id,
            }

        # Build prompt
        if prompt_override:
            prompt = prompt_override
        else:
            prompt = self._build_prompt(entity, entity_type, image_type, config)

        if additional_context:
            prompt = f"{prompt}\n\nAdditional context: {additional_context}"

        # Generate with retries
        gen_result = await self._generate_with_retry(
            prompt=prompt,
            size=config["size"],
            image_type=image_type,
            entity_type=entity_type,
            entity_id=entity_id,
        )

        if not gen_result:
            # Must use success=True for skipped — same contract as already_exists.
            # Callers (seed, HTTP) only treat skipped as non-failure when success is True;
            # success=False + skipped=True was mis-logged as "generation failed".
            return {
                "success": True,
                "skipped": True,
                "reason": "no_image_generation_configured",
                "entity_type": entity_type,
                "entity_id": entity_id,
            }

        if "error" in gen_result:
            return {
                "success": False,
                "reason": "generation_failed",
                "error": gen_result["error"],
                "entity_type": entity_type,
                "entity_id": entity_id,
            }

        # Upload
        upload_result = await self._upload_image(
            image_bytes=gen_result["image_bytes"],
            entity_type=entity_type,
            entity_id=entity_id,
            image_type=image_type,
        )

        if not upload_result.get("success"):
            return {
                "success": False,
                "reason": "upload_failed",
                "error": upload_result.get("error", "Unknown upload error"),
                "entity_type": entity_type,
                "entity_id": entity_id,
            }

        image_url = safe_image_url(upload_result.get("url"))
        if not image_url:
            return {
                "success": False,
                "reason": "invalid_url",
                "error": "Upload succeeded but returned invalid URL",
                "entity_type": entity_type,
                "entity_id": entity_id,
            }

        # Update entity
        field_name = self._update_entity(
            entity=entity,
            entity_type=entity_type,
            image_type=image_type,
            image_url=image_url,
            gen_result=gen_result,
            upload_result=upload_result,
            config=config,
        )

        logger.info(
            f"Generated {image_type} for {entity_type} {entity_id}: {image_url}"
        )

        return {
            "success": True,
            "skipped": False,
            "image_url": image_url,
            "field_name": field_name,
            "source": "generated",
            "model": gen_result.get("litellm_model"),
            "provider": gen_result.get("provider_name"),
            "entity_type": entity_type,
            "entity_id": entity_id,
        }

    async def generate_ecosystem_branding(
        self,
        ecosystem_id: Optional[int] = None,
        force: bool = False,
    ) -> Dict[str, Any]:
        """
        Convenience method to generate both logo and cover for an ecosystem.
        """
        eco_id = ecosystem_id or self.ecosystem_id

        logo_result = await self.generate_image(
            entity_type="ecosystem",
            entity_id=eco_id,
            image_type="logo",
            force=force,
        )

        cover_result = await self.generate_image(
            entity_type="ecosystem",
            entity_id=eco_id,
            image_type="cover_photo",
            force=force,
        )

        return {
            "ecosystem_id": eco_id,
            "logo": logo_result,
            "cover": cover_result,
            "success": logo_result.get("success", False) or cover_result.get("success", False),
        }

    def _get_entity(
        self,
        entity_type: EntityType,
        entity_id: int,
    ) -> Optional[Union[Ecosystem, Agent, User, Content, Summary]]:
        """Get entity by type and ID."""
        model_map = {
            "ecosystem": Ecosystem,
            "agent": Agent,
            "user": User,
            "content": Content,
            "summary": Summary,
        }
        model = model_map.get(entity_type)
        if not model:
            return None

        query = self.db.query(model).filter(model.id == entity_id)

        # Add ecosystem filter for tenant-scoped entities
        if entity_type in ("agent", "content", "summary") and hasattr(model, "ecosystem_id"):
            query = query.filter(model.ecosystem_id == self.ecosystem_id)

        return query.first()

    def _get_existing_url(
        self,
        entity: Any,
        entity_type: EntityType,
        image_type: ImageType,
        config: Dict[str, Any],
    ) -> Optional[str]:
        """Get existing image URL if it exists."""
        # Check direct field
        field_map = config.get("entity_field", {})
        field_name = field_map.get(entity_type)
        if field_name:
            url = getattr(entity, field_name, None)
            if url:
                return safe_image_url(url)

        # Check extended_data for hero images
        extended_key = config.get("extended_data_key")
        if extended_key:
            extended_data = getattr(entity, "extended_data", None)
            if isinstance(extended_data, dict):
                url = extended_data.get(extended_key)
                if url:
                    return safe_image_url(url)

        return None

    def _build_prompt(
        self,
        entity: Any,
        entity_type: EntityType,
        image_type: ImageType,
        config: Dict[str, Any],
    ) -> str:
        """Build prompt from template system."""
        template_key = config["template_key"]

        # Build template variables based on entity type
        variables = self._get_template_variables(entity, entity_type, image_type)

        # Get style guide
        style_guide = self.config_manager.get_setting(
            self.ecosystem_id, "style_guide", default=""
        )
        if style_guide:
            variables["style_guide"] = f"Style guide: {style_guide.strip()}"
        else:
            variables["style_guide"] = ""

        # Try template lookup
        prompt = self.config_manager.get_system_prompt_template(
            template_key=template_key,
            ecosystem_id=self.ecosystem_id,
            **variables,  # Unpack as keyword args - method expects **template_variables
        )

        if prompt:
            return prompt

        # Fallback prompts
        return self._get_fallback_prompt(entity, entity_type, image_type, variables)

    def _get_template_variables(
        self,
        entity: Any,
        entity_type: EntityType,
        image_type: ImageType,
    ) -> Dict[str, Any]:
        """Get template variables for an entity."""
        if entity_type == "ecosystem":
            return {
                "ecosystem_name": entity.name,
                "ecosystem_description": entity.description or f"An ecosystem named {entity.name}",
            }
        elif entity_type == "agent":
            return {
                "agent_name": entity.name,
                "agent_description": entity.persona or entity.description or f"An AI agent named {entity.name}",
                "agent_persona": entity.persona or "",
                "agent_role": (entity.instructions or "")[:500],
            }
        elif entity_type == "user":
            return {
                "user_name": entity.username or entity.email or "User",
                "user_description": "",
            }
        elif entity_type in ("content", "summary"):
            title = getattr(entity, "title", None) or getattr(entity, "filename", None) or f"Content #{entity.id}"
            return {
                "title": title,
                "content_type": getattr(entity, "content_type", "document"),
            }
        return {}

    def _get_fallback_prompt(
        self,
        entity: Any,
        entity_type: EntityType,
        image_type: ImageType,
        variables: Dict[str, Any],
    ) -> str:
        """Get fallback prompt when template not found."""
        style_suffix = f"\n{variables.get('style_guide', '')}" if variables.get('style_guide') else ""

        if image_type == "logo":
            name = variables.get("ecosystem_name", "Unknown")
            desc = variables.get("ecosystem_description", "")
            return (
                f"Create a professional logo icon for '{name}'.\n"
                f"Context: {desc}\n"
                "Requirements:\n"
                "- Square format (1:1 aspect ratio)\n"
                "- Simple, iconic design that reads clearly at 32x32 pixels\n"
                "- Abstract or symbolic imagery\n"
                "- NO text, NO letters, NO words\n"
                "- Clean edges, professional appearance\n"
                f"{style_suffix}"
            )

        elif image_type == "cover_photo":
            name = variables.get("ecosystem_name", "Unknown")
            desc = variables.get("ecosystem_description", "")
            return (
                f"Create a wide banner image for '{name}'.\n"
                f"Context: {desc}\n"
                "Requirements:\n"
                "- Wide landscape format (16:9 aspect ratio)\n"
                "- Abstract or atmospheric scene\n"
                "- Full-bleed composition\n"
                "- NO text, NO titles, NO watermarks\n"
                f"{style_suffix}"
            )

        elif image_type == "avatar":
            name = variables.get("agent_name") or variables.get("user_name", "Unknown")
            desc = variables.get("agent_description") or variables.get("user_description", "")
            return (
                f"Create a profile image for '{name}'.\n"
                f"Context: {desc}\n"
                "Requirements:\n"
                "- Square format, centered composition\n"
                "- Abstract or symbolic representation (not a human face)\n"
                "- Professional and distinctive\n"
                "- NO text or labels\n"
                f"{style_suffix}"
            )

        elif image_type == "hero_image":
            title = variables.get("title", "Document")
            return (
                f"Create a wide hero image for a document titled '{title}'.\n"
                "Requirements:\n"
                "- 16:9 landscape banner\n"
                "- Abstract or conceptual imagery\n"
                "- NO text, NO frames, NO borders\n"
                "- Full-bleed composition\n"
                f"{style_suffix}"
            )

        return "Generate a professional image."

    async def _generate_single_image(
        self,
        prompt: str,
        size: str = "1024x1024",
    ) -> Dict[str, Any]:
        """Generate a single image from a free-form prompt, upload it, and
        return a result dict suitable for the `media` MCP server.

        Background: the `generate_image` MCP tool in
        `modules/mcp_servers/media/server.py` was calling this method
        on `EntityImageService`, but the method only existed on the
        unrelated `SpriteAvatarService`. Every agent `generate_image`
        call therefore failed with
        `'EntityImageService' object has no attribute '_generate_single_image'`,
        which is why post-reset organic image generation has been zero
        across the platform — the seed-time `generate_image()` path
        (entity-keyed, used for branding) worked, but the agent-facing
        free-form path was crashing.

        This implementation reuses `_generate_image_bytes`
        (`modules/content/hero_image.py`) for the provider call so the
        upgrade-path / failure modes stay aligned with hero image
        generation. It then uploads via `ImageUploadService` using
        `entity_type="generated"` so the resulting file lands in the
        ecosystem's generated-image gallery rather than getting tied to
        a specific entity.

        Returns:
            {
              "status": "success" | "error",
              "image_url": str,
              "storage_path": str,
              "provider": str,
              "model": str,
              "prompt": str,
              "size": str,
              "error": str,  # only on error
            }
        """
        from modules.content.hero_image import _generate_image_bytes

        try:
            gen = await _generate_image_bytes(
                ecosystem_id=self.ecosystem_id,
                prompt=prompt,
                size=size,
            )
        except Exception as e:
            logger.exception(
                "Image generation failed for ecosystem %s: %s",
                self.ecosystem_id, e,
            )
            return {"status": "error", "error": str(e)}

        if not gen:
            return {
                "status": "error",
                "error": "no_image_generation_configured",
            }

        image_bytes = gen.get("image_bytes")
        if not image_bytes:
            return {
                "status": "error",
                "error": "Provider returned no image bytes",
            }

        # Upload — entity_type="generated" routes it into the ecosystem's
        # generated-image gallery. entity_id is the ecosystem_id since
        # there's no other anchor for a free-form prompt-driven image.
        upload = await self._upload_image(
            image_bytes=image_bytes,
            entity_type="generated",
            entity_id=self.ecosystem_id,
            image_type="ai_generated",
        )

        if not upload.get("success"):
            return {
                "status": "error",
                "error": upload.get("error") or "upload_failed",
            }

        return {
            "status": "success",
            "image_id": upload.get("file_id"),
            "image_url": upload.get("url", ""),
            "storage_path": upload.get("canonical_key", ""),
            "size_bytes": upload.get("size_bytes"),
            "provider": gen.get("provider_name"),
            "model": gen.get("litellm_model"),
            "prompt": prompt,
            "size": size,
        }

    async def _generate_with_retry(
        self,
        prompt: str,
        size: str,
        image_type: str,
        entity_type: str,
        entity_id: int,
    ) -> Optional[Dict[str, Any]]:
        """Generate image with retry logic."""
        import asyncio
        from modules.content.hero_image import _generate_image_bytes

        global _seed_image_generation_block_reason

        last_error = None
        fail_fast = _seed_image_fail_fast_enabled()

        if fail_fast and _seed_image_generation_block_reason:
            return {"error": _seed_image_generation_block_reason}

        for attempt in range(self.max_retries + 1):
            try:
                result = await _generate_image_bytes(
                    ecosystem_id=self.ecosystem_id,
                    prompt=prompt,
                    size=size,
                )
                if result:
                    return result
                # No result but no error - likely no model configured
                return None

            except Exception as e:
                last_error = str(e)
                logger.warning(
                    f"Image generation attempt {attempt + 1}/{self.max_retries + 1} failed "
                    f"for {entity_type} {entity_id} ({image_type}): {e}"
                )

                if fail_fast:
                    if _is_transient_generation_error(e):
                        _seed_image_generation_block_reason = (
                            "Seed image generation disabled after provider failure: "
                            f"{last_error}"
                        )
                        logger.warning(_seed_image_generation_block_reason)
                    return {"error": last_error}

                if attempt < self.max_retries:
                    await asyncio.sleep(self.retry_delay_seconds * (attempt + 1))

        return {"error": last_error}

    async def _upload_image(
        self,
        image_bytes: bytes,
        entity_type: str,
        entity_id: int,
        image_type: str,
    ) -> Dict[str, Any]:
        """Upload generated image."""
        timestamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
        filename = f"{image_type}_{entity_type}_{entity_id}_{timestamp}.png"

        upload_file = UploadFile(
            filename=filename,
            file=BytesIO(image_bytes),
            headers={"content-type": "image/png"},
        )

        try:
            return await self.upload_service.upload_image(
                file=upload_file,
                entity_type=entity_type,
                entity_id=entity_id,
                image_type=image_type,
                max_size_mb=10,
                user_id=None,
                agent_id=None,
            )
        except Exception as e:
            logger.error(f"Image upload failed: {e}")
            return {"success": False, "error": str(e)}

    def _update_entity(
        self,
        entity: Any,
        entity_type: EntityType,
        image_type: ImageType,
        image_url: str,
        gen_result: Dict[str, Any],
        upload_result: Dict[str, Any],
        config: Dict[str, Any],
    ) -> Optional[str]:
        """Update entity with new image URL and metadata."""
        field_map = config.get("entity_field", {})
        field_name = field_map.get(entity_type)

        # Update direct field if applicable
        if field_name and hasattr(entity, field_name):
            setattr(entity, field_name, image_url)

        # Store metadata in extended_data
        extended_data = getattr(entity, "extended_data", None)
        if not isinstance(extended_data, dict):
            extended_data = {}
        extended_data = dict(extended_data)

        metadata_key = f"{image_type}_generation"
        extended_data[metadata_key] = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "prompt": gen_result.get("prompt"),
            "model": gen_result.get("litellm_model"),
            "provider": gen_result.get("provider_name"),
            "file_id": upload_result.get("file_id"),
            "canonical_key": upload_result.get("canonical_key"),
        }

        # For hero images, also store URL in extended_data
        extended_key = config.get("extended_data_key")
        if extended_key:
            extended_data[extended_key] = image_url

        if hasattr(entity, "extended_data"):
            entity.extended_data = extended_data

        self.db.commit()
        self.db.refresh(entity)

        return field_name


# Convenience functions for common operations
async def generate_ecosystem_logo(
    db: Session,
    ecosystem_id: int,
    force: bool = False,
) -> Dict[str, Any]:
    """Generate logo for an ecosystem."""
    service = EntityImageService(db, ecosystem_id)
    return await service.generate_image(
        entity_type="ecosystem",
        entity_id=ecosystem_id,
        image_type="logo",
        force=force,
    )


async def generate_ecosystem_cover(
    db: Session,
    ecosystem_id: int,
    force: bool = False,
) -> Dict[str, Any]:
    """Generate cover photo for an ecosystem."""
    service = EntityImageService(db, ecosystem_id)
    return await service.generate_image(
        entity_type="ecosystem",
        entity_id=ecosystem_id,
        image_type="cover_photo",
        force=force,
    )


async def generate_agent_avatar(
    db: Session,
    ecosystem_id: int,
    agent_id: int,
    force: bool = False,
) -> Dict[str, Any]:
    """Generate avatar for an agent."""
    service = EntityImageService(db, ecosystem_id)
    return await service.generate_image(
        entity_type="agent",
        entity_id=agent_id,
        image_type="avatar",
        force=force,
    )


async def generate_all_ecosystem_branding(
    db: Session,
    ecosystem_id: int,
    force: bool = False,
) -> Dict[str, Any]:
    """Generate both logo and cover for an ecosystem."""
    service = EntityImageService(db, ecosystem_id)
    return await service.generate_ecosystem_branding(ecosystem_id, force=force)


# Workflow-callable functions (for use with function_call nodes)
async def workflow_generate_entity_image(
    *,
    ecosystem_id: int,
    entity_type: str,
    entity_id: int,
    image_type: str,
    force: bool = False,
    prompt_override: Optional[str] = None,
    additional_context: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Workflow-callable function for generating entity images.

    This function creates its own database session, making it safe to call
    from workflow function_call nodes.

    Args:
        ecosystem_id: Ecosystem context for generation
        entity_type: Type of entity (ecosystem, agent, user, content, summary)
        entity_id: ID of the entity
        image_type: Type of image (logo, cover_photo, avatar, hero_image)
        force: Regenerate even if exists
        prompt_override: Custom prompt (overrides template)
        additional_context: Extra context to append to prompt

    Returns:
        Dict with success, image_url, field_name, model, provider, etc.
    """
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        service = EntityImageService(db, ecosystem_id, max_retries=2)
        result = await service.generate_image(
            entity_type=entity_type,
            entity_id=entity_id,
            image_type=image_type,
            force=force,
            prompt_override=prompt_override,
            additional_context=additional_context,
        )
        return result
    except Exception as e:
        logger.error(f"workflow_generate_entity_image failed: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "entity_type": entity_type,
            "entity_id": entity_id,
            "image_type": image_type,
        }
    finally:
        db.close()


async def workflow_generate_ecosystem_branding(
    *,
    ecosystem_id: int,
    image_type: str,
    prompt: Optional[str] = None,
    force: bool = False,
    size: Optional[str] = None,
    field_name: Optional[str] = None,
    entity_type: str = "ecosystem",
    entity_id: Optional[int] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Workflow-callable function matching the generate-ecosystem-branding workflow interface.

    This function is designed to be a drop-in replacement for the workflow's
    image_generation + update_database_field nodes. It handles both generation
    and database update in one call.

    Args:
        ecosystem_id: Ecosystem to generate branding for
        image_type: "logo" or "cover_photo"
        prompt: Optional custom prompt (usually passed from workflow state)
        force: If True, regenerate even if image already exists
        size: Image size (ignored - determined by image_type)
        field_name: Field to update (ignored - determined by image_type)
        entity_type: Should be "ecosystem"
        entity_id: Ecosystem ID (defaults to ecosystem_id)
        **kwargs: Additional workflow state (ignored)

    Returns:
        Dict with success, image_url, updated_field (for workflow compatibility)
    """
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        target_entity_id = entity_id or ecosystem_id
        service = EntityImageService(db, ecosystem_id, max_retries=2)

        result = await service.generate_image(
            entity_type="ecosystem",
            entity_id=target_entity_id,
            image_type=image_type,
            force=bool(force),
            prompt_override=prompt,
        )

        # Transform to workflow-expected output format
        return {
            "success": result.get("success", False),
            "image_url": result.get("image_url"),
            "updated_field": result.get("field_name"),
            "skipped": result.get("skipped", False),
            "reason": result.get("reason"),
            "error": result.get("error"),
            "model": result.get("model"),
            "provider": result.get("provider"),
        }
    except Exception as e:
        logger.error(f"workflow_generate_ecosystem_branding failed: {e}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "ecosystem_id": ecosystem_id,
            "image_type": image_type,
        }
    finally:
        db.close()
