"""
EmbeddingService — single entry point for embedding generation.

Every consumer that needs embeddings (memory store, content RAG,
ontology, MCP tool discovery) routes through this service rather than
calling ``LiteLLMUnifiedProvider.embeddings()`` directly. The service
handles:

- Model resolution for the calling ecosystem via cascading config
  (``capability_models.embedding`` or ``settings.memory.embedding_model``).
- Cost recording via the existing litellm cost-callback path.
- Structured degradation when the resolver returns ``disabled:none`` —
  callers get an ``EmbeddingResult`` with ``degraded=True`` and a reason
  instead of an exception. This is the "stop eating silent errors"
  contract from the 2026-05 platform-functionality test.
- Dim awareness — the result carries the actual vector dimensionality
  so storage layers can route to the right per-dim column.

Why this exists:
- Before this service, embedding generation lived inline in
  ``LaborForgeMemoryStore._generate_embedding`` (memory) and was
  inconsistent across the other surfaces (ontology, MCP tool discovery)
  which had no live pipeline at all.
- The local-models overlay dropped the ``embedding`` capability entirely,
  so every consumer's resolver returned ``disabled:none`` — every call
  site silently failed in a slightly different way. Centralising fixes
  that: one place to handle the "no embedding pipeline" case correctly.

Does NOT:
- Persist embeddings. Storage is the consumer's job.
- Dictate which storage column to write to (consumers know their schema).
- Generate embeddings in batches yet — added when a real consumer needs
  it. The single-text path is the launch contract.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# Sentinel string value the resolver returns when the embedding capability
# is administratively disabled (local-mode overlay, ecosystem without an
# embedding model configured, etc.). Centralised here so the contract is
# visible at the service boundary, not buried in cascading_config.
DISABLED_MODEL_STRING = "disabled:none"


@dataclass
class EmbeddingResult:
    """
    Result of an embedding generation request.

    Successful result: ``degraded=False``, ``vector`` populated,
    ``dim``/``model``/``provider`` populated, ``reason=None``.

    Degraded result: ``degraded=True``, ``vector=None``, ``reason``
    carries a machine-readable signal. Consumers should not write a
    null/zero-vector to their storage — they should either skip the
    write (memory: persist row without embedding, lexical-only retrieval
    works) or surface the degradation up to the caller.

    Note: ``cost_record_id`` is best-effort. The litellm cost callback
    writes to ``unified_cost_records`` asynchronously to the embedding
    call; the service returns whatever id is available at result time
    (often None — the row exists in the DB but its id wasn't propagated
    back through the litellm callback contract). Cost attribution is
    still complete; it just isn't always linkable from the result.
    """

    vector: Optional[List[float]] = None
    dim: Optional[int] = None
    model: Optional[str] = None       # canonical "provider:model" string
    provider: Optional[str] = None    # provider key, e.g. "openai", "ollama"
    cost_record_id: Optional[int] = None
    degraded: bool = False
    reason: Optional[str] = None      # "disabled" | "no_model" | "call_failed" | "empty_response"
    error_detail: Optional[str] = None  # human-readable detail when reason != None

    # Free-shaped diagnostic context (model_config snapshot, latency, etc.).
    # Useful for debugging but not part of the load-bearing contract.
    diagnostics: Dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """True iff the result has a usable vector."""
        return not self.degraded and self.vector is not None and self.dim is not None


class EmbeddingUnavailableError(RuntimeError):
    """Raised by embedding callables that must signal failure by raising
    (rather than returning a degraded result) while still carrying the
    structured ``reason``/``error_detail`` from the underlying
    :class:`EmbeddingResult`.

    Subclasses ``RuntimeError`` deliberately: the legacy
    ``LaborForgeMemoryStore._get_embedding`` contract raised a bare
    ``RuntimeError`` on failure and several callers catch ``RuntimeError``
    / ``Exception``. Keeping the inheritance means those handlers are
    unaffected, while newer callers (the hybrid retriever) can read
    ``getattr(exc, "reason", None)`` to distinguish an administratively
    disabled pipeline (lexical-only by design) from a genuine outage
    (degraded — surface it). The ``__str__`` preserves the old message
    shapes so any string-matching handlers keep working.
    """

    def __init__(self, reason: Optional[str], error_detail: Optional[str] = None):
        self.reason = reason
        self.error_detail = error_detail
        if reason == "disabled":
            message = error_detail or "Embeddings disabled"
        else:
            message = (
                f"Embedding generation failed: reason={reason} detail={error_detail}"
            )
        super().__init__(message)


class EmbeddingService:
    """
    Generate embeddings for any platform surface that needs them.

    Stateless w.r.t. its own data — accepts a SQLAlchemy session per
    construction so it can resolve cascading config + record costs in
    the same transaction context as the caller.
    """

    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def embed(
        self,
        text: str,
        *,
        ecosystem_id: int,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        operation: Optional[str] = None,
        request_metadata: Optional[Dict[str, Any]] = None,
    ) -> EmbeddingResult:
        """
        Generate an embedding for ``text`` under the calling ecosystem.

        Args:
            text: The text to embed. Empty/whitespace-only strings return
                a degraded result (no point burning a provider call).
            ecosystem_id: Ecosystem owning this embedding. Drives model
                resolution + cost attribution + tenant isolation.
            agent_id: Optional agent making the request. Used for cost
                attribution; not load-bearing.
            conversation_id: Optional conversation context for cost
                attribution.
            operation: Optional operation label (e.g. "memory_save",
                "ontology_entity", "tool_discovery"). Surfaced in the
                cost record's ``operation`` field for per-surface
                cost analysis.
            request_metadata: Free-shaped metadata to pass through to
                the litellm cost callback.

        Returns:
            EmbeddingResult — check ``.ok`` before using ``.vector``.

        Never raises for "expected" failure modes (disabled pipeline,
        no model configured, provider call failed). Raises only for
        truly unexpected errors (DB unreachable mid-call, etc.).
        """
        # Empty input — short-circuit. Caller bug, not a pipeline issue.
        if not text or not text.strip():
            return EmbeddingResult(
                degraded=True,
                reason="empty_input",
                error_detail="EmbeddingService.embed called with empty or whitespace-only text",
            )

        # Resolve the embedding model for this ecosystem.
        resolved = self._resolve_embedding_model(ecosystem_id)
        if resolved is None:
            return EmbeddingResult(
                degraded=True,
                reason="no_model",
                error_detail=(
                    f"Ecosystem {ecosystem_id} has no embedding model configured "
                    f"(capability_models.embedding unset, no ecosystem-level override)."
                ),
                diagnostics={"ecosystem_id": ecosystem_id},
            )

        provider_key, model_name, full_model_string = resolved

        # Administratively disabled — operator explicitly turned it off
        # (typically local-mode overlay before this PR; could be any
        # tenant policy decision in the future).
        if (
            full_model_string == DISABLED_MODEL_STRING
            or provider_key == "disabled"
            or model_name == "none"
        ):
            return EmbeddingResult(
                degraded=True,
                reason="disabled",
                error_detail=(
                    f"Embedding pipeline is administratively disabled for "
                    f"ecosystem {ecosystem_id} (resolved to {full_model_string!r}). "
                    f"Recall + RAG will run lexical-only until a real embedding "
                    f"model is configured."
                ),
                diagnostics={
                    "ecosystem_id": ecosystem_id,
                    "resolved_model": full_model_string,
                },
            )

        # Do the actual call. Lazy imports to keep the service module
        # cheap to load (it'll be imported from a lot of places).
        try:
            from modules.providers.litellm_unified import LiteLLMUnifiedProvider
            from modules.providers.runtime_call_spec import RuntimeCallSpec
            from modules.providers.litellm_cost_callback import call_context

            llm_client = LiteLLMUnifiedProvider(
                provider=provider_key,
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
            )
            # Pin the call to the embedding model — the default call_spec
            # on LiteLLMUnifiedProvider is for text_generation, which is
            # the wrong model here.
            llm_client.call_spec = RuntimeCallSpec(
                provider_key=provider_key,
                litellm_model=f"{provider_key}/{model_name}",
                overrides=llm_client.call_spec.overrides,  # preserve api_base etc.
            )
            llm_client.model = llm_client.call_spec.litellm_model
            llm_client.native_model = model_name

            # Pass the function-level `operation` through to call_context
            # so the global litellm cost callback can land it as
            # request_metadata.task_id on the resulting UnifiedCostRecord
            # — that's what the attribution-quality integrity check reads.
            # Without this, embedding paths that lack agent/conversation
            # context (dim probes, memory_save fan-out from callers that
            # don't pass agent_id) wrote unattributed rows even though
            # the operation tag was being sent down at the provider layer.
            with call_context(
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                conversation_id=conversation_id,
                operation=operation or "embedding",
                extra_metadata=request_metadata or None,
            ):
                vector = llm_client.embeddings(
                    text,
                    conversation_id=conversation_id,
                    request_metadata={
                        "operation": operation or "embedding",
                        **(request_metadata or {}),
                    },
                )

        except Exception as exc:
            logger.warning(
                "EmbeddingService.embed: provider call failed for ecosystem=%s "
                "model=%s: %s",
                ecosystem_id, full_model_string, exc,
            )
            return EmbeddingResult(
                degraded=True,
                reason="call_failed",
                error_detail=f"{type(exc).__name__}: {exc}",
                model=full_model_string,
                provider=provider_key,
                diagnostics={"ecosystem_id": ecosystem_id},
            )

        # Provider returned but with no usable result.
        if not vector or not isinstance(vector, list):
            return EmbeddingResult(
                degraded=True,
                reason="empty_response",
                error_detail=(
                    f"Provider {provider_key} returned a falsy/non-list "
                    f"embedding for model {model_name}: type={type(vector).__name__}"
                ),
                model=full_model_string,
                provider=provider_key,
            )

        return EmbeddingResult(
            vector=vector,
            dim=len(vector),
            model=full_model_string,
            provider=provider_key,
            diagnostics={"ecosystem_id": ecosystem_id},
        )

    # ------------------------------------------------------------------
    # Internal — model resolution
    # ------------------------------------------------------------------

    def _resolve_embedding_model(
        self,
        ecosystem_id: int,
    ) -> Optional[tuple]:
        """
        Return (provider_key, model_name, "provider:model") for the
        ecosystem's embedding model, or None if unresolvable.

        Resolution order (handled by cascading_config):
        1. Ecosystem's ``settings.memory.embedding_model``
        2. Ecosystem's ``settings.capability_models.embedding``
        3. Admin ecosystem's same fields
        4. None (caller treats as "no model")

        The cascading config returns the model as a single string
        ``"provider:model"``. This helper splits it out for the
        provider-construction path.
        """
        try:
            from modules.cascading_config import CascadingConfigManager

            config_manager = CascadingConfigManager(self.db)
            all_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)

            # Memory-specific override wins if present.
            memory_settings = all_settings.get("memory") or {}
            embedding_model = memory_settings.get("embedding_model")

            # Fall through to general capability_models.
            if not embedding_model:
                capability_models = all_settings.get("capability_models") or {}
                embedding_model = capability_models.get("embedding")

            if not embedding_model:
                logger.debug(
                    "EmbeddingService._resolve_embedding_model: no model in settings "
                    "for ecosystem %s (memory.embedding_model and capability_models.embedding both empty)",
                    ecosystem_id,
                )
                return None

            embedding_model = str(embedding_model).strip()
            if not embedding_model:
                return None

            # Canonical form is "provider:model" — split it out.
            if ":" in embedding_model:
                provider_key, model_name = embedding_model.split(":", 1)
            else:
                # Legacy/loose: bare model name, default to openai. This
                # matches the prior behavior in memory_store._generate_embedding.
                provider_key = "openai"
                model_name = embedding_model
                logger.warning(
                    "EmbeddingService._resolve_embedding_model: bare model name %r "
                    "for ecosystem %s — defaulting provider=openai. Prefer 'provider:model' form.",
                    model_name, ecosystem_id,
                )

            # Local-mode divert: on a local-models stack, NEVER route
            # embeddings to a cloud provider — divert to the overlay's local
            # embedding model instead. This is the runtime backstop for stale
            # or re-poisoned config rows (observed 2026-07-03: the admin
            # ecosystem's capability_models.embedding reverted to
            # openrouter:qwen/qwen3-embedding-8b post-seed, opening the
            # openrouter circuit breaker and stalling every memory_save).
            # The write-spine capture (EcosystemService →
            # capture_model_config_write) prevents new poisoned rows; this
            # gate protects against ones that already exist, from any source
            # (including settings.memory.embedding_model overrides).
            if provider_key not in ("ollama", "openai_compatible", "disabled"):
                from modules import local_models_overlay

                if local_models_overlay.is_local_mode_active(self.db):
                    local_embed = local_models_overlay.get_local_model_overrides().get("embedding")
                    if local_embed:
                        diverted = f"{local_embed['provider']}:{local_embed['model']}"
                        logger.warning(
                            "EmbeddingService._resolve_embedding_model: local mode active — "
                            "diverting cloud embedding %r -> %r for ecosystem %s "
                            "(fix the stored config; see local_models_overlay.capture_model_config_write)",
                            embedding_model, diverted, ecosystem_id,
                        )
                        return local_embed["provider"], local_embed["model"], diverted

            return provider_key, model_name, embedding_model

        except Exception as exc:
            logger.warning(
                "EmbeddingService._resolve_embedding_model failed for ecosystem %s: %s",
                ecosystem_id, exc,
            )
            return None


# ---------------------------------------------------------------------------
# Module-level convenience accessor
# ---------------------------------------------------------------------------


def get_embedding_service(db: Session) -> EmbeddingService:
    """
    Get an EmbeddingService bound to the given session.

    Light wrapper for symmetry with other service modules. The service
    itself is cheap to construct; callers can also instantiate directly.
    """
    return EmbeddingService(db)
