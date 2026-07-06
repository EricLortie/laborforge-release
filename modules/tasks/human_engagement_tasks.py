"""Human-paced Engagement tasks — the *active patience* beat (P1 slice 3).

A periodic sweep that nudges/escalates engagements that are due, on a
business-day cadence. This is what makes the patient track *patient but not
passive*: a parked engagement doesn't just sit, it gently reminds the human and
— after the reminder budget is spent — escalates once, then goes quiet.

Deliberately **not** gated on LLM health (unlike campaign check-ins): reminding a
human is inference-free, so a nudge must fire even when the model backbone is
down. State + cadence live on the engagement blob (Campaign.settings); see
modules/services/engagement_service.py and
docs/architecture/HUMAN_PACED_ENGAGEMENT_KEYSTONE.md.
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from celery import shared_task
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.services.engagement_service import (
    ENGAGEMENT_SETTINGS_KEY,
    EngagementStatus,
    apply_touch,
    nudge_plan,
)

logger = logging.getLogger(__name__)


@shared_task(name="engagement.process_nudges")
def process_engagement_nudges() -> Dict[str, Any]:
    """Nudge/escalate due engagements (business-day cadence). No LLM gate."""
    return asyncio.run(_process_engagement_nudges_impl())


async def _process_engagement_nudges_impl(now: Optional[datetime] = None) -> Dict[str, Any]:
    from modules.models import Campaign

    now = now or datetime.now(timezone.utc)
    db: Session = SessionLocal()
    try:
        # Campaigns carry no RLS, so one worker session sees every tenant's
        # engagements. Only AWAITING ones can be nudged (resumed/closed are inert).
        rows = (
            db.query(Campaign)
            .filter(
                Campaign.settings[ENGAGEMENT_SETTINGS_KEY]["status"].astext
                == EngagementStatus.AWAITING
            )
            .all()
        )

        nudged = 0
        escalated = 0
        for campaign in rows:
            state = (campaign.settings or {}).get(ENGAGEMENT_SETTINGS_KEY) or {}
            plan = nudge_plan(state, now)
            if plan.action == "none":
                continue

            is_escalation = plan.action == "escalate"
            updated = apply_touch(state, now, escalated=is_escalation)

            # Reassign (not in-place) so SQLAlchemy flushes the JSONB column.
            settings = dict(campaign.settings or {})
            settings[ENGAGEMENT_SETTINGS_KEY] = updated
            campaign.settings = settings
            db.add(campaign)

            await _notify_human(db, campaign, updated, is_escalation)

            if is_escalation:
                escalated += 1
            else:
                nudged += 1

        db.commit()
        if nudged or escalated:
            logger.info(
                "Engagement nudge sweep: %s nudged, %s escalated (scanned %s)",
                nudged, escalated, len(rows),
            )
        return {
            "status": "success",
            "nudged": nudged,
            "escalated": escalated,
            "scanned": len(rows),
        }

    except Exception as e:  # pragma: no cover - defensive
        db.rollback()
        logger.exception("Error in engagement nudge sweep: %s", e)
        raise
    finally:
        db.close()


async def _notify_human(db, campaign, state: Dict[str, Any], escalate: bool) -> None:
    """Re-notify the waiting human. Reuses the engagement's dedupe_key so the
    reminder COLLAPSES onto the original notification rather than spamming a new
    row each time; escalation simply raises the priority."""
    from modules.services.notification_service import NotificationService

    human = state.get("human") or {}
    user_id = human.get("user_id")
    if not user_id:
        return

    ask = state.get("ask") or {}
    ask_title = ask.get("title") or "a decision"
    count = (state.get("nudge") or {}).get("count")

    if escalate:
        title = f"Escalation — still waiting on you: {ask_title}"
        priority = "high"
    else:
        title = f"Still waiting on you: {ask_title}"
        priority = "normal"

    notification_service = NotificationService(db, campaign.ecosystem_id)
    await notification_service.create_notification(
        user_id=user_id,
        agent_id=state.get("opened_by_agent_id"),
        notification_type="engagement_request",
        title=title,
        message=ask.get("summary") or "",
        priority=priority,
        data={
            "engagement_id": campaign.id,
            "kind": "human_decision",
            "nudge_count": count,
            "escalated": escalate,
            "deadline_at": state.get("deadline_at"),
        },
        # Same key the open notification used → updates that row in place.
        dedupe_key=f"engagement:{campaign.id}",
    )
