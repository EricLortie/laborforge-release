"""
Slack Communication Provider

Implements inbound webhook parsing and outbound messaging via Slack Web API.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List

import requests

from modules.communication_providers.base import (
    BaseCommunicationProvider,
    InboundCommunicationMessage,
    OutboundCommunicationMessage,
    CommunicationSendResult,
    CommunicationAttachment,
)
from modules.providers.external_service_rate_limiter import (
    ServiceRateLimitScope,
    acquire_service_slot,
    release_service_slot,
    record_service_error,
)

logger = logging.getLogger(__name__)


class SlackCommunicationProvider(BaseCommunicationProvider):
    provider_name = "slack"
    supports_threads = True
    supports_reactions = True
    supports_files = True
    supports_mentions = True
    supports_dms = True
    supports_typing_indicators = False
    max_message_length = 40000

    def __init__(
        self,
        access_token: Optional[str] = None,
        signing_secret: Optional[str] = None,
        bot_user_id: Optional[str] = None,
        **config: Any,
    ):
        super().__init__(**config)
        self.access_token = access_token or config.get("bot_token") or config.get("access_token")
        self.signing_secret = signing_secret or config.get("signing_secret")
        self.bot_user_id = bot_user_id or config.get("bot_user_id")
        self.base_url = config.get("base_url", "https://slack.com/api")
        self.ecosystem_id: Optional[int] = config.get("ecosystem_id")

        # Create rate limit scope for this provider instance
        api_key_hash = ServiceRateLimitScope.hash_api_key(self.access_token) if self.access_token else None
        self._rate_limit_scope = ServiceRateLimitScope(
            service_type="communication",
            provider="slack",
            api_key_id=api_key_hash,
            ecosystem_id=self.ecosystem_id,
        )

    def verify_webhook_signature(self, body: bytes, headers: Dict[str, str]) -> bool:
        if not self.signing_secret:
            logger.warning("Slack signing secret not configured.")
            return False

        timestamp = headers.get("X-Slack-Request-Timestamp") or headers.get("x-slack-request-timestamp")
        signature = headers.get("X-Slack-Signature") or headers.get("x-slack-signature")
        if not timestamp or not signature:
            return False

        try:
            ts_int = int(timestamp)
        except ValueError:
            return False

        # Prevent replay attacks: reject requests older than 5 minutes.
        if abs(int(datetime.now(timezone.utc).timestamp()) - ts_int) > 60 * 5:
            return False

        base_string = f"v0:{timestamp}:{body.decode('utf-8')}"
        digest = hmac.new(
            self.signing_secret.encode("utf-8"),
            base_string.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        computed = f"v0={digest}"
        return hmac.compare_digest(computed, signature)

    def parse_inbound_event(self, payload: Dict[str, Any]) -> Optional[InboundCommunicationMessage]:
        event = payload.get("event") or {}
        event_type = event.get("type")
        if event_type not in ("message", "app_mention"):
            return None

        subtype = event.get("subtype")
        if subtype in {"bot_message", "message_changed", "message_deleted"}:
            return None

        text = event.get("text") or ""
        channel_id = event.get("channel")
        user_id = event.get("user")
        message_ts = event.get("ts")
        thread_ts = event.get("thread_ts")
        channel_type = event.get("channel_type")

        if not channel_id or not message_ts:
            return None

        # The bot's own chat.postMessage messages come back as plain message
        # events (no bot_message subtype) — dropping them here prevents the
        # agent from re-triggering on its own replies.
        if user_id and self.bot_user_id and user_id == self.bot_user_id:
            return None

        is_direct = channel_id.startswith("D")
        is_thread = bool(thread_ts and thread_ts != message_ts)
        mentions_bot = False

        mentioned_user_ids: List[str] = []
        for match in re.findall(r"<@([A-Z0-9]+)>", text):
            mentioned_user_ids.append(match)
            if self.bot_user_id and match == self.bot_user_id:
                mentions_bot = True

        if event_type == "app_mention":
            mentions_bot = True

        attachments: List[CommunicationAttachment] = []
        for f in event.get("files") or []:
            attachments.append(
                CommunicationAttachment(
                    filename=f.get("name"),
                    content_type=f.get("mimetype"),
                    url=f.get("url_private"),
                    size_bytes=f.get("size"),
                    metadata={"file_id": f.get("id")},
                )
            )

        return InboundCommunicationMessage(
            provider_name=self.provider_name,
            channel_id=channel_id,
            channel_name=None,
            channel_type=channel_type,
            sender_id=user_id,
            sender_name=None,
            text=text,
            message_id=message_ts,
            thread_id=thread_ts or message_ts,
            is_direct=is_direct,
            is_thread=is_thread,
            is_bot=bool(event.get("bot_id")),
            mentions_bot=mentions_bot,
            mentioned_user_ids=mentioned_user_ids,
            workspace_id=payload.get("team_id"),
            workspace_name=None,
            attachments=attachments,
            metadata={
                "event_id": payload.get("event_id"),
                "event_time": payload.get("event_time"),
                "api_app_id": payload.get("api_app_id"),
            },
            raw_event=payload,
        )

    def send_message(self, message: OutboundCommunicationMessage) -> CommunicationSendResult:
        if not self.access_token:
            return CommunicationSendResult(
                success=False,
                error_message="Slack access token not configured",
            )

        # Check rate limit before making request
        rate_result = acquire_service_slot(self._rate_limit_scope)
        if not rate_result.allowed:
            logger.warning("Slack rate limited: %s", rate_result.reason)
            return CommunicationSendResult(
                success=False,
                error_message=f"Rate limited: {rate_result.reason}",
            )

        url = f"{self.base_url}/chat.postMessage"
        payload = {
            "channel": message.channel_id,
            "text": message.text,
            "mrkdwn": True,
        }
        if message.thread_id:
            payload["thread_ts"] = message.thread_id

        try:
            response = requests.post(
                url,
                headers={
                    "Authorization": f"Bearer {self.access_token}",
                    "Content-Type": "application/json; charset=utf-8",
                },
                data=json.dumps(payload),
                timeout=15,
            )
        except Exception as e:
            return CommunicationSendResult(success=False, error_message=str(e))
        finally:
            release_service_slot(self._rate_limit_scope)

        try:
            data = response.json()
        except Exception:
            data = {"ok": False, "error": f"Invalid JSON response ({response.status_code})"}

        if not data.get("ok"):
            # Record rate limit errors for cooldown
            error_str = str(data.get("error") or "")
            if "ratelimited" in error_str.lower() or response.status_code == 429:
                record_service_error(self._rate_limit_scope, error_str)
            return CommunicationSendResult(
                success=False,
                error_message=error_str or "Slack API error",
                provider_response=data,
            )

        return CommunicationSendResult(
            success=True,
            provider_message_id=data.get("ts"),
            provider_response=data,
        )

