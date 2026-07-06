"""Telegram messaging via the Bot API.

Direct HTTP against ``https://api.telegram.org/bot<TOKEN>/...`` rather
than ``python-telegram-bot``. Reasons:
  - Bot API is small (~10 endpoints we care about); the SDK's value-add
    is mostly the long-poll dispatcher we don't use (we'll receive via
    webhook).
  - Avoids pinning another large dep.
  - One transport (``httpx``) for every messaging provider keeps the
    Phase 0 instrumentation predictable.

Inbound: Telegram pushes updates to a webhook we register via
``setWebhook``. The validator's webhook step calls ``getWebhookInfo`` to
confirm the registered URL matches the configured one.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Set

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


_TG_BASE_URL = "https://api.telegram.org"
_HTTP_TIMEOUT = 15.0


# Telegram error description fragments → permanent classification.
_PERMANENT_TG_FRAGMENTS = (
    "chat not found",
    "user is deactivated",
    "bot was blocked by the user",
    "bot was kicked",
    "message is too long",
    "wrong file identifier",
    "unauthorized",
)


class TelegramProvider(BaseMessagingProvider):
    """Telegram Bot API client.

    ``to`` must be a Telegram chat_id (numeric for private chats, prefixed
    with ``@`` for public channels). The agent-facing layer should help
    users discover chat_ids; the provider doesn't try to resolve them.
    """

    name = "telegram"
    channel = MessageChannel.TELEGRAM.value

    def __init__(self, *, ecosystem_id: int, config: Dict[str, Any]) -> None:
        super().__init__(ecosystem_id=ecosystem_id, config=config)
        self._bot_token: str = str(config.get("telegram_bot_token") or "")
        self._webhook_url: Optional[str] = config.get("webhook_url")
        # Webhook secret-token: when set, Telegram passes it back in the
        # X-Telegram-Bot-Api-Secret-Token header on every webhook POST.
        # Constant-time comparison authenticates the request.
        self._webhook_secret: Optional[str] = config.get("webhook_secret_token")

    # ----- required interface ---------------------------------------------

    def required_secrets(self) -> List[str]:
        return ["telegram_bot_token"]

    def supported_capabilities(self) -> Set[str]:
        return {
            "messaging.send",
            "messaging.send_media",
            "messaging.receive_webhook",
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
                error_message="Telegram has no template concept; pass body=...",
                error_kind="permanent",
            )
        if not body and not media:
            return SendResult(
                success=False,
                error_message="send_message requires body or media",
                error_kind="permanent",
            )

        # Pick the right endpoint based on what we're sending.
        # Single-image / document / voice path: use sendPhoto/sendDocument
        # so the caption travels with the media. Multi-media path: send
        # body as sendMessage first, then sendMediaGroup for the media.
        # Phase 1 ships the simple path: one method per call.
        if media and len(media) == 1 and not body:
            return await self._send_single_media(to, media[0], in_reply_to)
        if media and len(media) == 1 and body:
            # Caption-on-media path.
            m = media[0]
            return await self._send_single_media(
                to, m, in_reply_to, caption=body
            )
        if media and len(media) > 1:
            return await self._send_media_group(to, media, body, in_reply_to)
        # Plain text.
        return await self._send_text(to, body or "", in_reply_to)

    async def health_check(self) -> ProviderHealthStatus:
        """``getMe`` is the canonical "is this bot token valid" check."""
        if not self._bot_token:
            return ProviderHealthStatus.misconfigured(
                declared=self.supported_capabilities(),
                reason="missing telegram_bot_token",
            )
        url = f"{_TG_BASE_URL}/bot{self._bot_token}/getMe"
        t0 = datetime.now(timezone.utc)
        try:
            async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
                resp = await client.get(url)
        except httpx.RequestError as exc:
            return ProviderHealthStatus.unreachable(
                declared=self.supported_capabilities(),
                reason=f"network error: {exc}",
            )
        latency_ms = (datetime.now(timezone.utc) - t0).total_seconds() * 1000.0
        if resp.status_code == 200:
            data = resp.json() if resp.content else {}
            if data.get("ok"):
                return ProviderHealthStatus.healthy(
                    declared=self.supported_capabilities(),
                    latency_ms=latency_ms,
                )
            return ProviderHealthStatus.misconfigured(
                declared=self.supported_capabilities(),
                reason=f"Telegram getMe ok=false: {data.get('description')}",
            )
        if resp.status_code == 401:
            return ProviderHealthStatus.misconfigured(
                declared=self.supported_capabilities(),
                reason="Telegram rejected bot token (401)",
            )
        return ProviderHealthStatus.unreachable(
            declared=self.supported_capabilities(),
            reason=f"Telegram getMe returned HTTP {resp.status_code}",
        )

    def supports_signed_webhooks(self) -> bool:
        # Telegram doesn't sign webhooks cryptographically; the
        # secret-token mechanism is the closest authentication available.
        # Returns True only if a secret token is configured.
        return bool(self._webhook_secret)

    def validate_webhook_signature(
        self, *, url: str, headers: Mapping[str, str], body: bytes,
    ) -> bool:
        """Validate Telegram's secret-token header.

        Returns False if no secret is configured — the webhook router
        will refuse to mount the endpoint in that case (per
        ``supports_signed_webhooks`` returning False).
        """
        import hmac
        if not self._webhook_secret:
            return False
        sent = (
            headers.get("X-Telegram-Bot-Api-Secret-Token")
            or headers.get("x-telegram-bot-api-secret-token")
            or ""
        )
        return hmac.compare_digest(sent, self._webhook_secret)

    async def validate_webhook_registration(self) -> bool:
        """Confirm Telegram has the configured webhook URL set.

        If no webhook_url is configured, returns True (nothing to check).
        Returns False if Telegram's getWebhookInfo reports a different URL
        — which means setWebhook hasn't been called or pointed elsewhere.
        """
        if not self._webhook_url or not self._bot_token:
            return True
        url = f"{_TG_BASE_URL}/bot{self._bot_token}/getWebhookInfo"
        try:
            async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
                resp = await client.get(url)
        except httpx.RequestError:
            return False
        if resp.status_code != 200:
            return False
        try:
            data = resp.json()
        except ValueError:
            return False
        registered = (data.get("result") or {}).get("url") or ""
        return registered.rstrip("/") == self._webhook_url.rstrip("/")

    # ----- inbound webhook -----------------------------------------------

    async def parse_inbound_webhook(
        self, *, headers: Mapping[str, str], body: bytes
    ) -> Optional[InboundMessage]:
        """Parse a Telegram Update payload from the webhook body."""
        try:
            import json
            payload = json.loads(body.decode("utf-8") if isinstance(body, (bytes, bytearray)) else body)
        except Exception:
            logger.warning("Telegram webhook: invalid JSON body")
            return None

        msg = payload.get("message") or payload.get("edited_message")
        if not msg:
            # Could be an inline-query / callback_query / channel_post; not
            # a chat message. Return None — the webhook router can dispatch
            # other update types separately if it cares.
            return None
        from_user = msg.get("from") or {}
        chat = msg.get("chat") or {}
        text = msg.get("text") or msg.get("caption")

        media: List[MediaAttachment] = []
        # Telegram inbound media references — files are downloaded via a
        # separate getFile call; we record the file_id here and let a Phase
        # 1+ inbound media handler resolve to a URL when needed.
        for kind_key, kind in (("photo", "image"), ("video", "video"), ("voice", "audio"), ("document", "document")):
            v = msg.get(kind_key)
            if not v:
                continue
            file_id = (v[-1] if isinstance(v, list) else v).get("file_id")
            mime = (v if isinstance(v, dict) else {}).get("mime_type") or "application/octet-stream"
            if file_id:
                media.append(MediaAttachment(
                    kind=kind,
                    mime_type=mime,
                    url=f"telegram://file_id/{file_id}",
                ))

        return InboundMessage(
            provider_name=self.name,
            channel=self.channel,
            from_address=str(from_user.get("id") or ""),
            to_address=str(chat.get("id") or ""),
            body=text,
            media=media,
            provider_message_id=str(msg.get("message_id") or ""),
            in_reply_to=str((msg.get("reply_to_message") or {}).get("message_id") or "") or None,
            raw=payload,
        )

    # ----- private send helpers ------------------------------------------

    async def _send_text(
        self, to: str, body: str, in_reply_to: Optional[str]
    ) -> SendResult:
        params: Dict[str, Any] = {"chat_id": to, "text": body}
        if in_reply_to:
            params["reply_to_message_id"] = in_reply_to
        return await self._post("sendMessage", params)

    async def _send_single_media(
        self,
        to: str,
        m: MediaAttachment,
        in_reply_to: Optional[str],
        caption: Optional[str] = None,
    ) -> SendResult:
        method = {
            "image": "sendPhoto",
            "video": "sendVideo",
            "audio": "sendVoice",
            "document": "sendDocument",
        }.get(m.kind, "sendDocument")
        # Telegram accepts URL strings inline as the media param value.
        if not m.url:
            return SendResult(
                success=False,
                error_message=(
                    "Telegram provider currently requires media URLs; "
                    "uploading raw bytes is a future enhancement"
                ),
                error_kind="permanent",
            )
        # The param name varies by method.
        param_key = {
            "sendPhoto": "photo", "sendVideo": "video",
            "sendVoice": "voice", "sendDocument": "document",
        }[method]
        params: Dict[str, Any] = {"chat_id": to, param_key: m.url}
        if caption or m.caption:
            params["caption"] = caption or m.caption
        if in_reply_to:
            params["reply_to_message_id"] = in_reply_to
        return await self._post(method, params)

    async def _send_media_group(
        self,
        to: str,
        media: List[MediaAttachment],
        caption: Optional[str],
        in_reply_to: Optional[str],
    ) -> SendResult:
        # Telegram's sendMediaGroup wants a JSON-encoded array of input
        # media descriptors. We attach the caption to the first item.
        items: List[Dict[str, Any]] = []
        for idx, m in enumerate(media):
            if not m.url:
                return SendResult(
                    success=False,
                    error_message="all media in a Telegram group must have URLs",
                    error_kind="permanent",
                )
            entry = {"type": m.kind if m.kind in ("photo", "video", "audio", "document") else "document",
                     "media": m.url}
            if idx == 0 and (caption or m.caption):
                entry["caption"] = caption or m.caption
            items.append(entry)
        import json
        params: Dict[str, Any] = {"chat_id": to, "media": json.dumps(items)}
        if in_reply_to:
            params["reply_to_message_id"] = in_reply_to
        return await self._post("sendMediaGroup", params)

    async def _post(self, method: str, params: Dict[str, Any]) -> SendResult:
        url = f"{_TG_BASE_URL}/bot{self._bot_token}/{method}"
        try:
            async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
                resp = await client.post(url, data=params)
        except httpx.RequestError as exc:
            return SendResult(
                success=False,
                error_message=f"network error contacting Telegram: {exc}",
                error_kind="transient",
            )
        return self._parse_send_response(resp)

    @staticmethod
    def _parse_send_response(resp: httpx.Response) -> SendResult:
        try:
            data = resp.json()
        except ValueError:
            data = {}
        if 200 <= resp.status_code < 300 and data.get("ok"):
            result = data.get("result") or {}
            return SendResult(
                success=True,
                provider_message_id=str(result.get("message_id") or ""),
                provider_response={"status": resp.status_code, "body": data},
            )
        desc = (data.get("description") or "")[:500] if isinstance(data, dict) else ""
        msg = desc or resp.text or "Telegram error"
        low = msg.lower()
        if any(frag in low for frag in _PERMANENT_TG_FRAGMENTS):
            kind = "permanent"
        elif resp.status_code == 429 or "too many requests" in low:
            kind = "rate_limit"
        elif 500 <= resp.status_code < 600:
            kind = "transient"
        else:
            kind = "permanent"
        return SendResult(
            success=False,
            provider_response={"status": resp.status_code, "body": data},
            error_message=f"Telegram HTTP {resp.status_code}: {msg}",
            error_kind=kind,
        )


MessagingProviderFactory.register_provider("telegram", TelegramProvider)
