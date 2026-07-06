"""
Google Mail provider.

First-class OAuth-backed Gmail transport using the Gmail API for send and inbox
polling. This keeps Gmail on the same provider/factory path as the rest of the
platform instead of routing through a parallel account runtime.
"""

from __future__ import annotations

import base64
import logging
from email import message_from_bytes
from email.message import EmailMessage as MimeEmailMessage
from email.utils import getaddresses, parseaddr
from typing import Any, Dict, List, Optional

import httpx

from modules.email_providers.base import (
    BaseEmailProvider,
    EmailAttachment,
    EmailMessage,
    EmailResult,
    InboundEmail,
)

logger = logging.getLogger(__name__)


class GoogleMailEmailProvider(BaseEmailProvider):
    """Gmail provider backed by Google OAuth and Gmail REST APIs."""

    API_BASE_URL = "https://gmail.googleapis.com/gmail/v1"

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
            raise ValueError("Google Mail provider requires an OAuth access token")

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

    def _build_mime_message(self, message: EmailMessage) -> MimeEmailMessage:
        mime = MimeEmailMessage()
        from_address = message.from_address or self.account_email
        from_name = message.from_name or self.default_from_name
        if from_name and from_address:
            mime["From"] = f"{from_name} <{from_address}>"
        elif from_address:
            mime["From"] = from_address
        mime["To"] = ", ".join(message.to)
        if message.cc:
            mime["Cc"] = ", ".join(message.cc)
        if message.bcc:
            mime["Bcc"] = ", ".join(message.bcc)
        if message.reply_to:
            mime["Reply-To"] = message.reply_to
        mime["Subject"] = message.subject
        for key, value in (message.headers or {}).items():
            mime[key] = value

        if message.body_html:
            mime.set_content(message.body or "")
            mime.add_alternative(message.body_html, subtype="html")
        else:
            mime.set_content(message.body or "")

        for attachment in message.attachments or []:
            maintype, subtype = self._split_content_type(attachment)
            mime.add_attachment(
                attachment.content,
                maintype=maintype,
                subtype=subtype,
                filename=attachment.filename,
            )
        return mime

    @staticmethod
    def _split_content_type(attachment: EmailAttachment) -> tuple[str, str]:
        content_type = attachment.content_type or "application/octet-stream"
        if "/" not in content_type:
            return "application", "octet-stream"
        return tuple(content_type.split("/", 1))  # type: ignore[return-value]

    async def send_email(self, message: EmailMessage) -> EmailResult:
        self._start_operation()
        try:
            is_valid, error_msg = await self.validate_message(message)
            if not is_valid:
                return EmailResult(success=False, error_message=error_msg)

            mime = self._build_mime_message(message)
            raw = base64.urlsafe_b64encode(mime.as_bytes()).decode("utf-8")
            data = await self._request("POST", "/users/me/messages/send", json={"raw": raw})
            self._end_operation(success=True)
            return EmailResult(
                success=True,
                message_id=data.get("id"),
                provider_response={"threadId": data.get("threadId")},
            )
        except Exception as exc:
            self._end_operation(success=False)
            logger.error("Failed to send email via Google Mail: %s", exc)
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
            "instructions": "Google Mail uses provider-native API polling through the connected OAuth account.",
        }

    async def poll_inbound_emails(self, inbound_config: Dict[str, Any]) -> List[InboundEmail]:
        max_results = inbound_config.get("max_results", 25)
        query = inbound_config.get("query") or "is:unread in:inbox"
        message_ids: List[str] = []
        latest_history_id = inbound_config.get("last_history_id")

        if latest_history_id:
            try:
                history_data = await self._request(
                    "GET",
                    "/users/me/history",
                    params={
                        "startHistoryId": latest_history_id,
                        "historyTypes": "messageAdded",
                        "maxResults": max_results,
                    },
                )
                latest_history_id = history_data.get("historyId", latest_history_id)
                for entry in history_data.get("history", []) or []:
                    for added in entry.get("messagesAdded", []) or []:
                        message = added.get("message") or {}
                        msg_id = message.get("id")
                        if msg_id:
                            message_ids.append(msg_id)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code != 404:
                    raise
                # History IDs eventually expire; fall back to a regular unread scan.
                inbound_config.pop("last_history_id", None)
                latest_history_id = None

        if not message_ids:
            list_data = await self._request(
                "GET",
                "/users/me/messages",
                params={"q": query, "maxResults": max_results},
            )
            for item in list_data.get("messages", []) or []:
                msg_id = item.get("id")
                if msg_id:
                    message_ids.append(msg_id)

        inbound_emails: List[InboundEmail] = []
        seen_ids = set()
        for msg_id in message_ids:
            if msg_id in seen_ids:
                continue
            seen_ids.add(msg_id)
            details = await self._request("GET", f"/users/me/messages/{msg_id}", params={"format": "raw"})
            raw = details.get("raw")
            if not raw:
                continue
            parsed = self._parse_raw_message(raw)
            if parsed:
                inbound_emails.append(parsed)
            history_id = details.get("historyId")
            if history_id:
                latest_history_id = history_id
            try:
                await self._request(
                    "POST",
                    f"/users/me/messages/{msg_id}/modify",
                    json={"removeLabelIds": ["UNREAD"]},
                )
            except Exception as exc:
                logger.warning("Failed to mark Gmail message %s as read: %s", msg_id, exc)
        if latest_history_id:
            inbound_config["last_history_id"] = latest_history_id
        return inbound_emails

    def _parse_raw_message(self, raw_message: str) -> Optional[InboundEmail]:
        raw_bytes = base64.urlsafe_b64decode(raw_message.encode("utf-8"))
        message = message_from_bytes(raw_bytes)
        body_text = ""
        body_html = None

        if message.is_multipart():
            for part in message.walk():
                content_type = part.get_content_type()
                disposition = part.get_content_disposition()
                if disposition == "attachment":
                    continue
                payload = part.get_payload(decode=True) or b""
                charset = part.get_content_charset() or "utf-8"
                text = payload.decode(charset, errors="ignore")
                if content_type == "text/plain" and not body_text:
                    body_text = text
                elif content_type == "text/html" and not body_html:
                    body_html = text
        else:
            payload = message.get_payload(decode=True) or b""
            charset = message.get_content_charset() or "utf-8"
            text = payload.decode(charset, errors="ignore")
            if message.get_content_type() == "text/html":
                body_html = text
            else:
                body_text = text

        from_name, from_email = parseaddr(message.get("From", ""))
        to_addresses = getaddresses(message.get_all("To", []))
        to_email = to_addresses[0][1] if to_addresses else (self.account_email or "")
        if not from_email or not to_email:
            return None

        return InboundEmail(
            from_email=from_email,
            from_name=from_name or None,
            to_email=to_email,
            subject=message.get("Subject", ""),
            body_text=body_text or "",
            body_html=body_html,
            message_id=message.get("Message-ID"),
            in_reply_to=message.get("In-Reply-To"),
            references=(message.get("References", "") or "").split(),
            cc=[addr for _, addr in getaddresses(message.get_all("Cc", [])) if addr],
            provider_name="google_mail",
        )

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
