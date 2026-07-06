"""
Image-backend factory + registry.

The single entry point callers use to obtain an `ImageBackend` for a resolved
provider. Mirrors `providers.factory.get_llm_client` for LLMs.

Resolution: provider name → registered backend, falling back to the cloud
backend for anything not explicitly registered. So adding a cloud provider is
free, and adding a local engine is `register_image_backend(MyBackend)` + a
provider→model entry in the local overlay — no caller, resolver, or cost-spine
changes.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Type

from modules.providers.image.base import ImageBackend
from modules.providers.image.diffusers_backend import DiffusersBackend
from modules.providers.image.litellm_cloud_backend import LiteLLMCloudBackend
from modules.providers.image.openai_compatible_backend import OpenAICompatibleBackend

logger = logging.getLogger(__name__)

_REGISTRY: Dict[str, Type[ImageBackend]] = {}


def register_image_backend(cls: Type[ImageBackend]) -> Type[ImageBackend]:
    """Register a backend under each of its `provider_keys`. Idempotent."""
    for key in cls.provider_keys:
        _REGISTRY[key.lower()] = cls
    return cls


def get_image_backend(
    *,
    provider_name: str,
    ecosystem_id: int,
    call_spec: Any,
    model_name: str,
) -> ImageBackend:
    """Return a backend instance for `provider_name`.

    Unknown providers fall back to the cloud (LiteLLM) backend, preserving the
    pre-factory behavior for every existing cloud provider.
    """
    cls = _REGISTRY.get((provider_name or "").lower(), LiteLLMCloudBackend)
    logger.debug("Image backend for provider=%r -> %s", provider_name, cls.__name__)
    return cls(
        ecosystem_id=ecosystem_id,
        call_spec=call_spec,
        provider_name=provider_name,
        model_name=model_name,
    )


# Register the cloud backend's explicit provider keys. (It is also the default
# fallback, so this is for clarity/introspection rather than necessity.)
register_image_backend(LiteLLMCloudBackend)
# Local engines.
register_image_backend(OpenAICompatibleBackend)
register_image_backend(DiffusersBackend)
