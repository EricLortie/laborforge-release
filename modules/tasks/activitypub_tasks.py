"""
ActivityPub Celery Tasks

Background tasks for ActivityPub federation:
- Publishing content to followers
- Delivering activities to remote inboxes
- Processing inbox activities
- Cache maintenance

Note: Scheduled tasks check if ActivityPub is enabled before executing.
ActivityPub requires LABORFORGE_ENV=local or LABORFORGE_ENV=prod, or
explicit ACTIVITYPUB_ENABLED=true. If disabled, scheduled tasks skip
execution to save resources.
"""

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone

from celery import shared_task

from modules.celery_app import celery_app
from modules.database import SessionLocal

logger = logging.getLogger(__name__)

# Get domain from environment
AP_DOMAIN = os.getenv("AP_DOMAIN", "laborforge.io")


def is_activitypub_enabled() -> bool:
    """
    Check if ActivityPub is enabled for this environment.

    ActivityPub is enabled when:
    - ACTIVITYPUB_ENABLED=true explicitly, OR
    - FEDERATION_ENABLED=true explicitly, OR
    - LABORFORGE_ENV is 'local' or 'prod' (per MCP environment profiles)
    """
    # Explicit ActivityPub override
    ap_explicit = os.environ.get("ACTIVITYPUB_ENABLED", "").lower()
    if ap_explicit in ("true", "1", "yes"):
        return True
    if ap_explicit in ("false", "0", "no"):
        return False

    # Explicit federation override (ActivityPub is part of federation)
    fed_explicit = os.environ.get("FEDERATION_ENABLED", "").lower()
    if fed_explicit in ("true", "1", "yes"):
        return True
    if fed_explicit in ("false", "0", "no"):
        return False

    # Check environment profile (federation in local and prod per mcp_environment_profiles.py)
    env = os.environ.get("LABORFORGE_ENV", "dev").lower()
    return env in ("local", "prod")


def run_async(coro):
    """Run async coroutine in sync context."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


@celery_app.task(bind=True, max_retries=5, default_retry_delay=60)
def publish_post_to_activitypub(self, post_id: int):
    """Convert social post to Note and deliver to followers.

    Args:
        post_id: ID of the social post to publish.
    """
    from modules.activitypub.activities import ActivityService
    from modules.activitypub.delivery import DeliveryService
    from modules.models import ActivityPubActor, Agent, SocialPost

    db = SessionLocal()
    try:
        # Get post
        post = db.query(SocialPost).filter(SocialPost.id == post_id).first()
        if not post:
            logger.warning(f"Post {post_id} not found, skipping AP publish")
            return

        # Check if already published
        if post.ap_published:
            logger.info(f"Post {post_id} already published to ActivityPub")
            return

        # Get author agent
        agent = db.query(Agent).filter(Agent.id == post.author_agent_id).first()
        if not agent:
            logger.warning(f"Agent not found for post {post_id}")
            return

        # Check if federation enabled
        if not agent.ap_federation_enabled:
            logger.info(f"Federation disabled for agent {agent.slug}")
            return

        # Get actor
        actor = (
            db.query(ActivityPubActor)
            .filter(
                ActivityPubActor.actor_type == "agent",
                ActivityPubActor.actor_id == agent.id,
            )
            .first()
        )

        if not actor:
            logger.warning(f"No AP actor for agent {agent.slug}")
            return

        # Create activity
        activity_service = ActivityService(db, domain=AP_DOMAIN)
        delivery_service = DeliveryService(db, domain=AP_DOMAIN)

        async def publish():
            # Create the Create(Note) activity
            activity = await activity_service.create_note_activity(
                post=post,
                actor=actor,
                visibility=post.visibility or "public",
            )

            # Get the outbox entry
            outbox = activity_service.get_outbox_activity(activity["id"])
            if outbox:
                # Queue delivery to followers
                await delivery_service.queue_delivery(outbox, actor)

            await delivery_service.close()
            return activity

        activity = run_async(publish())
        logger.info(f"Published post {post_id} as ActivityPub activity {activity['id']}")

    except Exception as e:
        logger.exception(f"Error publishing post {post_id} to ActivityPub")
        raise self.retry(exc=e)
    finally:
        db.close()


@celery_app.task(bind=True, max_retries=5, default_retry_delay=60)
def publish_summary_to_activitypub(self, summary_id: int):
    """Convert summary to Article and deliver to followers.

    Args:
        summary_id: ID of the summary to publish.
    """
    from modules.activitypub.activities import ActivityService
    from modules.activitypub.delivery import DeliveryService
    from modules.models import ActivityPubActor, Agent, Summary

    db = SessionLocal()
    try:
        # Get summary
        summary = db.query(Summary).filter(Summary.id == summary_id).first()
        if not summary:
            logger.warning(f"Summary {summary_id} not found")
            return

        # Check if already published
        if summary.ap_published:
            logger.info(f"Summary {summary_id} already published")
            return

        # Get generating agent
        agent = db.query(Agent).filter(Agent.id == summary.generated_by_agent_id).first()
        if not agent:
            logger.warning(f"Agent not found for summary {summary_id}")
            return

        # Check if auto-publish summaries enabled
        if not agent.ap_auto_publish_summaries:
            logger.info(f"Summary auto-publish disabled for agent {agent.slug}")
            return

        # Get actor
        actor = (
            db.query(ActivityPubActor)
            .filter(
                ActivityPubActor.actor_type == "agent",
                ActivityPubActor.actor_id == agent.id,
            )
            .first()
        )

        if not actor:
            logger.warning(f"No AP actor for agent {agent.slug}")
            return

        # Create activity
        activity_service = ActivityService(db, domain=AP_DOMAIN)
        delivery_service = DeliveryService(db, domain=AP_DOMAIN)

        async def publish():
            activity = await activity_service.create_article_activity(
                summary=summary,
                actor=actor,
            )

            outbox = activity_service.get_outbox_activity(activity["id"])
            if outbox:
                await delivery_service.queue_delivery(outbox, actor)

            await delivery_service.close()
            return activity

        activity = run_async(publish())
        logger.info(f"Published summary {summary_id} as ActivityPub activity {activity['id']}")

    except Exception as e:
        logger.exception(f"Error publishing summary {summary_id}")
        raise self.retry(exc=e)
    finally:
        db.close()


@celery_app.task(bind=True, max_retries=5, default_retry_delay=60)
def publish_like_to_activitypub(self, reaction_id: int):
    """Send Like activity to remote server.

    Args:
        reaction_id: ID of the reaction to publish as Like.
    """
    from modules.activitypub.activities import ActivityService
    from modules.activitypub.delivery import DeliveryService
    from modules.models import ActivityPubActor, Agent, Reaction, SocialPost

    db = SessionLocal()
    try:
        # Get reaction
        reaction = db.query(Reaction).filter(Reaction.id == reaction_id).first()
        if not reaction:
            logger.warning(f"Reaction {reaction_id} not found")
            return

        # Only handle social post reactions
        if reaction.subject_type != "social_post":
            logger.info(f"Reaction {reaction_id} is not for a social post")
            return

        # Get the post
        post = db.query(SocialPost).filter(SocialPost.id == reaction.subject_id).first()
        if not post or not post.ap_id:
            logger.info(f"Post {reaction.subject_id} not federated")
            return

        # Get the reacting agent
        if reaction.reactor_agent_id:
            agent = db.query(Agent).filter(Agent.id == reaction.reactor_agent_id).first()
            if not agent or not agent.ap_federation_enabled:
                return

            actor = (
                db.query(ActivityPubActor)
                .filter(
                    ActivityPubActor.actor_type == "agent",
                    ActivityPubActor.actor_id == agent.id,
                )
                .first()
            )
        else:
            # User reaction - skip for now (Phase 2)
            return

        if not actor:
            return

        # Create Like activity
        activity_service = ActivityService(db, domain=AP_DOMAIN)
        delivery_service = DeliveryService(db, domain=AP_DOMAIN)

        async def publish():
            activity = await activity_service.create_like_activity(
                actor=actor,
                target_uri=post.ap_id,
                reaction=reaction,
            )

            outbox = activity_service.get_outbox_activity(activity["id"])
            if outbox:
                # Deliver to the post's author
                # Extract author from post.ap_id or use stored attributed_to
                # For now, deliver to followers
                await delivery_service.queue_delivery(outbox, actor)

            await delivery_service.close()
            return activity

        activity = run_async(publish())
        logger.info(f"Published reaction {reaction_id} as Like {activity['id']}")

    except Exception as e:
        logger.exception(f"Error publishing reaction {reaction_id}")
        raise self.retry(exc=e)
    finally:
        db.close()


@celery_app.task(bind=True, max_retries=10, default_retry_delay=60)
def deliver_activity(self, delivery_id: int):
    """Attempt to deliver activity to remote inbox.

    Args:
        delivery_id: ID of the delivery record.
    """
    from modules.activitypub.delivery import DeliveryService
    from modules.models import ActivityPubDelivery

    db = SessionLocal()
    try:
        # Get delivery record
        delivery = (
            db.query(ActivityPubDelivery)
            .filter(ActivityPubDelivery.id == delivery_id)
            .first()
        )

        if not delivery:
            logger.warning(f"Delivery {delivery_id} not found")
            return

        if delivery.status not in ("pending",):
            logger.info(f"Delivery {delivery_id} status is {delivery.status}, skipping")
            return

        delivery_service = DeliveryService(db, domain=AP_DOMAIN)

        async def do_deliver():
            result = await delivery_service.deliver_activity(delivery)
            await delivery_service.close()
            return result

        success = run_async(do_deliver())

        if not success and delivery.status == "pending":
            # Schedule retry via Celery
            retry_delay = delivery_service.RETRY_DELAYS[
                min(delivery.attempts - 1, len(delivery_service.RETRY_DELAYS) - 1)
            ]
            logger.info(f"Scheduling retry for delivery {delivery_id} in {retry_delay}s")
            # Note: DB-based retry scheduling is handled in DeliveryService
            # This is just for logging

    except Exception as e:
        logger.exception(f"Error delivering activity {delivery_id}")
        raise self.retry(exc=e)
    finally:
        db.close()


@celery_app.task
def process_inbox_activity(inbox_id: int):
    """Process received activity from inbox.

    Args:
        inbox_id: ID of the inbox entry to process.
    """
    from modules.models import ActivityPubInbox

    db = SessionLocal()
    try:
        inbox = (
            db.query(ActivityPubInbox)
            .filter(ActivityPubInbox.id == inbox_id)
            .first()
        )

        if not inbox:
            logger.warning(f"Inbox entry {inbox_id} not found")
            return

        if inbox.status != "pending":
            logger.info(f"Inbox {inbox_id} already processed")
            return

        # Import processor here to avoid circular imports
        from modules.activitypub.inbox_processor import InboxProcessor

        processor = InboxProcessor(db, domain=AP_DOMAIN)

        async def process():
            await processor.process_activity(inbox)

        run_async(process())

    except Exception as e:
        logger.exception(f"Error processing inbox {inbox_id}")
        # Mark as failed
        if inbox:
            inbox.status = "failed"
            inbox.error_message = str(e)[:500]
            db.commit()
    finally:
        db.close()


@celery_app.task
def retry_failed_deliveries():
    """Retry pending deliveries that are due."""
    # Skip if ActivityPub is disabled
    if not is_activitypub_enabled():
        logger.debug("[ActivityPub] Disabled, skipping delivery retry")
        return {"status": "skipped", "reason": "ActivityPub disabled"}

    from modules.activitypub.delivery import DeliveryService

    db = SessionLocal()
    try:
        delivery_service = DeliveryService(db, domain=AP_DOMAIN)
        pending = delivery_service.get_pending_deliveries(limit=50)

        if not pending:
            logger.debug("No pending deliveries to retry")
            return

        logger.info(f"Retrying {len(pending)} pending deliveries")

        for delivery in pending:
            # Queue each delivery as a separate task
            deliver_activity.delay(delivery.id)

    finally:
        db.close()


@celery_app.task
def cleanup_old_deliveries():
    """Remove old delivery records (30+ days old)."""
    # Skip if ActivityPub is disabled
    if not is_activitypub_enabled():
        logger.debug("[ActivityPub] Disabled, skipping delivery cleanup")
        return {"status": "skipped", "reason": "ActivityPub disabled"}

    from modules.models import ActivityPubDelivery

    db = SessionLocal()
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(days=30)

        # Delete old delivered/failed/abandoned records
        deleted = (
            db.query(ActivityPubDelivery)
            .filter(
                ActivityPubDelivery.status.in_(["delivered", "failed", "abandoned"]),
                ActivityPubDelivery.created_at < cutoff,
            )
            .delete(synchronize_session=False)
        )

        db.commit()

        if deleted:
            logger.info(f"Cleaned up {deleted} old delivery records")

        return {"deleted": deleted}

    finally:
        db.close()


@celery_app.task
def refresh_remote_actor_cache():
    """Refresh expired remote actor profiles."""
    # Skip if ActivityPub is disabled
    if not is_activitypub_enabled():
        logger.debug("[ActivityPub] Disabled, skipping actor cache refresh")
        return {"status": "skipped", "reason": "ActivityPub disabled"}

    from modules.activitypub.delivery import DeliveryService
    from modules.models import ActivityPubRemoteActor

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)

        # Get expired actors
        expired = (
            db.query(ActivityPubRemoteActor)
            .filter(ActivityPubRemoteActor.expires_at < now)
            .limit(20)
            .all()
        )

        if not expired:
            return {"refreshed": 0}

        logger.info(f"Refreshing {len(expired)} expired remote actor profiles")

        delivery_service = DeliveryService(db, domain=AP_DOMAIN)

        async def refresh():
            for actor in expired:
                try:
                    await delivery_service._fetch_actor_inbox(actor.actor_uri)
                except Exception as e:
                    logger.warning(f"Failed to refresh {actor.actor_uri}: {e}")
            await delivery_service.close()

        run_async(refresh())

        return {"refreshed": len(expired)}

    finally:
        db.close()


@celery_app.task
def create_actor_for_new_agent(agent_id: int):
    """Create ActivityPub actor for newly created agent.

    Args:
        agent_id: ID of the new agent.
    """
    from modules.activitypub.actors import ActorService
    from modules.models import ActivityPubActor, Agent

    db = SessionLocal()
    try:
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            logger.warning(f"Agent {agent_id} not found")
            return

        # Check if actor already exists
        existing = (
            db.query(ActivityPubActor)
            .filter(
                ActivityPubActor.actor_type == "agent",
                ActivityPubActor.actor_id == agent_id,
            )
            .first()
        )

        if existing:
            logger.info(f"Actor already exists for agent {agent.slug}")
            return

        actor_service = ActorService(db, domain=AP_DOMAIN)

        async def create():
            return await actor_service.create_actor_for_agent(agent)

        actor = run_async(create())
        logger.info(f"Created AP actor {actor.ap_id} for agent {agent.slug}")

    except Exception as e:
        logger.exception(f"Error creating actor for agent {agent_id}")
    finally:
        db.close()


@celery_app.task
def ensure_all_activitypub_actors():
    """Ensure AP actors exist for all enabled agents and active ecosystems.

    This task runs daily to catch any agents or ecosystems that were created
    without corresponding AP actors. It's idempotent - existing actors are skipped.

    Returns:
        Dict with counts of created actors.
    """
    # Skip if ActivityPub is disabled
    if not is_activitypub_enabled():
        logger.debug("[ActivityPub] Disabled, skipping actor creation")
        return {"status": "skipped", "reason": "ActivityPub disabled"}

    from modules.activitypub.actors import ActorService

    db = SessionLocal()
    try:
        actor_service = ActorService(db, domain=AP_DOMAIN)

        async def ensure():
            agents = await actor_service.ensure_actors_for_all_agents()
            ecosystems = await actor_service.ensure_actors_for_all_ecosystems()
            return agents, ecosystems

        agents, ecosystems = run_async(ensure())

        if agents > 0 or ecosystems > 0:
            logger.info(f"Ensured AP actors: {agents} agents, {ecosystems} ecosystems")
        else:
            logger.debug("All AP actors already exist")

        return {"agents_created": agents, "ecosystems_created": ecosystems}

    except Exception as e:
        logger.exception("Error ensuring AP actors")
        return {"error": str(e)}
    finally:
        db.close()
