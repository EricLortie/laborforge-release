"""
Normalization Decision Tracking System

This module provides structured tracking of model normalization decisions
for debugging, analytics, and observability.
"""

from dataclasses import dataclass, asdict
from enum import Enum
from typing import List, Optional, Dict, Any
import logging

logger = logging.getLogger(__name__)

class Provider(Enum):
    """Canonical provider identifiers."""
    VERTEX_AI = "vertex_ai"
    HUGGINGFACE = "huggingface"
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"
    OLLAMA = "ollama"
    MISTRAL = "mistral"
    DEEPSEEK = "deepseek"
    GROQ = "groq"
    OPENROUTER = "openrouter"

class Capability(Enum):
    """Canonical capability identifiers."""
    TEXT_GENERATION = "text_generation"
    REALTIME = "realtime"
    EMBEDDINGS = "embeddings"
    IMAGE_ANALYSIS = "image_analysis"
    IMAGE_GENERATION = "image_generation"
    AUDIO_GENERATION = "audio_generation"
    AUDIO_TRANSCRIPTION = "audio_transcription"
    VIDEO_GENERATION = "video_generation"
    AVATAR_VIDEO_GENERATION = "avatar_video_generation"
    VIDEO_ANALYSIS = "video_analysis"
    CODE_GENERATION = "code_generation"
    REASONING = "reasoning"
    FUNCTION_CALLING = "function_calling"
    MULTIMODAL = "multimodal"

@dataclass(frozen=True)
class NormalizeDecision:
    """
    Immutable record of a model normalization decision.
    
    This captures the complete transformation applied to a model request,
    enabling debugging, analytics, and audit trails.
    """
    # Core identifiers
    provider: str
    capability: str
    requested_model: str
    final_model: str
    
    # Decision metadata
    actions: List[str]  # ["strip_realtime_suffix", "set_api_version_v1", "add_hf_prefix"]
    reason: Optional[str]  # Human-readable explanation
    warnings: List[str]  # Non-fatal issues that should be noted
    
    # Context for debugging
    decision_id: str  # Unique identifier for correlation
    timestamp: str  # ISO timestamp of decision
    
    # Additional context
    metadata: Dict[str, Any] = None
    
    def __post_init__(self):
        """Validate decision invariants."""
        if not self.actions:
            raise ValueError("NormalizeDecision must have at least one action")
        if not self.decision_id:
            raise ValueError("NormalizeDecision must have a decision_id")
        if not self.timestamp:
            raise ValueError("NormalizeDecision must have a timestamp")
    
    def was_changed(self) -> bool:
        """Return True if the model was actually modified."""
        return self.requested_model != self.final_model
    
    def has_warnings(self) -> bool:
        """Return True if there are any warnings."""
        return len(self.warnings) > 0
    
    def get_action_summary(self) -> str:
        """Return a human-readable summary of actions taken."""
        if not self.actions:
            return "No actions taken"
        return ", ".join(self.actions)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for logging/serialization."""
        return asdict(self)
    
    def log_decision(self, level: int = logging.INFO):
        """Log the decision with appropriate level."""
        if self.was_changed():
            logger.log(level, 
                "🔧 NORMALIZE DECISION: '%s' -> '%s' | Actions: %s | Reason: %s | ID: %s",
                self.requested_model, self.final_model, 
                self.get_action_summary(), self.reason or "N/A", self.decision_id
            )
        else:
            logger.log(level,
                "✅ NORMALIZE DECISION: No changes needed for '%s' | ID: %s",
                self.requested_model, self.decision_id
            )
        
        if self.has_warnings():
            for warning in self.warnings:
                logger.warning("⚠️ NORMALIZE WARNING: %s | ID: %s", warning, self.decision_id)

def create_decision_id() -> str:
    """Generate a unique decision ID for correlation."""
    import uuid
    return f"norm_{uuid.uuid4().hex[:8]}"

def create_timestamp() -> str:
    """Generate ISO timestamp for decision."""
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat() + "Z"

def normalize_provider_string(provider: str) -> Provider:
    """Normalize provider string to canonical enum."""
    provider_lower = (provider or "").lower().strip()

    # Map common variations to canonical values
    mapping = {
        "vertex": Provider.VERTEX_AI,
        "vertex_ai": Provider.VERTEX_AI,
        "google_vertex_ai": Provider.VERTEX_AI,
        "google-vertex-ai": Provider.VERTEX_AI,
        "vertex_ai_gemini": Provider.VERTEX_AI,
        "hf": Provider.HUGGINGFACE,
        "huggingface": Provider.HUGGINGFACE,
        "openai": Provider.OPENAI,
        "anthropic": Provider.ANTHROPIC,
        "gemini": Provider.GEMINI,
        "ollama": Provider.OLLAMA,
        # `ollama_chat` is LiteLLM's internal dispatch route (the /api/chat
        # endpoint that supports tools), not a separate provider. Treating
        # them as different keys split cost records: traffic dispatched via
        # `ollama_chat/` landed with `provider='ollama_chat'`, which the
        # ProviderModel pricing table (keyed `provider='ollama'`) didn't
        # match → `pricing_status='unknown'` accumulated. Observed live on
        # 2026-05-12: 101 unknown-pricing rows vs 90 correctly-priced.
        "ollama_chat": Provider.OLLAMA,
        "mistral": Provider.MISTRAL,
        "deepseek": Provider.DEEPSEEK,
        "groq": Provider.GROQ,
        "openrouter": Provider.OPENROUTER,
    }

    return mapping.get(provider_lower, Provider.OPENAI)  # Default fallback


def canonical_provider_name(provider: Optional[str]) -> str:
    """Return the canonical lowercase provider name as a plain string.

    Strips LiteLLM routing-variant suffixes (e.g. ``ollama_chat`` →
    ``ollama``) so cost records, pricing lookups, and integrity checks
    share one provider key per actual provider. Pass-through for unknown
    inputs — never coerces to a default (mis-attribution is worse than
    ``"unknown"``).

    Use this anywhere a provider string is about to be stored, queried,
    or compared as a key. Plain string return so storage paths don't
    have to round-trip through the Enum.

    Args:
        provider: Raw provider string from any source (LiteLLM
            ``custom_llm_provider``, agent config, prefix-on-model, etc.)

    Returns:
        Canonical lowercase string. Returns empty string for None / empty
        input so callers can treat falsy as "missing" uniformly.
    """
    if not provider:
        return ""
    s = str(provider).strip().lower()
    # Mirrors the Enum mapping. Keep these two in sync — a future provider
    # added there should usually get a string alias here too.
    aliases = {
        "ollama_chat": "ollama",
        "vertex": "vertex_ai",
        "google_vertex_ai": "vertex_ai",
        "google-vertex-ai": "vertex_ai",
        "vertex_ai_gemini": "vertex_ai",
        "hf": "huggingface",
    }
    return aliases.get(s, s)

def normalize_capability_string(capability: str) -> Capability:
    """Normalize capability string to canonical enum."""
    capability_lower = (capability or "").lower().strip()
    
    # Map common variations to canonical values
    mapping = {
        "text": Capability.TEXT_GENERATION,
        "text_generation": Capability.TEXT_GENERATION,
        "chat": Capability.TEXT_GENERATION,
        "completion": Capability.TEXT_GENERATION,
        "realtime": Capability.REALTIME,
        "live": Capability.REALTIME,
        "embedding": Capability.EMBEDDINGS,
        "embeddings": Capability.EMBEDDINGS,
        "image_analysis": Capability.IMAGE_ANALYSIS,
        "vision": Capability.IMAGE_ANALYSIS,
        "image_generation": Capability.IMAGE_GENERATION,
        "text_to_image": Capability.IMAGE_GENERATION,
        "audio_generation": Capability.AUDIO_GENERATION,
        "tts": Capability.AUDIO_GENERATION,
        "text_to_speech": Capability.AUDIO_GENERATION,
        "audio_transcription": Capability.AUDIO_TRANSCRIPTION,
        "stt": Capability.AUDIO_TRANSCRIPTION,
        "speech_to_text": Capability.AUDIO_TRANSCRIPTION,
        "video_generation": Capability.VIDEO_GENERATION,
        "text_to_video": Capability.VIDEO_GENERATION,
        "video_analysis": Capability.VIDEO_ANALYSIS,
        "code_generation": Capability.CODE_GENERATION,
        "code": Capability.CODE_GENERATION,
        "reasoning": Capability.REASONING,
        "function_calling": Capability.FUNCTION_CALLING,
        "tools": Capability.FUNCTION_CALLING,
        "multimodal": Capability.MULTIMODAL,
    }
    
    return mapping.get(capability_lower, Capability.TEXT_GENERATION)  # Default fallback

