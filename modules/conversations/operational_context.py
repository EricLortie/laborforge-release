"""
Operational snapshot for autonomous / system-initiated turns.

Provides compact, DB-backed facts (degradation, entity flags, scheduler pressure hints)
so deterministic and scheduled work does not run with only static instance_config text.

Used by UnifiedPromptBuilder interaction_context for conversation types like agent-task,
journal, and agent-agent — not a substitute for SitewideNotice alerts (see AlertContextService).
"""

from __future__ import annotations

import logging
import os
from typing import List, Optional

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_MAX_REASON_LEN = 160


def _trunc(reason: Optional[str]) -> str:
    if not reason:
        return ""
    r = reason.strip()
    if len(r) <= _MAX_REASON_LEN:
        return r
    return r[: _MAX_REASON_LEN - 1] + "…"


def _scheduler_env_summary() -> str:
    """Single line describing effective Celery scheduled-task caps (matches scheduled_tasks.py)."""

    def _gi(name: str, default: str) -> str:
        try:
            raw = (os.getenv(name, default) or default).strip()
            return str(int(raw))
        except Exception:
            return default

    parts = [
        f"queue_per_cycle={_gi('SCHEDULED_TASK_QUEUE_MAX_PER_CYCLE', '25')}",
        f"due_scan={_gi('SCHEDULED_TASK_DUE_SCAN_LIMIT', '100')}",
        f"max_active={_gi('SCHEDULED_TASK_MAX_ACTIVE', '75')}",
        f"max_active_eco={_gi('SCHEDULED_TASK_MAX_ACTIVE_PER_ECOSYSTEM', '25')}",
        f"max_active_agent={_gi('SCHEDULED_TASK_MAX_ACTIVE_PER_AGENT', '3')}",
    ]
    return "; ".join(parts)


def build_operational_snapshot(
    db: Session,
    *,
    ecosystem_id: int,
    agent_id: int,
) -> str:
    """
    Render a short markdown block with live operational facts for this agent/ecosystem.

    Best-effort: any query failure yields partial or empty output; callers should not gate
    the LLM on this block being non-empty.
    """
    lines: List[str] = ["## Operational snapshot"]

    try:
        from modules.models import Agent, DegradationState, Ecosystem, Task

        eco: Optional[Ecosystem] = (
            db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        )
        agent_row: Optional[Agent] = db.query(Agent).filter(Agent.id == agent_id).first()

        if eco:
            eco_active = bool(getattr(eco, "is_active", True))
            slug = getattr(eco, "slug", "") or f"id:{ecosystem_id}"
            lines.append(
                f"- Ecosystem `{slug}`: "
                f"{'active' if eco_active else 'inactive (ecosystem flagged off — downstream actions may be blocked)'}"
            )
        else:
            lines.append(f"- Ecosystem id `{ecosystem_id}`: not found in DB")

        if agent_row:
            en = bool(getattr(agent_row, "enabled", True))
            lines.append(
                f"- This agent: "
                f"{'enabled' if en else 'disabled (do not assume tools or outbound routing succeed)'}"
            )
        else:
            lines.append(f"- Agent id `{agent_id}`: not found in DB")

        # Active background tasks targeting this agent (queued / running)
        try:
            active_ct = (
                db.query(func.count(Task.id))
                .filter(
                    Task.target_agent_id == agent_id,
                    Task.status.in_(["queued", "running"]),
                )
                .scalar()
                or 0
            )
            if active_ct:
                lines.append(f"- Your tasks in flight (queued/running): {int(active_ct)}")
        except Exception as e:
            logger.debug("operational_snapshot task count skipped: %s", e)

        # Runtime gates (startup / reset)
        try:
            from modules.seeding_gate import is_in_warmup_period, is_seeding_in_progress

            gate_bits: List[str] = []
            if is_seeding_in_progress():
                gate_bits.append("seeding_in_progress")
            if is_in_warmup_period():
                gate_bits.append("warmup_period")
            if gate_bits:
                lines.append(f"- Platform gates: {', '.join(gate_bits)}")
        except Exception as e:
            logger.debug("operational_snapshot seeding gate skipped: %s", e)

        # Declared instance posture (from instance_config.yaml via cache)
        try:
            from modules.conversations.instance_context import get_instance_config_dict

            cfg = get_instance_config_dict() or {}
            inst = cfg.get("instance") or {}
            st = str(inst.get("status") or "").strip().lower()
            if st and st != "active":
                lines.append(f"- Instance declared status: {st} (from instance_config)")
        except Exception as e:
            logger.debug("operational_snapshot instance status skipped: %s", e)

        lines.append(f"- Scheduler env caps: {_scheduler_env_summary()}")

        # Degradation rows relevant to this turn
        try:
            d_rows = (
                db.query(DegradationState)
                .filter(
                    DegradationState.status.notin_(["healthy"]),
                    # recovered_at IS NULL = still active. Without it, recovered
                    # rows with a stale status='degraded' inject phantom
                    # degradation into every agent turn long after recovery.
                    DegradationState.recovered_at.is_(None),
                    or_(
                        and_(
                            DegradationState.scope == "agent",
                            DegradationState.entity_id == agent_id,
                        ),
                        and_(
                            DegradationState.scope == "ecosystem",
                            DegradationState.entity_id == ecosystem_id,
                        ),
                        and_(
                            DegradationState.scope == "platform",
                            DegradationState.entity_id.is_(None),
                        ),
                    ),
                )
                .all()
            )
            if d_rows:
                lines.append("- Degradation (non-healthy):")
                for d in d_rows[:6]:
                    scope = getattr(d, "scope", "?")
                    st = getattr(d, "status", "?")
                    rs = _trunc(getattr(d, "reason", None))
                    extra = f" — {rs}" if rs else ""
                    lines.append(f"  - {scope}: {st}{extra}")
            else:
                lines.append("- Degradation: no active non-healthy rows for you / your ecosystem / platform")
        except Exception as e:
            logger.warning("operational_snapshot degradation query failed: %s", e)

        # Need at least one substantive line besides the header
        if len(lines) <= 1:
            return ""

        return "\n".join(lines).strip()

    except Exception as e:
        logger.warning("build_operational_snapshot failed: %s", e)
        return ""


def conversation_type_is_autonomous(conv_type: Optional[str]) -> bool:
    """Return True if this conversation type should receive the operational snapshot."""
    if not conv_type:
        return False
    return conv_type in {
        "agent-task",
        "journal",
        "agent-agent",
        "workflow",
        "deferred",
        "a2a-task",
    }
