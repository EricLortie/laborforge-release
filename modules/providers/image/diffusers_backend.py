"""
Diffusers local image backend — the second local provider (for hardening).

A genuinely DIFFERENT runtime AND code path from the OpenAI-compatible/LocalAI
backend: it talks to a self-hosted Diffusers serving container over a small
NATIVE HTTP API (plain `POST /generate` → PNG bytes), with NO LiteLLM and NO
OpenAI image route in the path. That divergence is the point — an outage, hang,
or bug in one local engine doesn't take the other down, so the two can fail over
for each other.

HuggingFace is the weight/library source here (the `diffusers` library + HF Hub
weights), NOT the HF Inference API and NOT the existing `huggingface` *text*
provider. This backend is registered under its own `diffusers` provider key so
the two never entangle (separate registries anyway: this is the image factory,
that is the LLM provider registry).

Local = free: asserts $0 and records a best-effort $0 cost row through the same
`UnifiedCostService` spine as the OpenAI-compatible backend. Recording never
blocks a successful generation. See docs/architecture/LOCAL_IMAGE_GENERATION.md.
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
# Reuse the local-engine size clamp + TEST_MODE stub from the sibling backend so
# both local engines share one sizing policy (images.generation.max_dimension).
from modules.providers.image.openai_compatible_backend import _STUB_PNG, _clamp_local_size

logger = logging.getLogger(__name__)

# Endpoint as seen from inside the API container (the dev-only `diffusers`
# compose service). Overridable for non-default hosts.
DEFAULT_DIFFUSERS_ENDPOINT = "http://diffusers:8000"

# CPU diffusion is slow; a generous ceiling so a real generation completes
# instead of being cut off. Tunable via LF_DIFFUSERS_TIMEOUT_S; lower on a GPU.
DEFAULT_TIMEOUT_S = 600


class DiffusersBackend(ImageBackend):
    """Local image generation via a self-hosted Diffusers engine (native API)."""

    provider_keys = ("diffusers",)

    def _resolve_endpoint(self) -> str:
        """Resolve the engine base URL from call spec → credentials → env → default."""
        overrides = getattr(self.call_spec, "overrides", None) or {}
        api_base = overrides.get("api_base") or overrides.get("base_url") or overrides.get("endpoint")

        if not api_base:
            try:
                from modules.database import SessionLocal
                from modules.services.credential_service import UnifiedCredentialService

                db = SessionLocal()
                try:
                    creds = UnifiedCredentialService(db, self.ecosystem_id).get_provider_credentials(
                        self.provider_name
                    )
                    api_base = creds.custom_endpoint
                finally:
                    db.close()
            except Exception:
                logger.debug("diffusers: credential lookup failed", exc_info=True)

        if not api_base:
            api_base = (os.getenv("LF_DIFFUSERS_ENDPOINT", "") or "").strip() or DEFAULT_DIFFUSERS_ENDPOINT
        return str(api_base).rstrip("/")

    def _timeout(self) -> int:
        raw = (os.getenv("LF_DIFFUSERS_TIMEOUT_S", "") or "").strip()
        if raw:
            try:
                return int(raw)
            except ValueError:
                pass
        return DEFAULT_TIMEOUT_S

    async def generate(
        self, *, prompt: str, size: str, n: int = 1, **opts: Any
    ) -> ImageGenerationResult:
        if os.getenv("TEST_MODE", "").strip().lower() == "true":
            return ImageGenerationResult(
                image_bytes=_STUB_PNG,
                provider_name=self.provider_name,
                model_name=self.model_name,
                litellm_model=f"diffusers/{self.model_name}",
                prompt=prompt,
                cost_usd=0.0,
                extra={"stub": True},
            )

        import aiohttp

        endpoint = self._resolve_endpoint()
        # Same per-ecosystem local size cap as the OpenAI-compatible engine.
        size = _clamp_local_size(size, self.ecosystem_id)
        try:
            w_str, h_str = str(size).lower().split("x", 1)
            width, height = int(w_str), int(h_str)
        except Exception:
            width = height = 512

        payload: dict[str, Any] = {
            "prompt": prompt,
            "model": self.model_name,
            "width": width,
            "height": height,
        }
        # Pass through optional engine controls the caller supplied.
        for key in ("steps", "guidance_scale", "negative_prompt", "seed"):
            if opts.get(key) is not None:
                payload[key] = opts[key]

        image_data: Optional[bytes] = None
        timeout = aiohttp.ClientTimeout(total=self._timeout())
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(f"{endpoint}/generate", json=payload) as resp:
                if resp.status >= 400:
                    body = (await resp.text())[:300]
                    raise ImageGenerationArtifactError(
                        f"diffusers engine error HTTP {resp.status} for {self.model_name}: {body}"
                    )
                ctype = resp.headers.get("Content-Type", "")
                if ctype.startswith("image/"):
                    image_data = await resp.read()
                else:
                    # JSON fallback: {"image_base64": "..."} or {"images": ["..."]}.
                    data = await resp.json()
                    b64 = data.get("image_base64") or (data.get("images") or [None])[0]
                    if b64:
                        image_data = base64.b64decode(b64)

        if not image_data:
            raise ImageGenerationArtifactError(
                f"diffusers engine returned no image for {self.model_name} (endpoint={endpoint})"
            )

        self._record_free_usage(n=n)

        return ImageGenerationResult(
            image_bytes=image_data,
            provider_name=self.provider_name,
            model_name=self.model_name,
            litellm_model=f"diffusers/{self.model_name}",
            prompt=prompt,
            cost_usd=0.0,
        )

    async def health(self) -> bool:
        """Reachability probe against the engine's /healthz."""
        import aiohttp

        endpoint = self._resolve_endpoint()
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as session:
                async with session.get(f"{endpoint}/healthz") as resp:
                    return resp.status < 400
        except Exception:
            return False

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
            logger.debug("diffusers: $0 usage metering skipped", exc_info=True)
