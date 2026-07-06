"""Live generation-call feed — recent provider calls across every modality.

A thin read over ``provider_call_attempts`` (``ProviderCallAttempt``), which already records every
provider call attempt — text/llm, embedding, tts, stt, image_gen, video_gen — with its lifecycle
status (``started`` → ``succeeded``/``failed``), model, token counts, timing, and a link to the cost
record. That makes it the natural backbone for a "what's generating right now" card feed: active
calls are simply the most recent ``started`` rows.

Per-call **cost** is included only when the caller passes ``include_cost=True`` (the public endpoint
gates that on ``is_platform_public_cost_visible`` — the same gate the throughput endpoint uses — so
prod-public never leaks spend while a local console sees it). Tokens are always included; on a local
$0 stack they are the cost proxy.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session, joinedload, load_only

DEFAULT_LIMIT = 30
#: A ``started`` row older than this is treated as a stale orphan (e.g. a call abandoned when the
#: backbone wedged), not a live call — so the "active" flag doesn't pin dead rows to the top forever.
DEFAULT_ACTIVE_WINDOW_SECONDS = 120


def call_duration_ms(
    created_at: Optional[datetime],
    completed_at: Optional[datetime],
    now: datetime,
) -> Optional[int]:
    """Elapsed ms for a call. Uses ``completed_at`` when finished, else ``now`` (in-flight elapsed)."""
    if created_at is None:
        return None
    end = completed_at or now
    return max(0, int((end - created_at).total_seconds() * 1000))


def is_active_call(
    status: Optional[str],
    created_at: Optional[datetime],
    now: datetime,
    active_window_seconds: int,
) -> bool:
    """A call is 'active' (live) when it is ``started`` and recent — older started rows are stale."""
    if status != "started" or created_at is None:
        return False
    return (now - created_at).total_seconds() <= active_window_seconds


def _trace_ids_by_cost_record(db: Session, cost_record_ids: List[int]) -> Dict[int, str]:
    """Resolve trace_id for a batch of UnifiedCostRecord ids, in two queries (not N+1).

    ProviderCallAttempt.message_id is essentially always NULL on the main
    conversational path: the attempt row is created *before* the LLM call —
    before the assistant Message exists — so the cost callback can't stamp it
    (modules/providers/litellm_cost_callback.py's ctx["message_id"] stays
    None; the main turn path in graph_executor.py never passes message_id
    into call_context() for exactly this reason). What DOES get backfilled,
    once the assistant message is persisted, is UnifiedCostRecord.message_id
    (graph_executor.py, "Link this turn's cost records to the assistant
    message" — by design that backfill only ever targeted the older
    UnifiedCostRecord ledger, not the newer ProviderCallAttempt one). So the
    only join path with real data is
    ProviderCallAttempt.cost_record_id -> UnifiedCostRecord.message_id -> Message.trace_id.
    Verified against live data: 26 real calls resolve this way vs. 0 via
    ProviderCallAttempt.message_id directly.
    """
    from modules.models import Message, UnifiedCostRecord

    if not cost_record_ids:
        return {}
    ucr_message_id = dict(
        db.query(UnifiedCostRecord.id, UnifiedCostRecord.message_id)
        .filter(UnifiedCostRecord.id.in_(cost_record_ids), UnifiedCostRecord.message_id.isnot(None))
        .all()
    )
    if not ucr_message_id:
        return {}
    message_ids = list(set(ucr_message_id.values()))
    trace_by_message = dict(
        db.query(Message.id, Message.trace_id)
        .filter(Message.id.in_(message_ids), Message.trace_id.isnot(None))
        .all()
    )
    return {
        cost_id: trace_by_message[msg_id]
        for cost_id, msg_id in ucr_message_id.items()
        if msg_id in trace_by_message
    }


def recent_generation_calls(
    db: Session,
    *,
    limit: int = DEFAULT_LIMIT,
    active_window_seconds: int = DEFAULT_ACTIVE_WINDOW_SECONDS,
    include_cost: bool = False,
) -> List[Dict[str, Any]]:
    """Most-recent provider calls, newest first — one card per call for the live feed."""
    from modules.models import (
        Agent,
        Conversation,
        Ecosystem,
        LangGraphWorkflow,
        ProviderCallAttempt,
        UnifiedCostRecord,
        WorkflowExecution,
    )

    now = datetime.now(timezone.utc)
    rows = (
        db.query(ProviderCallAttempt)
        .options(
            joinedload(ProviderCallAttempt.ecosystem).load_only(
                Ecosystem.id, Ecosystem.name, Ecosystem.slug
            ),
            joinedload(ProviderCallAttempt.agent).load_only(
                Agent.id, Agent.name, Agent.slug
            ),
            joinedload(ProviderCallAttempt.conversation).load_only(
                Conversation.slug
            ),
            joinedload(ProviderCallAttempt.workflow_execution).joinedload(
                WorkflowExecution.workflow
            ).load_only(
                LangGraphWorkflow.slug, LangGraphWorkflow.name
            ),
        )
        .order_by(ProviderCallAttempt.created_at.desc())
        .limit(max(1, int(limit)))
        .all()
    )

    cost_by_record: Dict[int, float] = {}
    cost_ids = [r.cost_record_id for r in rows if r.cost_record_id]
    if include_cost and cost_ids:
        cost_by_record = {
            cid: float(c or 0.0)
            for cid, c in db.query(UnifiedCostRecord.id, UnifiedCostRecord.cost_usd)
            .filter(UnifiedCostRecord.id.in_(cost_ids))
            .all()
        }
    trace_by_cost_record = _trace_ids_by_cost_record(db, cost_ids)

    calls: List[Dict[str, Any]] = []
    for r in rows:
        created = r.created_at
        cost = cost_by_record.get(r.cost_record_id) if (include_cost and r.cost_record_id) else None
        eco = r.ecosystem
        agt = r.agent
        conv = r.conversation
        wf_exec = r.workflow_execution
        wf = wf_exec.workflow if wf_exec else None
        calls.append({
            "id": r.id,
            "modality": r.modality or "llm",
            "provider": r.provider,
            "model": r.model_name,
            "operation": r.operation,
            "status": r.status,
            "active": is_active_call(r.status, created, now, active_window_seconds),
            "totalTokens": r.total_tokens,
            "inputTokens": r.input_tokens,
            "outputTokens": r.output_tokens,
            "durationMs": call_duration_ms(created, r.completed_at, now),
            "createdAt": created.isoformat() if created else None,
            "errorType": r.error_type,
            "errorMessage": r.error_message,
            "costUsd": cost,
            "ecosystem": {"id": eco.id, "name": eco.name, "slug": eco.slug} if eco else None,
            "agent": {"id": agt.id, "name": agt.name, "slug": agt.slug} if agt else None,
            "conversationSlug": conv.slug if conv else None,
            "workflowSlug": wf.slug if wf else None,
            "workflowName": wf.name if wf else None,
            "traceId": trace_by_cost_record.get(r.cost_record_id) if r.cost_record_id else None,
        })
    return calls


def trace_related_activity(
    db: Session,
    trace_id: str,
    *,
    exclude_call_id: Optional[int] = None,
    limit: int = 25,
) -> Dict[str, Any]:
    """Everything else sharing one turn's trace_id — the Generation Calls
    "expand" action's data source.

    ProviderCallAttempt carries no trace_id itself (see recent_generation_calls);
    sibling calls are found via the Message rows stamped with this trace_id, not
    a direct column filter. MCPToolCallLog is stamped with trace_id directly
    (modules/mcp/tool_execution.py), so that lookup is a plain filter.

    This is deliberately a narrower, public-safe slice of what
    TraceService.expand() (modules/timeline/trace_service.py) returns for the
    authenticated /api/activity surface — no AgentEvent/federation detail, just
    the two things an operator watching Generation Calls actually asked for:
    "what tool calls happened in this turn" and "what other provider calls were
    part of it." Mirrors the same public-without-login posture already used by
    recent_generation_calls (see its docstring on include_cost).
    """
    from modules.models import (
        Agent,
        Conversation,
        Ecosystem,
        MCPToolCallLog,
        Message,
        ProviderCallAttempt,
        UnifiedCostRecord,
    )

    trace_id = (trace_id or "").strip()
    if not trace_id:
        return {"traceId": None, "toolCalls": [], "relatedCalls": []}

    message_ids = [
        mid for (mid,) in db.query(Message.id).filter(Message.trace_id == trace_id).all()
    ]

    related_calls: List[Dict[str, Any]] = []
    if message_ids:
        # See _trace_ids_by_cost_record's docstring: ProviderCallAttempt.message_id
        # is essentially never populated on the conversational path — the real
        # join is via cost_record_id -> UnifiedCostRecord.message_id.
        cost_record_ids = [
            cid for (cid,) in db.query(UnifiedCostRecord.id)
            .filter(UnifiedCostRecord.message_id.in_(message_ids))
            .all()
        ]
        q = (
            db.query(ProviderCallAttempt)
            .options(
                joinedload(ProviderCallAttempt.ecosystem).load_only(
                    Ecosystem.id, Ecosystem.name, Ecosystem.slug
                ),
                joinedload(ProviderCallAttempt.agent).load_only(Agent.id, Agent.name, Agent.slug),
            )
            .filter(ProviderCallAttempt.cost_record_id.in_(cost_record_ids))
        )
        if exclude_call_id:
            q = q.filter(ProviderCallAttempt.id != exclude_call_id)
        for r in q.order_by(ProviderCallAttempt.created_at.asc()).limit(limit).all():
            eco = r.ecosystem
            agt = r.agent
            related_calls.append({
                "id": r.id,
                "modality": r.modality or "llm",
                "provider": r.provider,
                "model": r.model_name,
                "status": r.status,
                "createdAt": r.created_at.isoformat() if r.created_at else None,
                "ecosystem": {"id": eco.id, "name": eco.name, "slug": eco.slug} if eco else None,
                "agent": {"id": agt.id, "name": agt.name, "slug": agt.slug} if agt else None,
            })

    tool_calls: List[Dict[str, Any]] = []
    tq = (
        db.query(MCPToolCallLog)
        .options(
            joinedload(MCPToolCallLog.ecosystem).load_only(Ecosystem.id, Ecosystem.name, Ecosystem.slug),
            joinedload(MCPToolCallLog.agent).load_only(Agent.id, Agent.name, Agent.slug),
            joinedload(MCPToolCallLog.conversation).load_only(Conversation.slug),
        )
        .filter(MCPToolCallLog.trace_id == trace_id)
        .order_by(MCPToolCallLog.timestamp.asc())
        .limit(limit)
    )
    for t in tq.all():
        eco = t.ecosystem
        agt = t.agent
        conv = t.conversation
        tool_calls.append({
            "id": t.id,
            "toolName": t.tool_name,
            "success": t.success,
            "durationMs": t.duration_ms,
            "timestamp": t.timestamp.isoformat() if t.timestamp else None,
            "errorMessage": t.error_message,
            "ecosystem": {"id": eco.id, "name": eco.name, "slug": eco.slug} if eco else None,
            "agent": {"id": agt.id, "name": agt.name, "slug": agt.slug} if agt else None,
            "conversationSlug": conv.slug if conv else None,
        })

    return {"traceId": trace_id, "toolCalls": tool_calls, "relatedCalls": related_calls}
