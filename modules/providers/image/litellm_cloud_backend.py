"""
Cloud image-generation backend (LiteLLM).

Serves the paid cloud providers (DALL·E, OpenRouter-routed FLUX/SD,
Gemini-image) and is the factory's default for any provider not explicitly
registered as a native local engine. This is a faithful lift of the original
`hero_image._generate_image_bytes` cloud path: it routes through
`LiteLLMUnifiedProvider`, so the per-image pricing guardrail and full cost
metering are preserved exactly as before.
"""

from __future__ import annotations

import logging
import re
from typing import Any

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


class LiteLLMCloudBackend(ImageBackend):
    """Image generation via LiteLLM for cloud providers."""

    provider_keys = (
        "openai",
        "openrouter",
        "gemini",
        "google",
        "vertex_ai",
        "vertex",
        "azure",
    )

    async def generate(
        self, *, prompt: str, size: str, n: int = 1, **opts: Any
    ) -> ImageGenerationResult:
        # Lazy imports: keep the provider/cost stack out of module load so the
        # factory and tests can import backends without pulling LiteLLM.
        from modules.providers.litellm_unified import LiteLLMUnifiedProvider
        from modules.providers.litellm_cost_callback import call_context

        litellm_model = getattr(self.call_spec, "litellm_model", None)

        provider = LiteLLMUnifiedProvider(
            provider=self.provider_name,
            ecosystem_id=self.ecosystem_id,
            runtime_call_spec=self.call_spec,
        )

        # Native Google/Gemini image models return bytes via chat completion +
        # modalities. OpenRouter uses the same model IDs (e.g.
        # google/gemini-2.5-flash-image) but must go through LiteLLM
        # image_generation — the multimodal chat path is wrong and fails.
        _gemini_image_id = bool(
            re.search(r"gemini", self.model_name, re.IGNORECASE)
            and re.search(r"image", self.model_name, re.IGNORECASE)
        )
        is_gemini = _gemini_image_id and self.provider_name in (
            "gemini",
            "google",
            "vertex_ai",
            "vertex",
        )

        # The `operation` tag on call_context lands in the cost row's
        # request_metadata.task_id (read by the attribution-quality check).
        with call_context(
            ecosystem_id=self.ecosystem_id,
            operation="content.hero_image",
            extra_metadata={"size": size, "is_gemini": is_gemini},
        ):
            if is_gemini:
                response = await provider.acompletion(
                    messages=[{"role": "user", "content": prompt}],
                    modalities=["image", "text"],
                    operation="hero_image_generation",
                    request_metadata={"size": size, "is_gemini": True},
                )
            else:
                response = await provider.aimage_generation(
                    prompt=prompt,
                    size=size,
                    quality="standard",
                    n=n,
                    operation="hero_image_generation",
                    request_metadata={"size": size, "is_gemini": False},
                )

        image_data = await extract_image_bytes_from_response(response)
        if not image_data:
            summary = response_shape_summary(response)
            logger.error(
                "Image generation returned no persistable artifact: ecosystem_id=%s model=%s response=%s",
                self.ecosystem_id,
                litellm_model,
                summary,
            )
            raise ImageGenerationArtifactError(
                f"Image generation returned no persistable artifact for {litellm_model}; response={summary}"
            )

        return ImageGenerationResult(
            image_bytes=image_data,
            provider_name=self.provider_name,
            model_name=self.model_name,
            litellm_model=litellm_model,
            prompt=prompt,
        )
