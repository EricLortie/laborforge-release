"""
LiteLLM Unified Provider for LaborForge

This module provides a LiteLLM-first implementation that follows best practices
while preserving LaborForge's ecosystem architecture and multi-tenant isolation.

Key principles:
1. Use LiteLLM directly instead of wrapping it
2. Follow LiteLLM's standard patterns and conventions
3. Preserve LaborForge's configuration hierarchy
4. Maintain multi-tenant isolation
5. Support dynamic model discovery
6. Use RuntimeCallSpec for immutable model resolution
7. Respect concurrency limits for local LLM providers (Ollama)
"""

import logging
import json
import hashlib
import os
import time
import uuid
from typing import Dict, Any, List, Optional, Iterator, Tuple
from modules.providers.base import BaseLLMClient
from modules.log_handlers.database_handler import LoggingContext
from modules.providers.unified_model_resolver import UnifiedModelResolver, ModelResolutionScope
from modules.providers.runtime_call_spec import RuntimeCallSpec
from modules.providers.log_redaction import redact_sensitive_params
from modules.providers.litellm_config_manager import LiteLLMConfigManager
from modules.providers.gemini_model_guard import normalize_gemini_model_decision
from modules.providers.decision_normalizer import normalize_model_request
from modules.providers.normalize_decision import Provider, Capability
from modules.providers.llm_concurrency import get_llm_semaphore_sync
from modules.providers.llm_priority import get_current_priority

# NOTE: Priority-based concurrency control is now handled by litellm_prefix_guard.py
# which wraps ALL litellm calls (completion, embedding, etc.) with the priority semaphore.
# The only place we still need explicit semaphore control is for direct HTTP calls
# that bypass LiteLLM (e.g., direct Ollama embedding requests).

logger = logging.getLogger(__name__)

# Import capability manager for model capability detection
# This replaces hardcoded model lists with dynamic capability lookup
from modules.providers.capability_data import get_capability_manager
from modules.providers.credit_exhaustion_signals import error_message_indicates_provider_credit_exhaustion

# Hard pre-flight guards on every LLM call. Imported here so every entry point
# (chat, acompletion, embeddings, chat_stream, aimage_generation) can refuse
# requests that would burn budget without producing useful output.
# See modules/providers/llm_guardrails.py for the policy.
from modules.local_models_overlay import apply_to_litellm_params as _apply_local_models_overlay
from modules.local_models_overlay import apply_to_ollama_embedding_params as _apply_local_embedding_overlay
from modules.providers.llm_guardrails import (
    check_llm_request as _guard_check_llm_request,
    record_llm_cost as _guard_record_llm_cost,
    GuardrailViolation as _GuardrailViolation,
)
from modules.security.environment import get_effective_environment, is_production


# One-shot latch so the production TEST_MODE misconfiguration is screamed
# about exactly once per process, not on every LLM call.
_TEST_MODE_PROD_WARNING_EMITTED = False


def _test_mode_active() -> bool:
    """Whether the TEST_MODE synthetic-response stubs may be used.

    ``TEST_MODE=true`` short-circuits every LLM entry point in this module
    (chat, chat_stream, acompletion, aimage_generation, to_langchain_model)
    with deterministic stub responses. That is exactly right for CI and local
    testing — and catastrophically wrong in production, where it would
    silently fake all inference. Gate on the canonical environment classifier
    (``modules.security.environment``, fail-closed: an unset or unrecognized
    ``ENVIRONMENT`` is production) and refuse the stub path in production,
    logging CRITICAL once per process.
    """
    if os.getenv("TEST_MODE", "").strip().lower() != "true":
        return False

    if is_production():
        global _TEST_MODE_PROD_WARNING_EMITTED
        if not _TEST_MODE_PROD_WARNING_EMITTED:
            _TEST_MODE_PROD_WARNING_EMITTED = True
            logger.critical(
                "TEST_MODE=true is set but the effective environment is %r "
                "(production-grade, fail-closed). Ignoring TEST_MODE — real "
                "LLM calls will be made. Unset TEST_MODE in this deployment, "
                "or set ENVIRONMENT=development explicitly to use dev stubs.",
                get_effective_environment(),
            )
        return False

    return True


# Per-call LLM request timeout, in seconds. LiteLLM's built-in default for
# Ollama is 300s, which is too tight for two real-world cases:
#   1. Local models with partial CPU offload (e.g. qwen2.5:14b on an 8 GB
#      GPU) — observed p99 latency ~294s, hitting the cliff and triggering
#      a cascade of "Can't reconnect" errors as the held DB transaction
#      gets killed by Postgres mid-call.
#   2. Long-context cloud models (Gemini 1.5+, Claude with 200k context,
#      reasoning models) where a single turn can legitimately take 5-10 min.
#
# 900s gives ~3x headroom over the slow-local-model p99, comfortably
# accommodates long-context turns, and stays under the Celery task ceiling
# (onboarding=2400s, default tasks=360s — callers with tighter task limits
# should pass an override).
#
# Coherence requirement: every layer above this must permit at least
# LLM_REQUEST_TIMEOUT_SECONDS. As of 2026-05:
#   - Postgres idle_in_transaction_session_timeout = 1200s (database.py)
#   - SSE stream STREAM_TIMEOUT_S = 1200s (api/conversations.py)
#   - Onboarding task soft_time_limit = 2400s (tasks/onboarding_tasks.py)
# If you change this value, audit those three together.
LLM_REQUEST_TIMEOUT_SECONDS = 900


def _extract_image_response_billing(
    response: Any,
) -> Tuple[Optional[int], Optional[int], Optional[float]]:
    """Best-effort ``(input_tokens, output_tokens, provider_reported_cost)`` from
    a LiteLLM image-generation response.

    OpenRouter-routed image models (``gemini-*-image``, ``flux.*``, …) bill
    per token and return a ``usage`` block plus ``_hidden_params.response_cost``
    just like a chat completion. Capturing them lets the cost row reflect what
    OpenRouter actually charged instead of pricing the call at $0.00 off a
    bare ``image_count`` (the image_gen under-report). DALL·E-style per-image
    endpoints return neither — callers then fall back to per-image catalog
    pricing. Never raises: a metering parse failure must not break a
    successful image generation.
    """
    def _as_dict(obj: Any) -> Dict[str, Any]:
        if obj is None:
            return {}
        if isinstance(obj, dict):
            return obj
        for method in ("model_dump", "dict"):
            fn = getattr(obj, method, None)
            if callable(fn):
                try:
                    return fn()
                except Exception:
                    pass
        out: Dict[str, Any] = {}
        for key in (
            "prompt_tokens", "completion_tokens", "input_tokens",
            "output_tokens", "total_tokens", "response_cost",
        ):
            if hasattr(obj, key):
                try:
                    out[key] = getattr(obj, key)
                except Exception:
                    pass
        return out

    def _to_int(value: Any) -> Optional[int]:
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    def _to_float(value: Any) -> Optional[float]:
        try:
            return float(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    try:
        usage = _as_dict(getattr(response, "usage", None))
        hidden = _as_dict(getattr(response, "_hidden_params", None))
        input_tokens = usage.get("prompt_tokens")
        if input_tokens is None:
            input_tokens = usage.get("input_tokens")
        output_tokens = usage.get("completion_tokens")
        if output_tokens is None:
            output_tokens = usage.get("output_tokens")
        return _to_int(input_tokens), _to_int(output_tokens), _to_float(hidden.get("response_cost"))
    except Exception:
        return None, None, None


class LiteLLMUnifiedProvider(BaseLLMClient):
    """
    LiteLLM-first provider that follows best practices.
    
    This provider uses LiteLLM directly while preserving LaborForge's
    ecosystem architecture and configuration system.
    """
    
    def __init__(
        self,
        provider: str,
        ecosystem_id: int,
        agent_id: Optional[int] = None,
        runtime_call_spec: Optional[RuntimeCallSpec] = None,
        **kwargs,
    ):
        self.provider = provider
        self.ecosystem_id = ecosystem_id
        self.agent_id = agent_id
        self.records_own_embedding_usage = True
        self.kwargs = kwargs

        # Debug logging for agent_id
        logger.info("LITELLM UNIFIED DEBUG: Received agent_id: %s (type: %s)", agent_id, type(agent_id))

        # Initialize capability manager for dynamic model capability detection
        self._capability_manager = get_capability_manager()

        # Initialize configuration managers
        self.unified_resolver = UnifiedModelResolver()
        self.config_manager = LiteLLMConfigManager(ecosystem_id)

        # Setup LiteLLM for this provider
        self.litellm_config = self.config_manager.setup_provider(provider)

        # Resolve model using unified resolver - returns RuntimeCallSpec
        if runtime_call_spec is not None:
            self.call_spec = runtime_call_spec
        else:
            scope = ModelResolutionScope(
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                capability="text_generation",
                provider=provider
            )
            self.call_spec = self.unified_resolver.resolve_model(scope)

        # Extract model name for backward compatibility
        self.model = self.call_spec.litellm_model
        # Handle case where model might not have provider prefix
        if "/" in self.call_spec.litellm_model:
            self.native_model = self.call_spec.litellm_model.split("/", 1)[1]
        else:
            self.native_model = self.call_spec.litellm_model

        # Install the last-mile prefix guard to catch any upstream prefix stripping
        from .litellm_prefix_guard import install_prefix_guard
        install_prefix_guard()

        logger.info(f"LiteLLMUnifiedProvider initialized: {provider} with call_spec={self.call_spec} for ecosystem {ecosystem_id}")
    
    def list_models(self) -> List[Dict[str, Any]]:
        """List available models using original provider's dynamic discovery."""
        # Use the original provider for model discovery to preserve sophisticated capability detection
        return self.unified_resolver._get_models_from_original_provider(self.provider)
    
    def get_model_metadata(self, model_name: str) -> Dict[str, Any]:
        """Get metadata for a specific model using original provider's detailed metadata."""
        try:
            # Use the original provider for detailed metadata extraction
            from modules.providers.factory import get_llm_client
            from modules.cascading_config import CascadingConfigManager
            
            # Get ecosystem configuration
            config_manager = CascadingConfigManager()
            ecosystem_settings = config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            
            # Create configuration for the provider
            cfg = {
                "providers": {
                    self.provider: {
                        "client_class": f"modules.providers.{self.provider}:Client",
                        "chat_model": None,
                        "embedding_model": None,
                        "reasoning_model": None
                    }
                },
                "providers_config": {
                    self.provider: {
                        "enabled": True,
                        "endpoint": None
                    }
                }
            }
            
            # Get the original provider client for detailed metadata
            original_client = get_llm_client(self.provider, cfg, self.ecosystem_id, agent_id=None, use_litellm=False)
            
            # Use the original provider's get_model_metadata method
            if hasattr(original_client, 'get_model_metadata'):
                metadata = original_client.get_model_metadata(model_name)
                if metadata:
                    logger.info(f"Retrieved detailed metadata from original {self.provider} provider for {model_name}")
                    return metadata
            
            # If no dynamic detection available, return empty dict to indicate unknown
            logger.warning(f"Original {self.provider} provider does not have get_model_metadata method")
            return {}
            
        except Exception as e:
            logger.error(f"Failed to get model metadata from original provider: {e}")
            # Return empty dict instead of hardcoded fallback
            return {}
    
    def _prepare_model_call(self, kwargs: dict, *, capability: str):
        """Prepare model normalization with decision tracking."""
        # Provider + model are already resolved upstream in your call_spec
        provider = (self.call_spec.provider_key or kwargs.get("provider"))
        model = kwargs.get("model") or self.call_spec.litellm_model

        # Use the new decision-based normalizer
        decision, modified_kwargs = normalize_model_request(
            provider=provider,
            capability=capability,
            model=model,
            kwargs=kwargs,
            ecosystem_id=self.ecosystem_id,
            agent_id=self.agent_id
        )
        
        # Apply the decision to kwargs
        kwargs.update(modified_kwargs)
        
        # Log the decision with structured logging
        decision.log_decision()
        
        # Emit metrics (placeholder for now)
        if decision.was_changed():
            logger.info("🔧 MODEL NORMALIZATION: %s -> %s | Actions: %s | ID: %s",
                       decision.requested_model, decision.final_model, 
                       decision.get_action_summary(), decision.decision_id)
        
        if decision.has_warnings():
            for warning in decision.warnings:
                logger.warning("NORMALIZATION WARNING: %s | ID: %s", warning, decision.decision_id)

        # Provider-specific sanitation: Gemini safety_settings must be a list of SafetySetting objects
        # Our older seeds may contain safety_settings: "default" which triggers a 400 from Google APIs
        if (self.provider in {"gemini", "vertex_ai", "google"}):
            safety_settings = kwargs.get("safety_settings")
            if isinstance(safety_settings, str):
                logger.warning("Removing invalid Gemini safety_settings string value: %r", safety_settings)
                kwargs.pop("safety_settings", None)

    def _merge_provider_config(self, litellm_params: Dict[str, Any]) -> None:
        """
        Merge provider-level defaults without overriding resolved call-spec auth/routing.

        RuntimeCallSpec overrides are authoritative (api_key, base urls, headers). Provider
        config only supplies defaults for unset values.
        """
        provider_config = self.litellm_config.get("config", {}) or {}
        if not isinstance(provider_config, dict):
            return

        # Merge headers non-destructively, preserving call-spec headers.
        configured_headers = provider_config.get("extra_headers")
        if isinstance(configured_headers, dict):
            existing_headers = litellm_params.get("extra_headers")
            if isinstance(existing_headers, dict):
                litellm_params["extra_headers"] = {**configured_headers, **existing_headers}
            elif existing_headers is None:
                litellm_params["extra_headers"] = configured_headers

        for key, value in provider_config.items():
            if key in {"provider", "extra_headers"}:
                continue
            # Never clobber runtime-resolved values with empty/placeholder config values.
            if value is None:
                continue
            if isinstance(value, str) and value.strip() == "":
                continue
            litellm_params.setdefault(key, value)

    def _merge_call_spec_overrides_into_langchain_params(
        self, langchain_params: Dict[str, Any]
    ) -> None:
        """Apply ``RuntimeCallSpec.overrides`` so ``ChatLiteLLM`` matches ``litellm.completion``.

        ``langchain_litellm.ChatLiteLLM`` snapshots provider API keys from constructor
        kwargs / env. The direct chat path always passes credentials via
        ``call_spec.to_litellm_kwargs()``; without mirroring those overrides here,
        LangGraph can hit OpenRouter with an empty Bearer while the same resolution
        would succeed on ``completion()`` (401 ``No cookie auth credentials found``).
        """
        overrides = self.call_spec.overrides or {}
        if not overrides:
            return

        api_key = overrides.get("api_key")
        if isinstance(api_key, str) and api_key.strip():
            langchain_params["api_key"] = api_key
            named_field = {
                "openai": "openai_api_key",
                "anthropic": "anthropic_api_key",
                "openrouter": "openrouter_api_key",
            }.get(self.provider)
            if named_field:
                langchain_params[named_field] = api_key

        api_base = overrides.get("api_base")
        if isinstance(api_base, str) and api_base.strip():
            langchain_params["api_base"] = api_base
        else:
            base_url = overrides.get("base_url")
            if isinstance(base_url, str) and base_url.strip():
                # Anthropic-style overrides use base_url; ChatLiteLLM only exposes api_base.
                langchain_params["api_base"] = base_url

        extra = overrides.get("extra_headers")
        if isinstance(extra, dict) and extra:
            existing = langchain_params.get("extra_headers")
            if isinstance(existing, dict):
                # Same precedence as _merge_provider_config: later dict wins per key.
                langchain_params["extra_headers"] = {**existing, **extra}
            else:
                langchain_params["extra_headers"] = dict(extra)

        # Body params (e.g. OpenRouter usage-accounting ``{"usage": {"include": True}}``)
        # ride ``extra_body``. ChatLiteLLM doesn't take ``extra_body`` directly, so
        # thread it through ``model_kwargs`` — the standard langchain passthrough that
        # is spread into the underlying ``litellm.completion`` call. This is how the
        # agent-turn path (the bulk of spend) gets provider-authoritative cost.
        extra_body = overrides.get("extra_body")
        if isinstance(extra_body, dict) and extra_body:
            model_kwargs = langchain_params.get("model_kwargs")
            model_kwargs = dict(model_kwargs) if isinstance(model_kwargs, dict) else {}
            existing_body = model_kwargs.get("extra_body")
            model_kwargs["extra_body"] = (
                {**existing_body, **extra_body} if isinstance(existing_body, dict) else dict(extra_body)
            )
            langchain_params["model_kwargs"] = model_kwargs

        org = overrides.get("organization")
        if isinstance(org, str) and org.strip():
            langchain_params["organization"] = org

    def _coerce_model_override(self, override_model: str) -> str:
        """
        Ensure model string includes the hosting provider prefix when needed.

        LiteLLM infers the upstream API from the first path segment of `model` when
        `custom_llm_provider` is unset. Nested OpenRouter routes like
        `openai/gpt-5-mini` are then misclassified as native OpenAI. Prefixing with
        the configured hosting provider (e.g. `openrouter/openai/...`) or setting
        `custom_llm_provider` disambiguates.
        """
        o = (override_model or "").strip()
        if not o:
            return o
        if "/" not in o:
            return f"{self.provider}/{o}"
        if not o.startswith(f"{self.provider}/"):
            return f"{self.provider}/{o}"
        return o

    def _apply_hosting_custom_llm_provider(self, litellm_params: Dict[str, Any]) -> None:
        """Force LiteLLM to use LaborForge's hosting provider for routing and auth."""
        # Ollama special case: when the route is `ollama_chat/<model>`,
        # LiteLLM needs `custom_llm_provider="ollama_chat"` so it dispatches
        # to the chat completion path (and strips the prefix when calling
        # Ollama's API). Setting `custom_llm_provider="ollama"` here would
        # force the legacy text-completion path and cause Ollama to receive
        # the literal string "ollama_chat/<model>" as the model name.
        provider_for_routing = self.provider
        model_for_routing = litellm_params.get("model") or self.model or ""
        if self.provider == "ollama" and model_for_routing.startswith("ollama_chat/"):
            provider_for_routing = "ollama_chat"
        litellm_params.setdefault("custom_llm_provider", provider_for_routing)
    
    def _validate_temperature(self, temperature: float) -> float:
        """
        Validate and clamp temperature based on model capabilities from database.

        Uses the capability system to get the valid temperature range for the model.
        This ensures we never send unsupported parameters to the provider.
        """
        return self._capability_manager.validate_temperature(
            self.provider,
            self.native_model,
            temperature
        )

    def _is_reasoning_model(self) -> bool:
        """Check if current model uses reasoning tokens (chain-of-thought)."""
        return self._capability_manager.is_reasoning_model(
            self.provider,
            self.native_model
        )

    def _get_recommended_max_tokens(self) -> int:
        """Get recommended max_tokens for current model."""
        return self._capability_manager.get_recommended_max_tokens(
            self.provider,
            self.native_model
        )

    def _get_reasoning_effort(self) -> Optional[str]:
        """
        Get appropriate reasoning_effort parameter for reasoning models.

        LiteLLM 1.81+ supports reasoning_effort parameter for models like:
        - Gemini 2.0 Flash Thinking (low/medium/high)
        - DeepSeek Reasoner (enabled/disabled via any value != "none")
        - Anthropic with extended thinking

        Returns:
            "low", "medium", "high", or None if not applicable
        """
        if not self._is_reasoning_model():
            return None

        # Check if model supports reasoning_effort via LiteLLM
        try:
            import litellm
            model_info = litellm.get_model_info(self.call_spec.litellm_model)
            if model_info and model_info.get("supports_reasoning_effort"):
                # Default to medium for balanced cost/quality
                return self.kwargs.get("reasoning_effort", "medium")
        except Exception:
            pass

        return None

    def _should_request_reasoning_metadata(self) -> bool:
        """
        Determine whether the provider can return separate reasoning metadata.

        This is intentionally capability-based rather than model-name based.
        Providers that require opaque reasoning/thinking state during tool loops
        need the metadata returned so LangGraph can round-trip it with tool
        results.
        """
        provider_config = self.litellm_config.get("config", {}) or {}
        if isinstance(provider_config, dict):
            for key in ("include_reasoning", "reasoning", "thinking"):
                if key in provider_config:
                    return True

        # OpenRouter can route a single model id through multiple upstream
        # providers whose reasoning support may be newer than LiteLLM's model
        # registry. Requesting separated reasoning metadata is the safe adapter
        # default here; non-reasoning routes simply return no continuation data.
        if (self.provider or "").strip().lower() == "openrouter":
            return True

        if self._is_reasoning_model():
            return True

        try:
            import litellm
            if hasattr(litellm, "supports_reasoning"):
                return bool(litellm.supports_reasoning(model=self.call_spec.litellm_model))
        except Exception:
            pass

        return False

    def _apply_reasoning_metadata_request_defaults(self, litellm_params: Dict[str, Any]) -> None:
        """
        Add safe provider-specific opt-ins for separated reasoning metadata.

        OpenRouter exposes reasoning text behind `include_reasoning`; other
        providers use different knobs (`thinking`, Responses API includes, etc.)
        and should be configured explicitly through provider config.
        """
        if not self._should_request_reasoning_metadata():
            return

        provider_key = (self.provider or "").strip().lower()
        if provider_key == "openrouter":
            has_reasoning_knob = any(
                key in litellm_params
                for key in ("include_reasoning", "reasoning", "thinking")
            )
            if not has_reasoning_knob:
                litellm_params["include_reasoning"] = True
                logger.info(
                    "Requesting OpenRouter reasoning metadata for %s",
                    self.call_spec.litellm_model,
                )

    def _supports_function_calling_native(self) -> bool:
        """
        Check function calling support using LiteLLM's native detection.

        Falls back to our capability database if LiteLLM doesn't have info.
        """
        try:
            import litellm
            return litellm.supports_function_calling(model=self.call_spec.litellm_model)
        except Exception:
            # Fallback to our capability database
            caps = self._capability_manager.get_model_capabilities(
                self.provider, self.native_model
            )
            return caps.supports_function_calling

    def _record_health_metric(
        self,
        *,
        success: bool,
        latency_ms: float,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        cost_cents: int = 0,
        error_type: Optional[str] = None,
        error_message: Optional[str] = None,
        retry_after_s: Optional[float] = None,
        was_retry: bool = False,
        auto_retry_succeeded: bool = False,
    ) -> Optional[int]:
        """
        Record health metrics for this provider call.

        Best-effort: silently fails if tables don't exist or recording fails.
        This should never impact the actual LLM call.
        """
        try:
            from modules.services.provider_health_service import record_provider_call

            # Resolve model from call_spec
            model = None
            if hasattr(self, 'call_spec') and self.call_spec:
                model = getattr(self.call_spec, 'litellm_model', None) or getattr(self.call_spec, 'model', None)

            record_provider_call(
                provider=self.provider,
                model=model,
                ecosystem_id=self.ecosystem_id,
                success=success,
                latency_ms=latency_ms,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cost_cents=cost_cents,
                error_type=error_type,
                error_message=error_message,
                retry_after_s=retry_after_s,
                was_retry=was_retry,
                auto_retry_succeeded=auto_retry_succeeded,
            )
        except Exception:
            # Best-effort: never fail the actual LLM call due to metrics recording
            logger.debug("Failed to record provider health metric (best-effort)", exc_info=True)

    def _native_model_name(self, model_name: str) -> str:
        return model_name.split("/", 1)[1] if "/" in model_name else model_name

    def _build_usage_idempotency_key(
        self,
        *,
        modality: str,
        model_name: str,
        request_id: Optional[str] = None,
        message_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        workflow_execution_id: Optional[int] = None,
        skill_execution_id: Optional[int] = None,
        operation: Optional[str] = None,
    ) -> str:
        stable_parts = [
            modality,
            self.provider,
            self._native_model_name(model_name),
            f"eco:{self.ecosystem_id}",
        ]
        # Order matters: per-call discriminators first (so we can stop scanning
        # once we know the key is unique), then per-aggregate (conv / wf / skill),
        # then categorical (op).
        #
        # NOTE on "per-call" vs "per-aggregate": only ``request_id`` (typically
        # the litellm call_id) and ``message_id`` (the conversation turn) are
        # safely 1:1 with a single LLM call from this writer's perspective. A
        # ``conversation_id`` / ``workflow_execution_id`` / ``skill_execution_id``
        # can each cover many LLM calls in the same scope, and ``operation`` is
        # categorical (every ``sync_chat`` shares it). If the key is built with
        # only the per-aggregate/categorical labels, every distinct call lands
        # on the same idempotency_key and the unified_cost_service dedup branch
        # treats unrelated calls as duplicates of each other. That was the
        # mechanism behind the post-reset metering inflation (May 2026): one
        # row accumulated 178 unrelated ``op:sync_chat`` calls with
        # ``duplicate_metering_attempt_count=178``.
        has_per_call_id = request_id is not None or message_id is not None
        for label, value in (
            ("msg", message_id),
            ("conv", conversation_id),
            ("wf", workflow_execution_id),
            ("skill", skill_execution_id),
            ("req", request_id),
            ("op", operation),
        ):
            if value is not None:
                stable_parts.append(f"{label}:{value}")
        if not has_per_call_id:
            stable_parts.append(f"nonce:{uuid.uuid4().hex}")
        return "|".join(stable_parts)

    def _extract_usage_fields(self, response: Any) -> Dict[str, int]:
        usage_obj = getattr(response, "usage", None)
        if usage_obj is None and isinstance(response, dict):
            usage_obj = response.get("usage")

        if not usage_obj:
            return {
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "reasoning_tokens": 0,
                "cache_read_tokens": 0,
                "cache_creation_tokens": 0,
                "audio_tokens": 0,
            }

        def _get(source: Any, key: str, default: int = 0) -> int:
            if isinstance(source, dict):
                return int(source.get(key, default) or default)
            return int(getattr(source, key, default) or default)

        prompt_tokens = _get(usage_obj, "prompt_tokens")
        completion_tokens = _get(usage_obj, "completion_tokens")

        prompt_details = getattr(usage_obj, "prompt_tokens_details", None)
        if prompt_details is None and isinstance(usage_obj, dict):
            prompt_details = usage_obj.get("prompt_tokens_details")

        completion_details = getattr(usage_obj, "completion_tokens_details", None)
        if completion_details is None and isinstance(usage_obj, dict):
            completion_details = usage_obj.get("completion_tokens_details")

        return {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "reasoning_tokens": _get(completion_details, "reasoning_tokens") if completion_details else 0,
            "cache_read_tokens": _get(prompt_details, "cached_tokens") if prompt_details else 0,
            "cache_creation_tokens": _get(prompt_details, "cache_creation_input_tokens") if prompt_details else 0,
            "audio_tokens": _get(usage_obj, "audio_tokens"),
        }

    def _estimate_payload_chars(self, payload: Any) -> int:
        try:
            return len(json.dumps(payload, default=str, ensure_ascii=True))
        except Exception:
            return len(str(payload or ""))

    def _context_telemetry(
        self,
        *,
        messages: Optional[List[Dict[str, Any]]] = None,
        prompt: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        workflow_state: Optional[Any] = None,
        rag_chunks: Optional[Any] = None,
        tool_payload: Optional[Any] = None,
    ) -> Dict[str, int]:
        message_chars = self._estimate_payload_chars(messages) if messages is not None else len(prompt or "")
        metadata_chars = self._estimate_payload_chars(metadata or {})
        workflow_state_chars = self._estimate_payload_chars(workflow_state) if workflow_state is not None else 0
        rag_chunk_chars = self._estimate_payload_chars(rag_chunks) if rag_chunks is not None else 0
        tool_payload_chars = self._estimate_payload_chars(tool_payload) if tool_payload is not None else 0
        context_chars = message_chars + metadata_chars + workflow_state_chars + rag_chunk_chars + tool_payload_chars
        return {
            "message_chars": message_chars,
            "metadata_chars": metadata_chars,
            "workflow_state_chars": workflow_state_chars,
            "rag_chunk_chars": rag_chunk_chars,
            "tool_payload_chars": tool_payload_chars,
            "context_chars": context_chars,
            "context_estimated_tokens": max(1, context_chars // 4) if context_chars else 0,
        }

    def _record_provider_attempt_start(
        self,
        *,
        modality: str,
        model_name: str,
        operation: Optional[str],
        conversation_id: Optional[int],
        message_id: Optional[int],
        workflow_execution_id: Optional[int],
        skill_execution_id: Optional[int],
        request_id: Optional[str],
        idempotency_key: Optional[str],
        context_telemetry: Dict[str, int],
        image_count: Optional[int] = None,
        request_metadata: Optional[Dict[str, Any]] = None,
    ) -> Optional[int]:
        try:
            from modules.database import SessionLocal
            from modules.services.unified_cost_service import ProviderAttemptRecord, UnifiedCostService

            db = SessionLocal()
            try:
                service = UnifiedCostService(db)
                attempt_id = service.record_provider_attempt_start(ProviderAttemptRecord(
                    provider=self.provider,
                    model_name=self._native_model_name(model_name),
                    modality=modality,
                    ecosystem_id=self.ecosystem_id,
                    operation=operation,
                    agent_id=self.agent_id,
                    conversation_id=conversation_id,
                    workflow_execution_id=workflow_execution_id,
                    message_id=message_id,
                    skill_execution_id=skill_execution_id,
                    idempotency_key=idempotency_key,
                    request_id=request_id,
                    image_count=image_count,
                    request_metadata=request_metadata,
                    **context_telemetry,
                ))
                if attempt_id:
                    db.commit()
                return attempt_id
            finally:
                db.close()
        except Exception:
            logger.error("Provider attempt start telemetry failed", exc_info=True)
            return None

    def _record_provider_attempt_finish(
        self,
        attempt_id: Optional[int],
        *,
        status: str,
        latency_ms: Optional[float] = None,
        usage: Optional[Dict[str, int]] = None,
        cost_record_id: Optional[int] = None,
        error: Optional[Exception] = None,
    ) -> None:
        if not attempt_id:
            return
        try:
            from modules.database import SessionLocal
            from modules.services.unified_cost_service import UnifiedCostService

            db = SessionLocal()
            try:
                usage = usage or {}
                service = UnifiedCostService(db)
                service.record_provider_attempt_finish(
                    attempt_id,
                    status=status,
                    latency_ms=latency_ms,
                    input_tokens=usage.get("prompt_tokens"),
                    output_tokens=usage.get("completion_tokens"),
                    total_tokens=(usage.get("prompt_tokens") or 0) + (usage.get("completion_tokens") or 0),
                    cost_record_id=cost_record_id,
                    error=error,
                )
                db.commit()
            finally:
                db.close()
        except Exception:
            logger.error("Provider attempt finish telemetry failed", exc_info=True)

    def _ensure_image_generation_priced(self, model_name: str) -> None:
        """Refuse paid image calls when the selected model has no known price."""
        try:
            from modules.database import SessionLocal
            from modules.services.unified_cost_service import MODALITY_IMAGE_GEN, UnifiedCostService

            native_model = self._native_model_name(model_name)
            db = SessionLocal()
            try:
                service = UnifiedCostService(db)
                pricing = service.get_modality_pricing(self.provider, native_model, MODALITY_IMAGE_GEN)
                if pricing:
                    return
            finally:
                db.close()
        except Exception as exc:
            logger.error(
                "Image generation pricing check failed for %s/%s",
                self.provider,
                model_name,
                exc_info=True,
            )
            raise _GuardrailViolation(
                f"Image generation refused: could not verify pricing for {self.provider}/{model_name}: {exc}"
            ) from exc

        raise _GuardrailViolation(
            "Image generation refused: no known per-image price is configured for "
            f"{self.provider}/{self._native_model_name(model_name)}. Sync provider pricing or set an explicit "
            "LABORFORGE_IMAGE_COST_ESTIMATE_USD before enabling paid image generation."
        )

    def _record_metered_usage(
        self,
        *,
        modality: str,
        model_name: str,
        latency_ms: float,
        input_tokens: Optional[int] = None,
        output_tokens: Optional[int] = None,
        image_count: Optional[int] = None,
        reasoning_tokens: Optional[int] = None,
        cache_read_tokens: Optional[int] = None,
        cache_creation_tokens: Optional[int] = None,
        audio_tokens: Optional[int] = None,
        retry_tokens: Optional[int] = None,
        context_tokens: Optional[int] = None,
        provider_reported_cost_usd: Optional[float] = None,
        conversation_id: Optional[int] = None,
        message_id: Optional[int] = None,
        workflow_execution_id: Optional[int] = None,
        skill_execution_id: Optional[int] = None,
        initiating_ecosystem_id: Optional[int] = None,
        is_platform_agent_call: bool = False,
        request_metadata: Optional[Dict[str, Any]] = None,
        idempotency_key: Optional[str] = None,
    ) -> Optional[int]:
        billable_tokens = (input_tokens or 0) + (output_tokens or 0)
        if billable_tokens <= 0 and not image_count:
            return None

        try:
            from modules.database import SessionLocal
            from modules.services.unified_cost_service import UnifiedCostService, UsageRecord

            native_model = self._native_model_name(model_name)
            metadata = dict(request_metadata or {})
            metadata.setdefault("latency_ms", latency_ms)
            metadata.setdefault("provider_route", model_name)
            reset_run_id = os.getenv("LABORFORGE_RESET_RUN_ID") or os.getenv("RESET_RUN_ID")
            if reset_run_id:
                metadata.setdefault("reset_run_id", reset_run_id)
            try:
                from celery import current_task
                if current_task and getattr(current_task, "request", None):
                    task_request = current_task.request
                    metadata.setdefault("celery_task_id", getattr(task_request, "id", None))
                    metadata.setdefault("celery_task_name", getattr(current_task, "name", None))
            except Exception:
                pass

            db = SessionLocal()
            try:
                service = UnifiedCostService(db)
                record = UsageRecord(
                    provider=self.provider,
                    model_name=native_model,
                    modality=modality,
                    ecosystem_id=self.ecosystem_id,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    image_count=image_count,
                    reasoning_tokens=reasoning_tokens,
                    cache_read_tokens=cache_read_tokens,
                    cache_creation_tokens=cache_creation_tokens,
                    audio_tokens=audio_tokens,
                    retry_tokens=retry_tokens,
                    context_tokens=context_tokens,
                    provider_reported_cost_usd=provider_reported_cost_usd,
                    agent_id=self.agent_id,
                    conversation_id=conversation_id,
                    message_id=message_id,
                    workflow_execution_id=workflow_execution_id,
                    skill_execution_id=skill_execution_id,
                    initiating_ecosystem_id=initiating_ecosystem_id,
                    is_platform_agent_call=is_platform_agent_call,
                    request_metadata=metadata,
                    idempotency_key=idempotency_key,
                )
                record_id = service.record_usage(record)
                if record_id:
                    db.commit()
                return record_id
            finally:
                db.close()
        except Exception:
            logger.error(
                "Provider usage metering failed for %s/%s modality=%s ecosystem=%s agent=%s",
                self.provider,
                model_name,
                modality,
                self.ecosystem_id,
                self.agent_id,
                exc_info=True,
            )
            return None

    def _record_embedding_usage(
        self,
        *,
        model_name: str,
        tokens_used: int,
        latency_ms: float,
        conversation_id: Optional[int] = None,
        message_id: Optional[int] = None,
        workflow_execution_id: Optional[int] = None,
        skill_execution_id: Optional[int] = None,
        request_metadata: Optional[Dict[str, Any]] = None,
        idempotency_key: Optional[str] = None,
    ) -> None:
        """
        Record embedding usage to the unified cost service.

        Best-effort: silently fails if recording fails.
        This should never impact the actual embedding call.
        """
        if tokens_used <= 0:
            return None

        from modules.services.unified_cost_service import MODALITY_EMBEDDING

        return self._record_metered_usage(
            modality=MODALITY_EMBEDDING,
            model_name=model_name,
            latency_ms=latency_ms,
            input_tokens=tokens_used,
            output_tokens=0,
            conversation_id=conversation_id,
            message_id=message_id,
            workflow_execution_id=workflow_execution_id,
            skill_execution_id=skill_execution_id,
            request_metadata=request_metadata,
            idempotency_key=idempotency_key,
        )

    def _record_llm_usage(
        self,
        *,
        model_name: str,
        input_tokens: int,
        output_tokens: int,
        latency_ms: float,
        conversation_id: Optional[int] = None,
        message_id: Optional[int] = None,
        workflow_execution_id: Optional[int] = None,
        skill_execution_id: Optional[int] = None,
        reasoning_tokens: Optional[int] = None,
        cache_read_tokens: Optional[int] = None,
        cache_creation_tokens: Optional[int] = None,
        audio_tokens: Optional[int] = None,
        retry_tokens: Optional[int] = None,
        context_tokens: Optional[int] = None,
        request_metadata: Optional[Dict[str, Any]] = None,
        idempotency_key: Optional[str] = None,
        initiating_ecosystem_id: Optional[int] = None,
        is_platform_agent_call: bool = False,
    ) -> Optional[int]:
        """
        Record LLM completion usage to the unified cost service.

        Best-effort: silently fails if recording fails.
        This should never impact the actual LLM call.
        """
        if input_tokens <= 0 and output_tokens <= 0:
            return None

        from modules.services.unified_cost_service import MODALITY_LLM

        return self._record_metered_usage(
            modality=MODALITY_LLM,
            model_name=model_name,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            reasoning_tokens=reasoning_tokens,
            cache_read_tokens=cache_read_tokens,
            cache_creation_tokens=cache_creation_tokens,
            audio_tokens=audio_tokens,
            retry_tokens=retry_tokens,
            context_tokens=context_tokens,
            conversation_id=conversation_id,
            message_id=message_id,
            workflow_execution_id=workflow_execution_id,
            skill_execution_id=skill_execution_id,
            initiating_ecosystem_id=initiating_ecosystem_id,
            is_platform_agent_call=is_platform_agent_call,
            request_metadata=request_metadata,
            idempotency_key=idempotency_key,
        )

    def chat(
        self,
        messages: List[Dict[str, str]],
        conversation_id: Optional[int] = None,
        request_id: Optional[str] = None,
        message_id: Optional[int] = None,
        workflow_execution_id: Optional[int] = None,
        skill_execution_id: Optional[int] = None,
    ) -> str:
        """Chat completion using LiteLLM with hardened model resolution."""
        # TEST_MODE stub: return deterministic response without calling external LLMs
        if _test_mode_active():
            last_user_msg = ""
            for msg in reversed(messages):
                if msg.get("role") == "user":
                    last_user_msg = msg.get("content", "")[:100]
                    break
            logger.info("TEST_MODE: returning stub response instead of calling LLM")
            return f"[stub] Echo: {last_user_msg}"

        # Track timing for health metrics
        call_start_time = time.time()
        prompt_tokens = 0
        completion_tokens = 0
        attempt_id = None

        # Import GenAI span for observability
        from modules.telemetry.spans import llm_call_span

        # Token Budget Check (best-effort, fail open)
        budget_result = None
        if self.agent_id:
            try:
                from modules.services.token_budget_service import check_agent_budget
                from modules.database import SessionLocal

                # Get last user message for complexity estimation
                last_user_msg = ""
                for msg in reversed(messages):
                    if msg.get("role") == "user":
                        last_user_msg = msg.get("content", "")
                        break

                db = SessionLocal()
                try:
                    budget_result = check_agent_budget(
                        db, self.agent_id,
                        estimated_tokens=0,  # Will use complexity-based estimate
                        task_text=last_user_msg[:500] if last_user_msg else None
                    )
                finally:
                    db.close()

                if not budget_result.allowed:
                    logger.info(
                        f"Token budget check failed for agent {self.agent_id}: "
                        f"action={budget_result.action}, reason={budget_result.reason}"
                    )
                    # For now, log but don't block (gradual rollout)
                    # In production, could raise an exception or return a budget-exceeded message
            except Exception as budget_err:
                logger.debug(f"Token budget check error (continuing): {budget_err}")

        try:
            from litellm import completion

            # Use RuntimeCallSpec for immutable model resolution
            self.call_spec.log_call_details(conversation_id, self.agent_id, request_id)
            
            # Prepare LiteLLM parameters using RuntimeCallSpec
            # Get parameters from agent config or use reasonable defaults
            temperature = self.kwargs.get("temperature", 0.7)

            # Use capability system to determine max_tokens based on model type
            # Reasoning models use many tokens for internal chain-of-thought
            # that doesn't appear in the output - capability data provides appropriate limits
            default_max = self._get_recommended_max_tokens()
            if self._is_reasoning_model():
                logger.info(f"Detected reasoning model '{self.native_model}', using max_tokens={default_max}")

            max_tokens = self.kwargs.get("max_tokens", default_max)

            # Validate and clamp parameters based on model capabilities
            temperature = self._validate_temperature(temperature)
            
            litellm_params = self.call_spec.to_litellm_kwargs(
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens
            )

            # Local-models overlay: pin ollama num_ctx + cap max_tokens to
            # match what the host can actually allocate. No-op when local
            # mode is off OR provider != ollama.
            _apply_local_models_overlay(litellm_params)

            # Add reasoning_effort for models that support it (LiteLLM 1.81+)
            # This controls thinking intensity for Gemini 2.0 Flash Thinking, DeepSeek, etc.
            reasoning_effort = self._get_reasoning_effort()
            if reasoning_effort:
                litellm_params["reasoning_effort"] = reasoning_effort
                logger.info(f"Adding reasoning_effort={reasoning_effort} for model '{self.native_model}'")

            # Add provider-specific configuration from LiteLLM config
            self._merge_provider_config(litellm_params)
            self._apply_reasoning_metadata_request_defaults(litellm_params)
            
            # Remove provider kwarg to prevent conflicts (prefix guard will handle normalization)
            litellm_params.pop("provider", None)

            # Allow explicit model override; auto-prefix if needed
            override_model = self.kwargs.get("model")
            if override_model:
                litellm_params["model"] = self._coerce_model_override(override_model)
            
            # Apply model normalization with decision tracking
            self._prepare_model_call(litellm_params, capability="text_generation")
            self._apply_hosting_custom_llm_provider(litellm_params)
            
            # Defensive logging - log exactly what hits LiteLLM (no emoji; Windows CP1252 safe)
            logger.info(
                "LITELLM CALL about to run: custom_llm_provider=%s model=%r",
                litellm_params.get("custom_llm_provider", "None"),
                litellm_params["model"],
            )
            # Redact credentials (api_key, auth headers) before logging — this
            # dict carries the live provider key. See log_redaction.py.
            logger.info("LITELLM CALL DEBUG: full_params=%s", redact_sensitive_params(litellm_params))
            
            # Validate model name before call (prefix guard will handle normalization)
            model_name = litellm_params['model']
            assert model_name == model_name.strip(), f"Whitespace in model name: '{model_name}'"
            assert model_name, f"Empty model name"
            sync_idempotency_key = self._build_usage_idempotency_key(
                modality="llm",
                model_name=self.call_spec.litellm_model,
                request_id=request_id,
                conversation_id=conversation_id,
                message_id=message_id,
                workflow_execution_id=workflow_execution_id,
                skill_execution_id=skill_execution_id,
                operation="sync_chat",
            )
            context_telemetry = self._context_telemetry(
                messages=litellm_params.get("messages") or messages,
                metadata={
                    "request_id": request_id,
                    "operation": "sync_chat",
                    "message_id": message_id,
                    "workflow_execution_id": workflow_execution_id,
                    "skill_execution_id": skill_execution_id,
                },
            )
            attempt_id = self._record_provider_attempt_start(
                modality="llm",
                model_name=self.call_spec.litellm_model,
                operation="sync_chat",
                conversation_id=conversation_id,
                message_id=message_id,
                workflow_execution_id=workflow_execution_id,
                skill_execution_id=skill_execution_id,
                request_id=request_id,
                idempotency_key=sync_idempotency_key,
                context_telemetry=context_telemetry,
                request_metadata={
                    "request_id": request_id,
                    "operation": "sync_chat",
                    "message_id": message_id,
                    "workflow_execution_id": workflow_execution_id,
                    "skill_execution_id": skill_execution_id,
                },
            )

            # Pre-flight guardrails: refuse oversized / over-budget requests
            # before they leave the box. See modules/providers/llm_guardrails.py.
            # GuardrailViolation propagates up — callers should NOT retry it
            # (a retry hits the same guard).
            _guard_check_llm_request(
                provider=self.provider,
                native_model=self.native_model,
                litellm_model=model_name,
                messages=litellm_params.get("messages") or messages,
                max_output_tokens=litellm_params.get("max_tokens"),
                ecosystem_id=self.ecosystem_id,
                agent_id=self.agent_id,
                conversation_id=conversation_id,
            )

            # Call LiteLLM with OpenTelemetry GenAI span for observability
            # This enables distributed tracing with standard semantic conventions
            # NOTE: deliberately not wrapping this `completion()` call in
            # `call_context`. The chat path has TWO classes of callers:
            #   1. LangChain ChatLiteLLM (graph_executor / agent turns) —
            #      these call `litellm.completion` directly, never
            #      `LiteLLMUnifiedProvider.chat()`. The outer
            #      call_context they set (with full agent/conversation
            #      attribution) reaches the cost callback as-is.
            #   2. Direct callers of `client.chat()` (reranker,
            #      query_expansion, ontology_extraction, memory_extract,
            #      etc.) — these already wrap themselves in
            #      call_context with a precise `operation` tag (see
            #      PR #318). Re-wrapping here would clobber that
            #      operation with "chat" and lose the subsystem
            #      breakdown in cost reports.
            #
            # The embeddings() path needs the wrap because its callers
            # pass attribution as kwargs and never set an outer
            # call_context (vector pipeline path); chat() callers
            # always have an outer context set elsewhere.
            with llm_call_span(
                provider=self.provider,
                model=self.native_model,
                operation="chat",
                ecosystem_id=self.ecosystem_id,
                agent_id=self.agent_id,
                conversation_id=conversation_id,
                request_id=request_id,
                temperature=litellm_params.get("temperature"),
                max_tokens=litellm_params.get("max_tokens"),
            ) as span_recorder:
                # Per-call request timeout. setdefault so a caller that
                # passed `timeout` via kwargs (e.g. a budgeted batch job)
                # still wins. Without this we inherit LiteLLM's built-in
                # default (300s for ollama), which is too tight for slow
                # local models and long-context cloud models alike.
                litellm_params.setdefault("timeout", LLM_REQUEST_TIMEOUT_SECONDS)
                # Call LiteLLM - priority-based concurrency control is handled by litellm_prefix_guard.py
                # which wraps the completion() function with the priority semaphore automatically.
                # This ensures ChatLiteLLM (LangChain) also respects priority.
                response = completion(**litellm_params)

                # Extract token usage from response (including reasoning_tokens for reasoning models)
                reasoning_tokens = 0
                cached_tokens = 0
                cache_creation_tokens = 0
                if hasattr(response, 'usage') and response.usage:
                    prompt_tokens = getattr(response.usage, 'prompt_tokens', 0) or 0
                    completion_tokens = getattr(response.usage, 'completion_tokens', 0) or 0

                    # Extract prompt caching metrics (LiteLLM prompt caching support)
                    # prompt_tokens_details contains cached_tokens for cache hits
                    prompt_details = getattr(response.usage, 'prompt_tokens_details', None)
                    if prompt_details:
                        cached_tokens = getattr(prompt_details, 'cached_tokens', 0) or 0
                        # Anthropic-specific: cache_creation_input_tokens for cache writes
                        cache_creation_tokens = getattr(prompt_details, 'cache_creation_input_tokens', 0) or 0

                        if cached_tokens > 0:
                            cache_hit_rate = (cached_tokens / prompt_tokens * 100) if prompt_tokens > 0 else 0
                            logger.info(
                                f"[PROMPT_CACHE_HIT] Model '{self.native_model}': "
                                f"{cached_tokens}/{prompt_tokens} tokens cached ({cache_hit_rate:.1f}% hit rate)"
                            )
                        if cache_creation_tokens > 0:
                            logger.info(
                                f"[PROMPT_CACHE_WRITE] Model '{self.native_model}': "
                                f"{cache_creation_tokens} tokens written to cache"
                            )

                    # Extract reasoning_tokens from completion_tokens_details (LiteLLM 1.63+)
                    # This helps track reasoning model overhead for cost analysis
                    completion_details = getattr(response.usage, 'completion_tokens_details', None)
                    if completion_details:
                        reasoning_tokens = getattr(completion_details, 'reasoning_tokens', 0) or 0
                        if reasoning_tokens > 0:
                            logger.info(
                                f"[REASONING_TOKENS] Model '{self.native_model}' used {reasoning_tokens} "
                                f"reasoning tokens out of {completion_tokens} completion tokens"
                            )

                # Calculate latency for span recording
                latency_ms = (time.time() - call_start_time) * 1000

                # Calculate cost (best-effort, don't fail if pricing unavailable)
                cost_usd = 0.0
                try:
                    from modules.pricing_manager import PricingManager
                    pricing_manager = PricingManager()
                    cost_usd = pricing_manager.calculate_cost(
                        self.provider,
                        self.native_model,
                        prompt_tokens,
                        completion_tokens
                    )
                except Exception as cost_err:
                    logger.debug(f"Could not calculate cost: {cost_err}")

                # Feed actual cost into the rolling-window guard counters.
                _guard_record_llm_cost(
                    agent_id=self.agent_id,
                    conversation_id=conversation_id,
                    actual_cost_usd=float(cost_usd or 0.0),
                )

                # Record usage to OpenTelemetry span (within context)
                span_recorder.record_usage(
                    input_tokens=prompt_tokens,
                    output_tokens=completion_tokens,
                    reasoning_tokens=reasoning_tokens,
                    cached_tokens=cached_tokens,
                    cost_usd=cost_usd,
                    latency_ms=latency_ms,
                )

            # Record successful call to health metrics (best-effort, outside span)
            self._record_health_metric(
                success=True,
                latency_ms=latency_ms,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
            )

            # Record token usage to budget system (best-effort)
            if self.agent_id:
                try:
                    from modules.services.token_budget_service import record_agent_tokens
                    from modules.database import SessionLocal

                    db = SessionLocal()
                    try:
                        total_tokens = prompt_tokens + completion_tokens
                        record_agent_tokens(db, self.agent_id, total_tokens)
                    finally:
                        db.close()
                except Exception as budget_err:
                    logger.debug(f"Token budget recording error (continuing): {budget_err}")

            # Log comprehensive LLM call metrics with context
            # Use LoggingContext to ensure ecosystem_id, agent_id, conversation_id are in LogEntry
            total_tokens = prompt_tokens + completion_tokens
            with LoggingContext(
                ecosystem_id=self.ecosystem_id,
                agent_id=self.agent_id,
                conversation_id=conversation_id,
                provider=self.provider,
                model=self.native_model,
            ):
                logger.info(
                    f"LLM call completed: {self.provider}/{self.native_model}",
                    extra={
                        "input_tokens": prompt_tokens,
                        "output_tokens": completion_tokens,
                        "total_tokens": total_tokens,
                        "reasoning_tokens": reasoning_tokens,
                        "cached_tokens": cached_tokens,
                        "cost": cost_usd,
                        "duration_ms": latency_ms,
                        "category": "llm",
                    }
                )

            # Record to unified cost service (best-effort)
            cost_record_id = self._record_llm_usage(
                model_name=self.call_spec.litellm_model,
                input_tokens=prompt_tokens,
                output_tokens=completion_tokens,
                latency_ms=latency_ms,
                conversation_id=conversation_id,
                message_id=message_id,
                workflow_execution_id=workflow_execution_id,
                skill_execution_id=skill_execution_id,
                reasoning_tokens=reasoning_tokens,
                cache_read_tokens=cached_tokens,
                cache_creation_tokens=cache_creation_tokens,
                request_metadata={"request_id": request_id, "operation": "sync_chat", "context_telemetry": context_telemetry},
                idempotency_key=sync_idempotency_key,
            )
            self._record_provider_attempt_finish(
                attempt_id,
                status="succeeded",
                latency_ms=latency_ms,
                usage={"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens},
                cost_record_id=cost_record_id,
            )

            # Extract response content
            if hasattr(response, 'choices') and response.choices:
                message = response.choices[0].message
                content = message.content

                # Log reasoning_content if present (LiteLLM 1.63+ for reasoning models)
                reasoning_content = getattr(message, 'reasoning_content', None)
                if reasoning_content:
                    preview = reasoning_content[:200] if len(reasoning_content) > 200 else reasoning_content
                    logger.info(
                        f"[REASONING_CONTENT] Model returned {len(reasoning_content)} chars of reasoning. "
                        f"Preview: {preview}..."
                    )

                # Log thinking_blocks if present (Anthropic-specific)
                thinking_blocks = getattr(message, 'thinking_blocks', None)
                if thinking_blocks:
                    logger.info(f"[THINKING_BLOCKS] Model returned {len(thinking_blocks)} thinking blocks")

                return content
            elif hasattr(response, 'content'):
                return response.content
            else:
                return str(response)
                
        except Exception as e:
            # Convert provider/library errors into structured exceptions so upstream (LangGraph/API)
            # can respond gracefully (retry-after, cooldown messaging, etc.) without hardcoding providers.
            from modules.providers.llm_errors import (
                LLMBudgetError,
                LLMRateLimitedError,
                LLMAuthenticationError,
                LLMTransientError,
            )
            from modules.providers.llm_rate_limit_utils import parse_retry_after_seconds

            msg = str(e)
            msg_l = msg.lower()
            retry_after_s = parse_retry_after_seconds(msg)
            latency_ms = (time.time() - call_start_time) * 1000
            self._record_provider_attempt_finish(
                attempt_id,
                status="failed",
                latency_ms=latency_ms,
                error=e,
            )

            # DB / internal errors bubbling through the LLM call path
            # must never be classified as provider errors. See the same
            # fix in modules/providers/retry.py — the OpenRouter circuit
            # breaker got tripped by a psycopg2.InFailedSqlTransaction
            # because the loose substring-match auth classifier saw
            # something resembling "auth" in the SQL error. Re-raise
            # here without going through provider-error classification
            # so the caller sees the original internal exception.
            _err_type_name = type(e).__name__.lower()
            _err_module = getattr(type(e), "__module__", "") or ""
            if (
                _err_type_name in {
                    "infailedsqltransaction", "pendingrollbackerror",
                    "integrityerror", "operationalerror", "dataerror",
                    "databaseerror", "interfaceerror", "internalerror",
                    "programmingerror", "statementerror",
                }
                or "psycopg2" in _err_module
                or "sqlalchemy" in _err_module
            ):
                logger.error(
                    "[LLM_UNIFIED] Internal DB/ORM error surfaced in LLM "
                    "call path (class=%s, module=%s). Re-raising without "
                    "provider classification. Message: %s",
                    type(e).__name__, _err_module, msg[:300],
                )
                raise

            provider = getattr(self, "provider", None)
            model = None
            try:
                model = str(getattr(self, "model", None) or "")
            except Exception:
                model = None

            # Log LLM error with full context for debugging and audit
            with LoggingContext(
                ecosystem_id=self.ecosystem_id,
                agent_id=self.agent_id,
                conversation_id=conversation_id,
                provider=self.provider,
                model=self.native_model,
            ):
                # Determine error type for categorization
                error_type = "unknown_error"
                if "rate limit" in msg_l or "429" in msg_l:
                    error_type = "rate_limit_error"
                elif error_message_indicates_provider_credit_exhaustion(msg):
                    error_type = "budget_error"
                elif (
                    # Require full-word "authentication" to avoid matching
                    # "authorization" on unrelated SQL content, but we
                    # already hard-exclude DB errors above so this is
                    # belt-and-suspenders.
                    "authentication" in msg_l
                    or " 401 " in msg_l or msg_l.endswith(" 401")
                    or " 403 " in msg_l or msg_l.endswith(" 403")
                    or "http 401" in msg_l or "http 403" in msg_l
                    or "status: 401" in msg_l or "status: 403" in msg_l
                ):
                    error_type = "auth_error"
                elif "timeout" in msg_l or "connection" in msg_l:
                    error_type = "transient_error"

                logger.error(
                    f"LLM call failed: {self.provider}/{self.native_model}",
                    extra={
                        "error_type": error_type,
                        "duration_ms": latency_ms,
                        "retry_after_s": retry_after_s,
                        "category": "llm",
                    }
                )

            # Single-shot retry with clamped max_tokens when the provider's
            # error message carries an "affordable tokens" hint. Observed
            # live in the $10 OpenRouter reset: 35 of 67 failed openrouter
            # calls were of the "you requested 4096 but can only afford
            # 1580" shape — there was real spending headroom left and we
            # just asked for too much. Without this clamp, every one of
            # those calls trips LLMBudgetError immediately and the
            # platform falls into half-open purgatory while money still
            # sits in the account. Guards live in :func:`compute_budget_clamp`.
            from modules.providers.credit_exhaustion_signals import (
                compute_budget_clamp,
            )

            clamped = compute_budget_clamp(
                msg, current_max_tokens=litellm_params.get("max_tokens")
            )
            if clamped is not None:
                logger.info(
                    "[BUDGET_CLAMP_RETRY] provider=%s model=%s "
                    "requested_max_tokens=%s retrying with max_tokens=%s",
                    self.provider, self.native_model,
                    litellm_params.get("max_tokens"), clamped,
                )
                try:
                    clamped_params = dict(litellm_params)
                    clamped_params["max_tokens"] = clamped
                    response = completion(**clamped_params)
                    # Retry succeeded — record + return
                    retry_latency_ms = (time.time() - call_start_time) * 1000
                    retry_prompt_tokens = 0
                    retry_completion_tokens = 0
                    if hasattr(response, 'usage') and response.usage:
                        retry_prompt_tokens = getattr(response.usage, 'prompt_tokens', 0) or 0
                        retry_completion_tokens = getattr(response.usage, 'completion_tokens', 0) or 0
                    self._record_health_metric(
                        success=True,
                        latency_ms=retry_latency_ms,
                        prompt_tokens=retry_prompt_tokens,
                        completion_tokens=retry_completion_tokens,
                        was_retry=True,
                        auto_retry_succeeded=True,
                    )
                    if hasattr(response, "choices") and response.choices:
                        return response.choices[0].message.content
                    elif hasattr(response, "content"):
                        return response.content
                    return str(response)
                except Exception as clamp_err:
                    clamp_msg = str(clamp_err)
                    logger.info(
                        "[BUDGET_CLAMP_RETRY] clamped retry also failed: %s",
                        clamp_msg[:200],
                    )
                    # Fall through to LLMBudgetError using the
                    # ORIGINAL error so observability reflects the
                    # initiating problem, not the follow-on.
            if error_message_indicates_provider_credit_exhaustion(msg):

                self._record_health_metric(
                    success=False,
                    latency_ms=latency_ms,
                    error_type="budget",
                    error_message=msg[:500],
                    retry_after_s=retry_after_s,
                )
                raise LLMBudgetError(
                    message=f"LLM budget exhausted: {msg}",
                    provider=provider,
                    model=model,
                    retry_after_s=retry_after_s,
                ) from e

            # Rate limit / quota exhaustion
            if (
                "rate limit" in msg_l
                or "too many requests" in msg_l
                or "resource_exhausted" in msg_l
                or "quota exceeded" in msg_l
                or "429" in msg_l
            ):
                # For interactive chat: retry only if the suggested delay is short.
                # (We intentionally avoid blocking a request thread for long cooldowns.)
                # OpenRouter and others often suggest 4–8s cooldown; a single in-process
                # retry within this window clears many spurious 429s without a new system.
                if retry_after_s is not None and retry_after_s <= 6.0:
                    try:
                        time.sleep(max(0.05, float(retry_after_s)))
                        # Re-run once with the same params; priority + prefix guard will re-apply.
                        response = completion(**litellm_params)
                        # Auto-retry succeeded - record as success with retry flag
                        retry_latency_ms = (time.time() - call_start_time) * 1000
                        retry_prompt_tokens = 0
                        retry_completion_tokens = 0
                        if hasattr(response, 'usage') and response.usage:
                            retry_prompt_tokens = getattr(response.usage, 'prompt_tokens', 0) or 0
                            retry_completion_tokens = getattr(response.usage, 'completion_tokens', 0) or 0
                        self._record_health_metric(
                            success=True,
                            latency_ms=retry_latency_ms,
                            prompt_tokens=retry_prompt_tokens,
                            completion_tokens=retry_completion_tokens,
                            was_retry=True,
                            auto_retry_succeeded=True,
                        )
                        if hasattr(response, "choices") and response.choices:
                            return response.choices[0].message.content
                        elif hasattr(response, "content"):
                            return response.content
                        return str(response)
                    except Exception as e2:
                        msg2 = str(e2)
                        retry_after_s2 = parse_retry_after_seconds(msg2) or retry_after_s
                        retry_latency_ms = (time.time() - call_start_time) * 1000
                        self._record_health_metric(
                            success=False,
                            latency_ms=retry_latency_ms,
                            error_type="rate_limited",
                            error_message=msg2[:500],
                            retry_after_s=retry_after_s2,
                            was_retry=True,
                        )
                        raise LLMRateLimitedError(
                            message=f"LLM rate limited: {msg2}",
                            provider=provider,
                            model=model,
                            retry_after_s=retry_after_s2,
                        ) from e2

                # Record rate limit failure
                self._record_health_metric(
                    success=False,
                    latency_ms=latency_ms,
                    error_type="rate_limited",
                    error_message=msg[:500],
                    retry_after_s=retry_after_s,
                )
                raise LLMRateLimitedError(
                    message=f"LLM rate limited: {msg}",
                    provider=provider,
                    model=model,
                    retry_after_s=retry_after_s,
                ) from e

            # Auth / permission
            if (
                "authentication" in msg_l
                or "unauthorized" in msg_l
                or "forbidden" in msg_l
                or "api key" in msg_l
                or "401" in msg_l
                or "403" in msg_l
            ):
                self._record_health_metric(
                    success=False,
                    latency_ms=latency_ms,
                    error_type="auth",
                    error_message=msg[:500],
                )
                raise LLMAuthenticationError(
                    message=f"LLM authentication failed: {msg}",
                    provider=provider,
                    model=model,
                ) from e

            # Transient-ish (timeouts/network/5xx)
            if (
                "timeout" in msg_l
                or "timed out" in msg_l
                or "connection" in msg_l
                or "temporar" in msg_l
                or "service unavailable" in msg_l
                or "502" in msg_l
                or "503" in msg_l
                or "504" in msg_l
            ):
                self._record_health_metric(
                    success=False,
                    latency_ms=latency_ms,
                    error_type="transient",
                    error_message=msg[:500],
                    retry_after_s=retry_after_s,
                )
                raise LLMTransientError(
                    message=f"LLM transient failure: {msg}",
                    provider=provider,
                    model=model,
                    retry_after_s=retry_after_s,
                ) from e

            # Unknown error - record as transient
            self._record_health_metric(
                success=False,
                latency_ms=latency_ms,
                error_type="transient",
                error_message=msg[:500],
            )
            logger.error("LiteLLM chat failed: %s", msg)
            raise RuntimeError(f"Chat completion failed: {msg}") from e

    async def acompletion(self, messages: List[Dict[str, Any]], **kwargs) -> Any:
        """Async completion with authoritative metering."""
        if _test_mode_active():
            last_user_msg = ""
            for msg in reversed(messages):
                if msg.get("role") == "user":
                    last_user_msg = str(msg.get("content", ""))[:100]
                    break
            return type(
                "StubResponse",
                (),
                {
                    "choices": [
                        type(
                            "StubChoice",
                            (),
                            {
                                "message": type("StubMessage", (), {"content": f"[stub] Echo: {last_user_msg}"})(),
                                "finish_reason": "stop",
                            },
                        )()
                    ],
                    "usage": type(
                        "StubUsage",
                        (),
                        {"prompt_tokens": 1, "completion_tokens": 1, "prompt_tokens_details": None, "completion_tokens_details": None},
                    )(),
                },
            )()

        from litellm import acompletion

        litellm_kwargs = dict(kwargs)
        call_start_time = time.time()
        conversation_id = litellm_kwargs.pop("conversation_id", None)
        message_id = litellm_kwargs.pop("message_id", None)
        workflow_execution_id = litellm_kwargs.pop("workflow_execution_id", None)
        skill_execution_id = litellm_kwargs.pop("skill_execution_id", None)
        initiating_ecosystem_id = litellm_kwargs.pop("initiating_ecosystem_id", None)
        is_platform_agent_call = bool(litellm_kwargs.pop("is_platform_agent_call", False))
        request_id = litellm_kwargs.pop("request_id", None)
        request_metadata = dict(litellm_kwargs.pop("request_metadata", {}) or {})
        operation = litellm_kwargs.pop("operation", "async_completion")
        idempotency_key = litellm_kwargs.pop("idempotency_key", None) or self._build_usage_idempotency_key(
            modality="llm",
            model_name=self.call_spec.litellm_model,
            request_id=request_id,
            message_id=message_id,
            conversation_id=conversation_id,
            workflow_execution_id=workflow_execution_id,
            skill_execution_id=skill_execution_id,
            operation=operation,
        )

        litellm_params = self.call_spec.to_litellm_kwargs(messages=messages, **litellm_kwargs)
        _apply_local_models_overlay(litellm_params)
        self._merge_provider_config(litellm_params)
        self._apply_reasoning_metadata_request_defaults(litellm_params)
        litellm_params.pop("provider", None)
        self._prepare_model_call(litellm_params, capability="text_generation")
        self._apply_hosting_custom_llm_provider(litellm_params)
        if "image" in (litellm_params.get("modalities") or []):
            self._ensure_image_generation_priced(self.call_spec.litellm_model)
        context_telemetry = self._context_telemetry(
            messages=litellm_params.get("messages") or messages,
            metadata=request_metadata,
            workflow_state=request_metadata.get("workflow_state") if isinstance(request_metadata, dict) else None,
            rag_chunks=request_metadata.get("rag_chunks") if isinstance(request_metadata, dict) else None,
            tool_payload=request_metadata.get("tool_payload") if isinstance(request_metadata, dict) else None,
        )
        attempt_id = self._record_provider_attempt_start(
            modality="llm",
            model_name=self.call_spec.litellm_model,
            operation=operation,
            conversation_id=conversation_id,
            message_id=message_id,
            workflow_execution_id=workflow_execution_id,
            skill_execution_id=skill_execution_id,
            request_id=request_id,
            idempotency_key=idempotency_key,
            context_telemetry=context_telemetry,
            request_metadata=request_metadata,
        )

        # Pre-flight guardrails — see chat() for rationale.
        try:
            _guard_check_llm_request(
                provider=self.provider,
                native_model=self.native_model,
                litellm_model=litellm_params.get("model") or self.call_spec.litellm_model,
                messages=litellm_params.get("messages") or messages,
                max_output_tokens=litellm_params.get("max_tokens"),
                ecosystem_id=self.ecosystem_id,
                agent_id=self.agent_id,
                conversation_id=conversation_id,
            )

            # Per-call request timeout. See LLM_REQUEST_TIMEOUT_SECONDS
            # docstring for the layered-timeout contract; setdefault so
            # caller-supplied overrides win.
            litellm_params.setdefault("timeout", LLM_REQUEST_TIMEOUT_SECONDS)
            try:
                response = await acompletion(**litellm_params)
            except Exception as call_err:
                # Mirror the sync chat() path: when the provider reports
                # a credit-exhaustion error with a parseable affordable
                # hint, retry once with max_tokens clamped. Without this,
                # async paths (safety classifier, workflow LLM nodes, MCP
                # sampling, sprite/avatar gen, vision tools) trip
                # LLMBudgetError → circuit open even when there's real
                # spending headroom left.
                from modules.providers.credit_exhaustion_signals import (
                    compute_budget_clamp,
                )

                clamped = compute_budget_clamp(
                    str(call_err),
                    current_max_tokens=litellm_params.get("max_tokens"),
                )
                if clamped is None:
                    raise
                logger.info(
                    "[BUDGET_CLAMP_RETRY] async provider=%s model=%s "
                    "requested_max_tokens=%s retrying with max_tokens=%s",
                    self.provider, self.native_model,
                    litellm_params.get("max_tokens"), clamped,
                )
                try:
                    clamped_params = dict(litellm_params)
                    clamped_params["max_tokens"] = clamped
                    response = await acompletion(**clamped_params)
                except Exception as clamp_err:
                    # Re-raise the ORIGINAL error so observability and
                    # the circuit-breaker see the initiating problem.
                    logger.info(
                        "[BUDGET_CLAMP_RETRY] async clamped retry also failed: %s",
                        str(clamp_err)[:200],
                    )
                    raise call_err from clamp_err
        except Exception as exc:
            latency_ms = (time.time() - call_start_time) * 1000
            self._record_provider_attempt_finish(
                attempt_id,
                status="failed",
                latency_ms=latency_ms,
                error=exc,
            )
            raise
        latency_ms = (time.time() - call_start_time) * 1000
        usage = self._extract_usage_fields(response)
        self._record_health_metric(
            success=True,
            latency_ms=latency_ms,
            prompt_tokens=usage["prompt_tokens"],
            completion_tokens=usage["completion_tokens"],
        )
        # Feed actual cost into the rolling-window guard counters.
        try:
            from modules.pricing_manager import PricingManager
            _async_cost_usd = PricingManager().calculate_cost(
                self.provider,
                self.native_model,
                usage["prompt_tokens"],
                usage["completion_tokens"],
            )
        except Exception:
            _async_cost_usd = 0.0
        _guard_record_llm_cost(
            agent_id=self.agent_id,
            conversation_id=conversation_id,
            actual_cost_usd=float(_async_cost_usd or 0.0),
        )
        request_metadata.update(
            {
                "operation": operation,
                "request_id": request_id,
                "context_telemetry": context_telemetry,
            }
        )
        cost_record_id = self._record_llm_usage(
            model_name=self.call_spec.litellm_model,
            input_tokens=usage["prompt_tokens"],
            output_tokens=usage["completion_tokens"],
            latency_ms=latency_ms,
            conversation_id=conversation_id,
            message_id=message_id,
            workflow_execution_id=workflow_execution_id,
            skill_execution_id=skill_execution_id,
            reasoning_tokens=usage["reasoning_tokens"],
            cache_read_tokens=usage["cache_read_tokens"],
            cache_creation_tokens=usage["cache_creation_tokens"],
            audio_tokens=usage["audio_tokens"],
            initiating_ecosystem_id=initiating_ecosystem_id,
            is_platform_agent_call=is_platform_agent_call,
            request_metadata=request_metadata,
            idempotency_key=idempotency_key,
        )
        self._record_provider_attempt_finish(
            attempt_id,
            status="succeeded",
            latency_ms=latency_ms,
            usage=usage,
            cost_record_id=cost_record_id,
        )
        return response

    async def aimage_generation(self, prompt: str, **kwargs) -> Any:
        """Async image generation with authoritative metering."""
        if _test_mode_active():
            return {"data": [{"b64_json": None, "url": "https://example.invalid/stub.png"}]}

        from litellm import aimage_generation

        litellm_kwargs = dict(kwargs)
        call_start_time = time.time()
        conversation_id = litellm_kwargs.pop("conversation_id", None)
        message_id = litellm_kwargs.pop("message_id", None)
        workflow_execution_id = litellm_kwargs.pop("workflow_execution_id", None)
        skill_execution_id = litellm_kwargs.pop("skill_execution_id", None)
        request_id = litellm_kwargs.pop("request_id", None)
        request_metadata = dict(litellm_kwargs.pop("request_metadata", {}) or {})
        operation = litellm_kwargs.pop("operation", "image_generation")
        image_count = int(litellm_kwargs.get("n", 1) or 1)
        idempotency_key = litellm_kwargs.pop("idempotency_key", None) or self._build_usage_idempotency_key(
            modality="image_gen",
            model_name=self.call_spec.litellm_model,
            request_id=request_id,
            message_id=message_id,
            conversation_id=conversation_id,
            workflow_execution_id=workflow_execution_id,
            skill_execution_id=skill_execution_id,
            operation=operation,
        )

        litellm_params = self.call_spec.to_litellm_kwargs(prompt=prompt, **litellm_kwargs)
        _apply_local_models_overlay(litellm_params)
        self._merge_provider_config(litellm_params)
        litellm_params.pop("provider", None)
        self._prepare_model_call(litellm_params, capability="image_generation")
        self._apply_hosting_custom_llm_provider(litellm_params)
        self._ensure_image_generation_priced(self.call_spec.litellm_model)
        context_telemetry = self._context_telemetry(
            prompt=prompt,
            metadata=request_metadata,
            workflow_state=request_metadata.get("workflow_state") if isinstance(request_metadata, dict) else None,
        )
        attempt_id = self._record_provider_attempt_start(
            modality="image_gen",
            model_name=self.call_spec.litellm_model,
            operation=operation,
            conversation_id=conversation_id,
            message_id=message_id,
            workflow_execution_id=workflow_execution_id,
            skill_execution_id=skill_execution_id,
            request_id=request_id,
            idempotency_key=idempotency_key,
            context_telemetry=context_telemetry,
            image_count=image_count,
            request_metadata=request_metadata,
        )

        try:
            response = await aimage_generation(**litellm_params)
        except Exception as exc:
            latency_ms = (time.time() - call_start_time) * 1000
            self._record_provider_attempt_finish(
                attempt_id,
                status="failed",
                latency_ms=latency_ms,
                error=exc,
            )
            raise
        latency_ms = (time.time() - call_start_time) * 1000
        # Token-priced image models (gemini-image, flux via OpenRouter) return
        # a usage block + response_cost on the image response. Capture both so
        # the cost row reflects the provider-billed amount (or the real token
        # counts for the catalog fallback) instead of pricing a bare
        # image_count at $0.00.
        img_input_tokens, img_output_tokens, img_provider_cost = _extract_image_response_billing(response)
        request_metadata.update(
            {
                "operation": operation,
                "request_id": request_id,
                "size": litellm_params.get("size"),
                "context_telemetry": context_telemetry,
            }
        )
        cost_record_id = self._record_metered_usage(
            modality="image_gen",
            model_name=self.call_spec.litellm_model,
            latency_ms=latency_ms,
            image_count=image_count,
            input_tokens=img_input_tokens,
            output_tokens=img_output_tokens,
            provider_reported_cost_usd=img_provider_cost,
            conversation_id=conversation_id,
            message_id=message_id,
            workflow_execution_id=workflow_execution_id,
            skill_execution_id=skill_execution_id,
            request_metadata=request_metadata,
            idempotency_key=idempotency_key,
        )
        self._record_provider_attempt_finish(
            attempt_id,
            status="succeeded",
            latency_ms=latency_ms,
            usage={
                "prompt_tokens": (
                    img_input_tokens
                    if img_input_tokens is not None
                    else context_telemetry.get("context_estimated_tokens", 0)
                ),
                "completion_tokens": img_output_tokens or 0,
            },
            cost_record_id=cost_record_id,
        )
        # Post-call recording for the rolling-rate / per-conversation guards.
        # Image generation is priced per-image (not per-token), so we don't
        # do a pre-flight token guard here — but we DO want a flood path
        # to trip the rolling-rate breaker on subsequent attempts.
        try:
            from modules.pricing_manager import PricingManager
            _img_cost_usd = PricingManager().calculate_image_cost(
                self.provider, self.native_model, image_count or 1
            ) if hasattr(PricingManager, 'calculate_image_cost') else 0.0
        except Exception:
            _img_cost_usd = 0.0
        _guard_record_llm_cost(
            agent_id=self.agent_id,
            conversation_id=conversation_id,
            actual_cost_usd=float(_img_cost_usd or 0.0),
        )
        return response
    
    def embeddings(
        self,
        text: str,
        conversation_id: Optional[int] = None,
        message_id: Optional[int] = None,
        workflow_execution_id: Optional[int] = None,
        skill_execution_id: Optional[int] = None,
        request_metadata: Optional[Dict[str, Any]] = None,
        idempotency_key: Optional[str] = None,
    ) -> List[float]:
        """Generate embeddings using LiteLLM with hardened model resolution."""
        import time as time_module
        from modules.telemetry.spans import embedding_call_span

        call_start_time = time_module.time()
        tokens_used = 0
        embedding_model_name = None
        attempt_id = None

        try:
            from litellm import embedding

            # CRITICAL FIX: Resolve embedding model specifically, NOT use text_generation model
            # The self.call_spec is for text_generation capability (chat models).
            # For embeddings, we need to resolve the embedding model from configuration.
            #
            # NOTE: agent_id is intentionally dropped from the scope here.
            # Embedding model selection is an ECOSYSTEM-LEVEL decision driven by
            # `model_config.embedding` / `capability_models.embedding`, not by
            # the agent whose conversation triggered the embed call. The agent's
            # `agent.provider`/`agent.model` columns describe its chat model and
            # have no embedding meaning — passing agent_id through here used to
            # let `_get_agent_model`'s legacy fallback leak the agent's chat
            # model back as the "embedding" answer (observed live: ecosystem
            # POLYGONE resolved `qwen/qwen3-embedding-8b` correctly in
            # EmbeddingService, then this re-resolution returned
            # `inclusionai/ling-2.6-flash` because that's the polygone agents'
            # chat model on openrouter). The fix in `_get_agent_model` gates
            # that legacy column to text_generation; this drop is defense in
            # depth so even mis-shaped agent.settings.model_config can't
            # influence embedding routing through this path.
            #
            # Per-agent embedding overrides are intentionally out of scope:
            # embedding routing lives in EmbeddingService + cascading config.
            # If a future tenant needs an agent-specific embedding model, the
            # right path is a dedicated capability config consumed by
            # EmbeddingService, not the chat model resolver.
            embedding_scope = ModelResolutionScope(
                ecosystem_id=self.ecosystem_id,
                agent_id=None,
                capability="embeddings",
                provider=self.provider
            )
            embedding_call_spec = self.unified_resolver.resolve_model(embedding_scope)

            embedding_model_name = embedding_call_spec.litellm_model
            logger.info(
                "EMBEDDINGS: Resolved embedding model: %s (provider: %s)",
                embedding_model_name,
                embedding_call_spec.provider_key
            )

            # Log call details for debugging
            embedding_call_spec.log_call_details()

            # Prepare LiteLLM parameters using the EMBEDDING-specific call_spec
            litellm_params = embedding_call_spec.to_litellm_kwargs(
                input=[text]
            )
            # Local-models mode: when the embedding model routes to Ollama,
            # pin it to CPU (num_gpu=0) + keep it warm (keep_alive) so the
            # background embedder never evicts the GPU-resident chat model on a
            # shared consumer GPU. Gated on the ollama prefix inside the helper
            # (the seed-time flag isn't propagated to runtime containers). This
            # is the embedding-path analogue of apply_to_litellm_params for
            # chat — it carries embedding-appropriate options (num_gpu /
            # keep_alive), not the chat-only num_ctx/max_tokens/think.
            _apply_local_embedding_overlay(litellm_params)

            # Add provider-specific configuration from LiteLLM config
            self._merge_provider_config(litellm_params)
            
            # Remove provider kwarg to prevent conflicts (prefix guard will handle normalization)
            litellm_params.pop("provider", None)
            
            # Apply model normalization with decision tracking
            self._prepare_model_call(litellm_params, capability="embeddings")
            self._apply_hosting_custom_llm_provider(litellm_params)
            
            # Defensive logging (no emoji; Windows CP1252 safe)
            logger.info(
                "LITELLM EMBEDDINGS DEBUG: model=%r provider=%r",
                litellm_params.get("model"),
                self.provider,
            )
            
            # Validate model name before call (prefix guard will handle normalization)
            model_name = litellm_params['model']
            assert model_name == model_name.strip(), f"Whitespace in model name: '{model_name}'"
            assert model_name, f"Empty model name"
            if not idempotency_key:
                text_hash = hashlib.sha256((text or "").encode("utf-8", errors="ignore")).hexdigest()[:24]
                idempotency_key = self._build_usage_idempotency_key(
                    modality="embedding",
                    model_name=embedding_model_name or model_name,
                    request_id=text_hash,
                    conversation_id=conversation_id,
                    workflow_execution_id=workflow_execution_id,
                    skill_execution_id=skill_execution_id,
                    operation=(request_metadata or {}).get("operation") or (request_metadata or {}).get("source") or "embedding",
                )
            context_telemetry = self._context_telemetry(
                prompt=text,
                metadata=request_metadata,
                rag_chunks=(request_metadata or {}).get("rag_chunks") if isinstance(request_metadata, dict) else None,
            )
            attempt_id = self._record_provider_attempt_start(
                modality="embedding",
                model_name=embedding_model_name or model_name,
                operation=(request_metadata or {}).get("operation") or (request_metadata or {}).get("source") or "embedding",
                conversation_id=conversation_id,
                message_id=message_id,
                workflow_execution_id=workflow_execution_id,
                skill_execution_id=skill_execution_id,
                request_id=None,
                idempotency_key=idempotency_key,
                context_telemetry=context_telemetry,
                request_metadata=request_metadata,
            )
            
            # Ollama embeddings: bypass LiteLLM and call Ollama directly so
            # we own the endpoint + payload + response shape. LiteLLM's
            # ollama embedding path has been historically buggy (wrong
            # endpoint, wrong field names) and the two real Ollama
            # endpoints have shifted between versions.
            #
            # Ollama 0.1.x — /api/embeddings, payload {"prompt": ...},
            #                response {"embedding": [...]}
            # Ollama 0.2.x+ — /api/embed (preferred), payload {"input": ...},
            #                response {"embeddings": [[...]]}
            #
            # The newer endpoint stays backward-readable in modern Ollama;
            # the older endpoint was dropped around 0.2.x. We use the
            # newer endpoint first, fall back to the old shape only if
            # the new one returns 404 (genuinely old Ollama installs).
            if self.provider == "ollama":
                import requests

                base_url = litellm_params.get("api_base", "http://host.docker.internal:11434")
                if base_url.endswith("/"):
                    base_url = base_url[:-1]

                # Strip the litellm provider prefix. litellm uses
                # ``ollama_chat/`` for the chat-style adapter and
                # ``ollama/`` for the legacy adapter — both are litellm-
                # internal naming and would 404 against Ollama's HTTP
                # API. Strip whichever is present so we send Ollama the
                # bare model name (e.g. "bge-m3", "qwen2.5:14b").
                ollama_model = model_name
                for prefix in ("ollama_chat/", "ollama/"):
                    if ollama_model.startswith(prefix):
                        ollama_model = ollama_model[len(prefix):]
                        break

                # Try the modern /api/embed endpoint first.
                endpoint_new = f"{base_url}/api/embed"
                payload_new = {"model": ollama_model, "input": text}
                endpoint_used = endpoint_new
                logger.info(
                    "Calling Ollama embedding: %s model=%s",
                    endpoint_new, ollama_model,
                )

                # Embedding request timeout — match the platform-wide
                # LLM ceiling (LLM_REQUEST_TIMEOUT_SECONDS=900). The
                # 120s literal that was here originally was too tight
                # under Ollama's serial-queue behaviour: when chat
                # traffic (qwen2.5:14b at ~200s/call) was hot, embedding
                # requests queued behind it and timed out before getting
                # a turn (8 of 14 embedding calls failing at exactly
                # 120s in the 2026-05 platform-functionality test).
                # Embedding calls themselves are fast (~1.5s on bge-m3
                # when Ollama is idle); the long ceiling is just the
                # queue-wait budget.
                bypass_timeout = LLM_REQUEST_TIMEOUT_SECONDS
                with get_llm_semaphore_sync(priority=get_current_priority()):
                    resp = requests.post(
                        endpoint_new, json=payload_new, timeout=bypass_timeout,
                    )
                    if resp.status_code == 404:
                        # Pre-0.2.x Ollama — fall back to legacy.
                        logger.info(
                            "Ollama /api/embed returned 404; falling back "
                            "to legacy /api/embeddings (Ollama < 0.2.x)"
                        )
                        endpoint_legacy = f"{base_url}/api/embeddings"
                        payload_legacy = {"model": ollama_model, "prompt": text}
                        endpoint_used = endpoint_legacy
                        resp = requests.post(
                            endpoint_legacy, json=payload_legacy, timeout=bypass_timeout,
                        )
                    resp.raise_for_status()

                result = resp.json()
                # New endpoint returns {"embeddings": [[...]]} (array of
                # arrays — supports batch input); legacy returns
                # {"embedding": [...]} (single vector). Normalise.
                vector = None
                if isinstance(result.get("embeddings"), list) and result["embeddings"]:
                    first = result["embeddings"][0]
                    if isinstance(first, list):
                        vector = first
                if vector is None and isinstance(result.get("embedding"), list):
                    vector = result["embedding"]

                if vector is None:
                    raise RuntimeError(
                        f"Ollama embedding response from {endpoint_used} missing "
                        f"both 'embeddings' (modern) and 'embedding' (legacy) "
                        f"fields. Keys: {list(result.keys())}"
                    )

                logger.info(
                    "Got Ollama embedding via %s: dim=%d",
                    endpoint_used, len(vector),
                )

                # Estimate tokens (Ollama doesn't return a count). Rough:
                # ~4 chars / token. Used for cost attribution only.
                estimated_tokens = max(1, len(text) // 4)
                latency_ms = (time_module.time() - call_start_time) * 1000
                cost_record_id = self._record_embedding_usage(
                    model_name=f"ollama/{ollama_model}",
                    tokens_used=estimated_tokens,
                    latency_ms=latency_ms,
                    conversation_id=conversation_id,
                    message_id=message_id,
                    workflow_execution_id=workflow_execution_id,
                    skill_execution_id=skill_execution_id,
                    request_metadata=request_metadata,
                    idempotency_key=idempotency_key,
                )
                self._record_provider_attempt_finish(
                    attempt_id,
                    status="succeeded",
                    latency_ms=latency_ms,
                    usage={"prompt_tokens": estimated_tokens, "completion_tokens": 0},
                    cost_record_id=cost_record_id,
                )
                return vector
            
            # Extract native model name for span
            native_embedding_model = embedding_model_name.split("/", 1)[1] if "/" in embedding_model_name else embedding_model_name

            # Pre-flight guardrails for embeddings. Embeddings are cheap per
            # call but high volume; the per-call dollar ceiling and rolling
            # rate guard still matter, especially in feedback loops.
            _guard_check_llm_request(
                provider=self.provider,
                native_model=native_embedding_model,
                litellm_model=litellm_params.get("model") or embedding_model_name or "unknown",
                # Embedding "messages" is the input text — wrap to fit signature.
                messages=litellm_params.get("input") or [{"role": "user", "content": str(litellm_params.get("input") or "")}],
                max_output_tokens=0,  # Embeddings produce no output tokens
                ecosystem_id=self.ecosystem_id,
                agent_id=self.agent_id,
                conversation_id=conversation_id,
            )

            # Call LiteLLM with OpenTelemetry GenAI span for observability.
            #
            # `call_context` propagates the attribution kwargs the caller
            # passed to this method into the litellm cost-callback's
            # ContextVar so the resulting `UnifiedCostRecord` carries
            # primary attribution (agent_id, conversation_id, operation,
            # etc.). Without this wrap the callback reads an empty
            # ContextVar and the row lands unattributed even though the
            # caller correctly passed the kwargs through — observed live
            # on the May 2026 stack: every embedding through this method
            # wrote `agent_id=None, conversation_id=None, operation=None`
            # despite the caller providing all three. The
            # `provider_attempt` telemetry (above) was already attributed
            # correctly because `_record_provider_attempt_start` reads
            # the kwargs directly; the cost callback couldn't, so
            # `cost.attribution_quality` integrity check failed even on
            # well-tagged paths.
            from modules.providers.litellm_cost_callback import call_context

            operation_tag = (
                (request_metadata or {}).get("operation")
                or (request_metadata or {}).get("source")
                or "embedding"
            )

            with call_context(
                ecosystem_id=self.ecosystem_id,
                agent_id=self.agent_id,
                conversation_id=conversation_id,
                message_id=message_id,
                workflow_execution_id=workflow_execution_id,
                skill_execution_id=skill_execution_id,
                operation=operation_tag,
                extra_metadata=request_metadata if isinstance(request_metadata, dict) else None,
            ), embedding_call_span(
                provider=self.provider,
                model=native_embedding_model,
                ecosystem_id=self.ecosystem_id,
                agent_id=self.agent_id,
                conversation_id=conversation_id,
                input_count=1,
            ) as emb_span_recorder:
                # Call LiteLLM - priority-based concurrency control is handled by litellm_prefix_guard.py
                # which wraps the embedding() function with the priority semaphore automatically.
                response = embedding(**litellm_params)

                # Extract token usage from response (best-effort)
                if hasattr(response, 'usage') and response.usage:
                    tokens_used = getattr(response.usage, 'total_tokens', 0) or getattr(response.usage, 'prompt_tokens', 0) or 0
                elif isinstance(response, dict) and 'usage' in response:
                    usage = response['usage']
                    tokens_used = usage.get('total_tokens', 0) or usage.get('prompt_tokens', 0)

                # Feed actual embedding cost into rolling-window guard counters.
                try:
                    from modules.pricing_manager import PricingManager
                    _embed_cost_usd = PricingManager().calculate_cost(
                        self.provider, native_embedding_model, tokens_used, 0
                    )
                except Exception:
                    _embed_cost_usd = 0.0
                _guard_record_llm_cost(
                    agent_id=self.agent_id,
                    conversation_id=conversation_id,
                    actual_cost_usd=float(_embed_cost_usd or 0.0),
                )

                # Record to span
                latency_ms_span = (time_module.time() - call_start_time) * 1000
                emb_span_recorder.record_usage(
                    tokens=tokens_used,
                    latency_ms=latency_ms_span,
                )

            # Helper to record usage and return embedding
            def return_with_recording(embedding_vector: List[float]) -> List[float]:
                latency_ms = (time_module.time() - call_start_time) * 1000
                cost_record_id = self._record_embedding_usage(
                    model_name=embedding_model_name or litellm_params.get('model', 'unknown'),
                    tokens_used=tokens_used,
                    latency_ms=latency_ms,
                    conversation_id=conversation_id,
                    message_id=message_id,
                    workflow_execution_id=workflow_execution_id,
                    skill_execution_id=skill_execution_id,
                    request_metadata=request_metadata,
                    idempotency_key=idempotency_key,
                )
                self._record_provider_attempt_finish(
                    attempt_id,
                    status="succeeded",
                    latency_ms=latency_ms,
                    usage={"prompt_tokens": tokens_used, "completion_tokens": 0},
                    cost_record_id=cost_record_id,
                )
                return embedding_vector

            # Extract embedding vector - handle both dict and object responses
            # LiteLLM can return different formats depending on the provider
            logger.debug(f"Embedding response type: {type(response)}, keys/attrs: {response.keys() if isinstance(response, dict) else dir(response)[:5]}")
            
            # Strategy 1: Try object with .data attribute (OpenAI format)
            if hasattr(response, 'data') and response.data:
                first_item = response.data[0]
                if hasattr(first_item, 'embedding'):
                    logger.debug(f"Extracted embedding from response.data[0].embedding (length: {len(first_item.embedding)})")
                    return return_with_recording(first_item.embedding)
                # Try dict-style access on the first item
                elif isinstance(first_item, dict) and 'embedding' in first_item:
                    logger.debug(f"Extracted embedding from response.data[0]['embedding'] (length: {len(first_item['embedding'])})")
                    return return_with_recording(first_item['embedding'])
                # Check if first_item itself is the embedding (list of floats)
                elif isinstance(first_item, (list, tuple)) and len(first_item) > 10 and all(isinstance(x, (int, float)) for x in first_item[:5]):
                    logger.debug(f"Extracted embedding from response.data[0] directly (length: {len(first_item)})")
                    return return_with_recording(list(first_item))
                else:
                    logger.warning(f"response.data[0] exists but has no .embedding attribute. Type: {type(first_item)}")
            
            # Strategy 2: Try dict with 'data' key (Ollama/dict format)
            if isinstance(response, dict):
                if 'data' in response and response['data']:
                    first_item = response['data'][0]
                    # Handle nested dict
                    if isinstance(first_item, dict) and 'embedding' in first_item:
                        logger.debug(f"Extracted embedding from response['data'][0]['embedding'] (length: {len(first_item['embedding'])})")
                        return return_with_recording(first_item['embedding'])
                    # Handle nested object
                    elif hasattr(first_item, 'embedding'):
                        logger.debug(f"Extracted embedding from response['data'][0].embedding (length: {len(first_item.embedding)})")
                        return return_with_recording(first_item.embedding)
                # Direct embedding key in dict
                elif 'embedding' in response:
                    logger.debug(f"Extracted embedding from response['embedding'] (length: {len(response['embedding'])})")
                    return return_with_recording(response['embedding'])

            # Strategy 3: Try object with direct .embedding attribute
            if hasattr(response, 'embedding'):
                logger.debug(f"Extracted embedding from response.embedding (length: {len(response.embedding)})")
                return return_with_recording(response.embedding)

            # Strategy 4: Last resort - try to convert to list (legacy behavior)
            # BUT validate that it's actually an embedding (list of floats), not object attributes
            try:
                result = list(response)
                # Embeddings are typically 384-4096 dimensional vectors of floats
                # If we get a short list (< 100 items) or non-numeric items, it's not an embedding
                if len(result) >= 100 and all(isinstance(x, (int, float)) for x in result[:10]):
                    logger.warning(f"Extracted embedding via list(response) - unusual format (length: {len(result)})")
                    return return_with_recording(result)
                else:
                    logger.warning(f"list(response) returned {len(result)} items but doesn't look like an embedding vector")
            except Exception as list_error:
                logger.debug(f"Cannot convert response to list: {list_error}")
            
            # If all strategies fail, raise descriptive error
            response_info = {
                "type": str(type(response)),
                "is_dict": isinstance(response, dict),
                "has_data": hasattr(response, 'data'),
                "has_embedding": hasattr(response, 'embedding'),
                "dict_keys": list(response.keys()) if isinstance(response, dict) else None
            }
            raise ValueError(f"Cannot extract embedding from response. Debug info: {response_info}")
                
        except Exception as e:
            latency_ms = (time_module.time() - call_start_time) * 1000
            self._record_provider_attempt_finish(
                attempt_id,
                status="failed",
                latency_ms=latency_ms,
                error=e,
            )
            from modules.providers.llm_errors import (
                LLMBudgetError,
                LLMRateLimitedError,
                LLMAuthenticationError,
                LLMTransientError,
            )
            from modules.providers.llm_rate_limit_utils import parse_retry_after_seconds

            msg = str(e)
            msg_l = msg.lower()
            retry_after_s = parse_retry_after_seconds(msg)
            provider = getattr(self, "provider", None)
            model = None
            try:
                model = str(getattr(self, "model", None) or "")
            except Exception:
                model = None

            if error_message_indicates_provider_credit_exhaustion(msg):
                self._record_health_metric(
                    success=False,
                    latency_ms=None,
                    error_type="budget",
                    error_message=msg[:500],
                    retry_after_s=retry_after_s,
                )
                raise LLMBudgetError(
                    message=f"LLM embeddings budget exhausted: {msg}",
                    provider=provider,
                    model=model,
                    retry_after_s=retry_after_s,
                ) from e

            if (
                "rate limit" in msg_l
                or "too many requests" in msg_l
                or "resource_exhausted" in msg_l
                or "quota exceeded" in msg_l
                or "429" in msg_l
            ):
                raise LLMRateLimitedError(
                    message=f"LLM embeddings rate limited: {msg}",
                    provider=provider,
                    model=model,
                    retry_after_s=retry_after_s,
                ) from e

            if (
                "authentication" in msg_l
                or "unauthorized" in msg_l
                or "forbidden" in msg_l
                or "api key" in msg_l
                or "401" in msg_l
                or "403" in msg_l
            ):
                raise LLMAuthenticationError(
                    message=f"LLM embeddings authentication failed: {msg}",
                    provider=provider,
                    model=model,
                ) from e

            if (
                "timeout" in msg_l
                or "timed out" in msg_l
                or "connection" in msg_l
                or "temporar" in msg_l
                or "service unavailable" in msg_l
                or "502" in msg_l
                or "503" in msg_l
                or "504" in msg_l
            ):
                raise LLMTransientError(
                    message=f"LLM embeddings transient failure: {msg}",
                    provider=provider,
                    model=model,
                    retry_after_s=retry_after_s,
                ) from e

            logger.error("LiteLLM embeddings failed: %s", msg)
            raise RuntimeError(f"Embedding generation failed: {msg}") from e
    
    def to_langchain_model(self, **kwargs) -> Any:
        """Convert to LangChain model using official langchain_litellm."""
        # TEST_MODE stub: return a fake LangChain model that doesn't call external LLMs
        if _test_mode_active():
            logger.info("TEST_MODE: returning stub LangChain model instead of ChatLiteLLM")
            from langchain_core.language_models.fake_chat_models import FakeListChatModel
            # FakeListChatModel expects strings, not AIMessage objects
            # Provide multiple responses to handle multi-turn conversations
            return FakeListChatModel(
                responses=["[stub] Test response from stub model"] * 10
            )

        try:
            from langchain_litellm import ChatLiteLLM

            # Resolve model for the specific purpose
            purpose = kwargs.get("purpose", "chat")
            
            # Defensive check: ensure we're using the prefixed model
            litellm_model = self.model
            assert litellm_model == self.call_spec.litellm_model, f"Model mismatch: {litellm_model} vs {self.call_spec.litellm_model}"
            assert "/" in litellm_model, f"Unprefixed model: {litellm_model}"
            # Ollama uses LiteLLM's `ollama_chat/` prefix for chat (vs the
            # legacy `ollama/` which is text-completion only). Both map to
            # the same provider key.
            valid_prefixes = (f"{self.provider}/",)
            if self.provider == "ollama":
                valid_prefixes = ("ollama/", "ollama_chat/")
            assert litellm_model.startswith(valid_prefixes), (
                f"Model/provider mismatch: {litellm_model} vs {self.provider}"
            )
            
            # Prepare LangChain parameters - NEVER pass provider kwarg
            # Late 2025: 4k+ tokens standard for agentic workflows
            langchain_params = {
                "model": litellm_model,
                "temperature": kwargs.get("temperature", 0.7),
                "max_tokens": kwargs.get("max_tokens", 4096)  # Increased from 1000 to 4096
            }

            # Add reasoning_effort for models that support it (LiteLLM 1.81+)
            reasoning_effort = self._get_reasoning_effort()
            if reasoning_effort:
                langchain_params["reasoning_effort"] = reasoning_effort
                logger.info(f"Adding reasoning_effort={reasoning_effort} to LangChain model '{self.native_model}'")

            # Add provider-specific configuration
            self._merge_provider_config(langchain_params)
            # Align auth / routing with litellm.completion (RuntimeCallSpec overrides).
            self._merge_call_spec_overrides_into_langchain_params(langchain_params)
            self._apply_reasoning_metadata_request_defaults(langchain_params)

            # Remove provider kwarg to prevent conflicts (prefix guard will handle normalization)
            langchain_params.pop("provider", None)
            self._apply_hosting_custom_llm_provider(langchain_params)

            # Local-models overlay for the LANGCHAIN path. to_langchain_model
            # builds the ChatLiteLLM that agents actually invoke, but — unlike
            # the direct acompletion/completion/streaming paths — it never
            # applied the overlay. So ollama agent turns fell back to Ollama's
            # tiny default context (num_ctx=4096) and any real ~10k-token agent
            # prompt was silently truncated, leaving no output budget → empty
            # responses. Apply it here too. The overlay writes Ollama-specific
            # options (num_ctx, think) as TOP-LEVEL kwargs, but ChatLiteLLM has
            # `extra=ignore` and forwards Ollama options only through
            # `model_kwargs` — a stray top-level kwarg it doesn't recognize is
            # SILENTLY DROPPED. num_ctx happened to be a recognized field, but
            # `think` is not: leaving think=false at the top level meant it never
            # reached Ollama, so qwen3 kept its default reasoning trace on and
            # emitted `<think>` tokens that graph_executor strips → empty agent
            # replies. Relocate BOTH into model_kwargs so litellm.completion (and
            # thus Ollama's /api/chat) actually receives them. No-op off local
            # mode / non-ollama.
            _apply_local_models_overlay(langchain_params)
            _ollama_opts = {
                k: langchain_params.pop(k)
                for k in ("num_ctx", "think")
                if k in langchain_params
            }
            if _ollama_opts:
                _mk = dict(langchain_params.get("model_kwargs") or {})
                _mk.update(_ollama_opts)
                langchain_params["model_kwargs"] = _mk

            # Defensive logging (no emoji; Windows CP1252 safe)
            logger.info(
                "LANGCHAIN WRAPPER: Creating ChatLiteLLM with model=%r purpose=%s",
                langchain_params.get("model"),
                purpose,
            )
            # Redact credentials (api_key, named *_api_key variants, auth
            # headers) before logging — these are live keys. See log_redaction.py.
            logger.info("LANGCHAIN WRAPPER DEBUG: full langchain_params=%s", redact_sensitive_params(langchain_params))
            
            # Create LangChain model
            chat_model = ChatLiteLLM(**langchain_params)
            
            # Debug: Check what model the ChatLiteLLM actually has
            logger.info(
                "LANGCHAIN MODEL DEBUG: ChatLiteLLM created with model=%r",
                getattr(chat_model, "model", "NO_MODEL_ATTR"),
            )
            
            # No monkey patching needed - we handle HuggingFace properly in the params
            
            return chat_model
            
        except ImportError as exc:
            # langchain_litellm is a required dependency (pyproject.toml:
            # "langchain-litellm = ^0.1.10"). If the import fails here, the
            # install is broken and there's no useful fallback — the old
            # _create_custom_langchain_wrapper path bypassed every piece of
            # instrumentation (retry, cost attribution, budget clamp) so
            # silently activating it would have been worse than raising.
            logger.error(
                "langchain_litellm is missing — this is a broken install, "
                "not an optional fallback. Reinstall the dep and try again."
            )
            raise RuntimeError(
                "langchain_litellm is required for LangChain model creation; "
                f"got ImportError: {exc}"
            ) from exc
        except Exception as e:
            logger.error(f"Failed to create LangChain model: {e}")
            raise RuntimeError(f"LangChain model creation failed: {e}")
    
    def health_check(self) -> Dict[str, Any]:
        """Perform a health check using the original provider's health check methods."""
        try:
            # Use the original provider for health checks to preserve provider-specific logic
            from modules.providers.factory import get_llm_client
            from modules.cascading_config import CascadingConfigManager
            
            # Get ecosystem configuration
            config_manager = CascadingConfigManager()
            ecosystem_settings = config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            
            # Create configuration for the provider
            cfg = {
                "providers": {
                    self.provider: {
                        "client_class": f"modules.providers.{self.provider}:Client",
                        "chat_model": None,
                        "embedding_model": None,
                        "reasoning_model": None
                    }
                },
                "providers_config": {
                    self.provider: {
                        "enabled": True,
                        "endpoint": None
                    }
                }
            }
            
            # Get the original provider client for health check
            original_client = get_llm_client(self.provider, cfg, self.ecosystem_id, agent_id=None, use_litellm=False)
            
            # Use the original provider's health check method
            if hasattr(original_client, 'health_check'):
                health_result = original_client.health_check()
                logger.info(f"Retrieved health check from original {self.provider} provider: {health_result}")
                return health_result
            elif hasattr(original_client, 'test_connection'):
                # Some providers use test_connection instead of health_check
                health_result = original_client.test_connection()
                logger.info(f"Retrieved test_connection from original {self.provider} provider: {health_result}")
                return health_result
            else:
                # If no health check method available, return unknown status
                logger.warning(f"Original {self.provider} provider does not have health check method")
                return {"status": "unknown", "message": f"No health check method available for {self.provider}"}
            
        except Exception as e:
            logger.error(f"Failed to perform health check with original provider: {e}")
            # Return error status instead of fallback
            return {"status": "unhealthy", "message": f"Failed to perform health check: {e}"}

    def get_embedding_dimension(self, model_name: str) -> int:
        """Get the embedding dimension for a specific model using original provider's method."""
        try:
            # Use the original provider for embedding dimension detection
            from modules.providers.factory import get_llm_client
            from modules.cascading_config import CascadingConfigManager
            
            # Get ecosystem configuration
            config_manager = CascadingConfigManager()
            provider_config = config_manager.get_provider_config(self.ecosystem_id, self.provider)
            
            # Create configuration for the provider with correct endpoint
            cfg = {
                "providers": {
                    self.provider: provider_config
                },
                "providers_config": {
                    self.provider: {
                        "enabled": True,
                        "endpoint": provider_config.get('config_data', {}).get('base_url')
                    }
                }
            }
            
            # Get the original provider client for embedding dimension detection
            original_client = get_llm_client(self.provider, cfg, self.ecosystem_id, agent_id=None, use_litellm=False)
            
            # Use the original provider's get_embedding_dimension method
            if hasattr(original_client, 'get_embedding_dimension'):
                dimension = original_client.get_embedding_dimension(model_name)
                if dimension:
                    logger.info(f"Retrieved embedding dimension from original {self.provider} provider for {model_name}: {dimension}")
                    return dimension
            
            # If no dynamic detection available, return None to indicate unknown
            logger.warning(f"Original {self.provider} provider does not have get_embedding_dimension method")
            return None
                
        except Exception as e:
            logger.error(f"Failed to get embedding dimension from original provider: {e}")
            # Return None instead of fallback
            return None

    def chat_stream(self, messages: List[Dict[str, str]], **kwargs) -> Iterator[str]:
        """
        Native LiteLLM streaming with ecosystem configuration.

        Args:
            messages: List of message dictionaries with 'role' and 'content'
            **kwargs: Additional parameters (temperature, max_tokens, etc.)

        Yields:
            str: Streaming response chunks
        """
        # TEST_MODE stub: yield deterministic response without calling external LLMs
        if _test_mode_active():
            last_user_msg = ""
            for msg in reversed(messages):
                if msg.get("role") == "user":
                    last_user_msg = msg.get("content", "")[:100]
                    break
            logger.info("TEST_MODE: returning stub streaming response instead of calling LLM")
            yield f"[stub] Echo: {last_user_msg}"
            return

        try:
            from litellm import completion

            # Use existing RuntimeCallSpec for model resolution
            temperature = kwargs.get("temperature", self.kwargs.get("temperature", 0.7))

            # Use capability system to determine max_tokens based on model type
            default_max = self._get_recommended_max_tokens()
            if self._is_reasoning_model():
                logger.info(f"Detected reasoning model '{self.native_model}' in streaming, using max_tokens={default_max}")

            max_tokens = kwargs.get("max_tokens", self.kwargs.get("max_tokens", default_max))
            
            litellm_params = self.call_spec.to_litellm_kwargs(
                messages=messages,
                stream=True,  # Enable native streaming
                temperature=temperature,
                max_tokens=max_tokens
            )

            # Local-models overlay: same num_ctx / max_tokens treatment
            # for the streaming path. No-op when local mode is off OR
            # provider != ollama.
            _apply_local_models_overlay(litellm_params)

            # Add reasoning_effort for models that support it (LiteLLM 1.81+)
            reasoning_effort = self._get_reasoning_effort()
            if reasoning_effort:
                litellm_params["reasoning_effort"] = reasoning_effort
                logger.info(f"Adding reasoning_effort={reasoning_effort} for streaming model '{self.native_model}'")

            # Add provider-specific configuration
            self._merge_provider_config(litellm_params)
            self._apply_reasoning_metadata_request_defaults(litellm_params)

            # Remove provider kwarg to prevent conflicts (prefix guard will handle normalization)
            litellm_params.pop("provider", None)

            # Allow explicit model override; auto-prefix if needed
            override_model = kwargs.get("model") or self.kwargs.get("model")
            if override_model:
                litellm_params["model"] = self._coerce_model_override(override_model)
            
            # Apply model normalization with decision tracking
            self._prepare_model_call(litellm_params, capability="text_generation")
            self._apply_hosting_custom_llm_provider(litellm_params)

            # Defensive logging
            logger.info("LITELLM STREAMING: model='%s', provider='%s'", litellm_params.get("model"), self.provider)

            # Request usage in final chunk for cost tracking
            litellm_params["stream_options"] = {"include_usage": True}

            # Pre-flight guardrails — refuse oversized streams BEFORE the
            # first chunk, since mid-stream cancellation is impractical.
            _guard_check_llm_request(
                provider=self.provider,
                native_model=self.native_model,
                litellm_model=litellm_params.get("model") or self.call_spec.litellm_model,
                messages=litellm_params.get("messages") or messages,
                max_output_tokens=litellm_params.get("max_tokens"),
                ecosystem_id=self.ecosystem_id,
                agent_id=self.agent_id,
                conversation_id=kwargs.get("conversation_id"),
            )

            # Per-call request timeout for streaming. See
            # LLM_REQUEST_TIMEOUT_SECONDS docstring for the layered-timeout
            # contract; setdefault so caller-supplied overrides win.
            litellm_params.setdefault("timeout", LLM_REQUEST_TIMEOUT_SECONDS)
            # Call LiteLLM with streaming
            call_start_time = time.time()
            response = completion(**litellm_params)

            # Track usage from stream (final chunk contains usage info)
            prompt_tokens = 0
            completion_tokens = 0
            conversation_id = kwargs.get("conversation_id")

            # Stream response chunks
            for chunk in response:
                if hasattr(chunk, 'choices') and chunk.choices:
                    delta = chunk.choices[0].delta
                    if hasattr(delta, 'content') and delta.content:
                        yield delta.content

                # Extract usage from final chunk (LiteLLM stream_options)
                if hasattr(chunk, 'usage') and chunk.usage:
                    prompt_tokens = getattr(chunk.usage, 'prompt_tokens', 0) or 0
                    completion_tokens = getattr(chunk.usage, 'completion_tokens', 0) or 0

            # Record usage after streaming completes (best-effort)
            if prompt_tokens > 0 or completion_tokens > 0:
                latency_ms = (time.time() - call_start_time) * 1000
                self._record_llm_usage(
                    model_name=self.call_spec.litellm_model,
                    input_tokens=prompt_tokens,
                    output_tokens=completion_tokens,
                    latency_ms=latency_ms,
                    conversation_id=conversation_id,
                    request_metadata={"operation": "stream_chat"},
                    idempotency_key=self._build_usage_idempotency_key(
                        modality="llm",
                        model_name=self.call_spec.litellm_model,
                        conversation_id=conversation_id,
                        operation="stream_chat",
                    ),
                )
                # Feed actual cost into the rolling-window guard counters.
                try:
                    from modules.pricing_manager import PricingManager
                    _stream_cost_usd = PricingManager().calculate_cost(
                        self.provider, self.native_model, prompt_tokens, completion_tokens
                    )
                except Exception:
                    _stream_cost_usd = 0.0
                _guard_record_llm_cost(
                    agent_id=self.agent_id,
                    conversation_id=conversation_id,
                    actual_cost_usd=float(_stream_cost_usd or 0.0),
                )

        except Exception as e:
            logger.error(f"LiteLLM streaming failed: {e}")
            raise RuntimeError(f"Streaming completion failed: {e}")

    def test_connection(self) -> Dict[str, Any]:
        """Test connection to the provider."""
        try:
            # Test with a simple chat completion
            test_messages = [{"role": "user", "content": "Hello"}]
            response = self.chat(test_messages)
            
            return {
                "provider": self.provider,
                "model": self.model,
                "ecosystem_id": self.ecosystem_id,
                "agent_id": self.agent_id,
                "status": "connected",
                "response_length": len(response) if response else 0,
                "config": self.litellm_config
            }
        except Exception as e:
            return {
                "provider": self.provider,
                "model": self.model,
                "ecosystem_id": self.ecosystem_id,
                "agent_id": self.agent_id,
                "status": "error",
                "error": str(e),
                "config": self.litellm_config
            }
