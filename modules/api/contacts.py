"""Contacts API — link + list a user's verified external channels.

Slice 1 of the contact identity & trust layer
(docs/architecture/EXTERNAL_CONTACT_IDENTITY_AND_TRUST.md): a platform user links
their *own* Telegram via a deep-link nonce. Redemption happens when the user taps
the link and the bot receives ``/start <nonce>`` (handled in
``InboundMessagingService``). Available to any authenticated user (their own
contact), not admin-only.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from modules.api.agents import get_current_ecosystem_id
from modules.api.auth import current_active_user
from modules.database import get_db
from modules.models import CommsProviderInstance, Contact, ContactChannel
from modules.services.contact_service import ContactService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/contacts", tags=["contacts"])


def _active_telegram_instance(db: Session, ecosystem_id: int) -> Optional[CommsProviderInstance]:
    return (
        db.query(CommsProviderInstance)
        .filter(
            CommsProviderInstance.ecosystem_id == ecosystem_id,
            CommsProviderInstance.channel == "telegram",
            CommsProviderInstance.is_active.is_(True),
        )
        .order_by(CommsProviderInstance.created_at.desc())
        .first()
    )


def _bot_username(token: str) -> Optional[str]:
    try:
        resp = httpx.get(f"https://api.telegram.org/bot{token}/getMe", timeout=10)
        data = resp.json()
        if data.get("ok"):
            return (data.get("result") or {}).get("username")
    except Exception:
        logger.warning("getMe failed while building telegram deep link", exc_info=True)
    return None


def _mask_address(channel: str, address: str) -> str:
    if not address:
        return ""
    if channel == "email" and "@" in address:
        name, _, dom = address.partition("@")
        return (name[:2] + "***@" + dom)
    tail = address[-4:]
    return "***" + tail


@router.post("/channels/link/telegram")
async def start_telegram_link(
    user=Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Mint a deep-link nonce for the current user to link their Telegram.

    Returns the ``t.me/<bot>?start=<nonce>`` URL to render as a button/QR. The
    user taps it; the bot receives ``/start <nonce>`` and the inbound dispatcher
    binds their chat_id as a verified channel.
    """
    instance = _active_telegram_instance(db, ecosystem_id)
    if instance is None:
        raise HTTPException(
            status_code=409,
            detail=(
                "No active Telegram channel is configured for this ecosystem. "
                "Add one under Settings -> Messaging first."
            ),
        )
    from modules.services.messaging_provider_runtime import hydrate_messaging_secrets
    token = hydrate_messaging_secrets(
        db,
        ecosystem_id,
        provider_name=str(instance.provider_name),
        secrets_ref=str(instance.secrets_ref or ""),
        config=instance.config,
    ).get("telegram_bot_token")
    username = _bot_username(token) if token else None
    if not username:
        raise HTTPException(status_code=502, detail="Could not resolve the Telegram bot username.")

    svc = ContactService(db, ecosystem_id)
    nonce, verification, contact = svc.start_link(
        user_id=int(user.id),
        channel="telegram",
        display_name=getattr(user, "username", None) or getattr(user, "email", None),
    )
    db.commit()
    return {
        "deep_link": f"https://t.me/{username}?start={nonce}",
        "bot_username": username,
        "expires_at": verification.expires_at.isoformat(),
        "contact_id": contact.id,
    }


@router.get("/channels")
async def list_my_channels(
    user=Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """List the current user's contact channels (for the settings UI)."""
    contact = (
        db.query(Contact)
        .filter(Contact.ecosystem_id == ecosystem_id, Contact.user_id == int(user.id))
        .first()
    )
    if not contact:
        return []
    channels = (
        db.query(ContactChannel)
        .filter(ContactChannel.contact_id == contact.id)
        .order_by(ContactChannel.created_at.desc())
        .all()
    )
    return [
        {
            "id": c.id,
            "channel": c.channel,
            "address_masked": _mask_address(c.channel, c.address),
            "status": c.status,
            "verified_at": c.verified_at.isoformat() if c.verified_at else None,
            "consent_state": c.consent_state,
            "trust_tier": contact.trust_tier,
        }
        for c in channels
    ]
