"""
Mem stewardship Celery tasks.

The platform's memory consolidation / decay / prune jobs already run on the
beat schedule (memory_tasks.consolidate_memories, scheduled_tasks.decay_agent_memories,
scheduled_tasks.prune_decayed_memories). This module adds the two pieces those
existing tasks don't cover:

  - **tier_promote_memories** — promote heavily-recalled and high-importance
    memories from `archival` into `working` / `hot` tiers so the recall path
    can weight them. The schema's `tier` column is unused today; this task
    starts using it.

  - **audit_memories** — sample retrieval_metrics + classifier verdict
    distribution + recall histograms per ecosystem and save findings as a
    `memory_audit` institutional memory in that ecosystem. When configured
    (mem.audit.surface_to_admin), surface critical findings to the
    ecosystem's admin agent via send_message.

Both tasks iterate ecosystems serially (never cross-tenant in a single
transaction), respect per-ecosystem `mem.*` cascading config, and attribute
work to the Mem system agent when it exists.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from celery import Task
from sqlalchemy import text as _sql

from modules.celery_app import celery_app
from modules.tasks.base import AdminDatabaseTask

logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------------
# Defaults — overridden per-ecosystem via cascading config under `mem.*`.
# -----------------------------------------------------------------------------

DEFAULTS: Dict[str, Any] = {
    "disabled": False,
    "promote": {
        "tier_enabled": True,
        "hot_recall_threshold": 3,
        "hot_recall_window_days": 30,
        "working_importance_threshold": 0.85,
    },
    "audit": {
        "hit_rate_warning": 0.4,
        "hit_rate_critical": 0.25,
        "window_days": 7,
        "surface_to_admin": False,
    },
}


# -----------------------------------------------------------------------------
# Cascading-config + agent helpers (private to this module).
# -----------------------------------------------------------------------------


def _read_mem_config(db, ecosystem_id: int) -> Dict[str, Any]:
    """
    Read `mem.*` config for an ecosystem with platform defaults underneath.

    Cascading order (handled by CascadingConfigManager.get_setting):
      1. Tenant ecosystem.settings["mem"]
      2. Admin ecosystem.settings["mem"]
      3. Hardcoded DEFAULTS

    Returns a fully-populated dict — safe to nested-index without KeyError.
    """
    from modules.cascading_config import CascadingConfigManager

    manager = CascadingConfigManager(db)
    raw = manager.get_setting(ecosystem_id, "mem", default={}) or {}

    merged: Dict[str, Any] = {
        "disabled": bool(raw.get("disabled", DEFAULTS["disabled"])),
        "promote": dict(DEFAULTS["promote"]),
        "audit": dict(DEFAULTS["audit"]),
    }
    if isinstance(raw.get("promote"), dict):
        merged["promote"].update(raw["promote"])
    if isinstance(raw.get("audit"), dict):
        merged["audit"].update(raw["audit"])
    return merged


def _find_mem_agent(db) -> Optional[int]:
    """
    Return the Mem system agent's id, or None if not seeded yet.

    Mem cascades from the admin ecosystem. We look there first; falling back
    to "any ecosystem with slug=mem" handles edge cases during reset / seed.
    """
    from modules.models import Agent
    from modules.constants import ADMIN_ECOSYSTEM_ID

    agent = (
        db.query(Agent)
        .filter(
            Agent.slug == "mem",
            Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
            Agent.is_platform_agent == True,  # noqa: E712
            Agent.enabled == True,  # noqa: E712
        )
        .first()
    )
    if agent is not None:
        return int(agent.id)

    # Fallback during seed / migration windows.
    agent = (
        db.query(Agent)
        .filter(
            Agent.slug == "mem",
            Agent.is_platform_agent == True,  # noqa: E712
            Agent.enabled == True,  # noqa: E712
        )
        .order_by(Agent.id.asc())
        .first()
    )
    return int(agent.id) if agent else None


def _active_real_ecosystems(db) -> List[Dict[str, Any]]:
    """
    Return active, non-test ecosystems as [{id, name, slug}, ...].

    Skips smoke-test ecosystems (HealTest-*, CostCB-*, FastTenant-*, DefaultTenant-*)
    by name pattern — those are short-lived fixtures and don't benefit from
    stewardship.
    """
    rows = db.execute(
        _sql(
            """
            SELECT id, name, slug
              FROM ecosystems
             WHERE is_active = true
               AND name NOT LIKE 'HealTest-%'
               AND name NOT LIKE 'CostCB-%'
               AND name NOT LIKE 'FastTenant-%'
               AND name NOT LIKE 'DefaultTenant-%'
             ORDER BY id
            """
        )
    ).fetchall()
    return [{"id": int(r.id), "name": r.name, "slug": r.slug} for r in rows]


# -----------------------------------------------------------------------------
# Task 1 — Tier promotion.
# -----------------------------------------------------------------------------


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name="modules.tasks.mem_stewardship_tasks.tier_promote_memories",
    soft_time_limit=300,
    time_limit=600,
    max_retries=1,
)
def tier_promote_memories(self: Task) -> Dict[str, Any]:
    """
    Per-ecosystem tier promotion.

    For each active non-test ecosystem (unless `mem.disabled = true`):
      - Memories with accessed_count ≥ hot_recall_threshold in the last
        hot_recall_window_days → tier='hot'
      - Memories with importance_score ≥ working_importance_threshold
        AND accessed_count > 0 → tier='working' (if not already 'hot')
      - All others left at their current tier (no demotion in v1 — that
        belongs in the prune/decay loop).

    Updates only the `tier` column. Never touches content, importance, or
    valid_to.
    """
    db = self.db
    summary: Dict[str, Any] = {
        "ran_at": datetime.now(timezone.utc).isoformat(),
        "ecosystems_processed": 0,
        "ecosystems_skipped_disabled": 0,
        "promoted_to_hot": 0,
        "promoted_to_working": 0,
        "errors": [],
    }

    for eco in _active_real_ecosystems(db):
        try:
            cfg = _read_mem_config(db, eco["id"])
            if cfg["disabled"]:
                summary["ecosystems_skipped_disabled"] += 1
                logger.info("[MEM] tier_promote skipped %s (mem.disabled)", eco["name"])
                continue
            if not cfg["promote"]["tier_enabled"]:
                continue

            hot_threshold = int(cfg["promote"]["hot_recall_threshold"])
            window_days = int(cfg["promote"]["hot_recall_window_days"])
            working_imp = float(cfg["promote"]["working_importance_threshold"])

            # Hot promotion: heavily-recalled in window.
            hot_result = db.execute(
                _sql(
                    """
                    UPDATE agent_memories
                       SET tier = 'hot', updated_at = NOW()
                     WHERE ecosystem_id = :eco
                       AND valid_to IS NULL
                       AND tier IS DISTINCT FROM 'hot'
                       AND accessed_count >= :n
                       AND last_accessed_at >= NOW() - (:days || ' days')::interval
                    """
                ),
                {"eco": eco["id"], "n": hot_threshold, "days": window_days},
            )
            promoted_hot = int(hot_result.rowcount or 0)

            # Working promotion: high-importance + at-least-one-recall, not already hot.
            working_result = db.execute(
                _sql(
                    """
                    UPDATE agent_memories
                       SET tier = 'working', updated_at = NOW()
                     WHERE ecosystem_id = :eco
                       AND valid_to IS NULL
                       AND tier = 'archival'
                       AND importance_score >= :imp
                       AND accessed_count > 0
                    """
                ),
                {"eco": eco["id"], "imp": working_imp},
            )
            promoted_working = int(working_result.rowcount or 0)

            db.commit()

            summary["ecosystems_processed"] += 1
            summary["promoted_to_hot"] += promoted_hot
            summary["promoted_to_working"] += promoted_working

            logger.info(
                "[MEM] tier_promote %s: hot=+%d working=+%d",
                eco["name"], promoted_hot, promoted_working,
                extra={"category": "mem_stewardship", "ecosystem_id": eco["id"]},
            )

        except Exception as exc:  # noqa: BLE001 — task continues across other ecosystems
            db.rollback()
            err = f"{eco['slug']}: {exc}"
            summary["errors"].append(err)
            logger.warning("[MEM] tier_promote failed for %s: %s", eco["name"], exc)

    return summary


# -----------------------------------------------------------------------------
# Task 2 — Audit reporting.
# -----------------------------------------------------------------------------


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name="modules.tasks.mem_stewardship_tasks.audit_memories",
    soft_time_limit=600,
    time_limit=900,
    max_retries=1,
)
def audit_memories(self: Task) -> Dict[str, Any]:
    """
    Per-ecosystem memory audit.

    For each active non-test ecosystem (unless `mem.disabled`):
      1. Sample retrieval_metrics over `audit.window_days`.
      2. Compute hit rate, write count, classifier-verdict distribution,
         and accessed_count percentiles for active memories.
      3. Persist findings as an institutional memory in the ecosystem under
         category=memory_audit, importance=0.6, attributed to Mem.
      4. When `audit.surface_to_admin` is true and hit_rate < warning, send
         a structured message to the ecosystem's admin agent (best-effort).

    Audit memories are themselves subject to consolidation by the next run —
    keep them short and stable. We use a deterministic content shape so
    successive audits supersede the previous one cleanly.
    """
    db = self.db
    mem_agent_id = _find_mem_agent(db)
    summary: Dict[str, Any] = {
        "ran_at": datetime.now(timezone.utc).isoformat(),
        "mem_agent_id": mem_agent_id,
        "ecosystems_audited": 0,
        "ecosystems_skipped_disabled": 0,
        "warnings_surfaced": 0,
        "errors": [],
    }

    if mem_agent_id is None:
        logger.warning(
            "[MEM] audit_memories: Mem agent not seeded yet — skipping run. "
            "Re-run after `python -m modules.seed_complete_database`."
        )
        summary["errors"].append("mem_agent_not_seeded")
        return summary

    for eco in _active_real_ecosystems(db):
        try:
            cfg = _read_mem_config(db, eco["id"])
            if cfg["disabled"]:
                summary["ecosystems_skipped_disabled"] += 1
                continue

            window_days = int(cfg["audit"]["window_days"])
            warning_threshold = float(cfg["audit"]["hit_rate_warning"])
            critical_threshold = float(cfg["audit"]["hit_rate_critical"])

            # 1. Hit rate over window (best-effort — skip when no metrics rows).
            hit_row = db.execute(
                _sql(
                    """
                    SELECT
                        COUNT(*) AS n,
                        SUM(CASE WHEN is_hit THEN 1 ELSE 0 END) AS hits
                      FROM retrieval_metrics
                     WHERE ecosystem_id = :eco
                       AND created_at > NOW() - (:days || ' days')::interval
                    """
                ),
                {"eco": eco["id"], "days": window_days},
            ).fetchone()
            sample_size = int(hit_row.n or 0) if hit_row else 0
            hits = int(hit_row.hits or 0) if hit_row else 0
            hit_rate = (hits / sample_size) if sample_size else None

            # 2. Memory store shape.
            stats_row = db.execute(
                _sql(
                    """
                    SELECT
                        COUNT(*) AS active,
                        COUNT(*) FILTER (WHERE supersedes_memory_id IS NOT NULL) AS supersedes_used,
                        COUNT(*) FILTER (WHERE COALESCE(jsonb_array_length(contradicts_memory_ids), 0) > 0) AS contradicts_used,
                        COUNT(*) FILTER (WHERE accessed_count > 0) AS ever_recalled,
                        COUNT(*) FILTER (WHERE accessed_count >= 3) AS heavily_recalled,
                        COUNT(*) FILTER (WHERE tier = 'hot') AS tier_hot,
                        COUNT(*) FILTER (WHERE tier = 'working') AS tier_working,
                        COUNT(*) FILTER (WHERE tier = 'archival') AS tier_archival,
                        ROUND(AVG(importance_score)::numeric, 3) AS avg_importance
                      FROM agent_memories
                     WHERE ecosystem_id = :eco
                       AND valid_to IS NULL
                    """
                ),
                {"eco": eco["id"]},
            ).fetchone()

            active = int(stats_row.active or 0) if stats_row else 0
            findings: Dict[str, Any] = {
                "window_days": window_days,
                "hit_rate": round(hit_rate, 4) if hit_rate is not None else None,
                "hit_sample_size": sample_size,
                "active_memories": active,
                "supersedes_used": int(stats_row.supersedes_used or 0) if stats_row else 0,
                "contradicts_used": int(stats_row.contradicts_used or 0) if stats_row else 0,
                "ever_recalled": int(stats_row.ever_recalled or 0) if stats_row else 0,
                "heavily_recalled": int(stats_row.heavily_recalled or 0) if stats_row else 0,
                "tiers": {
                    "hot": int(stats_row.tier_hot or 0) if stats_row else 0,
                    "working": int(stats_row.tier_working or 0) if stats_row else 0,
                    "archival": int(stats_row.tier_archival or 0) if stats_row else 0,
                },
                "avg_importance": float(stats_row.avg_importance) if stats_row and stats_row.avg_importance is not None else None,
            }

            # 3. Persist as institutional memory_audit memory under Mem's identity.
            #    Stable content shape so the write classifier supersedes prior audits.
            content = (
                f"Memory audit ({findings['window_days']}d window): "
                f"hit_rate={_fmt_pct(findings['hit_rate'])} (n={findings['hit_sample_size']}), "
                f"active={findings['active_memories']}, "
                f"recalled={findings['ever_recalled']}/{findings['active_memories']}, "
                f"tiers hot/working/archival={findings['tiers']['hot']}/{findings['tiers']['working']}/{findings['tiers']['archival']}, "
                f"classifier supersedes={findings['supersedes_used']} contradicts={findings['contradicts_used']}."
            )
            _persist_audit_memory(
                db,
                ecosystem_id=eco["id"],
                mem_agent_id=mem_agent_id,
                content=content,
                findings=findings,
            )

            # 4. Surface to admin if configured and hit rate is below warning.
            if (
                cfg["audit"]["surface_to_admin"]
                and hit_rate is not None
                and hit_rate < warning_threshold
            ):
                severity = "critical" if hit_rate < critical_threshold else "warning"
                _surface_to_admin(
                    db,
                    ecosystem_id=eco["id"],
                    mem_agent_id=mem_agent_id,
                    severity=severity,
                    hit_rate=hit_rate,
                    sample_size=sample_size,
                )
                summary["warnings_surfaced"] += 1

            summary["ecosystems_audited"] += 1

        except Exception as exc:  # noqa: BLE001 — continue across ecosystems
            db.rollback()
            err = f"{eco['slug']}: {exc}"
            summary["errors"].append(err)
            logger.warning("[MEM] audit failed for %s: %s", eco["name"], exc)

    return summary


# -----------------------------------------------------------------------------
# Persistence helpers.
# -----------------------------------------------------------------------------


def _fmt_pct(value: Optional[float]) -> str:
    if value is None:
        return "n/a"
    return f"{value * 100:.1f}%"


def _persist_audit_memory(
    db,
    *,
    ecosystem_id: int,
    mem_agent_id: int,
    content: str,
    findings: Dict[str, Any],
) -> None:
    """
    Save the audit as an institutional memory under category=memory_audit.

    Uses the LaborForgeMemoryStore so the write classifier runs — the prior
    audit memory should be detected as a supersession candidate, leaving a
    clean trail of one active audit per ecosystem.
    """
    try:
        from modules.providers.memory import get_memory_provider

        store = get_memory_provider(db, ecosystem_id)
        namespace = (ecosystem_id, "ecosystem", ecosystem_id, "memory_audit")
        import uuid

        store.put(
            namespace,
            str(uuid.uuid4()),
            {
                "text": content,
                "importance": 0.6,
                "saved_at": datetime.now(timezone.utc).isoformat(),
                "findings": findings,
            },
            is_institutional=True,
        )
    except Exception as exc:  # noqa: BLE001 — audit must not break the loop
        logger.warning(
            "[MEM] could not persist audit memory for ecosystem %d: %s",
            ecosystem_id, exc,
        )


def _surface_to_admin(
    db,
    *,
    ecosystem_id: int,
    mem_agent_id: int,
    severity: str,
    hit_rate: float,
    sample_size: int,
) -> None:
    """
    Surface a low-hit-rate finding so it's visible to operators.

    v1: structured warning log carrying mem_audit category + severity. The
    log layer already persists these to LogEntry with ecosystem_id and is
    queryable via the diagnostics MCP.

    Future: route through a real agent-to-agent messaging service when one
    exists. The ecosystem-scoped audit memory persisted by the caller already
    captures the finding for recall; this is just the operator-visible signal.
    """
    logger.warning(
        "[MEM] audit finding surfaced (severity=%s) for ecosystem %d: "
        "hit_rate=%.1f%% over %d retrievals — below warning threshold. "
        "Investigate embedding provider, classifier verdicts, and recent writes.",
        severity, ecosystem_id, hit_rate * 100, sample_size,
        extra={
            "category": "mem_audit",
            "severity": severity,
            "ecosystem_id": ecosystem_id,
            "hit_rate": round(hit_rate, 4),
            "sample_size": sample_size,
            "mem_agent_id": mem_agent_id,
        },
    )
