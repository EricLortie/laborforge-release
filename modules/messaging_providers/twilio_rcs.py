"""RCS Business Messaging via Twilio's Messaging API.

RCS (Rich Communication Services) is the carrier-backed Android default
that's replacing SMS for Android-heavy audiences — it carries rich
cards, suggested replies, read receipts, and the 24-hour-window
constraint that WhatsApp has does NOT apply, which makes RCS a better
fit for transactional + informational sends to Android users.

Twilio's RCS API is exposed through the same Messages endpoint as SMS
+ WhatsApp; the difference is the ``MessagingServiceSid`` (which Twilio
ties to your registered RCS-enabled sender) and the ``rcs:`` From-prefix
convention. Auth + signature verification are identical to the WhatsApp
provider.

Apple iMessage (via BCSP partner) is a separate provider — RCS does
NOT bridge to iOS; messages to iPhones from an RCS-only configuration
fall back to SMS. Tenants who want iMessage need the iMessage provider
once Apple BCSP partner approval lands.

What this provider supports today:
  - Plain-text RCS sends with delivery + read receipts.
  - URL-based media (images / video / documents up to Twilio's RCS
    limits — currently ~100 MB).
  - Inbound webhook parsing (signature-verified by the wrapper).

What's deliberately not in v1 (declared as `missing` in YAML):
  - Suggested-reply chips and rich-card carousels (RCS's killer
    features). The Twilio Content API supports them; wiring needs the
    same template-approval pattern the WhatsApp provider uses, and
    that pattern isn't fully shipped yet.
  - SMS-fallback when the recipient's carrier doesn't support RCS.
    Twilio handles fallback automatically when the Messaging Service
    has SMS sending enabled too — but our provider doesn't currently
    distinguish the resulting send-mode (SMS-fallback vs native RCS),
    which means the agent can't tell whether their rich content
    survived.
"""

from __future__ import annotations

import base64
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Set
from urllib.parse import parse_qs

import httpx

from modules.comms.validation import ProviderHealthStatus
from modules.messaging_providers.base import (
    BaseMessagingProvider,
    InboundMessage,
    MediaAttachment,
    MessageChannel,
    SendResult,
    TemplateSpec,
)
from modules.messaging_providers.factory import MessagingProviderFactory

logger = logging.getLogger(__name__)


_TWILIO_BASE_URL = "https://api.twilio.com/2010-04-01"
_HTTP_TIMEOUT = 15.0


# Twilio error codes specific to RCS (subset; full list:
# https://www.twilio.com/docs/api/errors). Permanent here means
# "don't retry — the recipient or config is the problem".
_PERMANENT_TWILIO_RCS_CODES = {
    21211,  # invalid 'To' phone number
    21408,  # permission to send to this number
    21610,  # message body required
    21614,  # 'To' is not a mobile number
    21617,  # message exceeds max length
    63003,  # channel not supported by recipient (carrier-side)
    63007,  # phone number not registered with the messaging service
    63017,  # invalid template
    63018,  # template not approved
    63031,  # RCS-specific: rich content rejected by recipient device
}


class TwilioRCSProvider(BaseMessagingProvider):
    """RCS Business Messaging via Twilio.

    Auth model is identical to the WhatsApp provider — same Twilio
    account_sid + auth_token. Tenants who already have Twilio
    configured for SMS or WhatsApp can enable RCS by:
      1. Registering an RCS-capable sender with Twilio's RCS
         onboarding flow (handled outside the platform).
      2. Putting the Messaging Service SID in
         ``CommsProviderInstance.config.twilio_messaging_service_sid``.
      3. Setting ``CommsProviderInstance.enabled = True``.
    """

    name = "twilio_rcs"
    channel = MessageChannel.RCS.value

    def __init__(self, *, ecosystem_id: int, config: Dict[str, Any]) -> None:
        super().__init__(ecosystem_id=ecosystem_id, config=config)
        self._account_sid: str = str(config.get("twilio_account_sid") or "")
        self._auth_token: str = str(config.get("twilio_auth_token") or "")
        # The MessagingService Sid is RCS's analog to "from address" —
        # Twilio routes to the registered RCS sender behind it.
        self._messaging_service_sid: str = str(
            config.get("twilio_messaging_service_sid") or ""
        )
        self._webhook_url: Optional[str] = config.get("webhook_url")

    # ----- required interface ---------------------------------------------

    def required_secrets(self) -> List[str]:
        return [
            "twilio_account_sid",
            "twilio_auth_token",
            "twilio_messaging_service_sid",
        ]

    def supported_capabilities(self) -> Set[str]:
        # Templates intentionally NOT in v1 — see module docstring.
        return {
            "messaging.send",
            "messaging.send_media",
            "messaging.receive_webhook",
            "messaging.delivery_receipts",
        }

    async def send_message(
        self,
        *,
        to: str,
        body: Optional[str],
        idempotency_key: str,
        media: Optional[List[MediaAttachment]] = None,
        template: Optional[TemplateSpec] = None,
        in_reply_to: Optional[str] = None,
    ) -> SendResult:
        if template is not None:
            return SendResult(
                success=False,
                error_message=(
                    "RCS template / rich-card sends are not yet supported in "
                    "this provider; see twilio_rcs.py module docstring"
                ),
                error_kind="permanent",
            )
        if not body and not media:
            return SendResult(
                success=False,
                error_message="send_message requires body or media",
                error_kind="permanent",
            )

        params: Dict[str, Any] = {
            "MessagingServiceSid": self._messaging_service_sid,
            "To": to,  # E.164 — Twilio resolves to the RCS sender for the
                       # carrier; SMS fallback handled by Twilio if the
                       # Messaging Service has SMS sending enabled.
        }
        if body:
            params["Body"] = body

        if media:
            url_attachments = [m.url for m in media if m.url]
            if not url_attachments:
                return SendResult(
                    success=False,
                    error_message=(
                        "Twilio RCS requires media URLs; uploading raw "
                        "bytes is not supported on this provider"
                    ),
                    error_kind="permanent",
                )
            for idx, url in enumerate(url_attachments[:10]):
                key = f"MediaUrl{idx if idx > 0 else ''}".rstrip()
                params[key] = url

        if self._webhook_url:
            params["StatusCallback"] = self._webhook_url

        url = f"{_TWILIO_BASE_URL}/Accounts/{self._account_sid}/Messages.json"
        try:
            async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
                resp = await client.post(
                    url,
                    headers=self._auth_headers(),
                    data=params,
                )
        except httpx.RequestError as exc:
            return SendResult(
                success=False,
                error_message=f"network error contacting Twilio: {exc}",
                error_kind="transient",
            )

        return self._parse_send_response(resp)

    async def health_check(self) -> ProviderHealthStatus:
        """Probe the Twilio Account endpoint + verify the Messaging
        Service Sid resolves. Two checks because a valid account_sid
        without a registered RCS sender silently no-ops sends (Twilio
        accepts the message but the carrier rejects it)."""
        if not (self._account_sid and self._auth_token and self._messaging_service_sid):
            return ProviderHealthStatus.misconfigured(
                declared=self.supported_capabilities(),
                reason="missing account_sid / auth_token / messaging_service_sid",
            )

        t_start = datetime.now(timezone.utc)
        try:
            async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
                acct_resp = await client.get(
                    f"{_TWILIO_BASE_URL}/Accounts/{self._account_sid}.json",
                    headers=self._auth_headers(),
                )
                if acct_resp.status_code in (401, 403):
                    return ProviderHealthStatus.misconfigured(
                        declared=self.supported_capabilities(),
                        reason=f"Twilio rejected credentials: HTTP {acct_resp.status_code}",
                    )
                if acct_resp.status_code != 200:
                    return ProviderHealthStatus.unreachable(
                        declared=self.supported_capabilities(),
                        reason=f"Twilio account probe returned HTTP {acct_resp.status_code}",
                    )

                # Messaging Service probe — RCS-specific. The Messaging
                # Services API is at messaging.twilio.com (not api.twilio.com),
                # so a separate base URL.
                ms_url = (
                    f"https://messaging.twilio.com/v1/Services/"
                    f"{self._messaging_service_sid}"
                )
                ms_resp = await client.get(ms_url, headers=self._auth_headers())
        except httpx.RequestError as exc:
            return ProviderHealthStatus.unreachable(
                declared=self.supported_capabilities(),
                reason=f"network error: {exc}",
            )

        latency_ms = (datetime.now(timezone.utc) - t_start).total_seconds() * 1000.0

        if ms_resp.status_code == 404:
            return ProviderHealthStatus.misconfigured(
                declared=self.supported_capabilities(),
                reason=(
                    f"Messaging Service Sid {self._messaging_service_sid!r} "
                    f"not found — verify it's registered with Twilio + has "
                    f"RCS sending enabled"
                ),
            )
        if ms_resp.status_code != 200:
            return ProviderHealthStatus.unreachable(
                declared=self.supported_capabilities(),
                reason=f"Messaging Service probe returned HTTP {ms_resp.status_code}",
            )

        return ProviderHealthStatus.healthy(
            declared=self.supported_capabilities(),
            latency_ms=latency_ms,
        )

    # ----- inbound webhook -----------------------------------------------

    def supports_signed_webhooks(self) -> bool:
        return True

    def validate_webhook_signature(
        self, *, url: str, headers: Mapping[str, str], body: bytes,
    ) -> bool:
        """Twilio signs RCS webhooks with the same algorithm as SMS +
        WhatsApp — see twilio_whatsapp.py for the implementation rationale.

        Algorithm: HMAC-SHA1 of (URL + sorted-key-then-value concat)
        keyed on auth_token; base64 result compared to X-Twilio-Signature.
        """
        import hashlib
        import hmac

        signature = (
            headers.get("X-Twilio-Signature")
            or headers.get("x-twilio-signature")
            or ""
        )
        if not signature or not self._auth_token:
            return False

        try:
            decoded = body.decode("utf-8") if isinstance(body, (bytes, bytearray)) else str(body)
        except UnicodeDecodeError:
            decoded = body.decode("utf-8", errors="replace")
        params = {k: v[0] for k, v in parse_qs(decoded).items() if v}

        signed_string = url + "".join(
            f"{k}{params[k]}" for k in sorted(params.keys())
        )
        digest = hmac.new(
            self._auth_token.encode("utf-8"),
            signed_string.encode("utf-8"),
            hashlib.sha1,
        ).digest()
        expected = base64.b64encode(digest).decode("utf-8")
        return hmac.compare_digest(expected, signature)

    async def parse_inbound_webhook(
        self, *, headers: Mapping[str, str], body: bytes
    ) -> Optional[InboundMessage]:
        """Twilio RCS inbound is the same form-encoded webhook as SMS +
        WhatsApp. Same parser shape applies."""
        try:
            decoded = body.decode("utf-8") if isinstance(body, (bytes, bytearray)) else str(body)
        except UnicodeDecodeError:
            decoded = body.decode("utf-8", errors="replace")
        parsed = {k: v[0] for k, v in parse_qs(decoded).items() if v}

        media: List[MediaAttachment] = []
        try:
            n_media = int(parsed.get("NumMedia", "0") or "0")
        except ValueError:
            n_media = 0
        for i in range(n_media):
            media_url = parsed.get(f"MediaUrl{i}")
            if not media_url:
                continue
            media.append(
                MediaAttachment(
                    kind=_kind_from_mime(parsed.get(f"MediaContentType{i}", "")),
                    mime_type=parsed.get(f"MediaContentType{i}", "application/octet-stream"),
                    url=media_url,
                )
            )
        return InboundMessage(
            provider_name=self.name,
            channel=self.channel,
            from_address=parsed.get("From", ""),
            to_address=parsed.get("To"),
            body=parsed.get("Body"),
            media=media,
            provider_message_id=parsed.get("MessageSid"),
            raw=parsed,
        )

    # ----- internals ------------------------------------------------------

    def _auth_headers(self) -> Dict[str, str]:
        token = base64.b64encode(
            f"{self._account_sid}:{self._auth_token}".encode()
        ).decode()
        return {
            "Authorization": f"Basic {token}",
            "Content-Type": "application/x-www-form-urlencoded",
        }

    @staticmethod
    def _parse_send_response(resp: httpx.Response) -> SendResult:
        try:
            data = resp.json()
        except ValueError:
            data = {}
        if 200 <= resp.status_code < 300:
            return SendResult(
                success=True,
                provider_message_id=data.get("sid"),
                provider_response={"status": resp.status_code, "body": data},
            )
        twilio_code = data.get("code") if isinstance(data, dict) else None
        msg = (data.get("message") if isinstance(data, dict) else None) or resp.text or "Twilio error"
        if isinstance(twilio_code, int) and twilio_code in _PERMANENT_TWILIO_RCS_CODES:
            kind = "permanent"
        elif resp.status_code == 429 or "rate" in str(msg).lower():
            kind = "rate_limit"
        elif 500 <= resp.status_code < 600:
            kind = "transient"
        else:
            kind = "permanent"
        return SendResult(
            success=False,
            provider_response={"status": resp.status_code, "body": data},
            error_message=f"Twilio HTTP {resp.status_code}: {msg}",
            error_kind=kind,
        )


def _kind_from_mime(mime: str) -> str:
    if not mime:
        return "document"
    head = mime.split("/", 1)[0].lower()
    return {
        "image": "image", "video": "video", "audio": "audio",
    }.get(head, "document")


# Self-register so factory.py picks this provider up.
MessagingProviderFactory.register_provider("twilio_rcs", TwilioRCSProvider)
