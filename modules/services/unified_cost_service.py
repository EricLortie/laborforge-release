"""
Unified Cost Service

Central service for tracking costs across all modalities (LLM, embedding, TTS, STT, image, etc.).

Key responsibilities:
- Record usage from any modality via providers
- Calculate costs using ProviderModel pricing catalog
- Persist to unified_cost_records table
- Support deferred reconciliation when pricing becomes available
"""
from __future__ import annotations

import logging
import os
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional, Tuple

from sqlalchemy import String, and_, func
from sqlalchemy.orm import Session

from modules.models import ProviderCallAttempt, ProviderModel, UnifiedCostRecord

logger = logging.getLogger(__name__)


# Modality constants
MODALITY_LLM = "llm"
MODALITY_EMBEDDING = "embedding"
MODALITY_TTS = "tts"
MODALITY_STT = "stt"
MODALITY_IMAGE_GEN = "image_gen"
MODALITY_IMAGE_ANALYSIS = "image_analysis"
MODALITY_VIDEO_GEN = "video_gen"

ALL_MODALITIES = [
    MODALITY_LLM,
    MODALITY_EMBEDDING,
    MODALITY_TTS,
    MODALITY_STT,
    MODALITY_IMAGE_GEN,
    MODALITY_IMAGE_ANALYSIS,
    MODALITY_VIDEO_GEN,
]


def _safe_decimal_or_none(value: Any) -> Optional[float]:
    """Coerce a numeric (or None) catalog attribute to a float, or None.

    SQLAlchemy DECIMAL columns surface as ``Decimal`` instances at the
    ORM layer; mocking tests sometimes substitute raw floats or ints,
    and an unset MagicMock attribute is a MagicMock (not None) which
    would otherwise look truthy here. Be conservative: only coerce
    things that already look numeric.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        # bool is a subclass of int — reject explicitly so a True/False
        # flag column accidentally aliased into a price slot doesn't
        # silently become 1.0/0.0.
        return None
    if isinstance(value, (int, float, Decimal)):
        return float(value)
    return None


@dataclass
class UsageRecord:
    """
    Universal usage record for any modality.

    Providers populate the relevant fields based on their modality:
    - LLM/Embedding: input_tokens, output_tokens
    - TTS: characters or duration_seconds
    - STT: duration_seconds
    - Image: image_count
    """
    provider: str
    model_name: str
    modality: str
    ecosystem_id: int

    # Usage metrics (modality-specific)
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    characters: Optional[int] = None
    duration_seconds: Optional[float] = None
    image_count: Optional[int] = None
    request_count: int = 1

    # Extended token tracking (2026-02) - captures hidden costs
    reasoning_tokens: Optional[int] = None  # Chain-of-thought (o1, o3, DeepSeek R1)
    cache_read_tokens: Optional[int] = None  # Tokens served from prompt cache
    cache_creation_tokens: Optional[int] = None  # Tokens written to cache
    audio_tokens: Optional[int] = None  # Audio processing tokens
    retry_tokens: Optional[int] = None  # Tokens consumed by failed retries
    context_tokens: Optional[int] = None  # Total context size for this turn

    # Attribution
    agent_id: Optional[int] = None
    conversation_id: Optional[int] = None
    workflow_execution_id: Optional[int] = None
    message_id: Optional[int] = None
    skill_execution_id: Optional[int] = None

    # Platform agent tracking (for subscription billing)
    initiating_ecosystem_id: Optional[int] = None  # Ecosystem that triggered platform agent
    is_platform_agent_call: bool = False  # True if this is a platform agent invocation

    # Additional context
    request_metadata: Optional[Dict[str, Any]] = None
    idempotency_key: Optional[str] = None

    # Provider-reported cost (preferred over local catalog when present).
    # LiteLLM populates this from the upstream API's billing field where the
    # provider returns it (OpenRouter), or from LiteLLM's own price catalog
    # for providers that don't (Anthropic). The local catalog is a fallback
    # for the rare case where neither is available. Using this avoids silent
    # divergence between what the provider charged and what we recorded.
    provider_reported_cost_usd: Optional[float] = None

    # Timestamp
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class ComputedCost:
    """Result of cost computation."""
    cost_usd: Optional[float]
    pricing_status: str  # "known", "unknown", "estimated"
    pricing_source: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


@dataclass
class ProviderAttemptRecord:
    provider: str
    model_name: str
    modality: str
    ecosystem_id: int
    operation: Optional[str] = None
    agent_id: Optional[int] = None
    conversation_id: Optional[int] = None
    workflow_execution_id: Optional[int] = None
    message_id: Optional[int] = None
    skill_execution_id: Optional[int] = None
    idempotency_key: Optional[str] = None
    request_id: Optional[str] = None
    context_chars: Optional[int] = None
    context_estimated_tokens: Optional[int] = None
    message_chars: Optional[int] = None
    metadata_chars: Optional[int] = None
    workflow_state_chars: Optional[int] = None
    tool_payload_chars: Optional[int] = None
    rag_chunk_chars: Optional[int] = None
    image_count: Optional[int] = None
    request_metadata: Optional[Dict[str, Any]] = None


@dataclass(frozen=True)
class CostWindow:
    """Resolved time window for cost queries."""
    since: datetime
    until: datetime


def parse_cost_window(range_value: str, *, now: Optional[datetime] = None) -> CostWindow:
    """Parse supported dashboard/reset ranges into an inclusive/exclusive window."""
    now = now or datetime.now(timezone.utc)
    mapping = {
        "1w": timedelta(days=7),
        "7d": timedelta(days=7),
        "1m": timedelta(days=30),
        "30d": timedelta(days=30),
        "3m": timedelta(days=90),
        "90d": timedelta(days=90),
    }
    delta = mapping.get((range_value or "").strip().lower(), timedelta(days=30))
    return CostWindow(since=now - delta, until=now)


def cost_status_for_record(record: UnifiedCostRecord) -> str:
    """Normalize record pricing into product-facing spend states."""
    status = (record.pricing_status or "").lower()
    if status == "estimated":
        return "estimated"
    if record.cost_usd is not None and status in {"known", ""}:
        return "known"
    if record.cost_usd is not None and float(record.cost_usd or 0) > 0:
        return "estimated" if status != "known" else "known"
    return "unknown"


def collect_text_reservoir_summary(db: Session) -> Dict[str, Any]:
    """Measure local text reservoirs that could become provider context."""
    from modules.models import (
        AgentMemory,
        Conversation,
        EcosystemDocument,
        EcosystemDocumentChunk,
        LangGraphWorkflow,
        MCPToolCallLog,
        Message,
        Summary,
        WorkflowExecution,
    )

    def stats(model: Any, column: Any) -> Dict[str, Any]:
        count, chars, avg, max_len = db.query(
            func.count(model.id),
            func.coalesce(func.sum(func.length(func.cast(column, String))), 0),
            func.coalesce(func.avg(func.length(func.cast(column, String))), 0),
            func.coalesce(func.max(func.length(func.cast(column, String))), 0),
        ).first()
        chars = int(chars or 0)
        return {
            "rows": int(count or 0),
            "chars": chars,
            "estimated_tokens": chars // 4,
            "avg_chars": float(avg or 0),
            "max_chars": int(max_len or 0),
        }

    reservoirs: Dict[str, Any] = {
        "messages.content": stats(Message, Message.content),
        "messages.metadata": stats(Message, Message.message_metadata),
        "conversations.metadata": stats(Conversation, Conversation.conversation_metadata),
        "mcp_tool_calls.arguments": stats(MCPToolCallLog, MCPToolCallLog.arguments),
        "mcp_tool_calls.result": stats(MCPToolCallLog, MCPToolCallLog.result),
        "workflows.reactflow_definition": stats(LangGraphWorkflow, LangGraphWorkflow.reactflow_definition),
        "workflow_executions.input_state": stats(WorkflowExecution, WorkflowExecution.input_state),
        "workflow_executions.output_state": stats(WorkflowExecution, WorkflowExecution.output_state),
        "document_chunks.content": stats(EcosystemDocumentChunk, EcosystemDocumentChunk.content),
        "document_chunks.metadata": stats(EcosystemDocumentChunk, EcosystemDocumentChunk.chunk_metadata),
        "summaries.summary": stats(Summary, Summary.summary),
        "agent_memories.content": stats(AgentMemory, AgentMemory.content),
    }
    vector_docs = db.query(
        func.count(EcosystemDocument.id),
        func.coalesce(func.sum(EcosystemDocument.chunk_count), 0),
        func.coalesce(func.sum(EcosystemDocument.file_size_bytes), 0),
    ).first()
    total_chars = sum(int(item.get("chars") or 0) for item in reservoirs.values())
    return {
        "reservoirs": reservoirs,
        "total_chars": total_chars,
        "total_estimated_tokens": total_chars // 4,
        "vector_documents": {
            "rows": int(vector_docs[0] or 0),
            "declared_chunks": int(vector_docs[1] or 0),
            "file_size_bytes": int(vector_docs[2] or 0),
        },
    }


class UnifiedCostService:
    """
    Unified cost tracking for all modalities.

    Usage:
        service = UnifiedCostService(db)

        # Record embedding usage
        record_id = service.record_usage(UsageRecord(
            provider="openai",
            model_name="text-embedding-3-small",
            modality="embedding",
            ecosystem_id=1,
            input_tokens=1500,
        ))

        # Reconcile unknown costs
        stats = service.reconcile_unknown_costs(since=datetime.now() - timedelta(days=7))
    """

    def __init__(self, db: Session):
        self.db = db

    def record_provider_attempt_start(self, attempt: ProviderAttemptRecord) -> Optional[int]:
        """Persist a pre-network provider attempt row for leak/duplicate auditing."""
        try:
            duplicate_seen_count = 0
            if attempt.idempotency_key:
                duplicate_seen_count = int(
                    self.db.query(func.count(ProviderCallAttempt.id)).filter(
                        ProviderCallAttempt.idempotency_key == attempt.idempotency_key,
                        ProviderCallAttempt.ecosystem_id == attempt.ecosystem_id,
                        ProviderCallAttempt.modality == attempt.modality,
                    ).scalar() or 0
                )
            row = ProviderCallAttempt(
                provider=attempt.provider,
                model_name=attempt.model_name,
                modality=attempt.modality,
                operation=attempt.operation,
                ecosystem_id=attempt.ecosystem_id,
                agent_id=attempt.agent_id,
                conversation_id=attempt.conversation_id,
                workflow_execution_id=attempt.workflow_execution_id,
                message_id=attempt.message_id,
                skill_execution_id=attempt.skill_execution_id,
                idempotency_key=attempt.idempotency_key,
                request_id=attempt.request_id,
                status="started",
                context_chars=attempt.context_chars,
                context_estimated_tokens=attempt.context_estimated_tokens,
                message_chars=attempt.message_chars,
                metadata_chars=attempt.metadata_chars,
                workflow_state_chars=attempt.workflow_state_chars,
                tool_payload_chars=attempt.tool_payload_chars,
                rag_chunk_chars=attempt.rag_chunk_chars,
                image_count=attempt.image_count,
                duplicate_seen_count=duplicate_seen_count,
                request_metadata=attempt.request_metadata or None,
            )
            self.db.add(row)
            self.db.flush()
            return int(row.id)
        except Exception:
            logger.error("Failed to record provider attempt start", exc_info=True)
            return None

    def record_provider_attempt_finish(
        self,
        attempt_id: Optional[int],
        *,
        status: str,
        latency_ms: Optional[float] = None,
        input_tokens: Optional[int] = None,
        output_tokens: Optional[int] = None,
        total_tokens: Optional[int] = None,
        cost_record_id: Optional[int] = None,
        error: Optional[Exception] = None,
    ) -> None:
        """Update a provider attempt row after success/failure."""
        if not attempt_id:
            return
        try:
            row = self.db.query(ProviderCallAttempt).filter(ProviderCallAttempt.id == attempt_id).first()
            if not row:
                return
            row.status = status
            row.completed_at = datetime.now(timezone.utc)
            row.latency_ms = latency_ms
            row.input_tokens = input_tokens
            row.output_tokens = output_tokens
            row.total_tokens = total_tokens if total_tokens is not None else (
                (input_tokens or 0) + (output_tokens or 0)
                if input_tokens is not None or output_tokens is not None else None
            )
            row.cost_record_id = cost_record_id
            if error is not None:
                row.error_type = error.__class__.__name__
                row.error_message = str(error)[:4000]
            self.db.flush()
        except Exception:
            logger.error("Failed to record provider attempt finish", exc_info=True)

    def record_usage(self, record: UsageRecord) -> Optional[int]:
        """
        Record usage and compute cost if pricing is available.

        Returns:
            ID of the created UnifiedCostRecord, or None on failure
        """
        try:
            existing = self._find_existing_record(record)
            if existing:
                # `_find_existing_record` only returns a row when the
                # idempotency_key matches — so reaching this branch means
                # we're looking at a true duplicate (a retry, a double-flush
                # of the same litellm call_id, etc.). Always accumulate so
                # repeated metering of the same call sums tokens rather than
                # silently overwriting. The previous gate that required
                # `message_id is None` collapsed multi-round agent turns
                # into a single row; it's gone deliberately.
                self._update_existing_record(existing, record, accumulate_duplicate=True)
                self.db.flush()
                return existing.id

            # Calculate cost
            computed = self.calculate_cost(record)
            request_metadata = dict(record.request_metadata or {})
            if record.idempotency_key:
                request_metadata["idempotency_key"] = record.idempotency_key
            request_metadata.setdefault("authoritative_source", "runtime_metered")
            # Bridge `operation` → `task_id` the same way litellm_cost_callback
            # already does. Without this, ambient embedding/LLM paths that set
            # `operation="memory_save"` / `"ontology.extraction"` / etc. in
            # request_metadata but route through the runtime_metered writer
            # (e.g. provider.embeddings → _record_embedding_usage) land with
            # `primary_attribution_present=False` and trip
            # `cost.attribution_quality` even though the operation tag is
            # present. 143 memory_save embedding rows in a 24h window were
            # orphaned exactly this way during the May 2026 audit.
            operation_tag = request_metadata.get("operation")
            if operation_tag:
                request_metadata.setdefault("task_id", operation_tag)
            primary_attribution = {
                "agent_id": record.agent_id,
                "conversation_id": record.conversation_id,
                "workflow_execution_id": record.workflow_execution_id,
                "message_id": record.message_id,
                "skill_execution_id": record.skill_execution_id,
                "task_execution_id": request_metadata.get("task_execution_id")
                or request_metadata.get("task_id")
                or request_metadata.get("celery_task_id")
                or operation_tag,
                "content_job_id": request_metadata.get("content_job_id")
                or request_metadata.get("vectorization_job_id"),
            }
            request_metadata["primary_attribution_present"] = any(
                value is not None for value in primary_attribution.values()
            )
            request_metadata["primary_attribution"] = {
                key: value for key, value in primary_attribution.items() if value is not None
            }
            if computed.metadata:
                request_metadata["pricing_details"] = computed.metadata

            # Create database record
            db_record = UnifiedCostRecord(
                provider=record.provider,
                model_name=record.model_name,
                modality=record.modality,
                ecosystem_id=record.ecosystem_id,
                input_tokens=record.input_tokens,
                output_tokens=record.output_tokens,
                total_tokens=record.total_tokens or (
                    (record.input_tokens or 0) + (record.output_tokens or 0)
                    if record.input_tokens or record.output_tokens else None
                ),
                characters=record.characters,
                duration_seconds=record.duration_seconds,
                image_count=record.image_count,
                request_count=record.request_count,
                # Extended token tracking (2026-02)
                reasoning_tokens=record.reasoning_tokens,
                cache_read_tokens=record.cache_read_tokens,
                cache_creation_tokens=record.cache_creation_tokens,
                audio_tokens=record.audio_tokens,
                retry_tokens=record.retry_tokens,
                context_tokens=record.context_tokens,
                # Cost calculation
                cost_usd=computed.cost_usd,
                pricing_status=computed.pricing_status,
                pricing_source=computed.pricing_source,
                agent_id=record.agent_id,
                conversation_id=record.conversation_id,
                workflow_execution_id=record.workflow_execution_id,
                message_id=record.message_id,
                skill_execution_id=record.skill_execution_id,
                # Platform agent tracking
                initiating_ecosystem_id=record.initiating_ecosystem_id,
                is_platform_agent_call=record.is_platform_agent_call,
                request_metadata=request_metadata or None,
                created_at=record.created_at,
            )

            self.db.add(db_record)
            self.db.flush()

            logger.debug(
                f"Recorded {record.modality} usage: {record.provider}/{record.model_name} "
                f"cost=${computed.cost_usd or 0:.6f} ({computed.pricing_status})"
            )

            # Update ecosystem and agent budget tracking
            if computed.cost_usd and computed.cost_usd > 0:
                try:
                    from modules.services.budget_enforcement_service import BudgetEnforcementService

                    budget_service = BudgetEnforcementService(self.db)
                    cost_decimal = Decimal(str(computed.cost_usd))

                    # Phase 1.4: if a budget reservation is active for
                    # this call (set by graph_executor's
                    # _check_budget_enforcement and propagated via the
                    # call_context dict), settle it. Settle releases
                    # the held reservation AND records the actual cost
                    # in one atomic operation — replaces the plain
                    # record_cost call. If no reservation was set
                    # (most non-chat paths), or the reservation has
                    # already been settled (a second LLM call in the
                    # same turn), settle returns False and we fall
                    # through to record_cost.
                    settled = False
                    try:
                        from modules.providers.litellm_cost_callback import get_call_context
                        ctx = get_call_context()
                        res_id = ctx.get("budget_reservation_id") if isinstance(ctx, dict) else None
                        if res_id:
                            settled = budget_service.settle(res_id, cost_decimal)
                            if settled and isinstance(ctx, dict):
                                # Clear so a subsequent LLM call in the
                                # same context doesn't re-attempt
                                # settling a nonexistent reservation.
                                ctx["budget_reservation_id"] = None
                    except Exception as settle_error:
                        logger.warning(
                            "Failed to settle budget reservation; "
                            "falling back to record_cost: %s",
                            settle_error,
                        )

                    # If no reservation handled the cost, record it
                    # post-hoc the legacy way.
                    if not settled:
                        budget_service.record_cost(record.ecosystem_id, cost_decimal)

                    # Record agent-level cost if agent_id is provided
                    # (agent budgets are tracked separately and aren't
                    # part of the ecosystem reservation flow).
                    if record.agent_id:
                        budget_service.record_agent_cost(
                            agent_id=record.agent_id,
                            ecosystem_id=record.ecosystem_id,
                            cost_usd=cost_decimal,
                        )
                except Exception as budget_error:
                    # Non-blocking: budget tracking failure shouldn't fail cost recording
                    logger.warning(
                        f"Failed to update budget for ecosystem {record.ecosystem_id}: {budget_error}"
                    )

            return db_record.id

        except Exception as e:
            logger.error(f"Failed to record usage: {e}", exc_info=True)
            return None

    def calculate_cost(self, record: UsageRecord) -> ComputedCost:
        """
        Calculate cost for a usage record.

        Source priority (most authoritative first):

        1. `record.provider_reported_cost_usd` — what the provider/LiteLLM
           reported the call actually cost. This is the authoritative
           number for billing and the only source that's correct when
           local pricing is stale, missing, or wrong (e.g., experimental
           models OpenRouter prices ahead of our catalog seed).
        2. Local `ProviderModel` catalog × token counts — fallback when
           the provider didn't report a cost.

        When both are present and disagree by more than 10%, log a
        warning. This is the in-flight equivalent of an out-of-band
        reconciliation script — drift gets surfaced as it happens, per
        provider, with no provider-specific machinery.
        """
        local_pricing = self.get_modality_pricing(
            record.provider,
            record.model_name,
            record.modality,
        )
        local_cost = self._compute_cost_from_pricing(record, local_pricing) if local_pricing else None

        provider_cost = record.provider_reported_cost_usd
        if provider_cost is not None and provider_cost >= 0:
            metadata: Dict[str, Any] = {
                "hidden_tokens_preserved": self._hidden_token_fields(record),
                "provider_reported_cost_usd": float(provider_cost),
            }
            if local_cost and local_cost.cost_usd is not None and local_cost.cost_usd > 0:
                metadata["local_catalog_cost_usd"] = float(local_cost.cost_usd)
                divergence = abs(float(provider_cost) - float(local_cost.cost_usd))
                pct = divergence / float(local_cost.cost_usd)
                metadata["catalog_divergence_pct"] = round(pct, 4)
                if pct > 0.10:
                    logger.warning(
                        "[COST_DRIFT] provider=%s model=%s reported=$%.6f catalog=$%.6f drift=%.1f%% — "
                        "local provider_models pricing disagrees with provider-reported cost; "
                        "investigate the catalog row.",
                        record.provider,
                        record.model_name,
                        float(provider_cost),
                        float(local_cost.cost_usd),
                        pct * 100,
                    )
            return ComputedCost(
                cost_usd=float(provider_cost),
                pricing_status="known",
                pricing_source="provider_reported",
                metadata=metadata,
            )

        if local_cost is not None:
            return local_cost

        return ComputedCost(
            cost_usd=None,
            pricing_status="unknown",
            pricing_source=None,
            metadata={
                "reason": "pricing_missing",
                "hidden_tokens_preserved": self._hidden_token_fields(record),
            },
        )

    def get_modality_pricing(
        self,
        provider: str,
        model_name: str,
        modality: str
    ) -> Optional[Dict[str, float]]:
        """
        Get pricing for a specific modality from ProviderModel catalog.

        Returns:
            For LLM/embedding: {"input_per_1m": X, "output_per_1m": Y}
            For audio: {"per_minute": X}
            For image: {"per_image": X}
            None if no pricing found
        """
        # Canonicalize provider before lookup. Historical cost records may
        # carry routing-variant names (e.g. `ollama_chat`) that no longer
        # match the canonical `ollama` row in ProviderModel — without this
        # defensive normalization, the orphan reconciler runs against stale
        # records and leaves them as pricing_status='unknown' forever even
        # after the upstream cost callback was fixed to emit canonical names.
        from modules.providers.normalize_decision import canonical_provider_name
        canonical_provider = canonical_provider_name(provider) or provider

        try:
            model = self.db.query(ProviderModel).filter(
                ProviderModel.provider == canonical_provider,
                ProviderModel.model_name == model_name,
                ProviderModel.is_available == True,  # noqa: E712
            ).first()

            if not model:
                # Try fuzzy match on model_id
                model = self.db.query(ProviderModel).filter(
                    ProviderModel.provider == canonical_provider,
                    ProviderModel.model_id == model_name,
                    ProviderModel.is_available == True,  # noqa: E712
                ).first()

            if not model and model_name and "/" not in model_name:
                # Bare model name (no `vendor/` prefix) — happens when the
                # litellm callback emits the short form even though the
                # platform's provider_models table stores canonical
                # `vendor/model` ids (e.g. `qwen3-embedding-8b` vs
                # `qwen/qwen3-embedding-8b`). Without this fallback, ~3k
                # provider_call_attempts/day land as pricing_status='unknown'
                # despite our catalog having the price right there. Match by
                # suffix-with-slash to avoid spurious hits on shorter names
                # that happen to be substrings of longer ones.
                from sqlalchemy import or_
                suffix = f"/{model_name}"
                model = self.db.query(ProviderModel).filter(
                    ProviderModel.provider == canonical_provider,
                    or_(
                        ProviderModel.model_name.like(f"%{suffix}"),
                        ProviderModel.model_id.like(f"%{suffix}"),
                    ),
                    ProviderModel.is_available == True,  # noqa: E712
                ).first()

            if not model:
                return None

            if modality in (MODALITY_LLM, MODALITY_EMBEDDING):
                input_price = model.input_price_per_1m_tokens
                output_price = model.output_price_per_1m_tokens
                if input_price is None:
                    return None
                pricing_out = {
                    "input_per_1m": float(input_price),
                    "output_per_1m": float(output_price) if output_price else 0.0,
                }
                # Cache-tier pricing (added 2026-05). Many providers bill
                # cache-hit input tokens at a heavily discounted rate
                # (DeepSeek V4-Pro: ~0.8% of input price; OpenAI: ~50%;
                # Anthropic: ~10% read, ~125% write). When the catalog
                # carries these prices, ``_compute_cost_from_pricing``
                # routes cache_read_tokens / cache_creation_tokens to
                # them instead of double-billing at the regular input
                # rate. Models without cache pricing fall back to the
                # existing behavior (input rate for everything, marked
                # ``estimated``).
                cache_read = _safe_decimal_or_none(
                    getattr(model, "cache_read_input_price_per_1m_tokens", None)
                )
                cache_write = _safe_decimal_or_none(
                    getattr(model, "cache_write_input_price_per_1m_tokens", None)
                )
                if cache_read is not None:
                    pricing_out["input_per_1m_cache_read"] = cache_read
                if cache_write is not None:
                    pricing_out["input_per_1m_cache_write"] = cache_write
                return pricing_out

            elif modality == MODALITY_TTS:
                price = model.audio_output_price_per_minute
                if price is None:
                    return None
                return {"per_minute": float(price)}

            elif modality == MODALITY_STT:
                price = model.audio_input_price_per_minute
                if price is None:
                    return None
                return {"per_minute": float(price)}

            elif modality == MODALITY_IMAGE_GEN:
                price = model.image_output_price
                if price is not None:
                    return {"per_image": float(price)}
                # Token-priced image models (e.g. OpenRouter's
                # `google/gemini-3.1-flash-image-preview`,
                # `black-forest-labs/flux.*` variants when routed via
                # OpenRouter) report cost via the same input/output token
                # mechanism as text LLMs — the response carries a usage
                # block and the litellm cost callback computes cost from
                # input_price_per_1m_tokens × tokens. Accept that as
                # "known pricing" so the safety check
                # (_ensure_image_generation_priced) doesn't refuse calls
                # that the cost pipeline can actually account for.
                token_input = model.input_price_per_1m_tokens
                if token_input is not None:
                    return {
                        "input_per_1m": float(token_input),
                        "output_per_1m": float(model.output_price_per_1m_tokens or 0.0),
                        "pricing_unit": "token",
                    }
                configured_estimate = os.getenv("LABORFORGE_IMAGE_COST_ESTIMATE_USD")
                if configured_estimate:
                    return {"estimated_per_image": float(configured_estimate)}
                return None

            elif modality == MODALITY_IMAGE_ANALYSIS:
                price = model.image_input_price
                if price is None:
                    return None
                return {"per_image": float(price)}

            elif modality == MODALITY_VIDEO_GEN:
                price = model.video_output_price_per_minute
                if price is None:
                    return None
                return {"per_minute": float(price)}

            return None

        except Exception as e:
            logger.error(f"Error getting pricing for {provider}/{model_name}: {e}")
            return None

    def _compute_cost_from_pricing(
        self,
        record: UsageRecord,
        pricing: Dict[str, float]
    ) -> ComputedCost:
        """Compute cost based on usage metrics and pricing."""
        try:
            if record.modality in (MODALITY_LLM, MODALITY_EMBEDDING):
                input_tokens = record.input_tokens or 0
                output_tokens = record.output_tokens or 0
                priced_input_tokens = input_tokens
                hidden_token_breakdown = self._hidden_token_fields(record)
                estimated_components: Dict[str, Any] = {}
                cache_tier_components: Dict[str, Any] = {}

                # Cache-tier billing routes cache_read_tokens to the
                # cache-read rate and cache_creation_tokens to the
                # cache-write rate WHEN those rates are populated in the
                # catalog. Otherwise we fall through to the existing
                # behavior (bill at the input rate, mark as estimated).
                #
                # Most providers now publish a separate cache rate that's
                # 10-120x cheaper than cache-miss input — without this
                # routing, prompt-caching-heavy agents look much more
                # expensive than they actually are in cost reports.
                cache_read_rate = pricing.get("input_per_1m_cache_read")
                cache_write_rate = pricing.get("input_per_1m_cache_write")

                cache_read_tokens = hidden_token_breakdown.get("cache_read_tokens") or 0
                cache_creation_tokens = hidden_token_breakdown.get("cache_creation_tokens") or 0

                cache_billed_cost = 0.0
                if cache_read_rate is not None and cache_read_tokens > 0:
                    cache_billed_cost += (cache_read_tokens / 1_000_000) * cache_read_rate
                    cache_tier_components["cache_read_tokens"] = {
                        "tokens": cache_read_tokens,
                        "rate_per_1m": cache_read_rate,
                        "pricing_mode": "cache_read_rate",
                    }
                if cache_write_rate is not None and cache_creation_tokens > 0:
                    cache_billed_cost += (cache_creation_tokens / 1_000_000) * cache_write_rate
                    cache_tier_components["cache_creation_tokens"] = {
                        "tokens": cache_creation_tokens,
                        "rate_per_1m": cache_write_rate,
                        "pricing_mode": "cache_write_rate",
                    }

                # Provider catalogs do not yet expose separate prices for hidden token
                # classes, so we include them at the input-token rate and mark the
                # resulting cost as estimated instead of silently dropping them.
                #
                # Cache-tier tokens above are routed to their own rates when the
                # catalog has them; only the unrouted-leftover cache tokens (and
                # the other hidden token classes) fall into the input-rate
                # fallback bucket below.
                for field_name in (
                    "reasoning_tokens",
                    "cache_read_tokens",
                    "cache_creation_tokens",
                    "audio_tokens",
                    "retry_tokens",
                ):
                    field_value = hidden_token_breakdown.get(field_name) or 0
                    if field_value <= 0:
                        continue
                    # Skip cache tokens we already billed at their cache-tier rate.
                    if field_name == "cache_read_tokens" and cache_read_rate is not None:
                        continue
                    if field_name == "cache_creation_tokens" and cache_write_rate is not None:
                        continue
                    priced_input_tokens += field_value
                    estimated_components[field_name] = {
                        "tokens": field_value,
                        "pricing_mode": "input_rate_fallback",
                    }

                input_cost = (priced_input_tokens / 1_000_000) * pricing.get("input_per_1m", 0)
                output_cost = (output_tokens / 1_000_000) * pricing.get("output_per_1m", 0)
                # "known" only when nothing fell into the estimated bucket;
                # cache-tier components don't taint the status because they
                # ARE known pricing (just on a different rate row).
                pricing_status = "estimated" if estimated_components else "known"
                return ComputedCost(
                    cost_usd=input_cost + output_cost + cache_billed_cost,
                    pricing_status=pricing_status,
                    pricing_source="provider_model",
                    metadata={
                        "billable_input_tokens": priced_input_tokens,
                        "visible_input_tokens": input_tokens,
                        "output_tokens": output_tokens,
                        "hidden_token_breakdown": hidden_token_breakdown,
                        "estimated_components": estimated_components,
                        "cache_tier_components": cache_tier_components,
                        "cache_billed_cost": cache_billed_cost,
                    },
                )

            elif record.modality in (MODALITY_TTS, MODALITY_STT, MODALITY_VIDEO_GEN):
                duration = record.duration_seconds or 0
                # Convert seconds to minutes
                minutes = duration / 60.0
                return ComputedCost(
                    cost_usd=minutes * pricing.get("per_minute", 0),
                    pricing_status="known",
                    pricing_source="provider_model",
                    metadata={"billed_minutes": minutes},
                )

            elif record.modality in (MODALITY_IMAGE_GEN, MODALITY_IMAGE_ANALYSIS):
                count = record.image_count or 1
                if "estimated_per_image" in pricing:
                    return ComputedCost(
                        cost_usd=count * pricing.get("estimated_per_image", 0),
                        pricing_status="estimated",
                        pricing_source="configured_estimate",
                        metadata={
                            "image_count": count,
                            "pricing_mode": "configured_per_image_estimate",
                        },
                    )
                # Token-priced image models. OpenRouter routes gemini-image,
                # flux.*, etc. through the standard per-token usage block, so
                # ``get_modality_pricing`` returns
                # ``{"input_per_1m", "output_per_1m", "pricing_unit": "token"}``
                # rather than a per-image rate. Price them from the token
                # counts captured off the image response, exactly like the LLM
                # path. The previous code only read ``pricing["per_image"]``,
                # which is absent from the token dict, so every token-priced
                # image computed to ``count * 0 = $0.00`` and was stamped
                # ``known`` — the image_gen=$0.00 under-report. Per-image
                # models (DALL·E-style) still take the per_image branch below.
                if "per_image" not in pricing and (
                    pricing.get("pricing_unit") == "token" or "input_per_1m" in pricing
                ):
                    input_tokens = record.input_tokens or 0
                    output_tokens = record.output_tokens or 0
                    input_cost = (input_tokens / 1_000_000) * pricing.get("input_per_1m", 0)
                    output_cost = (output_tokens / 1_000_000) * pricing.get("output_per_1m", 0)
                    return ComputedCost(
                        cost_usd=input_cost + output_cost,
                        pricing_status="known",
                        pricing_source="provider_model",
                        metadata={
                            "image_count": count,
                            "pricing_mode": "token",
                            "input_tokens": input_tokens,
                            "output_tokens": output_tokens,
                        },
                    )
                return ComputedCost(
                    cost_usd=count * pricing.get("per_image", 0),
                    pricing_status="known",
                    pricing_source="provider_model",
                    metadata={"image_count": count},
                )

            return ComputedCost(
                cost_usd=None,
                pricing_status="unknown",
                pricing_source=None,
                metadata={"reason": "unsupported_modality"},
            )

        except Exception as e:
            logger.error(f"Error computing cost: {e}")
            return ComputedCost(
                cost_usd=None,
                pricing_status="unknown",
                pricing_source=None,
                metadata={"reason": "compute_error", "error": str(e)},
            )

    def _hidden_token_fields(self, record: UsageRecord) -> Dict[str, int]:
        return {
            "reasoning_tokens": int(record.reasoning_tokens or 0),
            "cache_read_tokens": int(record.cache_read_tokens or 0),
            "cache_creation_tokens": int(record.cache_creation_tokens or 0),
            "audio_tokens": int(record.audio_tokens or 0),
            "retry_tokens": int(record.retry_tokens or 0),
            "context_tokens": int(record.context_tokens or 0),
        }

    def _find_existing_record(self, record: UsageRecord) -> Optional[UnifiedCostRecord]:
        """Locate a row that this incoming usage represents a true duplicate of.

        The previous implementation matched any row sharing `message_id` —
        which collapses every LLM round of a multi-step agent turn into a
        single row, since each round shares the message_id but differs in
        every other dimension. The corrected rule: a duplicate requires the
        same `idempotency_key` (which uniquely identifies a single LLM call
        via litellm_call_id, response id, or caller-assigned key). Without
        an idempotency_key we cannot prove this is a duplicate, so we
        return None and let `record_usage` insert a fresh row.
        """
        if not record.idempotency_key:
            return None

        candidate_query = self.db.query(UnifiedCostRecord).filter(
            UnifiedCostRecord.modality == record.modality,
            UnifiedCostRecord.ecosystem_id == record.ecosystem_id,
        )

        # Narrow by attribution dims when present — same call_id under a
        # different conversation is a different call, not a duplicate.
        if record.message_id is not None:
            candidate_query = candidate_query.filter(
                UnifiedCostRecord.message_id == record.message_id,
            )
        if record.conversation_id is not None:
            candidate_query = candidate_query.filter(
                UnifiedCostRecord.conversation_id == record.conversation_id,
            )
        if record.workflow_execution_id is not None:
            candidate_query = candidate_query.filter(
                UnifiedCostRecord.workflow_execution_id == record.workflow_execution_id,
            )
        if record.skill_execution_id is not None:
            candidate_query = candidate_query.filter(
                UnifiedCostRecord.skill_execution_id == record.skill_execution_id,
            )

        for candidate in candidate_query.order_by(UnifiedCostRecord.id.desc()).limit(200).all():
            metadata = candidate.request_metadata or {}
            if metadata.get("idempotency_key") == record.idempotency_key:
                return candidate
        return None

    def _update_existing_record(
        self,
        existing: UnifiedCostRecord,
        record: UsageRecord,
        *,
        accumulate_duplicate: bool = False,
    ) -> None:
        computed = self.calculate_cost(record)
        request_metadata = dict(existing.request_metadata or {})
        request_metadata.update(record.request_metadata or {})
        if record.idempotency_key:
            request_metadata["idempotency_key"] = record.idempotency_key
        if accumulate_duplicate:
            duplicate_count = int(request_metadata.get("duplicate_metering_attempt_count") or 0) + 1
            request_metadata["duplicate_metering_attempt_count"] = duplicate_count
            # Historical flag name kept for back-compat; the semantics changed
            # in May 2026: this branch no longer sums tokens / cost across
            # duplicate writes. It only bumps the duplicate counter and merges
            # metadata. The previous "accumulate tokens" behaviour assumed each
            # duplicate represented an additional real LLM call against the
            # provider, which is not what the dedup branch actually catches —
            # it catches the SAME logical call recorded twice by different
            # writers (litellm callback + runtime metered) or the runtime
            # writer firing more than once for a single call due to a coarse
            # idempotency_key. Summing in those cases produced 73x–190x token
            # inflation on records with duplicate_metering_attempt_count up to
            # 178 and a ~50% over-report on aggregate spend.
            request_metadata["duplicate_metering_accumulated"] = True
        request_metadata.setdefault("authoritative_source", "runtime_metered")
        # Mirror `record_usage`'s `operation` → `task_id` bridge so the
        # duplicate-metering path (e.g. litellm callback wrote first, runtime
        # metered second) doesn't regress an already-attributed row when the
        # incoming record adds operation context.
        operation_tag = request_metadata.get("operation")
        if operation_tag:
            request_metadata.setdefault("task_id", operation_tag)
        if computed.metadata:
            request_metadata["pricing_details"] = computed.metadata

        existing.provider = record.provider
        existing.model_name = record.model_name
        existing.ecosystem_id = record.ecosystem_id

        # Authoritative-cost guard (added with the provider-reported reconcile):
        # once a row carries provider-reported cost — from in-band OpenRouter
        # usage.cost OR the generation-API reconcile — a later duplicate
        # metering of the same call must NOT downgrade it back to a local
        # catalog estimate. Only an incoming provider-reported cost may
        # supersede an existing one. Evaluate against the stored value before
        # any column below is overwritten. (The accumulate branch already
        # preserves a non-None cost via fill-if-None; this also guards the
        # else branch's unconditional cost overwrite and the pricing label.)
        preserve_authoritative_cost = (
            existing.pricing_source == "provider_reported"
            and computed.pricing_source != "provider_reported"
        )

        if accumulate_duplicate:
            # Dedup path: a duplicate write of the same logical LLM call. Do
            # NOT touch any numeric token / cost / duration / count column —
            # the first writer's values are authoritative. Only bump the
            # bookkeeping counter (request_count) so observers can see that
            # multiple writers landed on this row, and only fill in token
            # columns the first writer left as None (defensive — should not
            # normally trigger). Attribution-merge happens unconditionally
            # below (the "never let a later write with None fields wipe" block).
            def fill_if_none(current: Optional[int], incoming: Optional[int]) -> Optional[int]:
                return incoming if current is None else current

            existing.input_tokens = fill_if_none(existing.input_tokens, record.input_tokens)
            existing.output_tokens = fill_if_none(existing.output_tokens, record.output_tokens)
            incoming_total = record.total_tokens or (
                (record.input_tokens or 0) + (record.output_tokens or 0)
                if record.input_tokens is not None or record.output_tokens is not None else None
            )
            existing.total_tokens = fill_if_none(existing.total_tokens, incoming_total)
            existing.characters = fill_if_none(existing.characters, record.characters)
            existing.image_count = fill_if_none(existing.image_count, record.image_count)
            existing.request_count = int(existing.request_count or 0) + 1
            existing.reasoning_tokens = fill_if_none(existing.reasoning_tokens, record.reasoning_tokens)
            existing.cache_read_tokens = fill_if_none(existing.cache_read_tokens, record.cache_read_tokens)
            existing.cache_creation_tokens = fill_if_none(existing.cache_creation_tokens, record.cache_creation_tokens)
            existing.audio_tokens = fill_if_none(existing.audio_tokens, record.audio_tokens)
            existing.retry_tokens = fill_if_none(existing.retry_tokens, record.retry_tokens)
            existing.context_tokens = fill_if_none(existing.context_tokens, record.context_tokens)
            if existing.duration_seconds is None and record.duration_seconds is not None:
                existing.duration_seconds = Decimal(str(record.duration_seconds))
            if existing.cost_usd is None and computed.cost_usd is not None:
                existing.cost_usd = Decimal(str(computed.cost_usd))
        else:
            existing.input_tokens = record.input_tokens
            existing.output_tokens = record.output_tokens
            existing.total_tokens = record.total_tokens or (
                (record.input_tokens or 0) + (record.output_tokens or 0)
                if record.input_tokens is not None or record.output_tokens is not None else None
            )
            existing.characters = record.characters
            existing.duration_seconds = record.duration_seconds
            existing.image_count = record.image_count
            existing.request_count = record.request_count
            existing.reasoning_tokens = record.reasoning_tokens
            existing.cache_read_tokens = record.cache_read_tokens
            existing.cache_creation_tokens = record.cache_creation_tokens
            existing.audio_tokens = record.audio_tokens
            existing.retry_tokens = record.retry_tokens
            existing.context_tokens = record.context_tokens
            if not preserve_authoritative_cost:
                existing.cost_usd = computed.cost_usd
        if not preserve_authoritative_cost:
            existing.pricing_status = computed.pricing_status
            existing.pricing_source = computed.pricing_source
        # Never let a later write with None fields wipe attribution that an
        # earlier write already established. Without this guard, the runtime
        # metered embedding writer (which sees only conversation/workflow IDs)
        # could overwrite the litellm-callback row's agent_id with None when
        # the callback wrote first and runtime_metered routed through this
        # duplicate-metering update path. The integrity check then sees the
        # row as orphaned even though the cost call was correctly attributed
        # on first write. Prefer the incoming non-None value; otherwise keep
        # whatever the existing row already had.
        existing.agent_id = record.agent_id if record.agent_id is not None else existing.agent_id
        existing.conversation_id = (
            record.conversation_id if record.conversation_id is not None else existing.conversation_id
        )
        existing.workflow_execution_id = (
            record.workflow_execution_id if record.workflow_execution_id is not None else existing.workflow_execution_id
        )
        existing.message_id = record.message_id if record.message_id is not None else existing.message_id
        existing.skill_execution_id = (
            record.skill_execution_id if record.skill_execution_id is not None else existing.skill_execution_id
        )
        existing.initiating_ecosystem_id = (
            record.initiating_ecosystem_id
            if record.initiating_ecosystem_id is not None
            else existing.initiating_ecosystem_id
        )
        # `is_platform_agent_call` is a bool — only let an explicit True from
        # the incoming record promote the flag; never let a False clear it.
        if record.is_platform_agent_call:
            existing.is_platform_agent_call = True
        # request_metadata was built starting from existing.request_metadata
        # (see top of this method) and only overlaid with the incoming record,
        # so the reconcile breadcrumbs (generation_id, provider_reported block)
        # already survive a duplicate write — no extra carry-over needed.
        existing.request_metadata = request_metadata or None

    def reconcile_unknown_costs(
        self,
        since: Optional[datetime] = None,
        limit: int = 1000
    ) -> Dict[str, int]:
        """
        Backfill costs for records where pricing is now available.

        Args:
            since: Only reconcile records created after this time
            limit: Maximum records to process

        Returns:
            Dict with reconciliation stats
        """
        if since is None:
            since = datetime.now(timezone.utc) - timedelta(days=7)

        try:
            unknown_records = self.db.query(UnifiedCostRecord).filter(
                UnifiedCostRecord.pricing_status == "unknown",
                UnifiedCostRecord.created_at >= since,
            ).limit(limit).all()

            reconciled = 0
            still_unknown = 0

            from modules.providers.normalize_decision import canonical_provider_name

            for record in unknown_records:
                # Canonicalize for the lookup AND, on success, persist the
                # canonical name back so historical routing-variant entries
                # (e.g. `ollama_chat`) converge to the real provider key
                # (`ollama`). See get_modality_pricing for the same reasoning.
                canonical_provider = (
                    canonical_provider_name(record.provider) or record.provider
                )
                pricing = self.get_modality_pricing(
                    canonical_provider,
                    record.model_name,
                    record.modality
                )

                if pricing:
                    # Build a UsageRecord from the DB record
                    usage = UsageRecord(
                        provider=canonical_provider,
                        model_name=record.model_name,
                        modality=record.modality,
                        ecosystem_id=record.ecosystem_id,
                        input_tokens=record.input_tokens,
                        output_tokens=record.output_tokens,
                        characters=record.characters,
                        duration_seconds=float(record.duration_seconds) if record.duration_seconds else None,
                        image_count=record.image_count,
                    )

                    computed = self._compute_cost_from_pricing(usage, pricing)
                    if computed.cost_usd is not None:
                        record.provider = canonical_provider
                        record.cost_usd = computed.cost_usd
                        record.pricing_status = computed.pricing_status
                        record.pricing_source = computed.pricing_source
                        metadata = dict(record.request_metadata or {})
                        if computed.metadata:
                            metadata["pricing_details"] = computed.metadata
                        record.request_metadata = metadata or None
                        record.reconciled_at = datetime.now(timezone.utc)
                        reconciled += 1
                    else:
                        still_unknown += 1
                else:
                    still_unknown += 1

            self.db.flush()

            logger.info(
                f"Cost reconciliation: {reconciled} reconciled, "
                f"{still_unknown} still unknown out of {len(unknown_records)} processed"
            )

            return {
                "processed": len(unknown_records),
                "reconciled": reconciled,
                "still_unknown": still_unknown,
            }

        except Exception as e:
            logger.error(f"Error reconciling costs: {e}", exc_info=True)
            return {"error": str(e)}

    def _openrouter_client_for_reconcile(self):
        """Build an OpenRouter REST client for the provider-reported reconcile.

        Uses the platform ``OPENROUTER_API_KEY`` from the environment — the
        same source the twice-daily ``sync_model_pricing`` job uses, and the
        key every platform LLM call is billed against, so a single key
        reconciles every row on this deployment. Returns ``None`` (caller
        skips) when no key is configured. (BYOK tenants that bill against
        their own key would need per-row key resolution — not handled here;
        see plan notes.)
        """
        api_key = os.environ.get("OPENROUTER_API_KEY")
        if not api_key:
            logger.warning(
                "[PROVIDER_COST] OPENROUTER_API_KEY not set — skipping "
                "provider-reported cost reconcile"
            )
            return None
        from modules.providers.openrouter import Client
        return Client(api_key=api_key)

    def reconcile_provider_reported_costs(
        self,
        since: Optional[datetime] = None,
        older_than_seconds: int = 120,
        limit: int = 200,
    ) -> Dict[str, Any]:
        """Backfill OpenRouter's ACTUAL billed cost onto catalog-estimated rows.

        The cost callback captures OpenRouter's generation id
        (``request_metadata.generation_id``) on every call, but ``usage.cost``
        only reaches us on non-streamed completions — streamed agent turns (the
        bulk of spend) fall back to a local-catalog estimate, which has been
        under-reporting ~2x. This pass fetches the authoritative ``total_cost``
        from OpenRouter's free generation API for those rows and rewrites them
        to ``pricing_source='provider_reported'`` so the ledger reconciles with
        the OpenRouter invoice.

        Targets only ``modality='llm'`` OpenRouter rows that (a) carry a
        ``gen-`` id, (b) aren't already ``provider_reported``, (c) haven't been
        reconciled, and (d) are at least ``older_than_seconds`` old (OpenRouter
        finalizes billing a few seconds after the call). Oldest-first so a
        backlog drains and nothing starves. Embeddings are intentionally
        excluded (sub-cent total; frequently no gen id).

        Each generation API call is best-effort: a 404 (not yet finalized) or
        transport error leaves the row untouched for the next pass.
        """
        from sqlalchemy import or_

        now = datetime.now(timezone.utc)
        if since is None:
            since = now - timedelta(hours=24)
        cutoff = now - timedelta(seconds=older_than_seconds)

        try:
            client = self._openrouter_client_for_reconcile()
            if client is None:
                return {"skipped": "no_openrouter_key"}

            gen_id_expr = UnifiedCostRecord.request_metadata["generation_id"].astext

            candidates = (
                self.db.query(UnifiedCostRecord)
                .filter(
                    UnifiedCostRecord.modality == MODALITY_LLM,
                    UnifiedCostRecord.provider == "openrouter",
                    UnifiedCostRecord.reconciled_at.is_(None),
                    or_(
                        UnifiedCostRecord.pricing_source.is_(None),
                        UnifiedCostRecord.pricing_source != "provider_reported",
                    ),
                    gen_id_expr.like("gen-%"),
                    UnifiedCostRecord.created_at >= since,
                    UnifiedCostRecord.created_at <= cutoff,
                )
                .order_by(UnifiedCostRecord.created_at.asc())
                .limit(limit)
                .all()
            )

            reconciled = 0
            pending = 0  # gen not finalized yet / transient — retry next pass
            no_cost = 0  # API returned a row but no usable total_cost
            corrected_delta = 0.0

            for record in candidates:
                gen_id = (record.request_metadata or {}).get("generation_id")
                data = client.get_generation(gen_id)
                if not data:
                    pending += 1
                    continue

                total_cost = data.get("total_cost")
                try:
                    total_cost = float(total_cost) if total_cost is not None else None
                except (TypeError, ValueError):
                    total_cost = None
                if total_cost is None or total_cost < 0:
                    no_cost += 1
                    continue

                old_cost = float(record.cost_usd) if record.cost_usd is not None else 0.0
                corrected_delta += (total_cost - old_cost)

                record.cost_usd = total_cost
                record.pricing_source = "provider_reported"
                record.pricing_status = "known"
                record.reconciled_at = now
                metadata = dict(record.request_metadata or {})
                metadata["provider_reported"] = {
                    "source": "openrouter_generation_api",
                    "total_cost": total_cost,
                    "prior_catalog_cost_usd": old_cost or None,
                    "tokens_prompt": data.get("tokens_prompt"),
                    "tokens_completion": data.get("tokens_completion"),
                    "native_tokens_completion": data.get("native_tokens_completion"),
                }
                record.request_metadata = metadata or None
                reconciled += 1

            self.db.flush()

            logger.info(
                "[PROVIDER_COST] Reconciled %d rows to provider-reported cost "
                "(pending=%d, no_cost=%d, examined=%d, net_correction=$%.4f)",
                reconciled, pending, no_cost, len(candidates), corrected_delta,
            )

            return {
                "examined": len(candidates),
                "reconciled": reconciled,
                "pending": pending,
                "no_cost": no_cost,
                "net_correction_usd": round(corrected_delta, 6),
            }

        except Exception as e:
            logger.error(f"Error reconciling provider-reported costs: {e}", exc_info=True)
            return {"error": str(e)}

    def get_costs_by_modality(
        self,
        ecosystem_id: int,
        since: datetime,
        until: Optional[datetime] = None
    ) -> Dict[str, Dict[str, Any]]:
        """
        Get cost breakdown by modality for an ecosystem.

        Returns:
            {
                "llm": {"cost_usd": 45.23, "count": 1234},
                "embedding": {"cost_usd": 12.10, "count": 5678},
                ...
            }
        """
        from sqlalchemy import func

        if until is None:
            until = datetime.now(timezone.utc)

        try:
            results = self.db.query(
                UnifiedCostRecord.modality,
                func.coalesce(func.sum(UnifiedCostRecord.cost_usd), 0).label("total_cost"),
                func.count(UnifiedCostRecord.id).label("record_count"),
            ).filter(
                UnifiedCostRecord.ecosystem_id == ecosystem_id,
                UnifiedCostRecord.created_at >= since,
                UnifiedCostRecord.created_at < until,
            ).group_by(
                UnifiedCostRecord.modality
            ).all()

            breakdown = {}
            for row in results:
                breakdown[row.modality] = {
                    "cost_usd": float(row.total_cost or 0),
                    "count": row.record_count,
                }

            return breakdown

        except Exception as e:
            logger.error(f"Error getting costs by modality: {e}")
            return {}

    def _cost_query(
        self,
        *,
        since: datetime,
        until: Optional[datetime] = None,
        ecosystem_id: Optional[int] = None,
        scope: str = "ecosystem",
    ):
        """Build the canonical UCR-first query used by dashboards and reports."""
        until = until or datetime.now(timezone.utc)
        query = self.db.query(UnifiedCostRecord).filter(
            UnifiedCostRecord.created_at >= since,
            UnifiedCostRecord.created_at < until,
        )
        if scope == "ecosystem" and ecosystem_id is not None:
            query = query.filter(UnifiedCostRecord.ecosystem_id == ecosystem_id)
        return query

    @staticmethod
    def _record_cost(record: UnifiedCostRecord) -> float:
        return float(record.cost_usd or 0.0)

    @staticmethod
    def _record_units(record: UnifiedCostRecord) -> Dict[str, Any]:
        units: Dict[str, Any] = {
            "input_tokens": int(record.input_tokens or 0),
            "output_tokens": int(record.output_tokens or 0),
            "total_tokens": int(record.total_tokens or 0),
            "request_count": int(record.request_count or 0),
        }
        if record.image_count:
            units["image_count"] = int(record.image_count or 0)
        if record.characters:
            units["characters"] = int(record.characters or 0)
        if record.duration_seconds:
            units["duration_seconds"] = float(record.duration_seconds or 0)
        for field in (
            "reasoning_tokens",
            "cache_read_tokens",
            "cache_creation_tokens",
            "audio_tokens",
            "retry_tokens",
            "context_tokens",
        ):
            value = int(getattr(record, field) or 0)
            if value:
                units[field] = value
        return units

    @staticmethod
    def _record_has_primary_attribution(record: UnifiedCostRecord) -> bool:
        metadata = record.request_metadata if isinstance(record.request_metadata, dict) else {}
        metadata_attribution = metadata.get("primary_attribution") if isinstance(metadata, dict) else {}
        metadata_has_primary = bool(
            metadata.get("primary_attribution_present")
            or (
                isinstance(metadata_attribution, dict)
                and any(value is not None for value in metadata_attribution.values())
            )
            or metadata.get("task_execution_id")
            or metadata.get("task_id")
            or metadata.get("celery_task_id")
            or metadata.get("content_job_id")
            or metadata.get("vectorization_job_id")
        )
        return any(
            (
                record.message_id,
                record.conversation_id,
                record.workflow_execution_id,
                record.skill_execution_id,
                record.agent_id,
                metadata_has_primary,
            )
        )

    @staticmethod
    def _record_has_surface_attribution(record: UnifiedCostRecord) -> bool:
        metadata = record.request_metadata if isinstance(record.request_metadata, dict) else {}
        metadata_attribution = metadata.get("primary_attribution") if isinstance(metadata, dict) else {}
        return any(
            (
                record.message_id,
                record.conversation_id,
                record.workflow_execution_id,
                record.skill_execution_id,
                metadata.get("task_execution_id"),
                metadata.get("task_id"),
                metadata.get("celery_task_id"),
                metadata.get("content_job_id"),
                metadata.get("vectorization_job_id"),
                isinstance(metadata_attribution, dict)
                and any(
                    metadata_attribution.get(key)
                    for key in ("task_execution_id", "task_id", "celery_task_id", "content_job_id", "vectorization_job_id")
                ),
            )
        )

    def summarize_canonical_costs(
        self,
        *,
        since: datetime,
        until: Optional[datetime] = None,
        ecosystem_id: Optional[int] = None,
        scope: str = "ecosystem",
    ) -> Dict[str, Any]:
        """
        Return a UCR-first cost summary.

        This is the canonical product/reporting contract: message-derived costs
        are repair data only, while every provider-layer usage record is visible
        as known, estimated, or unknown-priced activity.
        """
        records = self._cost_query(
            since=since,
            until=until,
            ecosystem_id=ecosystem_id,
            scope=scope,
        ).all()

        known_cost = 0.0
        estimated_cost = 0.0
        unknown_count = 0
        total_records = 0
        known_records = 0
        estimated_records = 0
        unattributed_records = 0
        orphan_records = 0
        total_input_tokens = 0
        total_output_tokens = 0
        total_tokens = 0

        breakdown_by_provider: Dict[str, float] = defaultdict(float)
        breakdown_known_by_provider: Dict[str, float] = defaultdict(float)
        breakdown_estimated_by_provider: Dict[str, float] = defaultdict(float)
        unknown_units_by_type: Dict[str, float] = defaultdict(float)
        unknown_entries_by_source_type: Dict[str, int] = defaultdict(int)
        status_counts: Dict[str, int] = defaultdict(int)
        modality_counts: Dict[str, int] = defaultdict(int)
        modality_costs: Dict[str, float] = defaultdict(float)

        for record in records:
            total_records += 1
            provider = record.provider or "unknown"
            modality = record.modality or "unknown"
            status = cost_status_for_record(record)
            status_counts[status] += 1
            modality_counts[modality] += 1

            cost = self._record_cost(record)
            if status == "known":
                known_cost += cost
                known_records += 1
                breakdown_known_by_provider[provider] += cost
                breakdown_by_provider[provider] += cost
                modality_costs[modality] += cost
            elif status == "estimated":
                estimated_cost += cost
                estimated_records += 1
                breakdown_estimated_by_provider[provider] += cost
                breakdown_by_provider[provider] += cost
                modality_costs[modality] += cost
            else:
                unknown_count += 1
                source_type = modality
                metadata = record.request_metadata or {}
                if isinstance(metadata, dict):
                    source_type = str(
                        metadata.get("operation")
                        or metadata.get("source")
                        or metadata.get("authoritative_source")
                        or modality
                    )
                unknown_entries_by_source_type[source_type] += 1
                units = self._record_units(record)
                for key, value in units.items():
                    if isinstance(value, (int, float)):
                        unknown_units_by_type[f"{modality}.{key}"] += float(value)

            total_input_tokens += int(record.input_tokens or 0)
            total_output_tokens += int(record.output_tokens or 0)
            total_tokens += int(record.total_tokens or 0)

            if not self._record_has_primary_attribution(record):
                unattributed_records += 1
            if not self._record_has_surface_attribution(record):
                orphan_records += 1

        return {
            "known_cost_usd": float(known_cost),
            "estimated_cost_usd": float(estimated_cost),
            "tracked_cost_usd": float(known_cost + estimated_cost),
            "unknown_cost_count": int(unknown_count),
            "record_count": int(total_records),
            "known_cost_count": int(known_records),
            "estimated_cost_count": int(estimated_records),
            "unknown_units_by_type": dict(unknown_units_by_type),
            "unknown_entries_by_source_type": dict(unknown_entries_by_source_type),
            "breakdown_by_provider": dict(breakdown_by_provider),
            "breakdown_known_by_provider": dict(breakdown_known_by_provider),
            "breakdown_estimated_by_provider": dict(breakdown_estimated_by_provider),
            "pricing_status_counts": dict(status_counts),
            "modality_counts": dict(modality_counts),
            "modality_costs": dict(modality_costs),
            "attribution_gaps": {
                "unattributed_records": int(unattributed_records),
                "orphan_records": int(orphan_records),
            },
            "total_input_tokens": int(total_input_tokens),
            "total_output_tokens": int(total_output_tokens),
            "total_tokens": int(total_tokens or (total_input_tokens + total_output_tokens)),
        }

    def list_canonical_line_items(
        self,
        *,
        since: datetime,
        until: Optional[datetime] = None,
        ecosystem_id: Optional[int] = None,
        scope: str = "ecosystem",
        limit: int = 200,
        offset: int = 0,
    ) -> Tuple[List[Dict[str, Any]], int]:
        """Return UCR line items with explicit known/estimated/unknown state."""
        query = self._cost_query(
            since=since,
            until=until,
            ecosystem_id=ecosystem_id,
            scope=scope,
        )
        total = int(query.count() or 0)
        records = (
            query.order_by(UnifiedCostRecord.created_at.desc(), UnifiedCostRecord.id.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        items: List[Dict[str, Any]] = []
        for record in records:
            metadata = record.request_metadata or {}
            operation = None
            if isinstance(metadata, dict):
                operation = metadata.get("operation") or metadata.get("source") or metadata.get("authoritative_source")
            items.append({
                "source_type": record.modality or "unknown",
                "source_id": str(record.id),
                "timestamp": record.created_at.isoformat() if record.created_at else datetime.now(timezone.utc).isoformat(),
                "ecosystem_id": record.ecosystem_id,
                "agent_id": record.agent_id,
                "conversation_id": record.conversation_id,
                "provider": record.provider,
                "model_name": record.model_name,
                "cost_usd": float(record.cost_usd) if record.cost_usd is not None else None,
                "cost_status": cost_status_for_record(record),
                "units": self._record_units(record),
                "description": f"{record.modality or 'usage'} via {record.provider or 'unknown'}/{record.model_name or 'unknown'}"
                + (f" ({operation})" if operation else ""),
                "workflow_execution_id": record.workflow_execution_id,
                "message_id": record.message_id,
                "skill_execution_id": record.skill_execution_id,
                "attribution_missing": not self._record_has_primary_attribution(record),
            })
        return items, total

    def aggregate_by_field(
        self,
        *,
        field_name: str,
        since: datetime,
        until: Optional[datetime] = None,
        ecosystem_id: Optional[int] = None,
        scope: str = "ecosystem",
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Aggregate UCR rows by a simple field such as provider, model_name, or agent_id."""
        records = self._cost_query(
            since=since,
            until=until,
            ecosystem_id=ecosystem_id,
            scope=scope,
        ).all()
        grouped: Dict[Any, Dict[str, Any]] = {}
        for record in records:
            key = getattr(record, field_name, None) or "unknown"
            bucket = grouped.setdefault(key, {
                "key": key,
                "known_cost_usd": 0.0,
                "estimated_cost_usd": 0.0,
                "unknown_cost_count": 0,
                "record_count": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "message_count": 0,
                "conversation_ids": set(),
            })
            bucket["record_count"] += 1
            status = cost_status_for_record(record)
            if status == "known":
                bucket["known_cost_usd"] += self._record_cost(record)
            elif status == "estimated":
                bucket["estimated_cost_usd"] += self._record_cost(record)
            else:
                bucket["unknown_cost_count"] += 1
            bucket["input_tokens"] += int(record.input_tokens or 0)
            bucket["output_tokens"] += int(record.output_tokens or 0)
            bucket["total_tokens"] += int(record.total_tokens or 0)
            if record.message_id:
                bucket["message_count"] += 1
            if record.conversation_id:
                bucket["conversation_ids"].add(record.conversation_id)

        rows = list(grouped.values())
        for row in rows:
            row["total_cost_usd"] = float(row["known_cost_usd"] + row["estimated_cost_usd"])
            row["conversation_count"] = len(row.pop("conversation_ids"))
        rows.sort(key=lambda item: (item["total_cost_usd"], item["record_count"]), reverse=True)
        return rows[:limit]

    def summarize_ledger_reconciliation(
        self,
        *,
        since: Optional[datetime] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Compare UCR spend vs provider_call_attempts linkage for observability."""

        since = since or (datetime.now(timezone.utc) - timedelta(hours=24))
        ucr_q = self.db.query(UnifiedCostRecord).filter(UnifiedCostRecord.created_at >= since)
        pca_q = self.db.query(ProviderCallAttempt).filter(ProviderCallAttempt.created_at >= since)
        if ecosystem_id is not None:
            ucr_q = ucr_q.filter(UnifiedCostRecord.ecosystem_id == ecosystem_id)
            pca_q = pca_q.filter(ProviderCallAttempt.ecosystem_id == ecosystem_id)

        ucr_rows = ucr_q.all()
        pca_rows = pca_q.all()
        ucr_total = sum(float(r.cost_usd or 0) for r in ucr_rows)
        linked_pca = [r for r in pca_rows if r.cost_record_id is not None]
        linked_cost = sum(
            float(r.cost_record.cost_usd or 0)
            for r in linked_pca
            if r.cost_record is not None
        )
        orphan_ucr = [
            r for r in ucr_rows
            if not self.db.query(ProviderCallAttempt.id)
            .filter(ProviderCallAttempt.cost_record_id == r.id)
            .limit(1)
            .first()
        ]
        orphan_ucr_usd = sum(float(r.cost_usd or 0) for r in orphan_ucr)
        failed_pca = [r for r in pca_rows if str(r.status or "").lower() == "failed"]
        return {
            "since": since.isoformat(),
            "ecosystem_id": ecosystem_id,
            "ucr_count": len(ucr_rows),
            "ucr_total_usd": round(ucr_total, 6),
            "pca_count": len(pca_rows),
            "pca_linked_count": len(linked_pca),
            "pca_linked_usd": round(linked_cost, 6),
            "orphan_ucr_count": len(orphan_ucr),
            "orphan_ucr_usd": round(orphan_ucr_usd, 6),
            "orphan_ucr_ratio": round(orphan_ucr_usd / ucr_total, 4) if ucr_total > 0 else 0.0,
            "failed_pca_count": len(failed_pca),
            "link_ratio": round(len(linked_pca) / len(pca_rows), 4) if pca_rows else 1.0,
        }


# Convenience function for provider integration
def get_usage_callback(
    db: Session,
    ecosystem_id: int,
    agent_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    workflow_execution_id: Optional[int] = None,
    skill_execution_id: Optional[int] = None,
) -> Callable[[UsageRecord], Optional[int]]:
    """
    Create a usage callback for providers to record costs.

    Usage in provider:
        callback = get_usage_callback(db, ecosystem_id, agent_id)

        def embeddings(self, texts):
            result = self._call_api(texts)
            callback(UsageRecord(
                provider="openai",
                model_name="text-embedding-3-small",
                modality="embedding",
                ecosystem_id=ecosystem_id,
                input_tokens=result.usage.total_tokens,
            ))
            return result.embeddings
    """
    service = UnifiedCostService(db)

    def callback(record: UsageRecord) -> Optional[int]:
        # Inject attribution if not set
        if record.agent_id is None:
            record.agent_id = agent_id
        if record.conversation_id is None:
            record.conversation_id = conversation_id
        if record.workflow_execution_id is None:
            record.workflow_execution_id = workflow_execution_id
        if record.skill_execution_id is None:
            record.skill_execution_id = skill_execution_id
        return service.record_usage(record)

    return callback
