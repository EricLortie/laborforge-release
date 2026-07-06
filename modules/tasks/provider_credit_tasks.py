"""Operator pre-exhaustion alerting: LLM provider credit balance + task backlog.

Two gaps the 2026-06 audit surfaced:

1. ``ProviderCreditService.check_all_and_warn`` already polls each provider's
   remaining balance and classifies it low (< $5) / critical (< $1) — but it had
   ZERO callers, so the platform only ever learned about credit exhaustion
   *reactively*, when the circuit tripped at $0 (``_create_or_update_provider_notice``
   with ``error_type='budget'``). This task wires that dead code to a beat so an
   operator gets a SitewideNotice *before* the account hits zero.

2. While the LLM backbone is account-down, scheduled tasks defer (LF-3,
   ``deferred_backbone_down``). LF-3 escalates a *single* chronically-deferred
   task; this adds the aggregate "N tasks are piling up" operator signal.

Both checks are deterministic and free (balance poll + a COUNT) — no LLM
inference — so this runs regardless of backbone health (it is most useful exactly
when the backbone is degraded). Notices are deduped per key and cleared on
recovery, so they never spam.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from modules.celery_app import celery_app

logger = logging.getLogger(__name__)

CREDIT_NOTICE_TYPE = "llm_provider_credit_low"
BACKLOG_NOTICE_TYPE = "task_backlog"

# A scheduled-task backlog this large (deferred for backbone-down) is worth an
# operator notice. Aligns with the autonomy-audit cluster-flag floor.
TASK_BACKLOG_NOTICE_THRESHOLD = 25


def _emit_or_clear_credit_notices(db, summary: Dict[str, Any]) -> int:
    """Create/update a per-provider credit notice for low/critical balances and
    deactivate notices for providers that have recovered. Returns notices touched.
    """
    from modules.models import SitewideNotice

    critical = {c["provider"]: c for c in summary.get("critical", [])}
    warnings = {w["provider"]: w for w in summary.get("warnings", [])}
    flagged = {**warnings, **critical}  # critical wins on key collision
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(hours=2)
    touched = 0

    for provider, info in flagged.items():
        is_critical = provider in critical
        remaining = info.get("remaining_usd")
        severity = "error" if is_critical else "warning"
        title = (
            f"LLM Provider Credits {'Critical' if is_critical else 'Low'}: {provider}"
        )
        amount = f"${remaining:.2f}" if isinstance(remaining, (int, float)) else "unknown"
        message = (
            f"{provider} has {amount} remaining "
            f"({'critical' if is_critical else 'low'} threshold). "
            f"Top up the account before it reaches $0 — at zero, background tasks "
            f"and platform automation using this provider pause until credits return."
        )
        metadata = {"provider": provider, "remaining_usd": remaining,
                    "level": "critical" if is_critical else "low"}

        existing = (
            db.query(SitewideNotice)
            .filter(
                SitewideNotice.notice_type == CREDIT_NOTICE_TYPE,
                SitewideNotice.is_active == True,  # noqa: E712
                SitewideNotice.notice_metadata["provider"].astext == provider,
            )
            .first()
        )
        if existing:
            existing.title = title
            existing.message = message
            existing.severity = severity
            existing.priority = 85 if is_critical else 75
            existing.notice_metadata = metadata
            existing.updated_at = now
            existing.expires_at = expires_at
        else:
            db.add(SitewideNotice(
                ecosystem_id=None,  # platform-wide
                title=title,
                message=message,
                severity=severity,
                priority=85 if is_critical else 75,
                is_dismissable=True,
                is_active=True,
                notice_type=CREDIT_NOTICE_TYPE,
                notice_metadata=metadata,
                expires_at=expires_at,
                action_url="/monitoring",
                action_label="View Status",
            ))
        touched += 1

    # Clear notices for providers that are no longer low/critical (recovered).
    stale = (
        db.query(SitewideNotice)
        .filter(
            SitewideNotice.notice_type == CREDIT_NOTICE_TYPE,
            SitewideNotice.is_active == True,  # noqa: E712
        )
        .all()
    )
    for notice in stale:
        provider = (notice.notice_metadata or {}).get("provider")
        if provider not in flagged:
            notice.is_active = False
            notice.updated_at = now
            touched += 1

    return touched


def _emit_or_clear_backlog_notice(db) -> int:
    """Emit an aggregate notice when many tasks are deferred for backbone-down;
    clear it once the backlog drains. Returns 1 if a notice changed, else 0."""
    from sqlalchemy import func
    from modules.models import SitewideNotice, Task

    backlog = (
        db.query(func.count(Task.id))
        .filter(
            Task.status == "scheduled",
            Task.last_error.like("activity_blocked: deferred%"),
        )
        .scalar()
    ) or 0

    existing = (
        db.query(SitewideNotice)
        .filter(
            SitewideNotice.notice_type == BACKLOG_NOTICE_TYPE,
            SitewideNotice.is_active == True,  # noqa: E712
        )
        .first()
    )
    now = datetime.now(timezone.utc)

    if backlog >= TASK_BACKLOG_NOTICE_THRESHOLD:
        message = (
            f"{backlog} scheduled tasks are deferred waiting for the LLM backbone. "
            f"They resume automatically when provider health recovers; chronically "
            f"deferred tasks escalate via the recovery sweep. This usually means the "
            f"provider account is down or out of credits."
        )
        if existing:
            existing.message = message
            existing.notice_metadata = {"backlog": int(backlog)}
            existing.updated_at = now
            existing.expires_at = now + timedelta(hours=2)
        else:
            db.add(SitewideNotice(
                ecosystem_id=None,
                title="Scheduled-task backlog accumulating",
                message=message,
                severity="warning",
                priority=70,
                is_dismissable=True,
                is_active=True,
                notice_type=BACKLOG_NOTICE_TYPE,
                notice_metadata={"backlog": int(backlog)},
                expires_at=now + timedelta(hours=2),
                action_url="/monitoring",
                action_label="View Status",
            ))
        return 1

    if existing:  # backlog drained -> clear
        existing.is_active = False
        existing.updated_at = now
        return 1
    return 0


def monitor_operator_alerts_sync(db) -> Dict[str, Any]:
    """Poll provider balances + task backlog and reconcile operator notices."""
    from modules.services.provider_credit_service import ProviderCreditService

    summary: Dict[str, Any] = {}
    try:
        service = ProviderCreditService(db)
        summary = asyncio.run(service.check_all_and_warn())
    except Exception as e:  # balance polling is best-effort
        logger.warning("[CREDIT_ALERT] balance poll failed: %s", e)
        summary = {"critical": [], "warnings": [], "providers_checked": 0}

    credit_touched = _emit_or_clear_credit_notices(db, summary)
    backlog_touched = _emit_or_clear_backlog_notice(db)
    db.commit()

    return {
        "providers_checked": summary.get("providers_checked", 0),
        "critical": len(summary.get("critical", [])),
        "low": len(summary.get("warnings", [])),
        "credit_notices_touched": credit_touched,
        "backlog_notice_touched": backlog_touched,
    }


@celery_app.task(
    name="modules.tasks.provider_credit_tasks.monitor_operator_alerts",
    bind=True,
    max_retries=0,
)
def monitor_operator_alerts(self) -> Dict[str, Any]:
    """Beat task: pre-exhaustion credit alert + deferred-task backlog alert.

    Never raises — alerting failures must not break the beat.
    """
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        result = monitor_operator_alerts_sync(db)
        logger.info(
            "[CREDIT_ALERT] checked=%s critical=%s low=%s credit_notices=%s backlog=%s",
            result["providers_checked"], result["critical"], result["low"],
            result["credit_notices_touched"], result["backlog_notice_touched"],
        )
        return result
    except Exception as e:
        logger.exception("[CREDIT_ALERT] outer error: %s", e)
        try:
            db.rollback()
        except Exception:
            pass
        return {"error": str(e)}
    finally:
        db.close()
