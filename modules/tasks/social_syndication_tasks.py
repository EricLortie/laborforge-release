"""Outbound social-syndication Celery tasks.

Generalizes ``publish_post_to_activitypub``: fan a PUBLIC ``SocialPost`` out to
the ecosystem's connected external accounts (or the subset named in the post's
``syndication_intent``), recording a per-(post, account) ``SocialSyndication``
row so re-runs are idempotent and failures are retryable. Auto-discovered by the
Celery app (``modules/tasks`` package scan).
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict

from modules.celery_app import celery_app
from modules.database import SessionLocal
from modules.database_rls import rls_ecosystem_context

logger = logging.getLogger(__name__)


def _run(coro):
    """Run an async coroutine from the sync Celery task body."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


@celery_app.task(
    name="modules.tasks.social_syndication_tasks.syndicate_post",
    bind=True,
    max_retries=0,
)
def syndicate_post(self, post_id: int) -> Dict[str, Any]:
    """Syndicate a public post to the ecosystem's connected external accounts."""
    from modules.models import (
        SocialPost,
        SocialPublishingAccount,
        SocialSyndication,
    )
    from modules.social_publishing.base import OutboundSocialPost
    from modules.social_publishing.constants import SocialVisibility, SyndicationStatus
    from modules.social_publishing.factory import get_social_publishing_client

    db = SessionLocal()
    stats = {"attempted": 0, "delivered": 0, "failed": 0}
    try:
        post = db.query(SocialPost).filter(SocialPost.id == post_id).first()
        if not post:
            return {"status": "skipped", "reason": "post not found"}
        if (post.visibility or "") != SocialVisibility.PUBLIC:
            return {
                "status": "skipped",
                "reason": f"visibility={post.visibility} (only public posts syndicate)",
            }

        ecosystem_id = int(post.ecosystem_id)
        with rls_ecosystem_context(ecosystem_id):
            # syndication_intent.targets narrows the fan-out; absent = all active
            # accounts (standing auto-syndicate, like agent.ap_auto_publish_posts).
            intent = getattr(post, "syndication_intent", None) or {}
            targets = intent.get("targets") if isinstance(intent, dict) else None

            accounts = (
                db.query(SocialPublishingAccount)
                .filter(
                    SocialPublishingAccount.ecosystem_id == ecosystem_id,
                    SocialPublishingAccount.is_active == True,  # noqa: E712
                )
                .all()
            )
            if targets:
                wanted = set(targets)
                accounts = [a for a in accounts if a.provider_name in wanted]
            if not accounts:
                return {"status": "skipped", "reason": "no connected accounts"}

            title = getattr(post, "title", None)
            body_text = f"{title}\n\n{post.content}" if title else (post.content or "")
            link = getattr(post, "ap_url", None) or getattr(post, "shared_url", None)

            for acct in accounts:
                stats["attempted"] += 1
                syn = (
                    db.query(SocialSyndication)
                    .filter(
                        SocialSyndication.social_post_id == post.id,
                        SocialSyndication.account_id == acct.id,
                    )
                    .first()
                )
                if syn is not None and syn.status == SyndicationStatus.DELIVERED:
                    continue  # idempotent — already delivered
                if syn is None:
                    syn = SocialSyndication(
                        social_post_id=post.id,
                        account_id=acct.id,
                        ecosystem_id=ecosystem_id,
                        target=acct.provider_name,
                        status=SyndicationStatus.PENDING,
                    )
                    db.add(syn)

                syn.attempts = (syn.attempts or 0) + 1
                syn.last_attempt_at = datetime.now(timezone.utc)
                try:
                    client = get_social_publishing_client(
                        acct.provider_name,
                        ecosystem_id,
                        db,
                        agent_id=post.author_agent_id,
                        account_id=acct.id,
                    )
                    out = OutboundSocialPost(
                        text=body_text,
                        link=link,
                        visibility=post.visibility,
                        idempotency_key=f"syn:{post.id}:{acct.id}",
                    )
                    result = _run(client.publish(out))
                    if result.success:
                        syn.status = SyndicationStatus.DELIVERED
                        syn.external_post_id = result.external_post_id
                        syn.external_url = result.external_url
                        syn.error_message = None
                        stats["delivered"] += 1
                    else:
                        syn.status = SyndicationStatus.FAILED
                        syn.error_message = (result.error_message or "")[:1000]
                        stats["failed"] += 1
                except Exception as exc:  # noqa: BLE001
                    syn.status = SyndicationStatus.FAILED
                    syn.error_message = str(exc)[:1000]
                    stats["failed"] += 1
                    logger.warning(
                        "syndicate_post: account %s (%s) failed: %s",
                        acct.id,
                        acct.provider_name,
                        exc,
                    )
                db.commit()

        return {"status": "done", **stats}
    except Exception as exc:  # noqa: BLE001
        logger.exception("syndicate_post failed for post %s", post_id)
        return {"status": "error", "error": str(exc)}
    finally:
        db.close()
