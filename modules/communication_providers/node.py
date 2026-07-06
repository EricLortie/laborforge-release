"""
Node Communication Provider

Lightweight provider for federated/edge nodes. Uses HMAC signatures
and optional reply webhooks to send responses back to nodes.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional

import requests

from modules.communication_providers.base import (
    BaseCommunicationProvider,
    InboundCommunicationMessage,
    OutboundCommunicationMessage,
    CommunicationSendResult,
)

logger = logging.getLogger(__name__)


class NodeCommunicationProvider(BaseCommunicationProvider):
    provider_name = "node"
    supports_threads = True
    supports_reactions = False
    supports_files = False
    supports_mentions = False
    supports_dms = True
    supports_typing_indicators = False
    max_message_length = 8000

    def __init__(
        self,
        shared_secret: Optional[str] = None,
        node_id: Optional[str] = None,
        reply_url: Optional[str] = None,
        **config: Any,
    ):
        super().__init__(**config)
        self.shared_secret = shared_secret or config.get("shared_secret")
        self.node_id = node_id or config.get("node_id")
        self.reply_url = reply_url or config.get("reply_url")

    def verify_webhook_signature(self, body: bytes, headers: Dict[str, str]) -> bool:
        if not self.shared_secret:
            logger.warning("Node shared_secret not configured.")
            return False

        signature = headers.get("X-LaborForge-Node-Signature") or headers.get("x-laborforge-node-signature")
        if not signature:
            return False

        digest = hmac.new(
            self.shared_secret.encode("utf-8"),
            body,
            hashlib.sha256,
        ).hexdigest()
        expected = f"sha256={digest}"
        return hmac.compare_digest(expected, signature)

    def parse_inbound_event(self, payload: Dict[str, Any]) -> Optional[InboundCommunicationMessage]:
        text = payload.get("text")
        channel_id = payload.get("channel_id") or payload.get("conversation_key") or payload.get("node_id")
        message_id = payload.get("message_id") or payload.get("event_id")

        if not text or not channel_id or not message_id:
            return None

        return InboundCommunicationMessage(
            provider_name=self.provider_name,
            channel_id=str(channel_id),
            channel_name=payload.get("channel_name"),
            channel_type=payload.get("channel_type") or "dm",
            sender_id=payload.get("sender_id"),
            sender_name=payload.get("sender_name"),
            text=str(text),
            message_id=str(message_id),
            thread_id=payload.get("thread_id") or payload.get("thread_ts") or str(message_id),
            is_direct=bool(payload.get("is_direct", True)),
            is_thread=bool(payload.get("thread_id")),
            is_bot=bool(payload.get("is_bot", False)),
            mentions_bot=bool(payload.get("mentions_bot", False)),
            workspace_id=payload.get("node_id"),
            workspace_name=payload.get("node_name"),
            metadata={
                "reply_url": payload.get("reply_url"),
                "node_metadata": payload.get("metadata") or {},
            },
            raw_event=payload,
        )

    def send_message(self, message: OutboundCommunicationMessage) -> CommunicationSendResult:
        reply_url = message.metadata.get("reply_url") if message.metadata else None
        reply_url = reply_url or self.reply_url

        if not reply_url:
            return CommunicationSendResult(
                success=False,
                error_message="Node reply_url not configured",
            )

        payload = {
            "node_id": self.node_id,
            "channel_id": message.channel_id,
            "thread_id": message.thread_id,
            "text": message.text,
            "sent_at": datetime.now(timezone.utc).isoformat(),
        }

        body = json.dumps(payload).encode("utf-8")
        signature = None
        if self.shared_secret:
            digest = hmac.new(
                self.shared_secret.encode("utf-8"),
                body,
                hashlib.sha256,
            ).hexdigest()
            signature = f"sha256={digest}"

        headers = {"Content-Type": "application/json"}
        if signature:
            headers["X-LaborForge-Node-Signature"] = signature

        try:
            response = requests.post(reply_url, data=body, headers=headers, timeout=15)
        except Exception as e:
            return CommunicationSendResult(success=False, error_message=str(e))

        if response.status_code >= 300:
            return CommunicationSendResult(
                success=False,
                error_message=f"Node reply failed ({response.status_code})",
                provider_response={"status_code": response.status_code, "body": response.text},
            )

        return CommunicationSendResult(
            success=True,
            provider_message_id=message.thread_id or message.channel_id,
            provider_response={"status_code": response.status_code},
        )

