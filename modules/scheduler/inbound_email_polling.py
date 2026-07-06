"""
Inbound Email Polling Task

Scheduled task that polls IMAP servers for new inbound emails.
Runs periodically to check for unread emails and process them through agents.
"""

import logging
from datetime import datetime, timezone
from modules.database import SessionLocal
from modules.models import EmailProvider
from modules.services.email_provider_runtime import (
    MissingCredentialError,
    build_inbound_runtime_config,
    get_email_provider_instance_for_record,
)
from modules.services.watch_event_dispatcher import WatchEventDispatcher
from modules.services.watch_subscription_service import WatchSubscriptionService

logger = logging.getLogger(__name__)


async def poll_inbound_emails_job(
    ecosystem_id: int | None = None,
    provider_ids: list[int] | None = None,
    bypass_watch_due_check: bool = False,
):
    """
    Poll IMAP-enabled email providers for new emails.

    Default invocation (no arguments) polls every active inbound
    provider, respecting per-watch polling cadence — this is what
    Celery Beat fires every 60 seconds.

    The on-demand path (called from the ``trigger_inbound_poll`` MCP
    tool when an agent is waiting for a magic link / OTP) narrows
    the scan with two optional filters and can override the
    per-watch cadence:

    Args:
        ecosystem_id: When set, only providers in this ecosystem are
            polled. Tenant-scoped on-demand polls should always pass
            this.
        provider_ids: When set, only providers with IDs in this list
            are polled. Lets a caller target a specific account
            without scanning the rest of the ecosystem.
        bypass_watch_due_check: When True, skip the
            ``WatchSubscriptionService.is_watch_due`` gate so a
            user-initiated trigger polls *now* rather than waiting for
            the next scheduled tick. The scheduled Celery path always
            passes False.

    Returns nothing; results are dispatched via WatchEventDispatcher.

    1. Fetches matching email providers with inbound support enabled
    2. For IMAP providers, polls for new unread emails
    3. Processes each email through the InboundEmailService
    4. Updates last_poll_at timestamp
    """
    summary: dict = {
        "providers_scanned": 0,
        "providers_polled": 0,
        "providers_skipped": 0,
        "providers_errored": 0,
        "emails_dispatched": 0,
        "per_provider": [],
    }
    db = SessionLocal()
    try:
        dispatcher = WatchEventDispatcher(db)
        # Get all providers with inbound support, narrowed by the
        # optional filter set.
        query = db.query(EmailProvider).filter(
            EmailProvider.supports_inbound == True,
            EmailProvider.is_active == True,
        )
        if ecosystem_id is not None:
            query = query.filter(EmailProvider.ecosystem_id == ecosystem_id)
        if provider_ids:
            query = query.filter(EmailProvider.id.in_(provider_ids))
        providers = query.all()
        summary["providers_scanned"] = len(providers)
        
        if not providers:
            logger.debug("No inbound email providers configured")
            return
        
        # Process each provider
        for provider_config in providers:
            watch_service = WatchSubscriptionService(db, int(provider_config.ecosystem_id))
            watch = watch_service.ensure_email_provider_watch(provider_config)

            # Activity control gate (ecosystem-wide): skip inbound
            # processing when paused. The gate exists to throttle
            # ambient background work when system health is degraded
            # (LLM providers critical, etc.) — so the scheduled Celery
            # path respects it. On-demand triggers (the same flag that
            # bypasses watch cadence) are explicit foreground intent
            # from an agent waiting on a verification email, so they
            # bypass the throttle the same way.
            if not bypass_watch_due_check:
                try:
                    from modules.activity_control.gates import check_activity_allowed

                    decision = check_activity_allowed(
                        db,
                        ecosystem_id=int(provider_config.ecosystem_id),
                        category="inbound_email",
                        agent_id=None,
                        conversation_id=None,
                    )
                    if not decision.allowed:
                        logger.info(
                            "Skipping inbound email polling for ecosystem %s: activity paused (%s): %s",
                            provider_config.ecosystem_id,
                            decision.scope,
                            decision.reason,
                        )
                        summary["per_provider"].append({
                            "provider_id": int(provider_config.id),
                            "ecosystem_id": int(provider_config.ecosystem_id),
                            "status": "skipped",
                            "skip_reason": (
                                f"activity_control: {decision.scope}: {decision.reason}"
                            ),
                        })
                        continue
                except Exception as e:
                    # Fail open: polling should continue if gate evaluation fails.
                    logger.debug("Activity control gate check failed for inbound email polling: %s", e)

            inbound_config = provider_config.inbound_config
            
            if not inbound_config:
                continue

            if watch.status != "watching":
                summary["per_provider"].append({
                    "provider_id": int(provider_config.id),
                    "ecosystem_id": int(provider_config.ecosystem_id),
                    "status": "skipped",
                    "skip_reason": f"watch.status={watch.status} (need 'watching')",
                })
                continue

            # Scheduled polls (Celery Beat) respect the per-watch
            # cadence so we don't hammer providers; on-demand polls
            # from the MCP tool path bypass this so an agent waiting
            # on a magic link doesn't have to wait for the next tick.
            if not bypass_watch_due_check and not watch_service.is_watch_due(watch):
                summary["per_provider"].append({
                    "provider_id": int(provider_config.id),
                    "ecosystem_id": int(provider_config.ecosystem_id),
                    "status": "skipped",
                    "skip_reason": "watch not due (next_sync_at in future)",
                })
                continue
            
            # Webhook-driven providers are handled by the webhook endpoint instead of polling.
            if inbound_config.get("method") == "webhook":
                continue

            if inbound_config.get("method") == "imap":
                # Hydrate ``secrets_ref`` into the runtime inbound_config
                # so the legacy IMAP code in email_providers/smtp.py sees
                # the actual creds. Rows with plaintext imap_password in
                # JSONB pass through unchanged (backward compatibility).
                try:
                    runtime_inbound_config = build_inbound_runtime_config(
                        db,
                        int(provider_config.ecosystem_id),
                        provider_config,
                    )
                except MissingCredentialError as e:
                    logger.warning(
                        "Skipping IMAP poll for provider %s (ecosystem %s): %s",
                        provider_config.id,
                        provider_config.ecosystem_id,
                        e,
                    )
                    continue

                required = ["imap_host", "imap_username", "imap_password"]
                missing = [k for k in required if not runtime_inbound_config.get(k)]
                if missing:
                    logger.warning(
                        "Skipping IMAP poll for provider %s (ecosystem %s): missing inbound_config fields: %s",
                        provider_config.id,
                        provider_config.ecosystem_id,
                        missing,
                    )
                    continue
            else:
                runtime_inbound_config = inbound_config

            try:
                logger.debug(
                    f"Polling IMAP for ecosystem {provider_config.ecosystem_id}, "
                    f"provider: {provider_config.provider_name}"
                )

                # Get provider instance
                provider = await get_email_provider_instance_for_record(
                    db,
                    int(provider_config.ecosystem_id),
                    provider_config,
                )

                # Check if provider supports inbound
                if not await provider.supports_inbound():
                    logger.warning(
                        f"Provider {provider_config.provider_name} does not support inbound, "
                        f"but supports_inbound flag is set. Skipping."
                    )
                    continue

                # Poll for new emails using the credentials-hydrated config.
                inbound_emails = await provider.poll_inbound_emails(runtime_inbound_config)

                if inbound_emails:
                    logger.info(
                        f"Found {len(inbound_emails)} new email(s) for ecosystem {provider_config.ecosystem_id}"
                    )

                dispatched_count = 0
                for inbound_email in inbound_emails:
                    try:
                        event = watch_service.record_inbound_email_event(
                            watch=watch,
                            provider=provider_config,
                            inbound_email=inbound_email,
                            delivery_mode="poll",
                        )
                        await dispatcher.dispatch_event(event)
                        dispatched_count += 1
                    except Exception as e:
                        logger.error(
                            f"Failed to process inbound email from {inbound_email.from_email}: {e}",
                            exc_info=True
                        )
                        continue

                summary["providers_polled"] += 1
                summary["emails_dispatched"] += dispatched_count
                summary["per_provider"].append({
                    "provider_id": int(provider_config.id),
                    "ecosystem_id": int(provider_config.ecosystem_id),
                    "emails_found": len(inbound_emails),
                    "emails_dispatched": dispatched_count,
                    "status": "polled",
                })
                
                # Update last poll timestamp
                inbound_config["last_poll_at"] = datetime.now(timezone.utc).isoformat()
                provider_config.inbound_config = inbound_config
                watch_service.mark_watch_polled(
                    watch,
                    cursor_state={
                        key: inbound_config[key]
                        for key in ("last_history_id", "delta_link", "last_poll_at")
                        if inbound_config.get(key)
                    },
                    poll_interval_seconds=inbound_config.get("polling_interval"),
                )
                db.commit()
                
            except Exception as e:
                watch_service.mark_watch_polled(
                    watch,
                    poll_interval_seconds=(provider_config.inbound_config or {}).get("polling_interval"),
                    error=str(e),
                )
                db.commit()
                logger.warning(
                    f"IMAP polling failed for provider {provider_config.id} "
                    f"(ecosystem {provider_config.ecosystem_id}): {e}",
                    exc_info=True
                )
                summary["providers_errored"] += 1
                summary["per_provider"].append({
                    "provider_id": int(provider_config.id),
                    "ecosystem_id": int(provider_config.ecosystem_id),
                    "status": "error",
                    "error": str(e),
                })
                continue

    except Exception as e:
        logger.error(f"Critical error in inbound email polling job: {e}", exc_info=True)
        summary["fatal_error"] = str(e)

    finally:
        db.close()

    # The scheduled Celery caller ignores this return; the on-demand
    # MCP tool surfaces it back to the agent.
    summary["providers_skipped"] = (
        summary["providers_scanned"]
        - summary["providers_polled"]
        - summary["providers_errored"]
    )
    return summary


# NOTE: APScheduler registration removed - this task now runs via Celery Beat:
# - email-polling-every-60-seconds (every 60 seconds)
# See modules/celery_app.py beat_schedule for configuration.


__all__ = ["poll_inbound_emails_job"]

