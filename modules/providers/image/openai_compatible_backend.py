"""
OpenAI-compatible local image backend (LocalAI, et al.).

The minimum local image-generation capability. Targets any server that
exposes the OpenAI `/v1/images/generations` wire format — LocalAI is the
reference engine (diffusers / stablediffusion.cpp under the hood, pulls
weights from HuggingFace, runs SDXL on an 8 GB box, no API key).

Unlike the cloud backend, this one talks to LiteLLM's image path directly
with an explicit `openai/<model>` route + `api_base`, so it does NOT hit the
paid-call pricing guardrail in `LiteLLMUnifiedProvider` — local generation is
free and asserts $0. A best-effort $0 cost row is still recorded through the
same `UnifiedCostService` spine so attribution stays consistent; recording
never blocks a successful generation.
"""

from __future__ import annotations

import base64
import logging
import os
from typing import Any, Optional

from modules.providers.image.base import (
    ImageBackend,
    ImageGenerationArtifactError,
    ImageGenerationResult,
)
from modules.providers.image.extract import (
    extract_image_bytes_from_response,
    response_shape_summary,
)

logger = logging.getLogger(__name__)

# Default endpoint as seen from inside the API container (the dev-only
# `localai` compose service). Overridable for non-default hosts. Mirrors the
# shape of LF_LOCAL_MODELS_ENDPOINT for Ollama.
DEFAULT_IMAGE_ENDPOINT = "http://localai:8080"

# Engine-appropriate size cap for a LOCAL diffusion engine. Diffusion compute
# scales with pixel count, so a CPU engine can't meet cloud-class 1024²/1792²
# in a sane budget (≈30 min/image) — it overruns the request timeout and
# produces nothing. Clamp the longest side to this so generations actually
# complete (1024² → 512²). Tunable via LF_LOCAL_MODELS_IMAGE_MAX_DIM; raise on a
# GPU. A starter for the per-engine size profile in GENERATIVE_WORK_HOPPER.md.
DEFAULT_IMAGE_MAX_DIM = 512


def _max_dim_from_config(ecosystem_id: Optional[int]) -> Optional[int]:
    """Per-ecosystem `images.generation.max_dimension` (cascades eco→admin), or None.

    Lives under the already-whitelisted `images.*` settings namespace, so tenants
    configure local image sizing the same way they configure image variants.
    """
    if ecosystem_id is None:
        return None
    try:
        from modules.database import SessionLocal
        from modules.cascading_config import CascadingConfigManager

        db = SessionLocal()
        try:
            value = CascadingConfigManager(db).get_setting(
                ecosystem_id, "images.generation.max_dimension", None
            )
        finally:
            db.close()
        return int(value) if value else None
    except Exception:
        logger.debug("images.generation.max_dimension lookup failed", exc_info=True)
        return None


def _resolve_max_dim(ecosystem_id: Optional[int]) -> int:
    """Local image size cap: per-ecosystem config → env override → default."""
    cfg = _max_dim_from_config(ecosystem_id)
    if cfg:
        return cfg
    raw = (os.getenv("LF_LOCAL_MODELS_IMAGE_MAX_DIM", "") or "").strip()
    if raw:
        try:
            return int(raw)
        except ValueError:
            pass
    return DEFAULT_IMAGE_MAX_DIM


def _clamp_local_size(size: str, ecosystem_id: Optional[int] = None) -> str:
    """Clamp a ``WxH`` size so the longest side ≤ the resolved local max dimension.

    The cap is configurable per ecosystem (`images.generation.max_dimension`,
    cascading eco→admin), then `LF_LOCAL_MODELS_IMAGE_MAX_DIM`, then the default.
    Preserves aspect ratio and rounds to multiples of 64 (diffusion-friendly).
    Returns the input unchanged if it can't be parsed or is already within cap.
    """
    max_dim = _resolve_max_dim(ecosystem_id)
    try:
        w_str, h_str = str(size).lower().split("x", 1)
        w, h = int(w_str), int(h_str)
    except Exception:
        return size
    if w <= max_dim and h <= max_dim:
        return size
    scale = max_dim / float(max(w, h))
    nw = max(64, (int(w * scale) // 64) * 64)
    nh = max(64, (int(h * scale) // 64) * 64)
    return f"{nw}x{nh}"

# 1x1 transparent PNG — returned in TEST_MODE so tests can exercise the full
# generate() path without a running engine (mirrors the cloud provider stub).
_STUB_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


class OpenAICompatibleBackend(ImageBackend):
    """Local image generation via an OpenAI-compatible `/v1/images` server."""

    provider_keys = ("openai_compatible", "localai")

    def _resolve_endpoint(self) -> tuple[str, str]:
        """Resolve (api_base, api_key) from the call spec, then credentials, then env."""
        overrides = getattr(self.call_spec, "overrides", None) or {}
        api_base = overrides.get("api_base") or overrides.get("base_url") or overrides.get("endpoint")
        api_key = overrides.get("api_key")

        if not api_base:
            try:
                from modules.database import SessionLocal
                from modules.services.credential_service import UnifiedCredentialService

                db = SessionLocal()
                try:
                    creds = UnifiedCredentialService(db, self.ecosystem_id).get_provider_credentials(
                        self.provider_name
                    )
                    api_base = api_base or creds.custom_endpoint
                    api_key = api_key or creds.api_key
                finally:
                    db.close()
            except Exception:
                logger.debug("openai_compatible: credential lookup failed", exc_info=True)

        if not api_base:
            api_base = (os.getenv("LF_LOCAL_MODELS_IMAGE_ENDPOINT", "") or "").strip() or DEFAULT_IMAGE_ENDPOINT
        # OpenAI-compatible servers require *some* key string even when they
        # don't authenticate. LocalAI ignores it.
        return api_base, (api_key or "not-required")

    async def generate(
        self, *, prompt: str, size: str, n: int = 1, **opts: Any
    ) -> ImageGenerationResult:
        if os.getenv("TEST_MODE", "").strip().lower() == "true":
            return ImageGenerationResult(
                image_bytes=_STUB_PNG,
                provider_name=self.provider_name,
                model_name=self.model_name,
                litellm_model=f"openai/{self.model_name}",
                prompt=prompt,
                cost_usd=0.0,
                extra={"stub": True},
            )

        from litellm import aimage_generation as litellm_aimage_generation
        from modules.providers.litellm_cost_callback import call_context

        api_base, api_key = self._resolve_endpoint()
        # Clamp to an engine-appropriate size so a local (CPU) engine actually
        # finishes within budget instead of overrunning the request timeout.
        # Cap is per-ecosystem configurable (images.generation.max_dimension).
        size = _clamp_local_size(size, self.ecosystem_id)
        # `openai/<model>` makes LiteLLM use the OpenAI image route against our
        # custom api_base — the standard OpenAI-compatible pattern.
        litellm_model = f"openai/{self.model_name}"

        with call_context(
            ecosystem_id=self.ecosystem_id,
            operation="content.hero_image",
            extra_metadata={"size": size, "local_image_engine": self.provider_name},
        ):
            response = await litellm_aimage_generation(
                model=litellm_model,
                prompt=prompt,
                size=size,
                n=n,
                api_base=api_base,
                api_key=api_key,
            )

        image_data = await extract_image_bytes_from_response(response)
        if not image_data:
            summary = response_shape_summary(response)
            logger.error(
                "Local image generation returned no persistable artifact: ecosystem_id=%s "
                "provider=%s model=%s endpoint=%s response=%s",
                self.ecosystem_id,
                self.provider_name,
                self.model_name,
                api_base,
                summary,
            )
            raise ImageGenerationArtifactError(
                f"Local image generation returned no persistable artifact for {litellm_model}; "
                f"response={summary}"
            )

        self._record_free_usage(n=n)

        return ImageGenerationResult(
            image_bytes=image_data,
            provider_name=self.provider_name,
            model_name=self.model_name,
            litellm_model=litellm_model,
            prompt=prompt,
            cost_usd=0.0,
        )

    def _record_free_usage(self, *, n: int) -> None:
        """Record a best-effort $0 image_gen cost row. Never raises."""
        try:
            from modules.database import SessionLocal
            from modules.services.unified_cost_service import (
                MODALITY_IMAGE_GEN,
                UnifiedCostService,
                UsageRecord,
            )

            db = SessionLocal()
            try:
                service = UnifiedCostService(db)
                record_id = service.record_usage(
                    UsageRecord(
                        provider=self.provider_name,
                        model_name=self.model_name,
                        modality=MODALITY_IMAGE_GEN,
                        ecosystem_id=self.ecosystem_id,
                        image_count=max(n, 1),
                        provider_reported_cost_usd=0.0,
                        request_metadata={"local_image_engine": self.provider_name},
                    )
                )
                if record_id:
                    db.commit()
            finally:
                db.close()
        except Exception:
            logger.debug("openai_compatible: $0 usage metering skipped", exc_info=True)
