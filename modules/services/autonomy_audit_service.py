"""Autonomy / scheduled-task audit service.

A high-value, read-only aggregate snapshot of the scheduled-task backlog plus the
ecosystem's autonomy posture — platform-wide or scoped to one ecosystem. This is
the single source of truth behind the ``audit_scheduled_tasks`` admin MCP tool,
the ``GET /admin/scheduler/tasks/audit`` REST endpoint, and ``lf autonomy audit``.

The platform should *always* be able to answer "what would my agents do if I let
them run right now, and how much of it is slop?" — this service answers that:

* tasks bucketed by ecosystem / type / category / action / agent / cadence,
* what fires next,
* slop signals: duplicate pile-ups, overdue backlog, and failures caused by
  provider degradation (which will retry the moment inference recovers and can
  stampede a freshly-restored key),
* the current autonomy gate (active / paused, and why).

Strictly read-only: it never mutates a row. Remediation is a separate, gated
concern.
"""
from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# Default backlog we audit: the rows that represent *pending* autonomy.
DEFAULT_AUDIT_STATUSES: Tuple[str, ...] = ("scheduled", "paused")

# last_error / error substrings that mean "the task failed only because inference
# was unavailable" — these heal on provider recovery (so they are recoverable
# backlog, not broken work) but will retry en-masse and can drain a fresh key.
_PROVIDER_DEGRADED_MARKERS: Tuple[str, ...] = (
    "activity_blocked",
    "llm backbone",
    "backbone down",
    "backbone_blocked",
    "provider-level",
    "provider unhealthy",
    "circuit breaker is open",
    "circuit_breaker",
    "no llm",
    "temporarily disabled",
    "deferred",
)

# Slop thresholds — a duplicate signature repeated this many times is a pile-up;
# an overdue / provider-degraded cluster this large is worth flagging.
DUP_SIGNATURE_MIN = 5
DUP_HIGH_SEVERITY = 50
CLUSTER_FLAG_MIN = 25
CLUSTER_HIGH_SEVERITY = 200


class AutonomyAuditService:
    """Read-only aggregate snapshot of the scheduled-task backlog + autonomy gate."""

    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------------ public
    def build_snapshot(
        self,
        ecosystem_id: Optional[int] = None,
        statuses: Sequence[str] = DEFAULT_AUDIT_STATUSES,
        sample_limit: int = 12,
    ) -> Dict[str, Any]:
        """Build the autonomy/task snapshot.

        Args:
            ecosystem_id: Scope to one ecosystem; ``None`` = platform-wide.
            statuses: Task statuses to audit (default scheduled + paused).
            sample_limit: How many example rows to include per signal list.
        """
        now = datetime.now(timezone.utc)
        statuses = [s for s in statuses] or list(DEFAULT_AUDIT_STATUSES)
        platform = ecosystem_id is None

        eco_names = self._ecosystem_names()
        agent_names = self._agent_names()

        # Raw fetches are isolated so the aggregation logic unit-tests without a
        # clause-sniffing fake DB (override these in tests).
        status_histogram = self._fetch_status_histogram(ecosystem_id, platform)
        rows = self._fetch_audited_rows(ecosystem_id, statuses, platform)

        by_status: Dict[str, Any] = {}
        for st in statuses:
            st_rows = [t for t in rows if (t.status or "") == st]
            by_status[st] = self._status_block(
                st, st_rows, now, eco_names, agent_names, sample_limit, platform
            )

        slop = self._slop_signals(by_status)

        return {
            "generated_at": now.isoformat(),
            "scope": {
                "ecosystem_id": ecosystem_id,
                "platform_wide": platform,
                "statuses": statuses,
            },
            "autonomy_status": self._autonomy_status(ecosystem_id),
            "convergence": self._convergence_status(ecosystem_id),
            "totals": {
                "all_tasks_in_scope": sum(status_histogram.values()),
                "status_histogram": status_histogram,
                "audited": len(rows),
            },
            "by_status": by_status,
            "slop_signals": slop,
            "recommendations": self._recommendations(slop),
        }

    # --------------------------------------------------------------- raw fetch
    def _fetch_status_histogram(
        self, ecosystem_id: Optional[int], platform: bool
    ) -> Dict[str, int]:
        from modules.models import Task

        q = self.db.query(Task.status, func.count()).group_by(Task.status)
        if not platform:
            q = q.filter(Task.ecosystem_id == ecosystem_id)
        return {str(s): int(c) for s, c in q.all()}

    def _fetch_audited_rows(
        self, ecosystem_id: Optional[int], statuses: Sequence[str], platform: bool
    ) -> List[Any]:
        from modules.models import Task

        q = self.db.query(Task).filter(Task.status.in_(list(statuses)))
        if not platform:
            q = q.filter(Task.ecosystem_id == ecosystem_id)
        return q.all()

    # ------------------------------------------------------------- aggregation
    def _status_block(
        self,
        status: str,
        rows: List[Any],
        now: datetime,
        eco_names: Dict[int, str],
        agent_names: Dict[int, str],
        sample_limit: int,
        platform: bool,
    ) -> Dict[str, Any]:
        n = len(rows)
        block: Dict[str, Any] = {"count": n}
        if not n:
            return block

        by_eco: Counter = Counter()
        by_type: Counter = Counter()
        by_cat: Counter = Counter()
        by_action: Counter = Counter()
        by_agent: Counter = Counter()
        by_prio: Counter = Counter()
        by_creator: Counter = Counter()
        dup_sig: Counter = Counter()
        recurring = oneshot = nocad = 0
        overdue: List[Tuple[Any, float]] = []
        failing: List[Any] = []

        for t in rows:
            by_eco[t.ecosystem_id] += 1
            by_type[t.task_type] += 1
            by_cat[t.task_category] += 1
            by_action[t.action_type] += 1
            by_prio[t.priority] += 1
            by_creator[t.created_by] += 1
            aid = t.target_agent_id or t.created_by_agent_id
            by_agent[aid] += 1

            sched = t.schedule or t.cron_expression
            if sched:
                recurring += 1
            elif t.scheduled_for:
                oneshot += 1
            else:
                nocad += 1

            due = self._aware(t.next_run) or self._aware(t.scheduled_for)
            if status == "scheduled" and due and due < now:
                overdue.append((t, (now - due).total_seconds() / 60.0))
            if self._is_failing(t):
                failing.append(t)

            dup_sig[(t.ecosystem_id, t.action_type, aid, sched)] += 1

        block["by_task_type"] = self._top(by_type)
        block["by_task_category"] = self._top(by_cat)
        block["by_action_type"] = self._top(by_action, 15)
        block["by_priority"] = {str(k): v for k, v in by_prio.items()}
        block["by_agent"] = self._named_top(by_agent, agent_names, 12, agent=True)
        block["by_creator"] = self._top(by_creator, 10)
        block["cadence"] = {"recurring": recurring, "oneshot": oneshot, "none": nocad}
        if platform:
            block["by_ecosystem"] = self._named_top(by_eco, eco_names, 12, agent=False)

        overdue.sort(key=lambda x: -x[1])
        block["overdue"] = {
            "count": len(overdue),
            "worst": [
                self._task_brief(t, eco_names, agent_names, overdue_min=m)
                for t, m in overdue[:sample_limit]
            ],
        }

        provider_degraded = sum(
            1 for t in failing if self._failing_reason(t) == "provider_degraded"
        )
        block["failing"] = {
            "count": len(failing),
            "provider_degraded": provider_degraded,
            "other_error": len(failing) - provider_degraded,
            "by_action": self._top(Counter(t.action_type for t in failing), 10),
            "samples": [
                self._task_brief(t, eco_names, agent_names, error=True)
                for t in sorted(failing, key=lambda x: -(x.total_failures or 0))[:6]
            ],
        }

        dups = sorted(
            ((k, c) for k, c in dup_sig.items() if c > 1), key=lambda x: -x[1]
        )
        block["duplicates"] = {
            "signature_count": len(dups),
            "rows_covered": sum(c for _, c in dups),
            "top": [self._dup_brief(k, c, eco_names, agent_names) for k, c in dups[:15]],
        }

        if status == "scheduled":
            upcoming: List[Tuple[Any, datetime]] = []
            for t in rows:
                due = self._aware(t.next_run) or self._aware(t.scheduled_for)
                if due and due >= now:
                    upcoming.append((t, due))
            upcoming.sort(key=lambda x: x[1])
            block["next_to_fire"] = {
                "future_dated": len(upcoming),
                "soonest": [
                    self._task_brief(
                        t, eco_names, agent_names,
                        due_in_min=(due - now).total_seconds() / 60.0,
                    )
                    for t, due in upcoming[:sample_limit]
                ],
            }
        return block

    # ----------------------------------------------------------- slop synthesis
    def _slop_signals(self, by_status: Dict[str, Any]) -> List[Dict[str, Any]]:
        signals: List[Dict[str, Any]] = []
        sched = by_status.get("scheduled") or {}

        for d in (sched.get("duplicates") or {}).get("top", []):
            if d["count"] >= DUP_SIGNATURE_MIN:
                signals.append({
                    "signal": "duplicate_pileup",
                    "severity": "high" if d["count"] >= DUP_HIGH_SEVERITY else "medium",
                    "action_type": d["action_type"],
                    "agent": d["agent"],
                    "ecosystem": d["ecosystem"],
                    "count": d["count"],
                    "recommendation": (
                        f"{d['count']} near-identical '{d['action_type']}' tasks "
                        f"({d['agent']}, {d['ecosystem']}) — prune to <=1 before resuming"
                    ),
                })

        failing = sched.get("failing") or {}
        degraded = int(failing.get("provider_degraded", 0))
        if degraded >= CLUSTER_FLAG_MIN:
            signals.append({
                "signal": "provider_degraded_backlog",
                "severity": "medium",
                "count": degraded,
                "recommendation": (
                    f"{degraded} scheduled tasks failed only because inference was "
                    f"down — they will retry now that the provider is recovering; "
                    f"dedupe before mass resume to avoid stampeding a fresh key"
                ),
            })

        overdue = int((sched.get("overdue") or {}).get("count", 0))
        if overdue >= CLUSTER_FLAG_MIN:
            signals.append({
                "signal": "overdue_backlog",
                "severity": "high" if overdue >= CLUSTER_HIGH_SEVERITY else "medium",
                "count": overdue,
                "recommendation": (
                    f"{overdue} scheduled tasks are past due — most are stale; "
                    f"audit/prune before a mass resume"
                ),
            })
        return signals

    @staticmethod
    def _recommendations(slop: List[Dict[str, Any]]) -> List[str]:
        if not slop:
            return ["No significant slop detected — backlog looks healthy to resume."]
        order = {"high": 0, "medium": 1, "low": 2}
        return [
            f"[{s['severity']}] {s['recommendation']}"
            for s in sorted(slop, key=lambda s: order.get(s["severity"], 9))
        ]

    # ------------------------------------------------------------------ lookups
    def _autonomy_status(self, ecosystem_id: Optional[int]) -> Dict[str, Any]:
        try:
            from modules.activity_control.control import get_activity_status

            if ecosystem_id is None:
                return get_activity_status(self.db, platform=True)
            return get_activity_status(self.db, ecosystem_id=ecosystem_id)
        except Exception as e:  # noqa: BLE001 — audit must never hard-fail
            logger.warning("autonomy status read failed: %s", e)
            return {"success": False, "error": str(e)}

    def _convergence_status(self, ecosystem_id: Optional[int]) -> Dict[str, Any]:
        """The launch-convergence phase — a SEPARATE gate from autonomy_status.

        While converging (phase != active), a TASK_GUARD defers most scheduled
        work, so a platform can look idle (0 tok/s, growing backlog) with no
        degradation and an *active* autonomy gate. Surfacing the phase here makes
        that invisible gate visible to every audit consumer (CLI, MCP, Console).
        Best-effort: never hard-fails the audit.
        """
        try:
            from modules.launch.convergence_policy import (
                diagnose_vectorization_blocker,
                get_platform_convergence_phase,
                get_ecosystem_convergence_phase,
                _audit_metrics,
            )

            if ecosystem_id is None:
                phase = get_platform_convergence_phase(self.db)
                metrics = _audit_metrics(self.db)
                vectorization = diagnose_vectorization_blocker(self.db)
            else:
                phase = get_ecosystem_convergence_phase(self.db, ecosystem_id)
                metrics = _audit_metrics(self.db, ecosystem_id=ecosystem_id)
                vectorization = diagnose_vectorization_blocker(
                    self.db, ecosystem_id=ecosystem_id
                )
            # phase is None once converged/active; treat that as "active" (done).
            gating = bool(phase) and phase != "active"
            return {
                "phase": phase or "active",
                "gating": gating,
                "vector_pct": metrics.get("vector_pct"),
                "local_mode_active": vectorization.get("local_mode_active"),
                "vectorization_blocked": vectorization.get("blocked"),
                "vectorization_reason": vectorization.get("reason"),
                "embedding_model": vectorization.get("embedding_model"),
            }
        except Exception as e:  # noqa: BLE001
            logger.warning("convergence status read failed: %s", e)
            return {"phase": None, "gating": False, "error": str(e)}

    def _ecosystem_names(self) -> Dict[int, str]:
        from modules.models import Ecosystem

        return {
            i: (nm or f"eco{i}")
            for i, nm in self.db.query(Ecosystem.id, Ecosystem.name).all()
        }

    def _agent_names(self) -> Dict[int, str]:
        from modules.models import Agent

        return {i: nm for i, nm in self.db.query(Agent.id, Agent.name).all()}

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _aware(dt: Optional[datetime]) -> Optional[datetime]:
        if dt is None:
            return None
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt

    @staticmethod
    def _is_failing(t: Any) -> bool:
        return (
            (t.consecutive_failures or 0) > 0
            or (t.total_failures or 0) > 0
            or (t.circuit_breaker_status or "") == "open"
            or bool(t.last_error)
            or bool(getattr(t, "error", None))
        )

    @classmethod
    def _failing_reason(cls, t: Any) -> str:
        msg = f"{t.last_error or ''} {getattr(t, 'error', '') or ''}".lower()
        if any(m in msg for m in _PROVIDER_DEGRADED_MARKERS):
            return "provider_degraded"
        return "error" if msg.strip() else "unknown"

    @staticmethod
    def _top(counter: Counter, n: int = 12) -> List[Dict[str, Any]]:
        return [{"key": str(k), "count": c} for k, c in counter.most_common(n)]

    @staticmethod
    def _named_top(
        counter: Counter, names: Dict[int, str], n: int, agent: bool
    ) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for k, c in counter.most_common(n):
            if k is None:
                label = "—"
            elif agent:
                label = f"{names.get(k, '?')}#{k}"
            else:
                label = f"{names.get(k, '?')} ({k})"
            out.append({"id": k, "label": label, "count": c})
        return out

    def _task_brief(
        self,
        t: Any,
        eco_names: Dict[int, str],
        agent_names: Dict[int, str],
        overdue_min: Optional[float] = None,
        due_in_min: Optional[float] = None,
        error: bool = False,
    ) -> Dict[str, Any]:
        aid = t.target_agent_id or t.created_by_agent_id
        brief: Dict[str, Any] = {
            "task_id": t.task_id,
            "ecosystem": f"{eco_names.get(t.ecosystem_id, '?')} ({t.ecosystem_id})",
            "action_type": t.action_type,
            "task_type": t.task_type,
            "agent": f"{agent_names.get(aid, '?')}#{aid}" if aid else "—",
            "priority": t.priority,
        }
        if overdue_min is not None:
            brief["overdue_days"] = round(overdue_min / 1440.0, 1)
        if due_in_min is not None:
            brief["fires_in_min"] = int(due_in_min)
        if error:
            brief["failures"] = t.total_failures
            brief["circuit"] = t.circuit_breaker_status
            brief["reason"] = self._failing_reason(t)
            brief["last_error"] = str(t.last_error or getattr(t, "error", "") or "")[:160]
        return brief

    @staticmethod
    def _dup_brief(
        key: Tuple[Any, ...], count: int, eco_names: Dict[int, str], agent_names: Dict[int, str]
    ) -> Dict[str, Any]:
        eid, action, aid, sched = key
        return {
            "count": count,
            "ecosystem": f"{eco_names.get(eid, '?')} ({eid})",
            "action_type": action,
            "agent": f"{agent_names.get(aid, '?')}#{aid}" if aid else "—",
            "schedule": sched or "oneshot",
        }


def render_audit_summary(snapshot: Dict[str, Any]) -> str:
    """Compact human/agent-readable markdown digest of a snapshot."""
    scope = snapshot.get("scope", {})
    where = "platform-wide" if scope.get("platform_wide") else f"ecosystem {scope.get('ecosystem_id')}"
    auto = snapshot.get("autonomy_status", {})
    conv = snapshot.get("convergence") or {}
    lines: List[str] = [
        f"**Autonomy/task audit — {where}**",
        f"- Autonomy gate: `{auto.get('mode', '?')}`"
        + (f" (source={auto.get('source')}, blocked={auto.get('blocked')})" if auto.get("mode") != "active" else ""),
    ]
    if conv.get("gating"):
        conv_line = f"- Convergence: phase `{conv.get('phase')}`"
        vp = conv.get("vector_pct")
        if vp is not None:
            conv_line += f", vector {float(vp):.0f}%"
        lines.append(conv_line)
    if conv.get("vectorization_blocked"):
        lines.append(f"- **Vectorization blocked**: {conv.get('vectorization_reason')}")
    totals = snapshot.get("totals", {})
    hist = totals.get("status_histogram", {})
    lines.append(
        f"- Tasks in scope: {totals.get('all_tasks_in_scope', 0)} "
        f"(audited {totals.get('audited', 0)}; "
        + ", ".join(f"{k}={v}" for k, v in sorted(hist.items(), key=lambda x: -x[1])[:6])
        + ")"
    )
    for st, block in (snapshot.get("by_status") or {}).items():
        if not block.get("count"):
            continue
        cad = block.get("cadence", {})
        line = (
            f"- **{st}**: {block['count']} "
            f"(recurring={cad.get('recurring', 0)}, oneshot={cad.get('oneshot', 0)})"
        )
        od = block.get("overdue", {}).get("count")
        fl = block.get("failing", {})
        if od:
            line += f"; overdue={od}"
        if fl.get("count"):
            line += f"; failing={fl['count']} (provider_degraded={fl.get('provider_degraded', 0)})"
        dup = block.get("duplicates", {})
        if dup.get("rows_covered"):
            line += f"; dup_rows={dup['rows_covered']}"
        lines.append(line)
    recs = snapshot.get("recommendations", [])
    if recs:
        lines.append("- Recommendations:")
        lines.extend(f"  - {r}" for r in recs)
    return "\n".join(lines)
