from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, Optional, Tuple

from sqlalchemy.orm import Session
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from modules.models import UnifiedCostRecord, Message, Conversation, ProviderModel, WorkflowExecution
from modules.services.unified_cost_service import cost_status_for_record
from modules.utils import utcnow
from decimal import Decimal

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ComputedCost:
    status: str  # known | unknown | estimated
    cost_usd: Optional[float]
    input_tokens: int
    output_tokens: int
    total_tokens: int
    pricing_source: Optional[str]
    metadata: Dict[str, Any]


def cost_records_table_available(db: Session) -> bool:
    """Check if unified_cost_records table exists."""
    try:
        return inspect(db.get_bind()).has_table("unified_cost_records")
    except Exception:
        return False


def _estimate_token_split(total_tokens: int) -> Tuple[int, int]:
    input_tokens = int(total_tokens * 0.7)
    output_tokens = int(total_tokens * 0.3)
    # preserve total
    output_tokens = max(0, total_tokens - input_tokens)
    return input_tokens, output_tokens


def compute_llm_cost_for_message(db: Session, message: Message) -> ComputedCost:
    """
    Compute cost for a Message using ProviderModel pricing when available.

    - Returns status='unknown' with cost_usd=None if pricing is missing.
    - Uses Message.input_tokens/output_tokens if present; otherwise estimates from tokens_used.
    """
    total_tokens = int(message.tokens_used or 0)
    if total_tokens <= 0:
        return ComputedCost(
            status="unknown",
            cost_usd=None,
            input_tokens=0,
            output_tokens=0,
            total_tokens=0,
            pricing_source=None,
            metadata={"reason": "missing_tokens"},
        )

    if message.input_tokens is not None and message.output_tokens is not None:
        input_tokens = int(message.input_tokens)
        output_tokens = int(message.output_tokens)
        token_split_estimated = False
    else:
        input_tokens, output_tokens = _estimate_token_split(total_tokens)
        token_split_estimated = True

    provider = message.provider_used
    model_name = message.model_used
    if not provider or not model_name:
        return ComputedCost(
            status="unknown",
            cost_usd=None,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            pricing_source=None,
            metadata={"reason": "missing_provider_or_model", "token_split_estimated": token_split_estimated},
        )

    catalog = db.query(ProviderModel).filter(
        ProviderModel.provider == provider,
        ProviderModel.model_name == model_name,
        ProviderModel.is_available == True,  # noqa: E712
    ).first()

    if not catalog:
        return ComputedCost(
            status="unknown",
            cost_usd=None,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            pricing_source=None,
            metadata={"reason": "no_catalog_entry", "token_split_estimated": token_split_estimated},
        )

    if catalog.input_price_per_1m_tokens is None or catalog.output_price_per_1m_tokens is None:
        return ComputedCost(
            status="unknown",
            cost_usd=None,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            pricing_source=catalog.data_source,
            metadata={"reason": "missing_pricing", "token_split_estimated": token_split_estimated},
        )

    input_price = float(catalog.input_price_per_1m_tokens)
    output_price = float(catalog.output_price_per_1m_tokens)
    cost_usd = (input_tokens / 1_000_000.0) * input_price + (output_tokens / 1_000_000.0) * output_price

    return ComputedCost(
        status="known",
        cost_usd=float(cost_usd),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        pricing_source=catalog.data_source,
        metadata={"token_split_estimated": token_split_estimated},
    )


def resolve_message_costs(db: Session, messages) -> Dict[int, ComputedCost]:
    """Resolve a per-message cost for each message, keyed by message id.

    Record-first: an explicit message-linked ``UnifiedCostRecord`` (produced by
    reconciliation or a provider webhook backfill) is authoritative. Live chat
    turns write their cost record WITHOUT ``message_id`` — the cost callback
    fires before the assistant ``Message`` is persisted — so for those we fall
    back to catalog-based computation from the message's stored tokens. This is
    what makes cost surface reliably even where the record pipeline isn't fully
    wired.

    Batched: one query loads every message-linked record up front; the catalog
    fallback reuses ``compute_llm_cost_for_message`` per message (cheap — a
    conversation's messages share a handful of (provider, model) keys).
    """
    result: Dict[int, ComputedCost] = {}
    msg_list = [m for m in (messages or []) if getattr(m, "id", None) is not None]
    if not msg_list:
        return result

    ids = [int(m.id) for m in msg_list]
    records_by_msg: Dict[int, UnifiedCostRecord] = {}
    if cost_records_table_available(db):
        recs = (
            db.query(UnifiedCostRecord)
            .filter(
                UnifiedCostRecord.message_id.in_(ids),
                UnifiedCostRecord.modality == "llm",
            )
            .all()
        )
        for r in recs:
            mid = int(r.message_id)
            # Keep the first usable (priced) record per message; otherwise hold
            # any record so we don't re-query, but prefer a priced one.
            existing = records_by_msg.get(mid)
            if existing is None or (existing.cost_usd is None and r.cost_usd is not None):
                records_by_msg[mid] = r

    for m in msg_list:
        mid = int(m.id)
        rec = records_by_msg.get(mid)
        status = cost_status_for_record(rec) if rec is not None else None
        if rec is not None and rec.cost_usd is not None and status in {"known", "estimated"}:
            result[mid] = ComputedCost(
                status=status,
                cost_usd=float(rec.cost_usd),
                input_tokens=int(rec.input_tokens or 0),
                output_tokens=int(rec.output_tokens or 0),
                total_tokens=int(rec.total_tokens or 0),
                pricing_source=rec.pricing_source or "cost_record",
                metadata={"source": "cost_record"},
            )
        else:
            result[mid] = compute_llm_cost_for_message(db, m)
    return result


def conversation_cost_summary(db: Session, conversation_id: int) -> Dict[str, Any]:
    """Best-effort dollar cost for a whole conversation, for the session HUD.

    Authoritative path: aggregate ``UnifiedCostRecord`` rows by
    ``conversation_id`` (these carry provider-reported costs and cover every
    modality used in the conversation — LLM turns, RAG embeddings, tools).

    Fallback path: when no usable (priced) records exist — e.g. a dev/test
    environment where the cost-record pipeline isn't running — sum catalog
    estimates over the conversation's assistant messages so the figure is still
    populated. ``source`` and ``pricing_status`` tell the UI how to label it
    (an exact total vs. an estimate vs. unknown).
    """
    summary: Dict[str, Any] = {
        "total_cost_usd": None,
        "pricing_status": "unknown",  # known | partial | estimated | unknown
        "source": "cost_records",     # cost_records | estimated_from_messages
        "currency": "USD",
        "total_tokens": 0,
        "priced_count": 0,
        "unknown_count": 0,
        # Breakdown so the UI can show what's folded into the total.
        "llm_cost_usd": None,
        "search_cost_usd": None,
    }

    # --- LLM / embedding / tool portion (UnifiedCostRecord, message fallback) ---
    llm_total: Optional[float] = None
    llm_status = "unknown"
    llm_source = "cost_records"
    priced = 0
    unknown = 0
    tokens = 0

    records = []
    if cost_records_table_available(db):
        records = (
            db.query(UnifiedCostRecord)
            .filter(UnifiedCostRecord.conversation_id == conversation_id)
            .all()
        )

    if records:
        total = 0.0
        for r in records:
            tokens += int(r.total_tokens or 0)
            if r.cost_usd is not None and cost_status_for_record(r) in {"known", "estimated"}:
                total += float(r.cost_usd)
                priced += 1
            else:
                unknown += 1
        if priced:
            llm_total = total
            llm_status = "known" if unknown == 0 else "partial"
            llm_source = "cost_records"

    if llm_total is None:
        # Fallback: estimate from the conversation's assistant messages.
        assistant_msgs = (
            db.query(Message)
            .filter(
                Message.conversation_id == conversation_id,
                Message.role == "assistant",
                Message.tokens_used.isnot(None),
                Message.tokens_used > 0,
            )
            .all()
        )
        if assistant_msgs:
            total = 0.0
            priced = 0
            unknown = 0
            tokens = 0
            for c in resolve_message_costs(db, assistant_msgs).values():
                tokens += c.total_tokens
                if c.cost_usd is not None and c.status in {"known", "estimated"}:
                    total += c.cost_usd
                    priced += 1
                else:
                    unknown += 1
            if priced:
                llm_total = total
                llm_status = "estimated"
            else:
                llm_status = "unknown"
            llm_source = "estimated_from_messages"

    # --- Web-search / extraction portion (separate SearchCost table) ---
    search_total: Optional[float] = None
    search_estimated = False
    try:
        from modules.models import SearchCost

        search_rows = (
            db.query(SearchCost)
            .filter(SearchCost.conversation_id == conversation_id)
            .all()
        )
        if search_rows:
            s = 0.0
            for row in search_rows:
                if row.cost is not None:
                    s += float(row.cost)
                if row.estimated_cost:
                    search_estimated = True
            search_total = s
    except Exception:
        logger.debug("search-cost aggregation failed (non-fatal)", exc_info=True)

    # --- Combine ---
    parts = [p for p in (llm_total, search_total) if p is not None]
    combined = round(sum(parts), 6) if parts else None

    if combined is None:
        status = "unknown"
    elif llm_status == "known" and not search_estimated:
        status = "known"
    elif llm_source == "estimated_from_messages":
        status = "estimated"
    else:
        # Some component is estimated/partial/unknown alongside priced data.
        status = "partial"

    summary.update(
        {
            "total_cost_usd": combined,
            "pricing_status": status,
            "source": llm_source,
            "total_tokens": tokens,
            "priced_count": priced,
            "unknown_count": unknown,
            "llm_cost_usd": round(llm_total, 6) if llm_total is not None else None,
            "search_cost_usd": round(search_total, 6) if search_total is not None else None,
        }
    )
    return summary


def upsert_llm_cost_record_for_message(db: Session, message: Message) -> Optional[UnifiedCostRecord]:
    """
    Repair or backfill a UnifiedCostRecord for a message (LLM modality).

    Safe behavior:
    - If the unified_cost_records table doesn't exist (migrations not applied), returns None.
    """
    if not cost_records_table_available(db):
        return None

    # Find ecosystem_id and agent_id via conversation
    conversation = db.query(Conversation).filter(Conversation.id == message.conversation_id).first()
    if not conversation or not conversation.ecosystem_id:
        return None

    computed = compute_llm_cost_for_message(db, message)

    existing = db.query(UnifiedCostRecord).filter(
        UnifiedCostRecord.message_id == message.id,
        UnifiedCostRecord.modality == "llm"
    ).first()
    if existing:
        metadata = dict(existing.request_metadata or {})
        authoritative_source = metadata.get("authoritative_source")

        existing.ecosystem_id = existing.ecosystem_id or conversation.ecosystem_id
        existing.conversation_id = existing.conversation_id or message.conversation_id
        existing.agent_id = existing.agent_id or conversation.agent_id
        existing.provider = existing.provider or message.provider_used
        existing.model_name = existing.model_name or message.model_used

        # Runtime-metered records are authoritative for usage counts. Reconciliation
        # should only backfill missing pricing/metadata, not overwrite the original
        # token envelope with a recomputed split.
        if authoritative_source not in {"runtime_metered", "conversation_message_save"}:
            existing.input_tokens = computed.input_tokens
            existing.output_tokens = computed.output_tokens
            existing.total_tokens = computed.total_tokens

        if existing.cost_usd is None or existing.pricing_status in {None, "unknown"}:
            existing.cost_usd = computed.cost_usd
            existing.pricing_status = computed.status
            existing.pricing_source = computed.pricing_source

        metadata["reconciled_from_message"] = True
        metadata["reconciliation_mode"] = "repair"
        metadata.setdefault("authoritative_source", authoritative_source or "message_repair")
        metadata.setdefault("repair_metadata", {}).update(computed.metadata or {})
        existing.reconciled_at = utcnow()
        existing.request_metadata = metadata
        return existing

    rec = UnifiedCostRecord(
        message_id=message.id,
        ecosystem_id=conversation.ecosystem_id,
        conversation_id=message.conversation_id,
        agent_id=conversation.agent_id,
        modality="llm",
        provider=message.provider_used,
        model_name=message.model_used,
        input_tokens=computed.input_tokens,
        output_tokens=computed.output_tokens,
        total_tokens=computed.total_tokens,
        cost_usd=computed.cost_usd,
        pricing_status=computed.status,
        pricing_source=computed.pricing_source,
        request_metadata={
            "authoritative_source": "message_repair",
            "reconciliation_mode": "repair",
            **(computed.metadata or {}),
        },
    )
    db.add(rec)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        # A concurrent insert likely won; refetch and update
        existing = db.query(UnifiedCostRecord).filter(
            UnifiedCostRecord.message_id == message.id,
            UnifiedCostRecord.modality == "llm"
        ).first()
        if existing:
            return existing
        return None
    return rec


def reconcile_recent_llm_cost_records(
    db: Session,
    *,
    days: int = 7,
    ecosystem_id: Optional[int] = None,
    limit: int = 5000,
) -> Dict[str, Any]:
    """
    Recompute and persist LLM cost records for recent messages.

    This is designed to be called after pricing refreshes. It will:
    - (re)compute costs for messages
    - keep costs NULL when pricing is missing, marking pricing_status='unknown'
    """
    if not cost_records_table_available(db):
        return {"success": False, "skipped": True, "reason": "unified_cost_records table missing"}

    cutoff = utcnow() - timedelta(days=days)

    msg_q = db.query(Message).join(Conversation, Message.conversation_id == Conversation.id).filter(
        Message.created_at >= cutoff,
        Message.tokens_used.isnot(None),
        Message.tokens_used > 0,
    )
    if ecosystem_id is not None:
        msg_q = msg_q.filter(Conversation.ecosystem_id == ecosystem_id)

    msgs = msg_q.order_by(Message.created_at.desc()).limit(limit).all()

    updated = 0
    known = 0
    unknown = 0
    for m in msgs:
        rec = upsert_llm_cost_record_for_message(db, m)
        if not rec:
            continue
        updated += 1
        if rec.pricing_status == "known":
            known += 1
        else:
            unknown += 1

    db.commit()
    return {
        "success": True,
        "updated": updated,
        "known": known,
        "unknown": unknown,
        "days": days,
        "ecosystem_id": ecosystem_id,
        "cutoff": cutoff.isoformat(),
    }


def reconcile_orphan_cost_records(
    db: Session,
    *,
    limit: int = 5000,
) -> Dict[str, Any]:
    """
    Update UnifiedCostRecords that have no message_id but have pricing available.

    These records are created from MCP tool calls, workflow executions, or direct
    LLM calls that bypass the conversation/message path. The standard reconciliation
    only processes Messages, so these orphan records need separate handling.
    """
    if not cost_records_table_available(db):
        return {"success": False, "skipped": True, "reason": "unified_cost_records table missing"}

    # Find orphan records with unknown pricing that might now have pricing available
    orphan_records = db.query(UnifiedCostRecord).filter(
        UnifiedCostRecord.message_id.is_(None),
        UnifiedCostRecord.pricing_status == "unknown",
        UnifiedCostRecord.total_tokens > 0,
    ).limit(limit).all()

    updated = 0
    now_known = 0
    still_unknown = 0

    from modules.providers.normalize_decision import canonical_provider_name

    for rec in orphan_records:
        provider = rec.provider
        model_name = rec.model_name

        if not provider or not model_name:
            still_unknown += 1
            continue

        # Canonicalize the provider before lookup. Records written by the
        # cost callback prior to the `ollama_chat` → `ollama` normalization
        # fix carry `provider='ollama_chat'` which the ProviderModel catalog
        # (keyed on `provider='ollama'`) does not match. Without this, those
        # rows stayed `pricing_status='unknown'` forever and the integrity
        # check kept counting them as missing pricing despite the catalog
        # having the (zero) price right there.
        canonical_provider = canonical_provider_name(provider) or provider

        # Look up pricing in ProviderModel
        catalog = db.query(ProviderModel).filter(
            ProviderModel.provider == canonical_provider,
            ProviderModel.model_name == model_name,
            ProviderModel.is_available == True,  # noqa: E712
        ).first()

        if not catalog or catalog.input_price_per_1m_tokens is None or catalog.output_price_per_1m_tokens is None:
            still_unknown += 1
            continue

        # Calculate cost
        input_tokens = rec.input_tokens or 0
        output_tokens = rec.output_tokens or 0

        # If we don't have split tokens, estimate from total
        if input_tokens == 0 and output_tokens == 0 and rec.total_tokens:
            input_tokens, output_tokens = _estimate_token_split(rec.total_tokens)

        input_price = float(catalog.input_price_per_1m_tokens)
        output_price = float(catalog.output_price_per_1m_tokens)
        cost_usd = (input_tokens / 1_000_000.0) * input_price + (output_tokens / 1_000_000.0) * output_price

        # Update record — including the canonicalized provider name so
        # subsequent analytics + integrity counts converge on a single
        # provider key per real provider. The original routing variant is
        # discarded; pricing_source carries the catalog provenance.
        rec.provider = canonical_provider
        rec.input_tokens = input_tokens
        rec.output_tokens = output_tokens
        rec.cost_usd = cost_usd
        rec.pricing_status = "known"
        rec.pricing_source = catalog.data_source
        rec.reconciled_at = utcnow()

        updated += 1
        now_known += 1

    db.commit()

    return {
        "success": True,
        "processed": len(orphan_records),
        "updated": updated,
        "now_known": now_known,
        "still_unknown": still_unknown,
    }


def aggregate_workflow_execution_costs(db: Session, execution_id: int) -> Dict[str, Any]:
    """
    Aggregate costs from all conversations created during a workflow execution.

    Finds conversations where conversation_metadata contains workflow_execution_id matching
    the given execution_id, then sums up their UnifiedCostRecord entries.

    Args:
        db: Database session
        execution_id: WorkflowExecution.id to aggregate costs for

    Returns:
        Dict with aggregated cost data and status
    """
    from sqlalchemy import cast, String
    from sqlalchemy.dialects.postgresql import JSONB

    execution = db.query(WorkflowExecution).filter(WorkflowExecution.id == execution_id).first()
    if not execution:
        return {"success": False, "error": f"Execution {execution_id} not found"}

    direct_records = db.query(UnifiedCostRecord).filter(
        UnifiedCostRecord.workflow_execution_id == execution_id,
    ).all()

    conversations = db.query(Conversation).filter(
        Conversation.conversation_metadata.isnot(None),
        cast(Conversation.conversation_metadata["workflow_execution_id"].astext, String) == str(execution_id)
    ).all()
    conversation_ids = [c.id for c in conversations]
    conversation_records = []
    if conversation_ids:
        conversation_records = db.query(UnifiedCostRecord).filter(
            UnifiedCostRecord.conversation_id.in_(conversation_ids),
        ).all()

    by_id = {record.id: record for record in direct_records + conversation_records if record.id is not None}
    cost_records = list(by_id.values())

    total_input_tokens = 0
    total_output_tokens = 0
    total_cost = Decimal("0")
    known_or_estimated_cost_count = 0

    for record in cost_records:
        total_input_tokens += record.input_tokens or 0
        total_output_tokens += record.output_tokens or 0
        if cost_status_for_record(record) in {"known", "estimated"} and record.cost_usd is not None:
            total_cost += record.cost_usd
            known_or_estimated_cost_count += 1

    # Update the execution record
    execution.total_input_tokens = total_input_tokens
    execution.total_output_tokens = total_output_tokens
    execution.total_cost_usd = total_cost if known_or_estimated_cost_count > 0 else None
    execution.cost_aggregated_at = utcnow()

    db.commit()

    logger.info(
        f"[WORKFLOW_COST] Aggregated costs for execution {execution_id}: "
        f"{total_input_tokens} input, {total_output_tokens} output, ${total_cost:.6f} "
        f"from {len(conversations)} conversations, {len(cost_records)} cost records"
    )

    return {
        "success": True,
        "execution_id": execution_id,
        "conversations_found": len(conversations),
        "cost_records_found": len(cost_records),
        "total_input_tokens": total_input_tokens,
        "total_output_tokens": total_output_tokens,
        "total_cost_usd": float(total_cost) if known_or_estimated_cost_count > 0 else None,
    }


async def aggregate_workflow_execution_costs_async(db, execution_id: int) -> Dict[str, Any]:
    """
    Async version of aggregate_workflow_execution_costs for use in async workflow executor.

    Args:
        db: Async database session (AsyncSession)
        execution_id: WorkflowExecution.id to aggregate costs for

    Returns:
        Dict with aggregated cost data and status
    """
    from sqlalchemy import select, cast, String
    from sqlalchemy.dialects.postgresql import JSONB

    result = await db.execute(
        select(WorkflowExecution).filter(WorkflowExecution.id == execution_id)
    )
    execution = result.scalar_one_or_none()
    if not execution:
        return {"success": False, "error": f"Execution {execution_id} not found"}

    direct_result = await db.execute(
        select(UnifiedCostRecord).filter(UnifiedCostRecord.workflow_execution_id == execution_id)
    )
    direct_records = direct_result.scalars().all()

    conv_result = await db.execute(
        select(Conversation).filter(
            Conversation.conversation_metadata.isnot(None),
            cast(Conversation.conversation_metadata["workflow_execution_id"].astext, String) == str(execution_id)
        )
    )
    conversations = conv_result.scalars().all()
    conversation_ids = [c.id for c in conversations]
    conversation_records = []
    if conversation_ids:
        cost_result = await db.execute(
            select(UnifiedCostRecord).filter(
                UnifiedCostRecord.conversation_id.in_(conversation_ids),
            )
        )
        conversation_records = cost_result.scalars().all()

    by_id = {record.id: record for record in list(direct_records) + list(conversation_records) if record.id is not None}
    cost_records = list(by_id.values())

    total_input_tokens = 0
    total_output_tokens = 0
    total_cost = Decimal("0")
    known_or_estimated_cost_count = 0

    for record in cost_records:
        total_input_tokens += record.input_tokens or 0
        total_output_tokens += record.output_tokens or 0
        if cost_status_for_record(record) in {"known", "estimated"} and record.cost_usd is not None:
            total_cost += record.cost_usd
            known_or_estimated_cost_count += 1

    # Update the execution record
    execution.total_input_tokens = total_input_tokens
    execution.total_output_tokens = total_output_tokens
    execution.total_cost_usd = total_cost if known_or_estimated_cost_count > 0 else None
    execution.cost_aggregated_at = utcnow()

    await db.commit()

    logger.info(
        f"[WORKFLOW_COST] Aggregated costs for execution {execution_id}: "
        f"{total_input_tokens} input, {total_output_tokens} output, ${total_cost:.6f} "
        f"from {len(conversations)} conversations, {len(cost_records)} cost records"
    )

    return {
        "success": True,
        "execution_id": execution_id,
        "conversations_found": len(conversations),
        "cost_records_found": len(cost_records),
        "total_input_tokens": total_input_tokens,
        "total_output_tokens": total_output_tokens,
        "total_cost_usd": float(total_cost) if known_or_estimated_cost_count > 0 else None,
    }


