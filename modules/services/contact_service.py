"""ContactService — the external contact identity & trust layer.

Owns every write to ``contacts`` / ``contact_channels`` / ``contact_verifications``
(the focused-service pattern, like ``OptOutService`` owns ``CommsOptOut``). It is
the only place these rows are mutated, so the verification/trust/consent
invariants live in one spot.

Three jobs:

* **Verify** — mint and redeem deep-link nonces (and, later, OTP codes) that prove
  a party controls a channel address. Secrets are stored hashed.
* **Trust** — derive a 0..3 trust tier from verification + consent + the linked
  user's MFA state, cached on ``Contact.trust_tier``.
* **Gate** — resolve an inbound sender address to a decision the inbound
  dispatcher acts on (verified → agent; unknown → greeting+challenge).

See docs/architecture/EXTERNAL_CONTACT_IDENTITY_AND_TRUST.md.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from modules.models import Contact, ContactChannel, ContactVerification


from modules.base import utc_now as _now


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


@dataclass
class InboundDecision:
    """What the inbound dispatcher should do with a sender."""
    status: str              # "verified" | "unknown" | "blocked"
    trust_tier: int          # 0..3
    channel: Optional[ContactChannel] = None
    contact: Optional[Contact] = None
    # True only the first time we ever see this address — the dispatcher greets
    # + challenges once, then stays quiet for unverified repeats (rate-limit).
    first_contact: bool = False

    @property
    def allow_agent(self) -> bool:
        # Only verified contacts reach the agent (and its tool surface).
        return self.status == "verified"


class ContactService:
    # Trust tiers
    TIER_UNKNOWN = 0
    TIER_SEEN = 1
    TIER_VERIFIED = 2
    TIER_STRONG = 3

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id

    # ------------------------------------------------------------------ trust
    def derive_trust_tier(self, channel: ContactChannel, *, user_has_mfa: bool = False) -> int:
        if channel.status in ("blocked", "revoked"):
            return self.TIER_UNKNOWN
        if channel.status == "verified":
            return self.TIER_STRONG if user_has_mfa else self.TIER_VERIFIED
        if channel.last_seen_at is not None:
            return self.TIER_SEEN
        return self.TIER_UNKNOWN

    def _user_has_mfa(self, user_id: Optional[int]) -> bool:
        if not user_id:
            return False
        try:
            from modules.models import User
            user = self.db.query(User).filter(User.id == user_id).first()
            if not user:
                return False
            # Defensive: schemas differ on the exact MFA flag/column.
            for attr in ("mfa_enabled", "totp_enabled", "mfa_secret", "totp_secret"):
                val = getattr(user, attr, None)
                if val:
                    return True
        except Exception:
            return False
        return False

    def _recompute_contact_trust(self, contact: Contact) -> None:
        has_mfa = self._user_has_mfa(contact.user_id)
        tiers = [self.derive_trust_tier(ch, user_has_mfa=has_mfa) for ch in contact.channels]
        contact.trust_tier = max(tiers) if tiers else self.TIER_UNKNOWN

    # --------------------------------------------------------------- contacts
    def get_or_create_user_contact(self, user_id: int, display_name: Optional[str] = None) -> Contact:
        contact = (
            self.db.query(Contact)
            .filter(Contact.ecosystem_id == self.ecosystem_id, Contact.user_id == user_id)
            .first()
        )
        if contact:
            return contact
        contact = Contact(
            ecosystem_id=self.ecosystem_id,
            user_id=user_id,
            kind="person",
            display_name=display_name,
        )
        self.db.add(contact)
        self.db.flush()
        return contact

    def find_channel(self, channel: str, address: str) -> Optional[ContactChannel]:
        return (
            self.db.query(ContactChannel)
            .filter(
                ContactChannel.ecosystem_id == self.ecosystem_id,
                ContactChannel.channel == channel,
                ContactChannel.address == str(address),
            )
            .first()
        )

    def record_seen(self, channel: str, address: str) -> ContactChannel:
        """Upsert a 'seen' (unverified) channel for an inbound unknown sender.

        Creates a standalone external ``Contact`` (no ``user_id``) if the address
        is brand new. Idempotent; bumps ``last_seen_at``.
        """
        existing = self.find_channel(channel, address)
        if existing:
            existing.last_seen_at = _now()
            self._recompute_contact_trust(existing.contact)
            self.db.flush()
            return existing

        contact = Contact(ecosystem_id=self.ecosystem_id, user_id=None, kind="person")
        self.db.add(contact)
        self.db.flush()
        ch = ContactChannel(
            contact_id=contact.id,
            ecosystem_id=self.ecosystem_id,
            channel=channel,
            address=str(address),
            status="pending",
            last_seen_at=_now(),
        )
        self.db.add(ch)
        self.db.flush()
        contact.trust_tier = self.TIER_SEEN
        self.db.flush()
        return ch

    # ----------------------------------------------------------- verification
    def start_link(
        self,
        *,
        user_id: int,
        channel: str = "telegram",
        purpose: str = "link_telegram",
        method: str = "deep_link_nonce",
        ttl_minutes: int = 15,
        display_name: Optional[str] = None,
    ) -> Tuple[str, ContactVerification, Contact]:
        """Mint a verification challenge for a platform user linking a channel.

        Returns ``(nonce_plaintext, verification, contact)``. The caller embeds the
        nonce in the channel-appropriate artifact (e.g. ``t.me/<bot>?start=<nonce>``)
        and never persists it — only its hash is stored.
        """
        contact = self.get_or_create_user_contact(user_id, display_name=display_name)
        nonce = secrets.token_urlsafe(24)
        verification = ContactVerification(
            ecosystem_id=self.ecosystem_id,
            contact_id=contact.id,
            channel=channel,
            purpose=purpose,
            method=method,
            code_hash=_hash(nonce),
            expires_at=_now() + timedelta(minutes=ttl_minutes),
        )
        self.db.add(verification)
        self.db.flush()
        return nonce, verification, contact

    def redeem_nonce(
        self,
        *,
        channel: str,
        nonce: str,
        address: str,
        consent_source: str = "deep_link",
    ) -> Optional[ContactChannel]:
        """Redeem a deep-link nonce: bind ``address`` to the challenged contact as
        verified, record consent, and consume the challenge.

        Returns the verified ``ContactChannel`` or ``None`` if the nonce is
        unknown/expired/already used.
        """
        code_hash = _hash(nonce)
        verification = (
            self.db.query(ContactVerification)
            .filter(
                ContactVerification.ecosystem_id == self.ecosystem_id,
                ContactVerification.channel == channel,
                ContactVerification.code_hash == code_hash,
                ContactVerification.consumed_at.is_(None),
            )
            .first()
        )
        if not verification:
            return None
        verification.attempts = (verification.attempts or 0) + 1
        if verification.expires_at <= _now():
            self.db.flush()
            return None
        # Constant-time re-check (defence in depth against hash-collision probing).
        if not hmac.compare_digest(verification.code_hash, code_hash):
            self.db.flush()
            return None

        ch = self.find_channel(channel, address)
        if ch is None:
            ch = ContactChannel(
                contact_id=verification.contact_id,
                ecosystem_id=self.ecosystem_id,
                channel=channel,
                address=str(address),
            )
            self.db.add(ch)
        else:
            # Claim a previously-"seen" address (created by inbound) onto the
            # verified contact.
            ch.contact_id = verification.contact_id

        now = _now()
        ch.status = "verified"
        ch.verification_method = verification.method
        ch.verified_at = now
        ch.verified_via = verification.method
        ch.consent_state = "granted"
        ch.consent_at = now
        ch.consent_source = consent_source
        ch.last_seen_at = now
        verification.consumed_at = now
        self.db.flush()

        contact = self.db.query(Contact).filter(Contact.id == verification.contact_id).first()
        if contact:
            self._recompute_contact_trust(contact)
        self.db.flush()
        return ch

    # ------------------------------------------------------------------- gate
    def resolve_inbound(self, channel: str, address: str) -> InboundDecision:
        """Decide what an inbound sender is allowed to do. Side effect: records
        the sender as 'seen' (creating an external contact) so unknowns are
        tracked + rate-limitable. Never invokes the agent itself.
        """
        ch = self.find_channel(channel, address)
        if ch is None:
            ch = self.record_seen(channel, address)
            return InboundDecision(status="unknown", trust_tier=self.TIER_SEEN,
                                   channel=ch, contact=ch.contact, first_contact=True)
        if ch.status == "blocked":
            return InboundDecision(status="blocked", trust_tier=self.TIER_UNKNOWN,
                                   channel=ch, contact=ch.contact)
        ch.last_seen_at = _now()
        has_mfa = self._user_has_mfa(ch.contact.user_id) if ch.contact else False
        tier = self.derive_trust_tier(ch, user_has_mfa=has_mfa)
        self.db.flush()
        if ch.status == "verified":
            return InboundDecision(status="verified", trust_tier=tier,
                                   channel=ch, contact=ch.contact)
        return InboundDecision(status="unknown", trust_tier=tier,
                               channel=ch, contact=ch.contact)
