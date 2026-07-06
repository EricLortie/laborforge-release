"""Recipient-level opt-out registry + STOP keyword detection.

Two responsibilities:

1. **Pre-send check**: ``OptOutService.is_opted_out(...)`` returns True
   if the (ecosystem, channel, recipient) tuple has an active opt-out
   row. Called by ``modules.comms.instrumented_send`` before every send.
2. **Inbound STOP detection**: ``detect_opt_out_keyword(text)`` scans an
   inbound message body for industry-standard opt-out keywords and
   returns the matched keyword. The webhook router upserts an opt-out
   row when a match is found.

UNSUBSCRIBE / START handling is symmetric — UNSTOP / START / YES revoke
the opt-out by setting ``revoked_at`` rather than deleting the row, so
the audit trail is preserved.

Standard keywords come from CTIA's Short Code Monitoring Handbook and
US-RFC 5234-shaped messaging conventions; they're case-insensitive and
must be the only word in the message (matched after stripping).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable, Optional, Tuple

from sqlalchemy.orm import Session

from modules.models import CommsOptOut

logger = logging.getLogger(__name__)


# CTIA-mandated US SMS opt-out keywords. Other channels often honor the
# same set; we use one canonical list across channels.
OPT_OUT_KEYWORDS: frozenset = frozenset({
    "STOP", "STOPALL", "UNSUBSCRIBE", "CANCEL", "END", "QUIT",
})

# CTIA-mandated opt-in / re-subscribe keywords.
OPT_IN_KEYWORDS: frozenset = frozenset({
    "START", "UNSTOP", "YES",
})


@dataclass(frozen=True)
class OptOutDecision:
    """Result of the pre-send opt-out check.

    ``allowed`` is True when the send may proceed. When False, ``reason``
    carries a human-readable explanation suitable for log lines and
    error messages returned to agents.
    """
    allowed: bool
    reason: Optional[str] = None
    matched_keyword: Optional[str] = None


def detect_opt_out_keyword(text: Optional[str]) -> Optional[str]:
    """Return the first opt-out keyword present in ``text``, or None.

    Only matches if the keyword is the *only* word in the message
    (modulo whitespace + punctuation). 'I would like to STOP' does NOT
    trigger; 'STOP' or 'stop.' or '  Stop!  ' does. This matches CTIA
    norms — partial matches create too many false positives.
    """
    if not text:
        return None
    cleaned = re.sub(r"[^\w\s]", " ", text).strip().upper()
    if cleaned in OPT_OUT_KEYWORDS:
        return cleaned
    return None


def detect_opt_in_keyword(text: Optional[str]) -> Optional[str]:
    """Symmetric to detect_opt_out_keyword for the opt-in keyword set."""
    if not text:
        return None
    cleaned = re.sub(r"[^\w\s]", " ", text).strip().upper()
    if cleaned in OPT_IN_KEYWORDS:
        return cleaned
    return None


def normalize_recipient(channel: str, recipient: str) -> str:
    """Canonical form of a recipient address for opt-out lookup.

    Email is lowercased; phone-shaped channels are stripped of
    ``whatsapp:`` / ``tel:`` prefixes and all non-digit characters
    except a leading '+'. Telegram chat_ids are kept as-is.

    The same normalization runs in both the opt-out write path
    (webhook) and the read path (pre-send check) so the unique
    constraint catches duplicates regardless of how the address was
    formatted by the original caller.
    """
    if not recipient:
        return recipient
    r = recipient.strip()
    if channel == "email":
        return r.lower()
    if channel in ("sms", "whatsapp", "rcs", "imessage", "voice", "voice_call_inbound"):
        r = r.replace("whatsapp:", "").replace("tel:", "").strip()
        # Keep leading + then strip everything except digits.
        leading_plus = r.startswith("+")
        digits = re.sub(r"\D", "", r)
        return f"+{digits}" if leading_plus else digits
    return r  # telegram chat_ids, signal numbers (already E.164), etc.


class OptOutService:
    """Tenant-scoped opt-out registry.

    The session is injected per-call so the same service object is safe
    to share across requests. Each method owns whether it commits — the
    pre-send check (read-only) doesn't commit; the webhook write paths
    commit explicitly so a downstream failure doesn't leak the opt-out.
    """

    def __init__(self, db: Session) -> None:
        self.db = db

    # ----- pre-send check (read-only, hot path) ----------------------

    def is_opted_out(
        self, *, ecosystem_id: int, channel: str, recipient: str,
    ) -> bool:
        """True if (ecosystem, channel, recipient) has an active opt-out.

        "Active" = row exists AND ``revoked_at IS NULL``. Revoked rows
        stay in the table for audit but no longer block sends.
        """
        normalized = normalize_recipient(channel, recipient)
        if not normalized:
            return False
        row = (
            self.db.query(CommsOptOut)
            .filter(
                CommsOptOut.ecosystem_id == ecosystem_id,
                CommsOptOut.channel == channel,
                CommsOptOut.recipient_address == normalized,
                CommsOptOut.revoked_at.is_(None),
            )
            .first()
        )
        return row is not None

    def check_send(
        self, *, ecosystem_id: int, channel: str, recipient: str,
    ) -> OptOutDecision:
        """Convenience wrapper returning a typed decision for the wrapper."""
        if self.is_opted_out(
            ecosystem_id=ecosystem_id, channel=channel, recipient=recipient,
        ):
            return OptOutDecision(
                allowed=False,
                reason=(
                    f"recipient has opted out of {channel!r} from this "
                    f"ecosystem (recorded in comms_opt_outs)"
                ),
            )
        return OptOutDecision(allowed=True)

    # ----- write paths (called from inbound webhook router) ----------

    def record_opt_out(
        self,
        *,
        ecosystem_id: int,
        channel: str,
        recipient: str,
        keyword: str,
        source: str = "inbound_keyword",
        inbound_message_id: Optional[str] = None,
    ) -> CommsOptOut:
        """Upsert an active opt-out row.

        If a row already exists (revoked or not), it's resurrected with
        a fresh ``opted_out_at`` and ``revoked_at`` cleared. We never
        delete history; the row is the audit trail.
        """
        normalized = normalize_recipient(channel, recipient)
        existing = (
            self.db.query(CommsOptOut)
            .filter(
                CommsOptOut.ecosystem_id == ecosystem_id,
                CommsOptOut.channel == channel,
                CommsOptOut.recipient_address == normalized,
            )
            .one_or_none()
        )
        now = datetime.now(timezone.utc)
        if existing is not None:
            existing.opted_out_at = now
            existing.revoked_at = None
            existing.revoked_source = None
            existing.source = source
            existing.reason = keyword
            if inbound_message_id:
                existing.inbound_message_id = inbound_message_id
            self.db.flush()
            return existing
        row = CommsOptOut(
            ecosystem_id=ecosystem_id,
            channel=channel,
            recipient_address=normalized,
            opted_out_at=now,
            source=source,
            reason=keyword,
            inbound_message_id=inbound_message_id,
        )
        self.db.add(row)
        self.db.flush()
        return row

    def record_opt_in(
        self,
        *,
        ecosystem_id: int,
        channel: str,
        recipient: str,
        source: str = "inbound_keyword",
    ) -> Optional[CommsOptOut]:
        """Mark an existing opt-out as revoked.

        Returns the row if one was revoked, None if no opt-out existed
        in the first place. We don't create an "opt-in confirmation"
        row in the latter case — the absence of an opt-out is itself
        permission.
        """
        normalized = normalize_recipient(channel, recipient)
        existing = (
            self.db.query(CommsOptOut)
            .filter(
                CommsOptOut.ecosystem_id == ecosystem_id,
                CommsOptOut.channel == channel,
                CommsOptOut.recipient_address == normalized,
                CommsOptOut.revoked_at.is_(None),
            )
            .one_or_none()
        )
        if existing is None:
            return None
        existing.revoked_at = datetime.now(timezone.utc)
        existing.revoked_source = source
        self.db.flush()
        return existing

    # ----- inbound dispatcher ----------------------------------------

    def process_inbound(
        self,
        *,
        ecosystem_id: int,
        channel: str,
        from_address: str,
        body: Optional[str],
        inbound_message_id: Optional[str] = None,
    ) -> Tuple[Optional[str], Optional[str]]:
        """Inspect an inbound message for opt-out / opt-in keywords.

        Returns ``(opt_out_keyword, opt_in_keyword)`` — at most one is
        non-None. The webhook router calls this once per inbound and
        commits if either is set.
        """
        opt_out_kw = detect_opt_out_keyword(body)
        if opt_out_kw:
            self.record_opt_out(
                ecosystem_id=ecosystem_id, channel=channel,
                recipient=from_address, keyword=opt_out_kw,
                inbound_message_id=inbound_message_id,
            )
            logger.info(
                "[OPT_OUT] recorded for %s/%s/%s (keyword=%s)",
                ecosystem_id, channel, normalize_recipient(channel, from_address), opt_out_kw,
            )
            return opt_out_kw, None
        opt_in_kw = detect_opt_in_keyword(body)
        if opt_in_kw:
            revoked = self.record_opt_in(
                ecosystem_id=ecosystem_id, channel=channel,
                recipient=from_address,
            )
            if revoked is not None:
                logger.info(
                    "[OPT_OUT] revoked for %s/%s/%s (keyword=%s)",
                    ecosystem_id, channel,
                    normalize_recipient(channel, from_address),
                    opt_in_kw,
                )
            return None, opt_in_kw
        return None, None
