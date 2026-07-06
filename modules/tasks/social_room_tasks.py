"""
Social Room Background Tasks

Celery tasks for event-driven social room operations:
- Process pending social room events
- Create scheduled check-in events
- Clean up old events

This replaces the poll-based execute_active_conversations approach
with an event-driven architecture.

Note: These tasks check for active social rooms before executing.
If no social rooms exist, they skip execution to save resources.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, Any

from modules.celery_app import celery_app
from modules.tasks.base import DatabaseTask
from modules.database import SessionLocal

logger = logging.getLogger(__name__)


# Cache for social rooms existence check (reset every 5 minutes)
_social_rooms_cache = {"exists": None, "checked_at": None}


def has_active_social_rooms(db) -> bool:
    """
    Check if any active social rooms exist in the database.

    Uses a short cache to avoid repeated queries when social rooms aren't used.
    """
    from modules.models import SocialRoom

    now = datetime.now(timezone.utc)

    # Check cache (5 minute TTL)
    if _social_rooms_cache["checked_at"]:
        age = (now - _social_rooms_cache["checked_at"]).total_seconds()
        if age < 300 and _social_rooms_cache["exists"] is not None:
            return _social_rooms_cache["exists"]

    # Query database - just check if any social rooms exist
    # Note: SocialRoom doesn't have is_active column; room status is implicit via conversation
    exists = db.query(SocialRoom).count() > 0

    # Update cache
    _social_rooms_cache["exists"] = exists
    _social_rooms_cache["checked_at"] = now

    return exists


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.social_room_tasks.process_social_events",
    max_retries=2,
    soft_time_limit=300,  # 5 minutes
    time_limit=360,
    queue="default",
)
def process_social_events(
    self,
    max_events: int = 50,
) -> Dict[str, Any]:
    """
    Process pending social room events.

    This is the main task that drives social room engagement.
    It processes events created by message posts, mentions, etc.
    and triggers agent responses.

    Should run frequently (every 30 seconds to 1 minute).

    Args:
        max_events: Maximum events to process per run

    Returns:
        Dict with processing results
    """
    # Skip cheaply when the shared LLM backbone is account-down. This task runs
    # every ~30-60s and triggers agent responses, so without the gate it churns
    # doomed agent calls against an open provider circuit for the whole outage.
    from modules.tasks._llm_gate import skip_if_backbone_down
    _gate = skip_if_backbone_down("SOCIAL_ROOM.process_social_events")
    if _gate is not None:
        return _gate

    from modules.launch.convergence_policy import evaluate_launch_convergence

    conv = evaluate_launch_convergence(self.db, "autonomous")
    if not conv.allowed:
        return {
            "skipped": True,
            "deferred": True,
            "reason": conv.reason,
            "message": conv.message,
            "resume_after_seconds": conv.resume_after_seconds,
        }

    from modules.services.social_room_service import SocialRoomService
    from modules.services.forum_room_engagement_service import ForumRoomEngagementService
    from modules.services.forum_room_outcome_service import ForumRoomOutcomeService
    from modules.models import Conversation, SocialRoom, SocialRoomEvent
    # Per-ecosystem activity-readiness gate: this loop drives ambient agent
    # responses, so skip ecosystems that are provisioning/paused (this task only
    # gated on backbone health before, bypassing the cascading activity gate).
    from modules.activity_control.gates import check_activity_allowed

    db = SessionLocal()

    # Skip if no social rooms exist
    if not has_active_social_rooms(db):
        db.close()
        return {"status": "skipped", "reason": "No active social rooms"}
    result = {
        "events_processed": 0,
        "responses_generated": 0,
        "errors": [],
    }

    try:
        # Check for pending events (across both chat-shape and forum-shape rooms).
        pending_count = db.query(SocialRoomEvent).filter(
            SocialRoomEvent.status == "pending"
        ).count()

        if pending_count == 0:
            logger.debug("No pending social room events to process")
            return result

        logger.info(
            f"Processing up to {min(pending_count, max_events)} of {pending_count} pending social events"
        )

        # ----- Chat-shape events (legacy conversation-backed rooms) -----
        # Discovered by JOIN through Conversation; forum-shape events
        # (conversation_id IS NULL, room_id set instead) don't appear here.
        chat_shape_ecosystem_rows = (
            db.query(Conversation.ecosystem_id)
            .join(SocialRoomEvent, SocialRoomEvent.conversation_id == Conversation.id)
            .filter(SocialRoomEvent.status == "pending")
            .filter(Conversation.ecosystem_id.isnot(None))
            .distinct()
            .all()
        )
        remaining = max_events
        for row in chat_shape_ecosystem_rows:
            if remaining <= 0:
                break
            ecosystem_id = int(row[0] or 1)
            if not check_activity_allowed(db, ecosystem_id=ecosystem_id, category="autonomous_tasks").allowed:
                continue  # tenant provisioning / paused — don't drive ambient agent activity
            service = SocialRoomService(db, ecosystem_id)
            processing_result = asyncio.run(
                service.process_pending_events(max_events=remaining)
            )
            result["events_processed"] += int(processing_result.get("events_processed", 0) or 0)
            result["responses_generated"] += int(processing_result.get("responses_generated", 0) or 0)
            result["errors"].extend(processing_result.get("errors", []) or [])
            remaining = max(0, max_events - result["events_processed"])

        # ----- Forum-shape events -----
        # Discovered by JOIN through SocialRoom; conversation_id is
        # NULL for forum events so the chat-shape path missed them.
        # Event types are namespaced ``room.*`` so the same
        # SocialRoomEvent table cleanly serves both vocabularies (see
        # commit "social_room_events extension forum rooms" for the
        # schema rationale + the CHECK constraint enforcing tenant
        # scope).
        #
        # Two services run side-by-side per forum-shape ecosystem with
        # NON-OVERLAPPING event-type filters so they can't race for
        # the same row:
        #   - Engagement service: room.post.created / thread.opened /
        #     thread.resolved / artifact.proposed (the agent-wake-up
        #     events that drive per-member engagement decisions).
        #   - Outcome service: room.artifact.finalized only (the
        #     downstream-routing event consumed by the institutional
        #     memory writer + future content-pipeline integrations).
        forum_shape_ecosystem_rows = (
            db.query(SocialRoom.owner_ecosystem_id)
            .join(SocialRoomEvent, SocialRoomEvent.room_id == SocialRoom.id)
            .filter(SocialRoomEvent.status == "pending")
            .filter(SocialRoomEvent.event_type.like("room.%"))
            .filter(SocialRoom.owner_ecosystem_id.isnot(None))
            .distinct()
            .all()
        )
        for row in forum_shape_ecosystem_rows:
            if remaining <= 0:
                break
            ecosystem_id = int(row[0] or 1)
            if not check_activity_allowed(db, ecosystem_id=ecosystem_id, category="autonomous_tasks").allowed:
                continue  # tenant provisioning / paused — don't drive ambient agent activity

            # Outcome handler runs FIRST so finalized artifacts route
            # to memory + downstream while their context is still hot
            # (and so the engagement pass doesn't unnecessarily lock
            # the row for processing).
            outcome_service = ForumRoomOutcomeService(db, ecosystem_id)
            outcome_result = outcome_service.process_pending_events(max_events=remaining)
            result["events_processed"] += int(outcome_result.get("events_processed", 0) or 0)
            result["responses_generated"] += int(outcome_result.get("responses_generated", 0) or 0)
            result["errors"].extend(outcome_result.get("errors", []) or [])
            remaining = max(0, max_events - result["events_processed"])
            if remaining <= 0:
                break

            engagement_service = ForumRoomEngagementService(db, ecosystem_id)
            engagement_result = engagement_service.process_pending_events(max_events=remaining)
            result["events_processed"] += int(engagement_result.get("events_processed", 0) or 0)
            result["responses_generated"] += int(engagement_result.get("responses_generated", 0) or 0)
            result["errors"].extend(engagement_result.get("errors", []) or [])
            remaining = max(0, max_events - result["events_processed"])

        logger.info(
            f"Social events processed: {result['events_processed']} events, "
            f"{result['responses_generated']} responses generated"
        )

    except Exception as e:
        logger.error(f"Error processing social events: {e}", exc_info=True)
        result["errors"].append(str(e))
        raise self.retry(exc=e, countdown=30)

    finally:
        # Rollback before close so the underlying connection returns to the
        # pool clean rather than poisoned. Without this, a needs-rollback
        # session (e.g. from a flush failure mid-LLM-call) leaks an
        # invalid-transaction connection back to the pool, and the next
        # task to check it out trips PendingRollbackError instantly.
        # Same shape as the per-task finally in onboarding_tasks.
        try:
            db.rollback()
        except Exception:
            pass
        db.close()

    return result


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.social_room_tasks.create_checkin_events",
    max_retries=1,
    soft_time_limit=60,
    time_limit=90,
    queue="low_priority",
)
def create_checkin_events(self) -> Dict[str, Any]:
    """
    Create scheduled check-in events for agents.

    Checks all social room subscriptions with check-in schedules
    and creates events for those that are due.

    Should run every minute.

    Returns:
        Dict with creation results
    """
    from modules.services.social_room_service import SocialRoomService
    from modules.models import Conversation, SocialRoomSubscription

    db = SessionLocal()

    # Skip if no social rooms exist
    if not has_active_social_rooms(db):
        db.close()
        return {"status": "skipped", "reason": "No active social rooms"}
    result = {
        "events_created": 0,
        "errors": [],
    }

    try:
        ecosystem_rows = (
            db.query(Conversation.ecosystem_id)
            .join(SocialRoomSubscription, SocialRoomSubscription.conversation_id == Conversation.id)
            .filter(
                SocialRoomSubscription.is_active == True,  # noqa: E712
                SocialRoomSubscription.check_in_schedule.isnot(None),
                Conversation.ecosystem_id.isnot(None),
            )
            .distinct()
            .all()
        )
        events_created = 0
        for row in ecosystem_rows:
            service = SocialRoomService(db, ecosystem_id=int(row[0] or 1))
            events_created += int(asyncio.run(service.create_scheduled_checkin_events()) or 0)

        result["events_created"] = events_created

        if events_created > 0:
            db.commit()
            logger.info(f"Created {events_created} scheduled check-in events")

    except Exception as e:
        logger.error(f"Error creating check-in events: {e}", exc_info=True)
        result["errors"].append(str(e))

    finally:
        db.close()

    return result


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.social_room_tasks.prune_stale_subscriptions",
    max_retries=1,
    soft_time_limit=300,
    time_limit=360,
    queue="low_priority",
)
def prune_stale_subscriptions(self) -> Dict[str, Any]:
    """
    Deactivate social room subscriptions whose agent or ecosystem has been
    disabled. These subscriptions linger as inert rows and waste evaluation
    cycles on every incoming event — this task sweeps them offline.

    Conditions for deactivation (any one triggers):
      1. Agent.enabled=False
      2. Agent's ecosystem.is_active=False
      3. Agent row is missing entirely (orphaned subscription)

    We DO NOT deactivate based on decline-streak / inactivity heuristics here
    — those are behavioral signals that a subscriber isn't contributing, but
    they don't mean the subscription is broken. Surface them via telemetry
    and let an operator decide whether to prune.

    Should run daily.
    """
    from modules.models import Agent, Ecosystem, SocialRoomSubscription

    db = SessionLocal()
    result = {
        "deactivated_disabled_agent": 0,
        "deactivated_inactive_ecosystem": 0,
        "deactivated_orphaned": 0,
        "errors": [],
    }

    try:
        # Load all currently-active subscriptions
        active_subs = db.query(SocialRoomSubscription).filter(
            SocialRoomSubscription.is_active == True,  # noqa: E712
        ).all()

        # Preload agent + ecosystem lookups (cheap for reasonable scale)
        agent_ids = {s.agent_id for s in active_subs if s.agent_id is not None}
        if not agent_ids:
            return result

        agents_by_id = {
            a.id: a for a in db.query(Agent).filter(Agent.id.in_(agent_ids)).all()
        }
        ecosystem_ids = {a.ecosystem_id for a in agents_by_id.values() if a.ecosystem_id is not None}
        ecosystems_by_id = {
            e.id: e for e in db.query(Ecosystem).filter(Ecosystem.id.in_(ecosystem_ids)).all()
        }

        now = datetime.now(timezone.utc)
        for sub in active_subs:
            agent = agents_by_id.get(sub.agent_id) if sub.agent_id else None
            reason = None
            if agent is None:
                reason = "deactivated_orphaned"
            elif not getattr(agent, "enabled", True):
                reason = "deactivated_disabled_agent"
            else:
                eco = ecosystems_by_id.get(agent.ecosystem_id) if agent.ecosystem_id else None
                if eco is not None and not getattr(eco, "is_active", True):
                    reason = "deactivated_inactive_ecosystem"

            if reason:
                sub.is_active = False
                sub.updated_at = now
                result[reason] += 1

        total = (
            result["deactivated_disabled_agent"]
            + result["deactivated_inactive_ecosystem"]
            + result["deactivated_orphaned"]
        )
        if total > 0:
            db.commit()
            logger.info(
                "prune_stale_subscriptions: deactivated %d subs "
                "(disabled_agent=%d inactive_eco=%d orphaned=%d)",
                total,
                result["deactivated_disabled_agent"],
                result["deactivated_inactive_ecosystem"],
                result["deactivated_orphaned"],
            )

    except Exception as e:
        logger.error("Error pruning stale subscriptions: %s", e, exc_info=True)
        result["errors"].append(str(e))
        db.rollback()
    finally:
        db.close()

    return result


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.social_room_tasks.cleanup_old_events",
    max_retries=1,
    soft_time_limit=300,
    time_limit=360,
    queue="low_priority",
)
def cleanup_old_events(
    self,
    max_age_hours: int = 168,  # 7 days
) -> Dict[str, Any]:
    """
    Clean up old processed/failed social room events.

    Args:
        max_age_hours: Maximum age in hours before deletion

    Returns:
        Dict with cleanup results
    """
    from modules.models import SocialRoomEvent

    db = SessionLocal()
    result = {
        "deleted": 0,
        "errors": [],
    }

    try:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_hours)

        deleted = db.query(SocialRoomEvent).filter(
            SocialRoomEvent.status.in_(["completed", "failed"]),
            SocialRoomEvent.created_at < cutoff,
        ).delete()

        db.commit()
        result["deleted"] = deleted

        if deleted > 0:
            logger.info(f"Cleaned up {deleted} old social room events")

    except Exception as e:
        logger.error(f"Error cleaning up social events: {e}", exc_info=True)
        result["errors"].append(str(e))
        db.rollback()

    finally:
        db.close()

    return result


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.social_room_tasks.create_stale_events",
    max_retries=1,
    soft_time_limit=60,
    time_limit=90,
    queue="low_priority",
)
def create_stale_events(self) -> Dict[str, Any]:
    """
    Create conversation.stale events for inactive social rooms.

    Checks for social rooms that haven't had activity and creates
    events so facilitator agents can prompt discussion.

    Should run every hour.

    Returns:
        Dict with creation results
    """
    from modules.models import Conversation, SocialRoomEvent

    db = SessionLocal()

    # Skip if no social rooms exist
    if not has_active_social_rooms(db):
        db.close()
        return {"status": "skipped", "reason": "No active social rooms"}
    result = {
        "events_created": 0,
        "rooms_checked": 0,
        "errors": [],
    }

    try:
        now = datetime.now(timezone.utc)

        # Find active social rooms
        social_rooms = db.query(Conversation).filter(
            Conversation.is_social_room == True,
            Conversation.status == "active",
        ).all()

        result["rooms_checked"] = len(social_rooms)

        for room in social_rooms:
            # Get stale threshold from room config (default 24 hours)
            room_config = room.social_room_config or {}
            stale_hours = room_config.get("stale_threshold_hours", 24)

            if stale_hours <= 0:
                continue  # Disabled

            stale_threshold = now - timedelta(hours=stale_hours)

            # Check if room is stale
            last_activity = room.last_activity_at or room.created_at
            if last_activity and last_activity < stale_threshold:
                # Check if we already have a recent stale event
                recent_stale = db.query(SocialRoomEvent).filter(
                    SocialRoomEvent.conversation_id == room.id,
                    SocialRoomEvent.event_type == "conversation.stale",
                    SocialRoomEvent.created_at > stale_threshold,
                ).first()

                if not recent_stale:
                    hours_since = int((now - last_activity).total_seconds() / 3600)

                    stale_event = SocialRoomEvent(
                        conversation_id=room.id,
                        event_type="conversation.stale",
                        payload={
                            "hours_since_activity": hours_since,
                            "last_activity_at": last_activity.isoformat(),
                        },
                        status="pending",
                        created_at=now,
                    )
                    db.add(stale_event)
                    result["events_created"] += 1

        if result["events_created"] > 0:
            db.commit()
            logger.info(f"Created {result['events_created']} stale conversation events")

    except Exception as e:
        logger.error(f"Error creating stale events: {e}", exc_info=True)
        result["errors"].append(str(e))
        db.rollback()

    finally:
        db.close()

    return result
