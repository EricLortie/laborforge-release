"""
Runtime Call Specification for LaborForge

This module defines the immutable RuntimeCallSpec that serves as the single source
of truth for model resolution and LiteLLM calls. It eliminates the class of bugs
caused by multiple normalization paths and late model mutations.
"""

from dataclasses import dataclass
from typing import Dict, Any, Optional
import logging

from modules.providers.log_redaction import redact_sensitive_params

logger = logging.getLogger(__name__)

@dataclass(frozen=True)
class RuntimeCallSpec:
    """
    Immutable specification for LLM calls that enforces invariants
    and eliminates model name mutation bugs.
    """
    provider_key: str
    litellm_model: str
    overrides: Dict[str, Any]
    
    def __post_init__(self):
        """Validate invariants after initialization."""
        self.assert_invariants()
    
    def assert_invariants(self):
        """
        Enforce critical invariants that prevent common model resolution bugs.
        
        Raises:
            AssertionError: If any invariant is violated
        """
        # No whitespace in model name. Checked first, before any structural
        # parsing: leading/trailing space corrupts the prefix split below — e.g.
        # " openai/gpt-4".split("/")[0] == " openai", which would mis-fire the
        # provider-match assertion ("Route/provider mismatch") instead of
        # surfacing the real, actionable problem. Keep this ahead of the split.
        assert self.litellm_model == self.litellm_model.strip(), f"Whitespace in model: '{self.litellm_model}'"

        # Must be prefixed: provider/model-or-deployment
        assert "/" in self.litellm_model, f"Unprefixed route: {self.litellm_model}"

        # Provider key must match the prefix. Special case: Ollama is routed
        # through LiteLLM's `ollama_chat/` prefix (vs the legacy `ollama/`)
        # because /api/chat is the only Ollama endpoint that supports the
        # `tools` parameter and returns proper tool_calls. Both prefixes map
        # to the same provider key.
        pfx, model_part = self.litellm_model.split("/", 1)
        valid_prefixes = {self.provider_key}
        if self.provider_key == "ollama":
            valid_prefixes.add("ollama_chat")
        assert pfx in valid_prefixes, (
            f"Route/provider mismatch: {self.litellm_model} vs {self.provider_key}"
        )

        # Model part should not be empty
        assert model_part, f"Empty model part in route: {self.litellm_model}"

        # Guard against double-prefix (e.g., "openai/openai/gpt-4"). The factory's
        # _normalize_native_model strips these, but callers may construct directly.
        assert not model_part.startswith(f"{self.provider_key}/"), (
            f"Double-prefixed route: {self.litellm_model} (model part redundantly starts with '{self.provider_key}/')"
        )
        
        # Overrides should be a dict
        assert isinstance(self.overrides, dict), f"Overrides must be dict, got {type(self.overrides)}"
    
    def to_litellm_kwargs(self, **additional_kwargs) -> Dict[str, Any]:
        """
        Convert to LiteLLM-compatible kwargs with overrides applied.
        
        Args:
            **additional_kwargs: Additional parameters to include
            
        Returns:
            Dict suitable for passing to litellm.completion()
        """
        # Start with overrides (highest priority)
        kwargs = self.overrides.copy()
        
        # Add additional kwargs (medium priority)
        kwargs.update(additional_kwargs)
        
        # Always set model from spec (highest priority)
        kwargs["model"] = self.litellm_model
        
        return kwargs
    
    def get_correlation_id(self, conversation_id: Optional[int] = None, agent_id: Optional[int] = None, request_id: Optional[str] = None) -> str:
        """
        Generate correlation ID for logging and debugging.
        
        Args:
            conversation_id: Conversation ID
            agent_id: Agent ID  
            request_id: Request ID
            
        Returns:
            Correlation ID string
        """
        parts = []
        if conversation_id is not None:
            parts.append(f"conv:{conversation_id}")
        if agent_id is not None:
            parts.append(f"agent:{agent_id}")
        if request_id:
            parts.append(f"req:{request_id}")
        
        # Always include provider and model for identification
        parts.append(f"route:{self.litellm_model}")
        
        return ":".join(parts)
    
    def log_call_details(self, conversation_id: Optional[int] = None, agent_id: Optional[int] = None, request_id: Optional[str] = None):
        """
        Log call details with correlation ID for debugging.
        
        Args:
            conversation_id: Conversation ID
            agent_id: Agent ID
            request_id: Request ID
        """
        corr_id = self.get_correlation_id(conversation_id, agent_id, request_id)

        # Mask credentials (api_key, named variants, auth headers) for logging.
        safe_overrides = redact_sensitive_params(self.overrides or {})

        logger.info(
            "LLM_CALL %s route=%s overrides=%s",
            corr_id,
            self.litellm_model,
            safe_overrides
        )

    def __repr__(self) -> str:
        """String representation for debugging (credentials masked)."""
        safe_overrides = redact_sensitive_params(self.overrides or {})
        return f"RuntimeCallSpec(provider='{self.provider_key}', model='{self.litellm_model}', overrides={safe_overrides})"


def create_runtime_call_spec(
    provider_key: str,
    native_model: str,
    overrides: Optional[Dict[str, Any]] = None
) -> RuntimeCallSpec:
    """
    Factory function to create RuntimeCallSpec with proper normalization.
    
    Args:
        provider_key: Provider identifier (e.g., 'ollama', 'huggingface')
        native_model: Native model name from discovery/storage
        overrides: Provider-specific overrides
        
    Returns:
        RuntimeCallSpec with validated invariants
    """
    if overrides is None:
        overrides = {}
    
    # Normalize the native model name
    logger.info(f"🔍 RUNTIME_CALL_SPEC: provider_key='{provider_key}', native_model='{native_model}' (BEFORE normalization)")
    normalized_model = _normalize_native_model(provider_key, native_model)
    logger.info(f"🔍 RUNTIME_CALL_SPEC: normalized_model='{normalized_model}' (AFTER normalization)")

    # Create the LiteLLM model route. For Ollama specifically, route through
    # the `ollama_chat/` LiteLLM prefix instead of `ollama/`. The `ollama/`
    # prefix uses /api/generate (text-completion only), while `ollama_chat/`
    # uses /api/chat — which honors the `tools` parameter and returns proper
    # `tool_calls` in the response. Without this, agents emit raw JSON blobs
    # in content text and the platform can't extract the function call.
    if provider_key == "ollama":
        litellm_model = f"ollama_chat/{normalized_model}"
    else:
        litellm_model = f"{provider_key}/{normalized_model}"
    logger.info(f"🔍 RUNTIME_CALL_SPEC: litellm_model='{litellm_model}' (FINAL)")
    
    return RuntimeCallSpec(
        provider_key=provider_key,
        litellm_model=litellm_model,
        overrides=overrides
    )


def _normalize_native_model(provider_key: str, native_model: str) -> str:
    """
    Normalize native model name based on provider-specific rules.

    Args:
        provider_key: Provider identifier
        native_model: Native model name

    Returns:
        Normalized model name
    """
    if not native_model:
        raise ValueError(f"Empty model name for provider {provider_key}")

    # Strip whitespace
    model = native_model.strip()

    # Defensive: strip redundant provider prefix. An agent seeded as
    # provider="openai", model="openai/gpt-4" must not produce "openai/openai/gpt-4".
    # The invariant below (pfx == provider_key) would silently pass it, and the
    # duplicate would then be keyed inconsistently across circuit breaker, health
    # metrics, and telemetry. Strip once, at the canonical normalization point.
    redundant_prefix = f"{provider_key}/"
    if model.startswith(redundant_prefix):
        stripped = model[len(redundant_prefix):]
        if stripped:
            logger.warning(
                "Stripping redundant provider prefix '%s' from model '%s' → '%s'",
                redundant_prefix, model, stripped,
            )
            model = stripped

    # Provider-specific normalization rules
    if provider_key == "gemini":
        # Strip Google's 'models/' prefix
        if model.startswith("models/"):
            model = model[7:]  # Remove "models/" prefix
    elif provider_key == "huggingface":
        # Preserve organization/model format (e.g., "openai/gpt-oss-20b")
        # No normalization needed
        pass
    elif provider_key == "ollama":
        # Use model name as-is
        # No normalization needed
        pass
    elif provider_key == "openai":
        # Use model name as-is
        # No normalization needed
        pass
    elif provider_key == "anthropic":
        # Use model name as-is
        # No normalization needed
        pass
    elif provider_key == "mistral":
        # Use model name as-is
        # No normalization needed
        pass
    elif provider_key == "openrouter":
        # Use provider detector for consistent normalization
        from modules.providers.provider_detector import ProviderDetector
        model = ProviderDetector.normalize_model_for_provider(provider_key, model)
    else:
        # Default: no normalization
        logger.warning(f"Unknown provider {provider_key}, using model as-is: {model}")
    
    # Final validation
    if not model:
        raise ValueError(f"Model name became empty after normalization for provider {provider_key}")
    
    return model


def validate_runtime_call_spec(spec: RuntimeCallSpec) -> bool:
    """
    Validate a RuntimeCallSpec without raising exceptions.
    
    Args:
        spec: RuntimeCallSpec to validate
        
    Returns:
        True if valid, False otherwise
    """
    try:
        spec.assert_invariants()
        return True
    except AssertionError as e:
        logger.error(f"RuntimeCallSpec validation failed: {e}")
        return False
    except Exception as e:
        logger.error(f"Unexpected error validating RuntimeCallSpec: {e}")
        return False
