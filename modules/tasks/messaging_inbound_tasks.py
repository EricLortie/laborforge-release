"""Inbound polling for messaging channels (Telegram).

Webhooks need a public URL Telegram can reach; a self-hosted / local
LaborForge often can't expose one. So inbound for polling-capable channels
(Telegram) is *pulled* via getUpdates on a short beat cadence and fed into the
SAME dispatcher the webhook path uses (``InboundMessagingService``) — agents
answer identically regardless of transport.

Two tasks so the fast fetch never blocks on a slow agent turn:

- ``poll_messaging_inbound`` (beat, ~10s): one getUpdates per enabled Telegram
  provider, enqueue one process task per message, advance the stored offset.
- ``process_inbound_messaging_update``: parse + opt-out + dispatch one update
  (this is where the agent turn runs).

Offset is stored on ``CommsProviderInstance.config['_inbound_offset']`` — the
classic Telegram long-poll cursor (next call passes ``offset = last+1`` which
also ACKs the batch so it isn't redelivered).
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, Optional

import httpx

from modules.celery_app import celery_app
from modules.database import SessionLocal
from modules.database_rls import rls_ecosystem_context
from modules.models import CommsProviderInstance
from modules.services.messaging_provider_runtime import hydrate_messaging_secrets

logger = logging.getLogger(__name__)

_OFFSET_KEY = "_inbound_offset"
_TELEGRAM_API = "https://api.telegram.org"


@celery_app.task(
    name="modules.tasks.messaging_inbound_tasks.poll_messaging_inbound",
    bind=True,
    max_retries=0,
)
def poll_messaging_inbound(self) -> Dict[str, int]:
    """Fetch new inbound updates for every enabled Telegram provider and
    enqueue them for dispatch. Fast — never runs the agent turn itself."""
    db = SessionLocal()
    stats = {"providers": 0, "enqueued": 0}
    try:
        instances = (
            db.query(CommsProviderInstance)
            .filter(
                CommsProviderInstance.channel == "telegram",
                CommsProviderInstance.enabled.is_(True),
            )
            .all()
        )
        for inst in instances:
            stats["providers"] += 1
            cfg = dict(inst.config or {})
            # The bot token lives in the encrypted credential store (with a
            # plaintext-config fallback for un-migrated rows); resolve it
            # rather than reading config directly. ``cfg`` still owns the
            # non-secret ``_inbound_offset`` cursor we advance below.
            token = hydrate_messaging_secrets(
                db,
                int(inst.ecosystem_id),
                provider_name=str(inst.provider_name),
                secrets_ref=str(inst.secrets_ref or ""),
                config=cfg,
            ).get("telegram_bot_token")
            if not token:
                continue
            offset = int(cfg.get(_OFFSET_KEY) or 0)
            try:
                resp = httpx.get(
                    f"{_TELEGRAM_API}/bot{token}/getUpdates",
                    params={
                        "offset": offset,
                        "timeout": 0,
                        "allowed_updates": json.dumps(["message"]),
                    },
                    timeout=20.0,
                )
                data = resp.json()
            except Exception as e:  # network blip — try again next cycle
                logger.warning("[MSG_POLL] getUpdates failed for instance %s: %s", inst.id, e)
                continue
            if not data.get("ok"):
                # 409 = a webhook is set on this bot; polling can't run until
                # it's removed (the create flow calls deleteWebhook to avoid this).
                logger.warning(
                    "[MSG_POLL] getUpdates not ok for instance %s: %s",
                    inst.id, data.get("description"),
                )
                continue
            updates = data.get("result") or []
            if not updates:
                continue
            max_id = offset - 1
            for upd in updates:
                try:
                    uid = int(upd.get("update_id", 0))
                except Exception:
                    continue
                max_id = max(max_id, uid)
                if upd.get("message") or upd.get("edited_message"):
                    process_inbound_messaging_update.delay(
                        int(inst.id), json.dumps(upd), int(inst.ecosystem_id)
                    )
                    stats["enqueued"] += 1
            # ACK the batch so Telegram doesn't redeliver it.
            cfg[_OFFSET_KEY] = max_id + 1
            inst.config = cfg
            db.commit()
        return stats
    finally:
        db.close()


@celery_app.task(
    name="modules.tasks.messaging_inbound_tasks.process_inbound_messaging_update",
    bind=True,
    max_retries=2,
    default_retry_delay=10,
)
def process_inbound_messaging_update(
    self, instance_id: int, update_json: str, ecosystem_id: Optional[int] = None
) -> Dict[str, Any]:
    """Parse one inbound update and route it to the bound agent (slow path —
    runs the agent turn + sends the reply back).

    Runs under ``rls_ecosystem_context`` so the tenant's RLS policies are set
    on every transaction — without it, writes to RLS-protected tables (e.g.
    ``contacts``) fail: unlike the webhook path, this Celery task has no
    request middleware to establish tenant context. ``ecosystem_id`` is passed
    by the poller; if absent (older enqueued task), it's derived from the
    instance first, before the RLS-scoped session opens.
    """
    if ecosystem_id is None:
        probe = SessionLocal()
        try:
            probe_inst = probe.get(CommsProviderInstance, instance_id)
            ecosystem_id = int(probe_inst.ecosystem_id) if probe_inst is not None else None
        finally:
            probe.close()
        if ecosystem_id is None:
            return {"status": "skipped", "reason": "instance missing/disabled"}

    with rls_ecosystem_context(int(ecosystem_id)):
        db = SessionLocal()
        try:
            inst = db.get(CommsProviderInstance, instance_id)
            if inst is None or not bool(inst.enabled):
                return {"status": "skipped", "reason": "instance missing/disabled"}
            return asyncio.run(_handle_update(db, inst, update_json))
        except Exception as exc:  # noqa: BLE001
            logger.exception("[MSG_POLL] process update failed for instance %s", instance_id)
            return {"status": "error", "error": str(exc)}
        finally:
            db.close()


async def _handle_update(db, inst: CommsProviderInstance, update_json: str) -> Dict[str, Any]:
    from modules.comms.compliance import OptOutService
    from modules.messaging_providers import get_messaging_provider
    from modules.services.inbound_messaging_service import InboundMessagingService

    provider = get_messaging_provider(
        name=str(inst.provider_name),
        ecosystem_id=int(inst.ecosystem_id),
        db=db,
        instance_id=int(inst.id),
    )
    inbound = await provider.parse_inbound_webhook(headers={}, body=update_json.encode("utf-8"))
    if inbound is None:
        return {"status": "ignored", "reason": "non-message update"}

    # Opt-out / START detection — parity with the webhook path.
    try:
        opt_out_kw, opt_in_kw = OptOutService(db).process_inbound(
            ecosystem_id=int(inst.ecosystem_id),
            channel=str(provider.channel),
            from_address=inbound.from_address,
            body=inbound.body,
            inbound_message_id=inbound.provider_message_id,
        )
        db.commit()
        if opt_out_kw or opt_in_kw:
            return {"status": "optout", "opt_out": opt_out_kw, "opt_in": opt_in_kw}
    except Exception:
        logger.exception("[MSG_POLL] opt-out check failed")

    result = await InboundMessagingService(
        db=db, ecosystem_id=int(inst.ecosystem_id),
    ).process_inbound(provider_instance=inst, inbound=inbound)
    return {"status": "dispatched", "dispatch": result}
