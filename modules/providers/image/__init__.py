"""
Image-generation backends.

A first-class provider abstraction for image generation, parallel to the LLM
provider factory. Callers use `get_image_backend(...)`; backends own their
transport and metering. See `docs/architecture/LOCAL_IMAGE_GENERATION.md`.
"""

from modules.providers.image.base import (
    ImageBackend,
    ImageGenerationArtifactError,
    ImageGenerationResult,
)
from modules.providers.image.factory import get_image_backend, register_image_backend

# Import backends for the side effect of registering them in the factory.
from modules.providers.image.litellm_cloud_backend import LiteLLMCloudBackend  # noqa: F401
from modules.providers.image.openai_compatible_backend import OpenAICompatibleBackend  # noqa: F401

__all__ = [
    "ImageBackend",
    "ImageGenerationArtifactError",
    "ImageGenerationResult",
    "get_image_backend",
    "register_image_backend",
    "LiteLLMCloudBackend",
    "OpenAICompatibleBackend",
]
