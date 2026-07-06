"""
SendGrid Email Provider

Full implementation with both outbound (sending) and inbound (receiving) support.
Uses SendGrid's Mail API for sending and Inbound Parse webhook for receiving.
"""

import asyncio
import logging
from typing import Dict, Any, List, Optional
import base64

from modules.email_providers.base import (
    BaseEmailProvider,
    EmailMessage,
    EmailResult,
    EmailAttachment,
    EmailPriority,
    InboundEmail
)

logger = logging.getLogger(__name__)


class SendGridEmailProvider(BaseEmailProvider):
    """
    SendGrid email provider with full send + receive support.
    
    Outbound: SendGrid Mail API v3
    Inbound: SendGrid Inbound Parse webhook
    """
    
    def __init__(self):
        super().__init__()
        self.api_key = None
        self.client = None
        
        # SendGrid capabilities
        self.supports_html = True
        self.supports_attachments = True
        self.supports_inline_images = True
        self.supports_templates = True
        self.supports_tracking = True
        self.supports_bulk_send = True
        self.max_recipients_per_message = 1000
        self.max_attachment_size_mb = 30
    
    async def configure(self, config: Dict[str, Any]) -> None:
        """Configure SendGrid with API key and defaults"""
        self.config = config
        self._validate_config(["sendgrid_api_key", "from_address"])
        
        self.api_key = config["sendgrid_api_key"]
        self.default_from_address = config["from_address"]
        self.default_from_name = config.get("from_name", "LaborForge")
        
        # Initialize SendGrid client
        try:
            from sendgrid import SendGridAPIClient
            self.client = SendGridAPIClient(self.api_key)
            self.is_configured = True
            logger.info("SendGrid provider configured successfully")
        except ImportError:
            logger.error("sendgrid package not installed. Run: pip install sendgrid")
            raise
        except Exception as e:
            logger.error(f"Failed to configure SendGrid: {e}")
            raise
    
    async def send_email(self, message: EmailMessage) -> EmailResult:
        """Send email via SendGrid Mail API"""
        self._start_operation()
        
        try:
            # Validate message
            is_valid, error_msg = await self.validate_message(message)
            if not is_valid:
                return EmailResult(success=False, error_message=error_msg)
            
            # Build SendGrid mail object
            from sendgrid.helpers.mail import Mail, Attachment, FileContent, FileName, FileType, Disposition
            
            from_email = message.from_address or self.default_from_address
            from_name = message.from_name or self.default_from_name
            
            mail = Mail(
                from_email=(from_email, from_name),
                to_emails=message.to,
                subject=message.subject,
                plain_text_content=message.body,
                html_content=message.body_html
            )
            
            # Add CC recipients
            if message.cc:
                for cc_email in message.cc:
                    mail.add_cc(cc_email)
            
            # Add BCC recipients
            if message.bcc:
                for bcc_email in message.bcc:
                    mail.add_bcc(bcc_email)
            
            # Add reply-to
            if message.reply_to:
                mail.reply_to = message.reply_to
            
            # Add custom headers
            if message.headers:
                for key, value in message.headers.items():
                    mail.add_header(key, value)
            
            # Add attachments
            for attachment in message.attachments:
                encoded = base64.b64encode(attachment.content).decode()
                sg_attachment = Attachment(
                    FileContent(encoded),
                    FileName(attachment.filename),
                    FileType(attachment.content_type),
                    Disposition('inline' if attachment.inline else 'attachment')
                )
                if attachment.content_id:
                    sg_attachment.content_id = attachment.content_id
                mail.add_attachment(sg_attachment)
            
            # Add tracking tags
            if message.tags:
                mail.add_category(message.tags[0])  # SendGrid supports one category
            
            # Send email
            response = self.client.send(mail)
            
            self._end_operation(success=True)
            
            return EmailResult(
                success=True,
                message_id=response.headers.get("X-Message-Id"),
                provider_response={
                    "status_code": response.status_code,
                    "headers": dict(response.headers)
                }
            )
            
        except Exception as e:
            self._end_operation(success=False)
            logger.error(f"SendGrid send failed: {e}", exc_info=True)
            return EmailResult(
                success=False,
                error_message=str(e)
            )
    
    async def send_bulk(self, messages: List[EmailMessage]) -> List[EmailResult]:
        """Send multiple emails via SendGrid"""
        results = []
        for message in messages:
            result = await self.send_email(message)
            results.append(result)
            
            # Respect rate limits
            if self.rate_limit_per_second:
                await asyncio.sleep(1.0 / self.rate_limit_per_second)
        
        return results
    
    async def verify_email(self, email: str) -> bool:
        """Basic email validation (SendGrid doesn't provide verification API)"""
        return self._validate_email_address(email)
    
    # ==================== INBOUND SUPPORT ====================
    
    async def supports_inbound(self) -> bool:
        """SendGrid supports inbound via Inbound Parse webhook"""
        return True
    
    async def setup_inbound(self, inbound_config: Dict[str, Any]) -> Dict[str, Any]:
        """
        Setup SendGrid Inbound Parse.
        
        Returns instructions for user to configure at SendGrid dashboard.
        """
        ecosystem_id = inbound_config.get("ecosystem_id")
        webhook_url = inbound_config.get("webhook_url")  # e.g., https://your-domain.com
        
        # Generate webhook path
        webhook_path = f"/api/webhooks/email/{ecosystem_id}/sendgrid"
        full_webhook_url = f"{webhook_url}{webhook_path}"
        
        return {
            "method": "webhook",
            "webhook_path": webhook_path,
            "webhook_url": full_webhook_url,
            "instructions": f"""
SendGrid Inbound Parse Setup:

1. Log in to SendGrid dashboard (https://app.sendgrid.com/)
2. Navigate to: Settings → Inbound Parse
3. Click "Add Host & URL"
4. Configure:
   - Subdomain: Choose a subdomain (e.g., 'mail' or leave blank for root)
   - Domain: Your domain (e.g., acme-corp.laborforge)
   - URL: {full_webhook_url}
   - Check "POST the raw, full MIME message"
5. Update your domain's MX records:
   - Type: MX
   - Host: @ (or your subdomain)
   - Value: mx.sendgrid.net
   - Priority: 10
6. Test by sending email to any agent email address

Your agents will automatically receive and process emails!
            """.strip(),
            "mx_records": [
                {"type": "MX", "host": "@", "value": "mx.sendgrid.net", "priority": 10}
            ],
            "docs_url": "https://docs.sendgrid.com/for-developers/parsing-email/setting-up-the-inbound-parse-webhook"
        }
    
    async def parse_inbound_webhook(self, request) -> InboundEmail:
        """
        Parse SendGrid Inbound Parse webhook payload.
        
        Payload structure (multipart/form-data):
        - to: Recipient email (agent's email)
        - from: Sender email
        - subject: Email subject
        - text: Plain text body
        - html: HTML body
        - attachments: Number of attachments
        - attachment1, attachment2, ... : Attachment data
        - headers: Email headers (JSON)
        - envelope: SMTP envelope (JSON)
        """
        try:
            form_data = await request.form()
            
            # Extract core fields
            from_email = form_data.get("from", "")
            to_email = form_data.get("to", "")
            subject = form_data.get("subject", "")
            body_text = form_data.get("text", "")
            body_html = form_data.get("html")
            
            # Parse from name (format: "Name <email@domain.com>")
            from_name = None
            if "<" in from_email:
                from_name = from_email.split("<")[0].strip().strip('"')
                from_email = from_email.split("<")[1].split(">")[0].strip()
            
            # Parse CC (if present)
            cc = form_data.get("cc", "").split(",") if form_data.get("cc") else []
            cc = [email.strip() for email in cc if email.strip()]
            
            # Parse headers
            import json
            headers = json.loads(form_data.get("headers", "{}"))
            message_id = headers.get("Message-ID")
            in_reply_to = headers.get("In-Reply-To")
            references_str = headers.get("References", "")
            references = [ref.strip() for ref in references_str.split() if ref.strip()]
            
            # Parse attachments
            attachments = []
            attachment_count = int(form_data.get("attachments", 0))
            
            for i in range(1, attachment_count + 1):
                att_key = f"attachment{i}"
                att_info_key = f"attachment-info"
                
                if att_key in form_data:
                    att_file = form_data[att_key]
                    
                    # Get attachment info if available
                    att_info = {}
                    if att_info_key in form_data:
                        try:
                            att_info = json.loads(form_data[att_info_key])
                            if isinstance(att_info, dict) and str(i) in att_info:
                                att_info = att_info[str(i)]
                        except:
                            pass
                    
                    content = await att_file.read()
                    
                    attachments.append(EmailAttachment(
                        filename=att_file.filename or att_info.get("filename", f"attachment{i}"),
                        content=content,
                        content_type=att_file.content_type or att_info.get("type", "application/octet-stream"),
                        inline=False
                    ))
            
            # Parse spam score
            spam_score = None
            spf_result = headers.get("Received-SPF", "").split()[0].lower() if "Received-SPF" in headers else None
            dkim_result = headers.get("DKIM-Signature") is not None
            
            logger.info(f"Parsed SendGrid inbound email: {from_email} → {to_email} (subject: {subject})")
            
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
                provider_name="sendgrid",
                provider_metadata={
                    "envelope": form_data.get("envelope"),
                    "spam_score": spam_score,
                    "charsets": form_data.get("charsets")
                },
                spf_result=spf_result,
                dkim_result="pass" if dkim_result else None
            )
            
        except Exception as e:
            logger.error(f"Failed to parse SendGrid webhook: {e}", exc_info=True)
            raise
    
    async def validate_inbound_webhook(self, request) -> bool:
        """
        Validate SendGrid webhook.

        SendGrid Inbound Parse doesn't include signature validation, so we:
        1. Validate against SendGrid's published IP ranges
        2. Support optional custom header authentication
        """
        # SendGrid's IP ranges for Inbound Parse (as of 2025)
        # These should be periodically verified against SendGrid's documentation
        # https://docs.sendgrid.com/for-developers/parsing-email/setting-up-the-inbound-parse-webhook
        SENDGRID_IPS = [
            "167.89.0.0/17",   # SendGrid IP range
            "208.117.48.0/20", # SendGrid IP range
            "50.31.32.0/19",   # SendGrid IP range
        ]

        # Check if IP validation is configured (default: enabled)
        enable_ip_validation = self.config.get("webhook_ip_validation", True)

        if enable_ip_validation:
            # Allow additional custom IPs from config
            custom_ips = self.config.get("webhook_allowed_ips", [])
            allowed_ips = SENDGRID_IPS + custom_ips

            if not self._validate_ip_allowlist(request, allowed_ips):
                logger.warning("SendGrid webhook rejected: IP not in allowlist")
                return False

        # Check optional basic auth header
        basic_auth_user = self.config.get("webhook_basic_auth_user")
        basic_auth_pass = self.config.get("webhook_basic_auth_password")

        if basic_auth_user and basic_auth_pass:
            import base64
            auth_header = request.headers.get("Authorization", "")
            if auth_header.startswith("Basic "):
                try:
                    credentials = base64.b64decode(auth_header[6:]).decode()
                    user, password = credentials.split(":", 1)
                    if user != basic_auth_user or password != basic_auth_pass:
                        logger.warning("SendGrid webhook rejected: Invalid basic auth credentials")
                        return False
                except Exception:
                    logger.warning("SendGrid webhook rejected: Malformed Authorization header")
                    return False
            else:
                logger.warning("SendGrid webhook rejected: Missing Authorization header")
                return False

        return True
    
    async def health_check(self) -> bool:
        """Check SendGrid API connectivity"""
        try:
            # Test API key by fetching API key scopes
            response = self.client.client.api_keys.get()
            return response.status_code == 200
        except Exception as e:
            logger.error(f"SendGrid health check failed: {e}")
            return False

