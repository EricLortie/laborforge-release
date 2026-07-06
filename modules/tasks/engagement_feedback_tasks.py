"""
Engagement Feedback Tasks

Celery tasks for evaluating agent social post engagement and
adjusting posting frequency based on feedback.

This implements a feedback loop:
1. Agents create social posts
2. After 24h, we check if posts got engagement (reactions/comments)
3. Agents with consistently low engagement have their posting_frequency_factor reduced
4. Reduced frequency means activity threshold service skips more posts
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, Any

from celery import shared_task
from sqlalchemy import func, Integer

from modules.celery_app import celery_app

logger = logging.getLogger(__name__)


# Configuration
ENGAGEMENT_CHECK_LOOKBACK_HOURS = 48  # Check posts from 24-48 hours ago
MIN_POSTS_FOR_EVALUATION = 3  # Need at least this many posts to evaluate
LOW_ENGAGEMENT_THRESHOLD = 0  # Zero reactions+comments = low engagement
MAX_LOW_ENGAGEMENT_STREAK = 5  # After this many, reduce frequency
FREQUENCY_REDUCTION_FACTOR = 0.5  # Reduce by 50% each time
MIN_FREQUENCY_FACTOR = 0.25  # Never go below 25% of normal rate
RECOVERY_THRESHOLD = 3  # Need this many successful posts to recover


@celery_app.task(
    bind=True,
    name="modules.tasks.engagement_feedback_tasks.evaluate_engagement_feedback",
    max_retries=2,
    soft_time_limit=300,
    time_limit=360,
)
def evaluate_engagement_feedback(self) -> Dict[str, Any]:
    """
    Evaluate engagement on recent agent social posts.

    Runs daily to:
    1. Find posts from 24-48 hours ago (enough time to accumulate engagement)
    2. Check which agents got engagement vs not
    3. Update low_engagement_streak counters
    4. Adjust posting_frequency_factor for agents with consistently low engagement

    Returns:
        Summary of evaluation results
    """
    from modules.database import SessionLocal
    from modules.models import SocialPost, AgentQuota, Agent

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        # Check posts from 24-48 hours ago (enough time for engagement)
        check_start = now - timedelta(hours=ENGAGEMENT_CHECK_LOOKBACK_HOURS)
        check_end = now - timedelta(hours=24)

        # Get posts individually and compute engagement in Python
        # (JSON aggregation in SQL is complex and error-prone)

        posts = db.query(SocialPost).filter(
            SocialPost.author_agent_id.isnot(None),
            SocialPost.created_at >= check_start,
            SocialPost.created_at <= check_end,
        ).all()

        # Group by agent
        agent_posts = {}
        for post in posts:
            agent_id = post.author_agent_id
            if agent_id not in agent_posts:
                agent_posts[agent_id] = []
            agent_posts[agent_id].append(post)

        results = {
            "agents_evaluated": 0,
            "agents_with_engagement": 0,
            "agents_without_engagement": 0,
            "agents_frequency_reduced": 0,
            "agents_frequency_recovered": 0,
            "total_posts_checked": len(posts),
        }

        for agent_id, agent_post_list in agent_posts.items():
            if len(agent_post_list) < MIN_POSTS_FOR_EVALUATION:
                continue

            results["agents_evaluated"] += 1

            # Calculate engagement for this agent's posts
            engaged_posts = 0
            for post in agent_post_list:
                total_reactions = sum((post.reaction_counts or {}).values())
                total_comments = post.comment_count or 0
                if total_reactions + total_comments > LOW_ENGAGEMENT_THRESHOLD:
                    engaged_posts += 1

            engagement_rate = engaged_posts / len(agent_post_list)

            # Get or create agent quota
            quota = db.query(AgentQuota).filter(
                AgentQuota.agent_id == agent_id
            ).first()

            if not quota:
                # No quota record - skip for now
                continue

            # Update engagement tracking
            quota.engagement_check_count = (quota.engagement_check_count or 0) + len(agent_post_list)
            quota.engagement_success_count = (quota.engagement_success_count or 0) + engaged_posts
            quota.last_engagement_check = now

            if engagement_rate > 0:
                # At least some engagement - reset streak if recovering
                results["agents_with_engagement"] += 1

                if quota.low_engagement_streak >= RECOVERY_THRESHOLD:
                    # Agent has been doing well - recover frequency
                    old_factor = float(quota.posting_frequency_factor or 1.0)
                    new_factor = min(1.0, old_factor / FREQUENCY_REDUCTION_FACTOR)
                    quota.posting_frequency_factor = new_factor
                    quota.low_engagement_streak = 0
                    results["agents_frequency_recovered"] += 1
                    logger.info(
                        f"Agent {agent_id} engagement recovered: "
                        f"frequency factor {old_factor:.2f} -> {new_factor:.2f}"
                    )
                else:
                    quota.low_engagement_streak = 0
            else:
                # Zero engagement on all posts
                results["agents_without_engagement"] += 1
                quota.low_engagement_streak = (quota.low_engagement_streak or 0) + 1

                if quota.low_engagement_streak >= MAX_LOW_ENGAGEMENT_STREAK:
                    # Reduce posting frequency
                    old_factor = float(quota.posting_frequency_factor or 1.0)
                    new_factor = max(MIN_FREQUENCY_FACTOR, old_factor * FREQUENCY_REDUCTION_FACTOR)

                    if new_factor < old_factor:
                        quota.posting_frequency_factor = new_factor
                        results["agents_frequency_reduced"] += 1
                        logger.info(
                            f"Agent {agent_id} low engagement streak: "
                            f"frequency factor {old_factor:.2f} -> {new_factor:.2f}"
                        )

        db.commit()

        logger.info(
            f"Engagement feedback evaluation complete: {results['agents_evaluated']} agents, "
            f"{results['agents_frequency_reduced']} reduced, {results['agents_frequency_recovered']} recovered"
        )

        return results

    except Exception as e:
        db.rollback()
        logger.exception(f"Error in engagement feedback evaluation: {e}")
        raise
    finally:
        db.close()


@celery_app.task(
    bind=True,
    name="modules.tasks.engagement_feedback_tasks.reset_daily_engagement_counters",
    max_retries=1,
)
def reset_daily_engagement_counters(self) -> Dict[str, Any]:
    """
    Reset daily engagement counters (if needed).
    Currently just a placeholder - engagement is tracked cumulatively.
    """
    return {"status": "no_reset_needed"}
