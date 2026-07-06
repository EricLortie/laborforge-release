"""
Image-generation backend abstraction.

Parallel to the LLM provider factory (`get_llm_client`), this defines the
contract every image-generation engine implements. A backend owns its own
transport AND its own metering: paid cloud backends route through
`LiteLLMUnifiedProvider` (per-image pricing guardrail + full cost rows),
while free/local backends talk to their engine directly and assert $0.

Callers never construct backends — they go through
`modules.providers.image.factory.get_image_backend`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, ClassVar, Dict, Optional, Tuple


class ImageGenerationArtifactError(RuntimeError):
    """Raised when an image-generation call returns no persistable image."""


@dataclass
class ImageGenerationResult:
    """Normalized result every backend returns.

    `as_dict()` reproduces the exact shape historically returned by
    `hero_image._generate_image_bytes`, so existing consumers
    (`EntityImageService`, `ensure_document_hero_image`, `api/avatars`)
    need no changes.
    """

    image_bytes: bytes
    provider_name: str
    model_name: str
    prompt: str
    litellm_model: Optional[str] = None
    cost_usd: float = 0.0
    extra: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "image_bytes": self.image_bytes,
            "provider_name": self.provider_name,
            "model_name": self.model_name,
            "litellm_model": self.litellm_model,
            "prompt": self.prompt,
        }


class ImageBackend(ABC):
    """One image-generation engine.

    Subclasses set `provider_keys` (the provider names they serve) and are
    registered in the factory. The factory falls back to the cloud backend
    for any provider not explicitly registered, so adding cloud providers is
    free and adding a local engine is a drop-a-driver + register operation.
    """

    #: Provider names this backend serves (lowercased at registration).
    provider_keys: ClassVar[Tuple[str, ...]] = ()

    def __init__(
        self,
        *,
        ecosystem_id: int,
        call_spec: Any,
        provider_name: str,
        model_name: str,
    ) -> None:
        self.ecosystem_id = ecosystem_id
        self.call_spec = call_spec
        self.provider_name = provider_name
        self.model_name = model_name

    @abstractmethod
    async def generate(
        self, *, prompt: str, size: str, n: int = 1, **opts: Any
    ) -> ImageGenerationResult:
        """Generate `n` image(s) and return the first as bytes.

        `opts` carries optional engine-specific controls (sampler, seed,
        LoRA, …). The minimum contract is prompt + size; backends ignore
        opts they don't understand.
        """

    async def health(self) -> bool:
        """Cheap reachability probe. Default True; engines override."""
        return True
