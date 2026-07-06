"""
Postmark Email Provider

Full implementation with both outbound (sending) and inbound (receiving) support.
Uses Postmark's Email API for sending and Inbound webhook for receiving.
"""

import asyncio
import logging
from typing import Dict, Any, List, Optional
import requests
import base64

from modules.email_providers.base import (
    BaseEmailProvider,
    EmailMessage,
    EmailResult,
    EmailAttachment,
    EmailPriority,
    InboundEmail
)
from modules.providers.external_service_rate_limiter import (
    ServiceRateLimitScope,
    ServiceRateLimitContext,
    record_service_error,
)

logger = logging.getLogger(__name__)


class PostmarkEmailProvider(BaseEmailProvider):
    """
    Postmark email provider with full send + receive support.
    
    Outbound: Postmark Email API
    Inbound: Postmark Inbound webhook
    """
    
    def __init__(self):
        super().__init__()
        self.server_token = None
        self.api_base_url = "https://api.postmarkapp.com"
        self.ecosystem_id: Optional[int] = None
        self._rate_limit_scope: Optional[ServiceRateLimitScope] = None

        # Postmark capabilities
        self.supports_html = True
        self.supports_attachments = True
        self.supports_templates = True
        self.supports_tracking = True
        self.max_recipients_per_message = 50
        self.max_attachment_size_mb = 10
    
    async def configure(self, config: Dict[str, Any]) -> None:
        """Configure Postmark with server token"""
        self.config = config
        self._validate_config(["postmark_server_token", "from_address"])

        self.server_token = config["postmark_server_token"]
        self.default_from_address = config["from_address"]
        self.default_from_name = config.get("from_name", "LaborForge")
        self.ecosystem_id = config.get("ecosystem_id")

        # Create rate limit scope for this provider instance
        api_key_hash = ServiceRateLimitScope.hash_api_key(self.server_token)
        self._rate_limit_scope = ServiceRateLimitScope(
            service_type="email",
            provider="postmark",
            api_key_id=api_key_hash,
            ecosystem_id=self.ecosystem_id,
        )

        self.is_configured = True
        logger.info("Postmark provider configured successfully")
    
    async def send_email(self, message: EmailMessage) -> EmailResult:
        """Send email via Postmark Email API"""
        self._start_operation()

        try:
            # Validate message
            is_valid, error_msg = await self.validate_message(message)
            if not is_valid:
                return EmailResult(success=False, error_message=error_msg)

            # Check rate limit before sending
            if self._rate_limit_scope:
                with ServiceRateLimitContext(self._rate_limit_scope) as rate_result:
                    if not rate_result.allowed:
                        logger.warning(
                            f"Postmark rate limited: {rate_result.reason} "
                            f"(retry in {rate_result.retry_after_seconds:.1f}s)"
                        )
                        self._end_operation(success=False)
                        return EmailResult(
                            success=False,
                            error_message=f"Rate limited: {rate_result.reason}",
                        )
                    return await self._send_email_internal(message)
            else:
                return await self._send_email_internal(message)

        except Exception as e:
            self._end_operation(success=False)
            logger.error(f"Postmark send failed: {e}", exc_info=True)
            # Record error for rate limiter cooldown if it looks like rate limiting
            if self._rate_limit_scope and ("429" in str(e) or "rate" in str(e).lower()):
                record_service_error(self._rate_limit_scope, str(e))
            return EmailResult(
                success=False,
                error_message=str(e)
            )

    async def _send_email_internal(self, message: EmailMessage) -> EmailResult:
        """Internal method to send email after rate limit check."""
        # Build request payload
        from_email = message.from_address or self.default_from_address
        from_name = message.from_name or self.default_from_name

        payload = {
            "From": f"{from_name} <{from_email}>",
            "To": ",".join(message.to),
            "Subject": message.subject,
            "TextBody": message.body
        }

        if message.body_html:
            payload["HtmlBody"] = message.body_html

        if message.cc:
            payload["Cc"] = ",".join(message.cc)

        if message.bcc:
            payload["Bcc"] = ",".join(message.bcc)

        if message.reply_to:
            payload["ReplyTo"] = message.reply_to

        # Add custom headers
        if message.headers:
            payload["Headers"] = [
                {"Name": key, "Value": value}
                for key, value in message.headers.items()
            ]

        # Add tags
        if message.tags:
            payload["Tag"] = message.tags[0]  # Postmark supports one tag

        # Add attachments
        if message.attachments:
            payload["Attachments"] = []
            for attachment in message.attachments:
                encoded = base64.b64encode(attachment.content).decode()
                payload["Attachments"].append({
                    "Name": attachment.filename,
                    "Content": encoded,
                    "ContentType": attachment.content_type,
                    "ContentID": attachment.content_id if attachment.inline else None
                })

        # Add tracking
        if message.metadata:
            payload["Metadata"] = message.metadata

        # Send via Postmark API
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Postmark-Server-Token": self.server_token
        }

        response = requests.post(
            f"{self.api_base_url}/email",
            json=payload,
            headers=headers,
            timeout=self.timeout
        )

        response.raise_for_status()
        result_data = response.json()

        self._end_operation(success=True)

        return EmailResult(
            success=True,
            message_id=result_data.get("MessageID"),
            provider_response=result_data
        )
    
    async def send_bulk(self, messages: List[EmailMessage]) -> List[EmailResult]:
        """Send multiple emails via Postmark batch API"""
        results = []
        
        # Postmark supports batch sending up to 500 emails
        batch_size = min(500, len(messages))
        
        for i in range(0, len(messages), batch_size):
            batch = messages[i:i + batch_size]
            
            # Build batch payload
            batch_payload = []
            for message in batch:
                from_email = message.from_address or self.default_from_address
                from_name = message.from_name or self.default_from_name
                
                email_data = {
                    "From": f"{from_name} <{from_email}>",
                    "To": ",".join(message.to),
                    "Subject": message.subject,
                    "TextBody": message.body
                }
                
                if message.body_html:
                    email_data["HtmlBody"] = message.body_html
                
                batch_payload.append(email_data)
            
            # Send batch
            try:
                headers = {
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                    "X-Postmark-Server-Token": self.server_token
                }
                
                response = requests.post(
                    f"{self.api_base_url}/email/batch",
                    json=batch_payload,
                    headers=headers,
                    timeout=self.timeout
                )
                
                response.raise_for_status()
                batch_results = response.json()
                
                for result in batch_results:
                    if result.get("ErrorCode") == 0:
                        results.append(EmailResult(
                            success=True,
                            message_id=result.get("MessageID"),
                            provider_response=result
                        ))
                    else:
                        results.append(EmailResult(
                            success=False,
                            error_message=result.get("Message")
                        ))
                
            except Exception as e:
                logger.error(f"Postmark batch send failed: {e}")
                for _ in batch:
                    results.append(EmailResult(success=False, error_message=str(e)))
        
        return results
    
    async def verify_email(self, email: str) -> bool:
        """Basic email validation"""
        return self._validate_email_address(email)
    
    # ==================== INBOUND SUPPORT ====================
    
    async def supports_inbound(self) -> bool:
        """Postmark supports inbound webhooks"""
        return True
    
    async def setup_inbound(self, inbound_config: Dict[str, Any]) -> Dict[str, Any]:
        """
        Setup Postmark Inbound webhook.
        
        Returns instructions for user to configure at Postmark.
        """
        ecosystem_id = inbound_config.get("ecosystem_id")
        webhook_url = inbound_config.get("webhook_url")
        
        webhook_path = f"/api/webhooks/email/{ecosystem_id}/postmark"
        full_webhook_url = f"{webhook_url}{webhook_path}"
        
        return {
            "method": "webhook",
            "webhook_path": webhook_path,
            "webhook_url": full_webhook_url,
            "instructions": f"""
Postmark Inbound Setup:

1. Log in to Postmark dashboard (https://account.postmarkapp.com/)
2. Select your server
3. Navigate to: Inbound
4. Configure:
   - Inbound Hook URL: {full_webhook_url}
   - Include raw email: Optional (recommended for full headers)
5. Click "Check" to test the webhook
6. Update your domain's MX records:
   - MX 10 inbound.postmarkapp.com
7. Add inbound address (e.g., @yourdomain.com)

Your agents will automatically receive emails!

Note: Postmark provides a unique inbound email address.
Forward your agent emails to this address, or use MX records.
            """.strip(),
            "mx_records": [
                {"type": "MX", "host": "@", "value": "inbound.postmarkapp.com", "priority": 10}
            ],
            "docs_url": "https://postmarkapp.com/developer/user-guide/inbound"
        }
    
    async def parse_inbound_webhook(self, request) -> InboundEmail:
        """
        Parse Postmark inbound webhook payload.
        
        Payload structure (JSON):
        {
            "FromFull": {"Email": "user@example.com", "Name": "User Name"},
            "ToFull": [{"Email": "agent@domain.com", "Name": "Agent"}],
            "CcFull": [...],
            "Subject": "Email subject",
            "TextBody": "Plain text",
            "HtmlBody": "<p>HTML</p>",
            "MessageID": "message-id",
            "Headers": [...],
            "Attachments": [...]
        }
        """
        try:
            payload = await request.json()
            
            # Extract from
            from_full = payload.get("FromFull", {})
            from_email = from_full.get("Email", "")
            from_name = from_full.get("Name")
            
            # Extract to (get first recipient)
            to_full = payload.get("ToFull", [])
            to_email = to_full[0].get("Email") if to_full else ""
            
            # Extract core fields
            subject = payload.get("Subject", "")
            body_text = payload.get("TextBody", "")
            body_html = payload.get("HtmlBody")
            message_id = payload.get("MessageID")
            
            # Extract headers
            headers_list = payload.get("Headers", [])
            headers = {h["Name"]: h["Value"] for h in headers_list}
            in_reply_to = headers.get("In-Reply-To")
            references_str = headers.get("References", "")
            references = [ref.strip() for ref in references_str.split() if ref.strip()]
            
            # Extract CC
            cc_full = payload.get("CcFull", [])
            cc = [email.get("Email") for email in cc_full if email.get("Email")]
            
            # Parse attachments
            attachments = []
            for att in payload.get("Attachments", []):
                content = base64.b64decode(att.get("Content", ""))
                attachments.append(EmailAttachment(
                    filename=att.get("Name", "attachment"),
                    content=content,
                    content_type=att.get("ContentType", "application/octet-stream"),
                    content_id=att.get("ContentID")
                ))
            
            # Extract spam info
            spam_score = payload.get("SpamScore")
            
            logger.info(f"Parsed Postmark inbound email: {from_email} → {to_email}")
            
            return InboundEmail(
                from_email=from_email,
                from_name=from_name,
                to_email=to_email,
                subject=subject,
                body_text=body_text,
                body_html=body_html,
                message_id=message_id,
                in_reply_to=in_reply_to,
                references=references,
                cc=cc,
                attachments=attachments,
                provider_name="postmark",
                provider_metadata={
                    "date": payload.get("Date"),
                    "message_id": payload.get("MessageID"),
                    "mail_server": payload.get("MailboxHash")
                },
                spam_score=spam_score
            )
            
        except Exception as e:
            logger.error(f"Failed to parse Postmark webhook: {e}", exc_info=True)
            raise
    
    async def validate_inbound_webhook(self, request) -> bool:
        """
        Validate Postmark webhook.

        Postmark doesn't sign inbound webhooks, so we validate by:
        1. IP allowlisting (Postmark's published IPs)
        2. Optional custom header authentication (if configured)

        Postmark's IP ranges (as of 2025):
        https://postmarkapp.com/support/article/800-ips-for-firewalls
        """
        # Postmark's published IP addresses for webhooks
        # These should be periodically verified against Postmark's documentation
        POSTMARK_IPS = [
            "3.134.147.250",
            "50.31.156.6",
            "50.31.156.77",
            "18.217.206.57",
        ]

        # Check if IP validation is configured
        enable_ip_validation = self.config.get("webhook_ip_validation", True)

        if enable_ip_validation:
            # Allow additional custom IPs from config
            custom_ips = self.config.get("webhook_allowed_ips", [])
            allowed_ips = POSTMARK_IPS + custom_ips

            if not self._validate_ip_allowlist(request, allowed_ips):
                logger.warning("Postmark webhook rejected: IP not in allowlist")
                return False

        # Check optional custom header authentication
        custom_header = self.config.get("webhook_auth_header")
        custom_value = self.config.get("webhook_auth_value")

        if custom_header and custom_value:
            header_value = request.headers.get(custom_header)
            if header_value != custom_value:
                logger.warning(f"Postmark webhook rejected: Invalid {custom_header} header")
                return False

        return True
    
    async def health_check(self) -> bool:
        """Check Postmark API connectivity"""
        try:
            headers = {
                "Accept": "application/json",
                "X-Postmark-Server-Token": self.server_token
            }
            
            response = requests.get(
                f"{self.api_base_url}/server",
                headers=headers,
                timeout=5
            )
            return response.status_code == 200
        except Exception as e:
            logger.error(f"Postmark health check failed: {e}")
            return False

