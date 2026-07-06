"""WhatsApp via Twilio's Messages API.

Why Twilio first (not Meta WA Cloud API direct): the platform already
has Twilio creds for SMS + voice. The abstraction layer means switching
to Meta WA Cloud (~3-5× cheaper at scale) is a Phase 4+ optimization;
the agent-facing surface stays unchanged.

Implementation uses ``httpx.AsyncClient`` directly against Twilio's REST
API rather than the ``twilio`` Python SDK because:
  1. The SDK's send is synchronous-only (would block the event loop).
  2. We're already calling the same shape from Phase 0 reliability code.
  3. Less indirection when reading Twilio's HTTP responses for retry
     classification.

Compliance:
  - Templates outside the 24-hour customer-service window MUST be Meta-
    approved. The provider doesn't gate on this — it's the agent /
    workflow author's job to know which template to use. Twilio returns
    a 63016 error if a non-template send hits a closed window; the
    error_kind classifier maps that to permanent.
  - STOP / opt-out keywords are Twilio-side; honored automatically by
    the provider on inbound (a STOP message gets recorded; we won't send
    again to that number until UNSTOP). The opt-out enforcement at
    LaborForge layer is a follow-up — see Phase 1 doc TCPA section.
"""

from __future__ import annotations

import base64
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Set
from urllib.parse import urlencode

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
_HTTP_TIMEOUT = 15.0  # seconds — Twilio's send is usually <1s

# Twilio error codes that indicate a permanent problem (don't retry).
# See https://www.twilio.com/docs/api/errors
_PERMANENT_TWILIO_CODES = {
    21211,  # invalid 'To' phone number
    21408,  # permission to send to this number
    21610,  # message body required
    21614,  # 'To' is not a mobile number
    63007,  # WhatsApp number not registered
    63016,  # outside 24-hour window without template
    63017,  # invalid template
    63018,  # template not approved
}


class TwilioWhatsAppProvider(BaseMessagingProvider):
    """WhatsApp messaging through Twilio's Messages API."""

    name = "twilio_whatsapp"
    channel = MessageChannel.WHATSAPP.value

    def __init__(self, *, ecosystem_id: int, config: Dict[str, Any]) -> None:
        super().__init__(ecosystem_id=ecosystem_id, config=config)
        self._account_sid: str = str(config.get("twilio_account_sid") or "")
        self._auth_token: str = str(config.get("twilio_auth_token") or "")
        self._whatsapp_number: str = str(config.get("twilio_whatsapp_number") or "")
        # Webhook URL is read by the inbound webhook router; provider uses
        # it for status callbacks if set.
        self._webhook_url: Optional[str] = config.get("webhook_url")

    # ----- required interface ---------------------------------------------

    def required_secrets(self) -> List[str]:
        return ["twilio_account_sid", "twilio_auth_token", "twilio_whatsapp_number"]

    def supported_capabilities(self) -> Set[str]:
        return {
            "messaging.send",
            "messaging.send_template",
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
        """Post to Twilio's Messages endpoint.

        Twilio's WhatsApp formatting: both ``From`` and ``To`` need the
        ``whatsapp:`` prefix. We add it if the caller didn't.
        """
        from_addr = self._whatsapp_address(self._whatsapp_number)
        to_addr = self._whatsapp_address(to)

        params: Dict[str, Any] = {"From": from_addr, "To": to_addr}
        if template is not None:
            # Twilio Content API accepts ContentSid/ContentVariables for
            # pre-approved templates. The template.name carries the
            # ContentSid in the Twilio shape.
            params["ContentSid"] = template.name
            if template.variables:
                # Twilio expects a JSON-encoded dict.
                import json
                params["ContentVariables"] = json.dumps(dict(template.variables))
        elif body:
            params["Body"] = body
        else:
            return SendResult(
                success=False,
                error_message="send_message requires either body or template",
                error_kind="permanent",
            )

        if media:
            # Twilio supports up to 10 MediaUrl entries per message.
            url_attachments = [m.url for m in media if m.url]
            if not url_attachments:
                return SendResult(
                    success=False,
                    error_message=(
                        "Twilio WhatsApp requires media URLs; uploading raw "
                        "bytes is not supported on this provider"
                    ),
                    error_kind="permanent",
                )
            for idx, url in enumerate(url_attachments[:10]):
                params[f"MediaUrl{idx if idx > 0 else ''}".rstrip()] = url

        if self._webhook_url:
            params["StatusCallback"] = self._webhook_url

        # Idempotency: Twilio doesn't have a header for it; we rely on the
        # Phase 0 DLQ unique constraint to dedupe retries.

        url = f"{_TWILIO_BASE_URL}/Accounts/{self._account_sid}/Messages.json"
        try:
            async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
                resp = await client.post(
                    url,
                    headers=self._auth_headers(),
                    data=params,  # httpx urlencodes form data
                )
        except httpx.RequestError as exc:
            return SendResult(
                success=False,
                error_message=f"network error contacting Twilio: {exc}",
                error_kind="transient",
            )

        return self._parse_send_response(resp)

    async def health_check(self) -> ProviderHealthStatus:
        """Probe the Twilio Account endpoint — minimal, doesn't cost a send.

        Returns ProviderHealthStatus matching the Phase 0 validator shape so
        the same ProviderValidator.validate() pipeline reuses this output.
        """
        if not (self._account_sid and self._auth_token):
            return ProviderHealthStatus.misconfigured(
                declared=self.supported_capabilities(),
                reason="missing account_sid or auth_token",
            )
        url = f"{_TWILIO_BASE_URL}/Accounts/{self._account_sid}.json"
        t0 = datetime.now(timezone.utc)
        try:
            async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
                resp = await client.get(url, headers=self._auth_headers())
        except httpx.RequestError as exc:
            return ProviderHealthStatus.unreachable(
                declared=self.supported_capabilities(),
                reason=f"network error: {exc}",
            )
        latency_ms = (datetime.now(timezone.utc) - t0).total_seconds() * 1000.0
        if resp.status_code == 200:
            return ProviderHealthStatus.healthy(
                declared=self.supported_capabilities(),
                latency_ms=latency_ms,
            )
        if resp.status_code in (401, 403):
            return ProviderHealthStatus.misconfigured(
                declared=self.supported_capabilities(),
                reason=f"Twilio rejected credentials: HTTP {resp.status_code}",
            )
        return ProviderHealthStatus.unreachable(
            declared=self.supported_capabilities(),
            reason=f"Twilio account probe returned HTTP {resp.status_code}",
        )

    # ----- inbound webhook -----------------------------------------------

    def supports_signed_webhooks(self) -> bool:
        return True

    def validate_webhook_signature(
        self, *, url: str, headers: Mapping[str, str], body: bytes,
    ) -> bool:
        """Verify Twilio's X-Twilio-Signature header.

        Twilio's algorithm: sort form params, concatenate with the URL,
        HMAC-SHA1 with the auth token, base64. Production webhooks MUST
        validate; without this, anyone who knows the URL can post
        forged inbound messages.
        """
        from urllib.parse import parse_qs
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

        # Twilio's canonical string: URL + sorted-key-then-value concat.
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
        """Twilio posts inbound messages as application/x-www-form-urlencoded.

        Webhook signature validation lives in the API layer that mounts the
        webhook (it has the request URL); this method just normalizes the
        already-validated form payload into our InboundMessage shape.
        """
        from urllib.parse import parse_qs

        try:
            decoded = body.decode("utf-8") if isinstance(body, (bytes, bytearray)) else str(body)
        except UnicodeDecodeError:
            decoded = body.decode("utf-8", errors="replace")
        parsed = {k: v[0] for k, v in parse_qs(decoded).items() if v}

        from_raw = parsed.get("From", "")
        to_raw = parsed.get("To", "")
        media: List[MediaAttachment] = []
        try:
            n_media = int(parsed.get("NumMedia", "0") or "0")
        except ValueError:
            n_media = 0
        for i in range(n_media):
            url = parsed.get(f"MediaUrl{i}")
            if not url:
                continue
            media.append(
                MediaAttachment(
                    kind=_kind_from_mime(parsed.get(f"MediaContentType{i}", "")),
                    mime_type=parsed.get(f"MediaContentType{i}", "application/octet-stream"),
                    url=url,
                )
            )
        return InboundMessage(
            provider_name=self.name,
            channel=self.channel,
            from_address=from_raw.replace("whatsapp:", ""),
            to_address=to_raw.replace("whatsapp:", ""),
            body=parsed.get("Body"),
            media=media,
            provider_message_id=parsed.get("MessageSid"),
            raw=parsed,
        )

    # ----- internals ------------------------------------------------------

    @staticmethod
    def _whatsapp_address(number: str) -> str:
        if not number:
            return number
        return number if number.startswith("whatsapp:") else f"whatsapp:{number}"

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
        # Twilio returns JSON for both success and error responses.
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
        # Twilio error envelope: {"code": int, "message": str, ...}
        twilio_code = data.get("code") if isinstance(data, dict) else None
        msg = (data.get("message") if isinstance(data, dict) else None) or resp.text or "Twilio error"
        if isinstance(twilio_code, int) and twilio_code in _PERMANENT_TWILIO_CODES:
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
    """Map a MIME prefix to our four canonical media kinds."""
    if not mime:
        return "document"
    head = mime.split("/", 1)[0].lower()
    return {
        "image": "image", "video": "video", "audio": "audio",
    }.get(head, "document")


# Self-register so ``from modules.messaging_providers.factory import ...``
# picks this provider up via the bundled-providers import block.
MessagingProviderFactory.register_provider(
    "twilio_whatsapp", TwilioWhatsAppProvider
)
