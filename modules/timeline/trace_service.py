"""Expand a single `trace_id` into its full cross-subsystem operation.

The correlation spine, reconstructed from the DB (works in prod; an OTEL/Phoenix
deep-link is added when the exporter is configured). Given one trace_id, returns
the agent events + messages + tool calls + logs + LLM cost + (if federated) the
hop chain — every row that shares the trace. Precedent for trace-based
reconstruction: modules/workflows/helpers/incident_review.py; the canonical join
is documented in docs/architecture/OBSERVABILITY.md.

Visibility reuses the ActivityPrincipal from activity_query_service: a principal
may expand a trace only if it can read every ecosystem the trace touches (or is
platform/superuser). Fail-closed.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from modules.models import (
    AgentEvent,
    FederatedInvocationTrace,
    LogEntry,
    MCPToolCallLog,
    Message,
)
from modules.timeline.activity_query_service import ActivityAccessError, ActivityPrincipal

logger = logging.getLogger(__name__)

_PER_SECTION_LIMIT = 500


class TraceService:
    def __init__(self, db: Session):
        self.db = db

    # ── ecosystem resolution + visibility ────────────────────────────────────

    def _trace_ecosystems(self, trace_id: str) -> set:
        ecos: set = set()
        try:
            for (eid,) in (
                self.db.query(AgentEvent.ecosystem_id)
                .filter(AgentEvent.trace_id == trace_id)
                .distinct()
            ):
                if eid is not None:
                    ecos.add(eid)
        except Exception:  # pragma: no cover - defensive
            pass
        try:
            for (eid,) in (
                self.db.query(MCPToolCallLog.ecosystem_id)
                .filter(MCPToolCallLog.trace_id == trace_id)
                .distinct()
            ):
                if eid is not None:
                    ecos.add(eid)
        except Exception:  # pragma: no cover - defensive
            pass
        return ecos

    def expand(self, principal: ActivityPrincipal, trace_id: str) -> Dict[str, Any]:
        trace_id = (trace_id or "").strip()
        if not trace_id:
            raise ActivityAccessError("trace_id is required")

        ecosystems = self._trace_ecosystems(trace_id)
        if not ecosystems:
            return {"trace_id": trace_id, "found": False, "ecosystems": []}

        # Fail-closed: must be able to read EVERY ecosystem the trace touches.
        if not principal.platform_ok and not ecosystems.issubset(principal.member_ecosystem_ids):
            raise ActivityAccessError("not permitted to read this trace")

        events = self._events(trace_id)
        messages = self._messages(trace_id)
        tool_calls = self._tool_calls(trace_id)
        logs = self._logs(trace_id)
        cost = self._cost(trace_id, [m["id"] for m in messages])
        federation = self._federation(messages)

        return {
            "trace_id": trace_id,
            "found": True,
            "ecosystems": sorted(ecosystems),
            "summary": {
                "events": len(events),
                "messages": len(messages),
                "tool_calls": len(tool_calls),
                "logs": len(logs),
                "cost_records": cost["records"],
                "cost_usd": cost["total_usd"],
                "federated": bool(federation),
            },
            "events": events,
            "messages": messages,
            "tool_calls": tool_calls,
            "logs": logs,
            "cost": cost,
            "federation": federation,
            "otel_deep_link": self._otel_link(trace_id),
        }

    # ── per-table reconstruction (each defensive) ────────────────────────────

    def _events(self, trace_id: str) -> List[Dict[str, Any]]:
        rows = (
            self.db.query(AgentEvent)
            .filter(AgentEvent.trace_id == trace_id)
            .order_by(AgentEvent.timestamp.asc())
            .limit(_PER_SECTION_LIMIT)
            .all()
        )
        return [e.to_dict() for e in rows]

    def _messages(self, trace_id: str) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        rows = (
            self.db.query(Message)
            .filter(Message.trace_id == trace_id)
            .order_by(Message.id.asc())
            .limit(_PER_SECTION_LIMIT)
            .all()
        )
        for m in rows:
            content = getattr(m, "content", None) or ""
            out.append(
                {
                    "id": m.id,
                    "conversation_id": getattr(m, "conversation_id", None),
                    "sender": getattr(m, "sender", None),
                    "role": getattr(m, "role", None),
                    "preview": content[:200],
                    "created_at": m.created_at.isoformat() if getattr(m, "created_at", None) else None,
                    "federation_trace_id": getattr(m, "federation_trace_id", None),
                }
            )
        return out

    def _tool_calls(self, trace_id: str) -> List[Dict[str, Any]]:
        rows = (
            self.db.query(MCPToolCallLog)
            .filter(MCPToolCallLog.trace_id == trace_id)
            .order_by(MCPToolCallLog.timestamp.asc())
            .limit(_PER_SECTION_LIMIT)
            .all()
        )
        return [
            {
                "id": t.id,
                "tool_name": getattr(t, "tool_name", None),
                "success": getattr(t, "success", None),
                "duration_ms": getattr(t, "duration_ms", None),
                "error_message": getattr(t, "error_message", None),
                "timestamp": t.timestamp.isoformat() if getattr(t, "timestamp", None) else None,
            }
            for t in rows
        ]

    def _logs(self, trace_id: str) -> List[Dict[str, Any]]:
        rows = (
            self.db.query(LogEntry)
            .filter(LogEntry.trace_id == trace_id)
            .order_by(LogEntry.id.asc())
            .limit(_PER_SECTION_LIMIT)
            .all()
        )
        out: List[Dict[str, Any]] = []
        for l in rows:
            out.append(
                {
                    "id": l.id,
                    "level": getattr(l, "level", None),
                    "category": getattr(l, "category", None),
                    "message": (getattr(l, "message", None) or "")[:300],
                    "timestamp": l.timestamp.isoformat() if getattr(l, "timestamp", None) else None,
                }
            )
        return out

    def _cost(self, trace_id: str, message_ids: List[int]) -> Dict[str, Any]:
        """Cost via UnifiedCostRecord — by message_id FK OR the JSONB trace path."""
        try:
            row = self.db.execute(
                text(
                    "SELECT count(*) AS records, COALESCE(SUM(cost_usd), 0) AS total_usd "
                    "FROM unified_cost_records "
                    "WHERE request_metadata->>'trace_id' = :tid "
                    "   OR (:has_msgs AND message_id = ANY(:mids))"
                ),
                {
                    "tid": trace_id,
                    "has_msgs": bool(message_ids),
                    "mids": message_ids or [0],
                },
            ).fetchone()
            return {
                "records": int(row._mapping["records"]) if row else 0,
                "total_usd": float(row._mapping["total_usd"]) if row else 0.0,
            }
        except Exception as e:  # pragma: no cover - defensive (schema variance)
            logger.debug("trace cost lookup failed: %s", e)
            return {"records": 0, "total_usd": 0.0}

    def _federation(self, messages: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        fed_ids = {m.get("federation_trace_id") for m in messages if m.get("federation_trace_id")}
        if not fed_ids:
            return None
        hops: List[Dict[str, Any]] = []
        try:
            for ftid in fed_ids:
                rows = (
                    self.db.query(FederatedInvocationTrace)
                    .filter(FederatedInvocationTrace.trace_id == ftid)
                    .order_by(FederatedInvocationTrace.hop_number.asc())
                    .all()
                )
                for h in rows:
                    hops.append(
                        {
                            "federation_trace_id": ftid,
                            "hop_number": getattr(h, "hop_number", None),
                            "from_instance_id": getattr(h, "from_instance_id", None),
                            "to_instance_id": getattr(h, "to_instance_id", None),
                            "status": getattr(h, "status", None),
                        }
                    )
        except Exception as e:  # pragma: no cover - defensive
            logger.debug("federation hop lookup failed: %s", e)
        return {"federation_trace_ids": sorted(fed_ids), "hops": hops}

    @staticmethod
    def _otel_link(trace_id: str) -> Optional[str]:
        import os

        if (os.getenv("OTEL_EXPORTER_ENABLED") or "").strip().lower() in ("1", "true", "yes"):
            base = (os.getenv("OTEL_TRACE_UI_URL") or "").rstrip("/")
            if base:
                return f"{base}?trace_id={trace_id}"
        return None
