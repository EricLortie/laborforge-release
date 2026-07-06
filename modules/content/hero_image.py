"""
Document hero image helpers.

Used by the document-summarization workflow to ensure a Summary carries a
`hero_image_url` in `Summary.extended_data` when possible.

Rules:
- Never hardcode model names: use UnifiedModelResolver for image_generation.
- Prefer extracting an existing image URL from markdown/HTML content.
- Paid image generation is opt-in via feature flags.
- If no image_generation capability is configured, generation is skipped gracefully.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from io import BytesIO
from typing import Any, Dict, Optional

from fastapi import UploadFile

from modules.database import SessionLocal
from modules.models import Content, Summary
from modules.providers.image.base import ImageGenerationArtifactError  # re-exported for back-compat
from modules.services.file_storage_service import FileStorageService
from modules.services.image_upload_service import ImageUploadService
from modules.utils import safe_image_url

logger = logging.getLogger(__name__)

__all__ = ["ImageGenerationArtifactError", "ensure_document_hero_image"]


def _auto_generate_document_hero_images_enabled(db: Any, ecosystem_id: int) -> bool:
    """Return whether paid document hero image generation is enabled."""
    try:
        from modules.cascading_config import CascadingConfigManager

        cfg = CascadingConfigManager(db)
        return cfg.check_feature_flag(
            ecosystem_id,
            "content_management.auto_generate_document_hero_images",
            default=False,
        )
    except Exception:
        logger.warning(
            "Could not read auto_generate_document_hero_images flag for ecosystem %s",
            ecosystem_id,
            exc_info=True,
        )
        return False


def _extract_first_image_url(text: str) -> Optional[str]:
    """
    Extract a likely "hero" image URL from markdown/HTML-ish text.

    This is intentionally conservative: we only return URLs that are already
    safe for rendering in the browser.
    """
    if not isinstance(text, str) or not text:
        return None

    # 1) OpenGraph / social meta tags
    meta_patterns = [
        r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+name=["\']twitter:image:src["\'][^>]+content=["\']([^"\']+)["\']',
    ]
    for pat in meta_patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m:
            url = safe_image_url(m.group(1))
            if url:
                return url

    # 2) HTML <img src="...">
    m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', text, flags=re.IGNORECASE)
    if m:
        url = safe_image_url(m.group(1))
        if url:
            return url

    # 3) Markdown image: ![alt](url "title")
    m = re.search(r'!\[[^\]]*\]\(([^)\s]+)', text)
    if m:
        url = safe_image_url(m.group(1))
        if url:
            return url

    return None


async def _read_text_prefix_from_storage(storage: FileStorageService, canonical_key: str) -> str:
    """
    Read a small prefix of a stored file for quick parsing.
    """
    file_data = await storage.download_file_by_key(canonical_key=canonical_key)
    if not file_data:
        return ""

    try:
        if isinstance(file_data, (bytes, bytearray)):
            raw = bytes(file_data[:262144])
        elif hasattr(file_data, "read"):
            try:
                raw = file_data.read(262144)
            except TypeError:
                raw = file_data.read()
                raw = raw[:262144] if isinstance(raw, (bytes, bytearray)) else raw
            try:
                file_data.close()
            except Exception:
                pass
            if not isinstance(raw, (bytes, bytearray)):
                raw = bytes(raw)
        else:
            raw = bytes(file_data)
            raw = raw[:262144]
    except Exception:
        return ""

    try:
        return raw.decode("utf-8", errors="ignore")
    except Exception:
        return ""


async def _generate_image_bytes(
    *,
    ecosystem_id: int,
    prompt: str,
    size: str = "1792x1024",
) -> Optional[Dict[str, Any]]:
    """
    Generate image bytes using the configured image_generation capability.

    Resolves the image_generation model, then dispatches to the matching
    image backend (cloud via LiteLLM, or a local engine) through the image
    backend factory. Returns dict with keys: image_bytes, provider_name,
    model_name, litellm_model, prompt. Returns None if no model configured.
    """
    from modules.providers.image import get_image_backend
    from modules.providers.unified_model_resolver import UnifiedModelResolver, ModelResolutionScope
    from modules.services.model_name_parser import ModelNameParser

    resolver = UnifiedModelResolver()
    scope = ModelResolutionScope(ecosystem_id=ecosystem_id, capability="image_generation")
    call_spec = resolver.resolve_model(scope)
    if not call_spec or not call_spec.litellm_model:
        return None

    provider_name, model_name = ModelNameParser.parse_provider_model(call_spec.litellm_model)
    backend = get_image_backend(
        provider_name=provider_name,
        ecosystem_id=ecosystem_id,
        call_spec=call_spec,
        model_name=model_name,
    )
    result = await backend.generate(prompt=prompt, size=size, n=1)
    return result.as_dict()


async def ensure_document_hero_image(
    *,
    content_id: int,
    ecosystem_id: int,
    summary_id: int | None = None,
) -> Dict[str, Any]:
    """
    Ensure Summary.extended_data includes a `hero_image_url` for a document summary.

    Used as a workflow function_call node. Returns a small dict that is safe to store in workflow state.
    """
    db = SessionLocal()
    try:
        content = db.query(Content).filter(Content.id == content_id, Content.ecosystem_id == ecosystem_id).first()
        if not content:
            return {"success": False, "skipped": True, "reason": "content_not_found", "content_id": content_id}

        # Be robust to workflow state passing "None" as a string (common in JSON-based workflow state).
        coerced_summary_id: int | None = None
        try:
            from modules.utils.resource_reference import _coerce_resource_id
            coerced_summary_id = _coerce_resource_id(summary_id, "summary_id")
        except Exception:
            coerced_summary_id = None

        summary = None
        if coerced_summary_id is not None:
            summary = db.query(Summary).filter(Summary.id == coerced_summary_id, Summary.ecosystem_id == ecosystem_id).first()
        if not summary:
            # NOTE: The unique constraint is on (subject_type, subject_id) only, not ecosystem_id.
            summary = db.query(Summary).filter(
                Summary.subject_type == "document",
                Summary.subject_id == content_id,
            ).first()

        if not summary:
            return {"success": False, "skipped": True, "reason": "summary_not_found", "content_id": content_id}

        ext = (summary.extended_data or {}) if isinstance(summary.extended_data, dict) else {}
        ext = dict(ext)

        existing_url = safe_image_url(ext.get("hero_image_url"))
        if existing_url:
            return {
                "success": True,
                "skipped": True,
                "reason": "already_set",
                "content_id": content_id,
                "summary_id": summary.id,
                "hero_image_url": existing_url,
                "source": ext.get("hero_image_source") or "existing",
            }

        # Try extraction (markdown/html only)
        filename = (content.filename or "").lower()
        extn = filename.rsplit(".", 1)[-1] if "." in filename else ""
        if extn in ("md", "markdown", "html", "htm", "txt"):
            storage = FileStorageService(db, ecosystem_id)
            prefix = await _read_text_prefix_from_storage(storage, content.path)
            extracted = _extract_first_image_url(prefix)
            if extracted:
                ext["hero_image_url"] = extracted
                ext["hero_image_source"] = "extracted"
                ext["hero_image_extracted_at"] = datetime.now(timezone.utc).isoformat()
                summary.extended_data = ext
                db.commit()
                db.refresh(summary)
                return {
                    "success": True,
                    "content_id": content_id,
                    "summary_id": summary.id,
                    "hero_image_url": extracted,
                    "source": "extracted",
                }

        # Try generating only when explicitly enabled. Extracted images above are free;
        # provider-backed generation can be materially more expensive than token rows.
        if not _auto_generate_document_hero_images_enabled(db, ecosystem_id):
            return {
                "success": True,
                "skipped": True,
                "reason": "auto_generate_document_hero_images_disabled",
                "content_id": content_id,
                "summary_id": summary.id,
            }

        # Try generating (only if image_generation capability is configured)
        title = (summary.title or content.filename or f"Document #{content_id}").strip()
        try:
            from modules.cascading_config import CascadingConfigManager
            cfg = CascadingConfigManager(db)
            # Get ecosystem style guide for consistent branding across all generated images
            style_guide = cfg.get_setting(ecosystem_id, "style_guide", default="")
            if style_guide:
                style_guide = f"Style: {style_guide.strip()}"
            prompt = cfg.get_system_prompt_template(
                template_key="content.hero_image",
                ecosystem_id=ecosystem_id,
                title=title,
                style_guide=style_guide,
            )
        except Exception:
            # Final fallback (should be rare once prompt templates are seeded).
            prompt = (
                f"Create a wide, full-bleed hero image for a document titled '{title}'. "
                "16:9 landscape banner. No text. No borders or frames. Do not place the artwork inside a centered square."
            )
        gen = await _generate_image_bytes(ecosystem_id=ecosystem_id, prompt=prompt, size="1792x1024")
        if not gen:
            return {"success": True, "skipped": True, "reason": "no_image_found_or_configured", "content_id": content_id}

        image_bytes = gen["image_bytes"]
        content_type = "image/png"
        filename_out = f"hero_content_{content_id}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.png"
        upload_file = UploadFile(filename=filename_out, file=BytesIO(image_bytes), headers={"content-type": content_type})

        image_service = ImageUploadService(db, ecosystem_id)
        upload_result = await image_service.upload_image(
            file=upload_file,
            entity_type="content",
            entity_id=content_id,
            image_type="hero_image",
            max_size_mb=10,
            user_id=None,
            agent_id=summary.generated_by_agent_id,
        )
        if not upload_result.get("success"):
            return {"success": False, "skipped": False, "reason": "upload_failed", "content_id": content_id}

        hero_url = safe_image_url(upload_result.get("url"))
        if not hero_url:
            return {"success": False, "skipped": False, "reason": "invalid_uploaded_url", "content_id": content_id}

        ext["hero_image_url"] = hero_url
        ext["hero_image_source"] = "generated"
        ext["hero_image_generated_at"] = datetime.now(timezone.utc).isoformat()
        ext["hero_image_generation_prompt"] = gen.get("prompt")
        ext["hero_image_generation_model"] = gen.get("litellm_model")
        ext["hero_image_file_id"] = upload_result.get("file_id")
        ext["hero_image_canonical_key"] = upload_result.get("canonical_key")
        summary.extended_data = ext

        try:
            from modules.models import FileRecord

            file_record = db.query(FileRecord).filter(FileRecord.id == upload_result.get("file_id")).first()
            if file_record:
                metadata = file_record.processing_metadata if isinstance(file_record.processing_metadata, dict) else {}
                metadata.update(
                    {
                        "generation_prompt": gen.get("prompt"),
                        "generation_model": gen.get("litellm_model"),
                        "generation_provider": gen.get("provider_name"),
                        "summary_id": summary.id,
                        "content_id": content_id,
                        "display_surface": "summary_hero_image",
                    }
                )
                file_record.processing_metadata = metadata
        except Exception:
            logger.warning("Failed to annotate generated hero image file metadata", exc_info=True)

        db.commit()
        db.refresh(summary)

        return {
            "success": True,
            "content_id": content_id,
            "summary_id": summary.id,
            "hero_image_url": hero_url,
            "source": "generated",
        }
    except Exception as e:
        logger.error("ensure_document_hero_image failed: %s", e, exc_info=True)
        return {"success": False, "skipped": False, "reason": "exception", "error": str(e), "content_id": content_id}
    finally:
        db.close()

