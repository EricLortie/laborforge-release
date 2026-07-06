"""
Microsoft Mail provider.

First-class OAuth-backed Outlook/Graph mail transport using Microsoft Graph for
send and inbox polling.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import httpx

from modules.email_providers.base import BaseEmailProvider, EmailAttachment, EmailMessage, EmailResult, InboundEmail

logger = logging.getLogger(__name__)


class MicrosoftMailEmailProvider(BaseEmailProvider):
    """Microsoft Graph mail provider."""

    API_BASE_URL = "https://graph.microsoft.com/v1.0"

    def __init__(self, config: Dict[str, Any] | None = None):
        super().__init__()
        self.access_token: Optional[str] = None
        self.refresh_token: Optional[str] = None
        self.token_expiry = None
        self.account_email: Optional[str] = None
        self.default_from_name: Optional[str] = None
        self._client: Optional[httpx.AsyncClient] = None
        self.supports_bulk_send = True
        self.supports_attachments = True
        if isinstance(config, dict) and config:
            self.config = config

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.API_BASE_URL,
                headers={"Authorization": f"Bearer {self.access_token}"},
                timeout=30.0,
            )
        return self._client

    async def configure(self, config: Dict[str, Any]) -> None:
        self.config = config
        access_token = config.get("access_token")
        if not access_token:
            raise ValueError("Microsoft Mail provider requires an OAuth access token")
        self.access_token = access_token
        self.refresh_token = config.get("refresh_token")
        self.token_expiry = config.get("token_expiry")
        self.account_email = config.get("account_email") or config.get("from_address")
        self.default_from_name = config.get("from_name")
        self.is_configured = True

    async def _request(self, method: str, path: str, **kwargs) -> Any:
        response = await self.client.request(method, path, **kwargs)
        response.raise_for_status()
        if not response.content:
            return {}
        return response.json()

    @staticmethod
    def _graph_attachment(attachment: EmailAttachment) -> Dict[str, Any]:
        return {
            "@odata.type": "#microsoft.graph.fileAttachment",
            "name": attachment.filename,
            "contentType": attachment.content_type or "application/octet-stream",
            "contentBytes": attachment.content.decode("utf-8")
            if isinstance(attachment.content, str)
            else __import__("base64").b64encode(attachment.content).decode("utf-8"),
        }

    async def send_email(self, message: EmailMessage) -> EmailResult:
        self._start_operation()
        try:
            is_valid, error_msg = await self.validate_message(message)
            if not is_valid:
                return EmailResult(success=False, error_message=error_msg)

            payload: Dict[str, Any] = {
                "message": {
                    "subject": message.subject,
                    "body": {
                        "contentType": "HTML" if message.body_html else "Text",
                        "content": message.body_html or message.body,
                    },
                    "toRecipients": [{"emailAddress": {"address": addr}} for addr in message.to],
                    "ccRecipients": [{"emailAddress": {"address": addr}} for addr in message.cc],
                    "bccRecipients": [{"emailAddress": {"address": addr}} for addr in message.bcc],
                },
                "saveToSentItems": True,
            }
            if message.reply_to:
                payload["message"]["replyTo"] = [{"emailAddress": {"address": message.reply_to}}]
            if message.attachments:
                payload["message"]["attachments"] = [self._graph_attachment(att) for att in message.attachments]

            await self._request("POST", "/me/sendMail", json=payload)
            self._end_operation(success=True)
            return EmailResult(success=True, message_id=self.request_id)
        except Exception as exc:
            self._end_operation(success=False)
            logger.error("Failed to send email via Microsoft Mail: %s", exc)
            return EmailResult(success=False, error_message=str(exc))

    async def send_bulk(self, messages: List[EmailMessage]) -> List[EmailResult]:
        return [await self.send_email(message) for message in messages]

    async def verify_email(self, email: str) -> bool:
        return self._validate_email_address(email)

    async def supports_inbound(self) -> bool:
        return True

    async def setup_inbound(self, inbound_config: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "method": "api_poll",
            "polling_interval": inbound_config.get("polling_interval", 60),
            "instructions": "Microsoft Mail uses provider-native API polling through the connected OAuth account.",
        }

    async def poll_inbound_emails(self, inbound_config: Dict[str, Any]) -> List[InboundEmail]:
        select_fields = ",".join([
            "id",
            "subject",
            "from",
            "toRecipients",
            "ccRecipients",
            "body",
            "bodyPreview",
            "internetMessageId",
            "replyTo",
            "conversationId",
            "isRead",
        ])
        delta_link = inbound_config.get("delta_link")
        if delta_link:
            data = await self._request("GET", delta_link)
        else:
            params = {
                "$top": str(inbound_config.get("max_results", 25)),
                "$select": select_fields,
                "changeType": inbound_config.get("change_type", "created"),
            }
            data = await self._request("GET", "/me/mailFolders/inbox/messages/delta", params=params)

        while data.get("@odata.nextLink"):
            next_data = await self._request("GET", data["@odata.nextLink"])
            data["value"] = (data.get("value") or []) + (next_data.get("value") or [])
            data["@odata.nextLink"] = next_data.get("@odata.nextLink")
            if next_data.get("@odata.deltaLink"):
                data["@odata.deltaLink"] = next_data.get("@odata.deltaLink")

        if data.get("@odata.deltaLink"):
            inbound_config["delta_link"] = data["@odata.deltaLink"]

        inbound_emails: List[InboundEmail] = []
        for item in data.get("value", []) or []:
            if item.get("@removed"):
                continue
            from_obj = (item.get("from") or {}).get("emailAddress") or {}
            to_recipients = item.get("toRecipients") or []
            to_email = None
            if to_recipients:
                to_email = ((to_recipients[0] or {}).get("emailAddress") or {}).get("address")
            if not from_obj.get("address") or not to_email:
                continue
            body = item.get("body") or {}
            body_type = (body.get("contentType") or "").lower()
            inbound_emails.append(
                InboundEmail(
                    from_email=from_obj.get("address"),
                    from_name=from_obj.get("name"),
                    to_email=to_email,
                    subject=item.get("subject") or "",
                    body_text=item.get("bodyPreview") or "",
                    body_html=body.get("content") if body_type == "html" else None,
                    message_id=item.get("internetMessageId"),
                    cc=[
                        ((recipient or {}).get("emailAddress") or {}).get("address")
                        for recipient in (item.get("ccRecipients") or [])
                        if ((recipient or {}).get("emailAddress") or {}).get("address")
                    ],
                    provider_name="microsoft_mail",
                    provider_metadata={"conversationId": item.get("conversationId")},
                )
            )
            if not item.get("isRead"):
                try:
                    await self._request("PATCH", f"/me/messages/{item['id']}", json={"isRead": True})
                except Exception as exc:
                    logger.warning("Failed to mark Microsoft message %s as read: %s", item.get("id"), exc)
        return inbound_emails

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
