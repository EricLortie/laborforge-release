"""
Mailgun Email Provider

Full implementation with both outbound (sending) and inbound (receiving) support.
Uses Mailgun's Messages API for sending and Routes for receiving.
"""

import asyncio
import logging
from typing import Dict, Any, List, Optional
import requests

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


class MailgunEmailProvider(BaseEmailProvider):
    """
    Mailgun email provider with full send + receive support.
    
    Outbound: Mailgun Messages API
    Inbound: Mailgun Routes webhook
    """
    
    def __init__(self):
        super().__init__()
        self.api_key = None
        self.domain = None
        self.api_base_url = "https://api.mailgun.net/v3"
        self.ecosystem_id: Optional[int] = None
        self._rate_limit_scope: Optional[ServiceRateLimitScope] = None

        # Mailgun capabilities
        self.supports_html = True
        self.supports_attachments = True
        self.supports_templates = True
        self.supports_tracking = True
        self.max_recipients_per_message = 1000
        self.max_attachment_size_mb = 25
    
    async def configure(self, config: Dict[str, Any]) -> None:
        """Configure Mailgun with API key and domain"""
        self.config = config
        self._validate_config(["mailgun_api_key", "mailgun_domain", "from_address"])

        self.api_key = config["mailgun_api_key"]
        self.domain = config["mailgun_domain"]
        self.default_from_address = config["from_address"]
        self.default_from_name = config.get("from_name", "LaborForge")
        self.ecosystem_id = config.get("ecosystem_id")

        # Support EU region
        if config.get("mailgun_region") == "eu":
            self.api_base_url = "https://api.eu.mailgun.net/v3"

        # Create rate limit scope for this provider instance
        api_key_hash = ServiceRateLimitScope.hash_api_key(self.api_key)
        self._rate_limit_scope = ServiceRateLimitScope(
            service_type="email",
            provider="mailgun",
            api_key_id=api_key_hash,
            ecosystem_id=self.ecosystem_id,
        )

        self.is_configured = True
        logger.info(f"Mailgun provider configured for domain: {self.domain}")
    
    async def send_email(self, message: EmailMessage) -> EmailResult:
        """Send email via Mailgun Messages API"""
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
                            f"Mailgun rate limited: {rate_result.reason} "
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
            logger.error(f"Mailgun send failed: {e}", exc_info=True)
            # Record error for rate limiter cooldown if it looks like rate limiting
            if self._rate_limit_scope and ("429" in str(e) or "rate" in str(e).lower()):
                record_service_error(self._rate_limit_scope, str(e))
            return EmailResult(
                success=False,
                error_message=str(e)
            )

    async def _send_email_internal(self, message: EmailMessage) -> EmailResult:
        """Internal method to send email after rate limit check."""
        # Build request data
        from_email = message.from_address or self.default_from_address
        from_name = message.from_name or self.default_from_name

        data = {
            "from": f"{from_name} <{from_email}>",
            "to": ",".join(message.to),
            "subject": message.subject,
            "text": message.body
        }

        if message.body_html:
            data["html"] = message.body_html

        if message.cc:
            data["cc"] = ",".join(message.cc)

        if message.bcc:
            data["bcc"] = ",".join(message.bcc)

        if message.reply_to:
            data["h:Reply-To"] = message.reply_to

        # Add custom headers
        for key, value in message.headers.items():
            data[f"h:{key}"] = value

        # Add tags
        if message.tags:
            for tag in message.tags[:3]:  # Mailgun supports up to 3 tags
                data["o:tag"] = tag

        # Prepare files (attachments)
        files = []
        for attachment in message.attachments:
            files.append(
                ("attachment", (attachment.filename, attachment.content, attachment.content_type))
            )

        # Send via Mailgun API
        url = f"{self.api_base_url}/{self.domain}/messages"
        response = requests.post(
            url,
            auth=("api", self.api_key),
            data=data,
            files=files if files else None,
            timeout=self.timeout
        )

        response.raise_for_status()
        result_data = response.json()

        self._end_operation(success=True)

        return EmailResult(
            success=True,
            message_id=result_data.get("id"),
            provider_response=result_data
        )
    
    async def send_bulk(self, messages: List[EmailMessage]) -> List[EmailResult]:
        """Send multiple emails via Mailgun"""
        results = []
        for message in messages:
            result = await self.send_email(message)
            results.append(result)
            
            if self.rate_limit_per_second:
                await asyncio.sleep(1.0 / self.rate_limit_per_second)
        
        return results
    
    async def verify_email(self, email: str) -> bool:
        """Verify email using Mailgun validation API"""
        try:
            url = f"{self.api_base_url}/address/validate"
            response = requests.get(
                url,
                auth=("api", self.api_key),
                params={"address": email},
                timeout=5
            )
            
            if response.status_code == 200:
                data = response.json()
                return data.get("is_valid", False)
            
            return False
        except:
            return self._validate_email_address(email)
    
    # ==================== INBOUND SUPPORT ====================
    
    async def supports_inbound(self) -> bool:
        """Mailgun supports inbound via Routes"""
        return True
    
    async def setup_inbound(self, inbound_config: Dict[str, Any]) -> Dict[str, Any]:
        """
        Setup Mailgun Routes for inbound email.
        
        Returns instructions for user to configure routes at Mailgun.
        """
        ecosystem_id = inbound_config.get("ecosystem_id")
        webhook_url = inbound_config.get("webhook_url")
        
        webhook_path = f"/api/webhooks/email/{ecosystem_id}/mailgun"
        full_webhook_url = f"{webhook_url}{webhook_path}"
        
        return {
            "method": "webhook",
            "webhook_path": webhook_path,
            "webhook_url": full_webhook_url,
            "instructions": f"""
Mailgun Routes Setup:

1. Log in to Mailgun dashboard (https://app.mailgun.com/)
2. Select your domain: {self.domain}
3. Navigate to: Sending → Routes
4. Click "Create Route"
5. Configure:
   - Priority: 0
   - Filter Expression: match_recipient(".*@{self.domain}")
   - Actions:
     * forward("{full_webhook_url}")
     * stop()
6. Save the route

Your agents will automatically receive emails!

Note: Mailgun routes forward emails to your webhook.
Make sure your domain's MX records point to Mailgun:
- MX 10 mxa.mailgun.org
- MX 10 mxb.mailgun.org
            """.strip(),
            "mx_records": [
                {"type": "MX", "host": "@", "value": "mxa.mailgun.org", "priority": 10},
                {"type": "MX", "host": "@", "value": "mxb.mailgun.org", "priority": 10}
            ],
            "docs_url": "https://documentation.mailgun.com/en/latest/user_manual.html#routes"
        }
    
    async def parse_inbound_webhook(self, request) -> InboundEmail:
        """
        Parse Mailgun inbound webhook payload.
        
        Payload structure (multipart/form-data):
        - recipient: Recipient email (agent's email)
        - sender: Sender email
        - from: From header (may include name)
        - subject: Email subject
        - body-plain: Plain text body
        - body-html: HTML body
        - stripped-text: Text with quotes removed
        - stripped-html: HTML with quotes removed
        - message-headers: Email headers (JSON)
        - attachment-count: Number of attachments
        - attachment-x: Attachment data
        """
        try:
            form_data = await request.form()
            
            # Extract core fields
            from_email = form_data.get("sender", "")
            from_full = form_data.get("from", "")
            to_email = form_data.get("recipient", "")
            subject = form_data.get("subject", "")
            body_text = form_data.get("stripped-text") or form_data.get("body-plain", "")
            body_html = form_data.get("stripped-html") or form_data.get("body-html")
            
            # Parse from name
            from_name = None
            if "<" in from_full:
                from_name = from_full.split("<")[0].strip().strip('"')
            
            # Parse headers
            import json
            message_headers = json.loads(form_data.get("message-headers", "[]"))
            headers = {h[0]: h[1] for h in message_headers if isinstance(h, list) and len(h) == 2}
            
            message_id = headers.get("Message-Id")
            in_reply_to = headers.get("In-Reply-To")
            references_str = headers.get("References", "")
            references = [ref.strip() for ref in references_str.split() if ref.strip()]
            
            # Parse CC
            cc_str = form_data.get("Cc", "")
            cc = [email.strip() for email in cc_str.split(",") if email.strip()]
            
            # Parse attachments
            attachments = []
            attachment_count = int(form_data.get("attachment-count", 0))
            
            for i in range(1, attachment_count + 1):
                att_key = f"attachment-{i}"
                if att_key in form_data:
                    att_file = form_data[att_key]
                    content = await att_file.read()
                    
                    attachments.append(EmailAttachment(
                        filename=att_file.filename or f"attachment{i}",
                        content=content,
                        content_type=att_file.content_type or "application/octet-stream"
                    ))
            
            logger.info(f"Parsed Mailgun inbound email: {from_email} → {to_email}")
            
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
                provider_name="mailgun",
                provider_metadata={
                    "timestamp": form_data.get("timestamp"),
                    "token": form_data.get("token"),
                    "signature": form_data.get("signature")
                }
            )
            
        except Exception as e:
            logger.error(f"Failed to parse Mailgun webhook: {e}", exc_info=True)
            raise
    
    async def validate_inbound_webhook(self, request) -> bool:
        """
        Validate Mailgun webhook signature.
        
        Mailgun signs webhooks with HMAC-SHA256.
        """
        try:
            import hmac
            import hashlib
            
            form_data = await request.form()
            timestamp = form_data.get("timestamp", "")
            token = form_data.get("token", "")
            signature = form_data.get("signature", "")
            
            # Verify signature
            value = f"{timestamp}{token}".encode()
            expected_signature = hmac.new(
                key=self.api_key.encode(),
                msg=value,
                digestmod=hashlib.sha256
            ).hexdigest()
            
            return hmac.compare_digest(signature, expected_signature)
            
        except Exception as e:
            logger.error(f"Mailgun signature validation failed: {e}")
            return False
    
    async def health_check(self) -> bool:
        """Check Mailgun API connectivity"""
        try:
            url = f"{self.api_base_url}/{self.domain}"
            response = requests.get(
                url,
                auth=("api", self.api_key),
                timeout=5
            )
            return response.status_code == 200
        except Exception as e:
            logger.error(f"Mailgun health check failed: {e}")
            return False

