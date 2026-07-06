# Inbound Email - Streamlined Provider Enhancement

**Date**: 2025-10-18  
**Version**: 0.21.2  
**Status**: Implementation Plan

---

## 🎯 **The Streamlined Approach**

**DO NOT** build a separate inbound system.  
**DO** extend the existing `EmailProvider` system to support receiving.

**Key Principle**: Same provider for **both** send and receive (where supported)

---

## 📐 **Architecture: Extend What Exists**

### **Current State**

```python
# modules/email/base.py
class BaseEmailProvider(ABC):
    @abstractmethod
    async def send_email(self, message: EmailMessage) -> EmailResult
        """Send emails (implemented)"""
    
    @abstractmethod
    async def send_bulk(self, messages: List[EmailMessage]) -> List[EmailResult]:
        """Bulk send (implemented)"""
```

### **Enhanced State**

```python
# modules/email/base.py
class BaseEmailProvider(ABC):
    # EXISTING (no changes)
    @abstractmethod
    async def send_email(self, message: EmailMessage) -> EmailResult:
        """Send emails"""
    
    # NEW (optional, providers implement if they support inbound)
    async def supports_inbound(self) -> bool:
        """Does this provider support receiving emails?"""
        return False  # Default: no inbound support
    
    async def setup_inbound(self, inbound_config: Dict[str, Any]) -> Dict[str, Any]:
        """
        Setup inbound email handling.
        
        Returns:
            Dict with setup instructions for user
            Example: {"webhook_url": "https://...", "instructions": "..."}
        """
        raise NotImplementedError("Inbound not supported")
    
    async def parse_inbound_webhook(self, request: Request) -> InboundEmail:
        """
        Parse provider-specific webhook payload into InboundEmail.
        
        Called by /api/webhooks/email/{ecosystem_id}/{provider}
        """
        raise NotImplementedError("Inbound not supported")
    
    async def validate_inbound_webhook(self, request: Request) -> bool:
        """
        Validate webhook signature/authentication.
        
        Prevents spam/spoofing.
        """
        return True  # Override for signature validation
```

---

## 📦 **New Data Structures**

### **1. InboundEmail** (New)

```python
# modules/email/base.py

@dataclass
class InboundEmail:
    """Parsed inbound email data (provider-agnostic)"""
    
    # Core fields
    from_email: str
    from_name: Optional[str] = None
    to_email: str  # Which agent email received this
    subject: str
    body_text: str
    body_html: Optional[str] = None
    
    # Headers and metadata
    message_id: Optional[str] = None  # Email Message-ID header
    in_reply_to: Optional[str] = None  # For threading
    references: List[str] = field(default_factory=list)  # Email thread
    cc: List[str] = field(default_factory=list)
    
    # Attachments
    attachments: List[EmailAttachment] = field(default_factory=list)
    
    # Provider metadata
    provider_name: str = ""  # "sendgrid", "mailgun", etc.
    provider_metadata: Dict[str, Any] = field(default_factory=dict)
    received_at: datetime = field(default_factory=lambda: datetime.utcnow())
    
    # Spam/quality
    spam_score: Optional[float] = None
    spf_result: Optional[str] = None
    dkim_result: Optional[str] = None
```

---

## 🗄️ **Database Changes** (Minimal)

### **Extend EmailProvider Model**

```python
# modules/models.py

class EmailProvider(Base):
    __tablename__ = "email_providers"
    
    # EXISTING FIELDS (no changes)
    id = Column(Integer, primary_key=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"))
    provider_name = Column(String)  # "smtp", "sendgrid", etc.
    provider_config = Column(JSON)  # Outbound config
    is_default = Column(Boolean, default=False)
    is_active = Column(Boolean, default=True)
    daily_limit = Column(Integer, nullable=True)
    daily_sent_count = Column(Integer, default=0)
    last_reset_date = Column(Date, nullable=True)
    
    # NEW FIELDS (add these)
    supports_inbound = Column(Boolean, default=False)
    inbound_config = Column(JSON, nullable=True)
    # {
    #   "method": "webhook" | "imap",
    #   "webhook_path": "/api/webhooks/email/1/sendgrid",  # Auto-generated
    #   "imap_host": "imap.gmail.com",  # For SMTP/IMAP
    #   "imap_username": "inbox@domain.com",
    #   "imap_password": "encrypted",
    #   "polling_interval": 60,
    #   "last_poll_at": "2025-10-18T10:30:00Z"
    # }
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now())
    
    ecosystem = relationship("Ecosystem", back_populates="email_providers")
```

### **Migration**

```python
# alembic/versions/xxxxx_add_inbound_email_support.py

def upgrade():
    op.add_column('email_providers', 
        sa.Column('supports_inbound', sa.Boolean(), default=False))
    op.add_column('email_providers',
        sa.Column('inbound_config', sa.JSON(), nullable=True))

def downgrade():
    op.drop_column('email_providers', 'inbound_config')
    op.drop_column('email_providers', 'supports_inbound')
```

---

## 🔌 **Provider Implementations**

### **Provider Capabilities Matrix**

| Provider | Outbound | Inbound Method | Implementation |
|----------|----------|----------------|----------------|
| **SMTP** | ✅ | IMAP Polling | Extend `SMTPEmailProvider` |
| **SendGrid** | ✅ | Webhook | Create `SendGridEmailProvider` |
| **Mailgun** | ✅ | Webhook | Create `MailgunEmailProvider` |
| **Postmark** | ✅ | Webhook | Create `PostmarkEmailProvider` |
| **AWS SES** | ✅ | SNS → Lambda → Webhook | Create `AWSSESEmailProvider` |

---

### **Implementation 1: SendGrid (Webhook)**

```python
# modules/email/sendgrid.py (NEW FILE)

from sendgrid import SendGridAPIClient
from sendgrid.helpers.mail import Mail
from modules.email.base import BaseEmailProvider, EmailMessage, EmailResult, InboundEmail
import logging

logger = logging.getLogger(__name__)


class SendGridEmailProvider(BaseEmailProvider):
    """SendGrid email provider with inbound webhook support"""
    
    def __init__(self):
        super().__init__()
        self.api_key = None
        self.client = None
        
        # Capabilities
        self.supports_html = True
        self.supports_attachments = True
        self.supports_templates = True
        self.supports_tracking = True
    
    async def configure(self, config: Dict[str, Any]) -> None:
        """Configure SendGrid"""
        self.config = config
        self._validate_config(["sendgrid_api_key", "from_address"])
        
        self.api_key = config["sendgrid_api_key"]
        self.default_from_address = config["from_address"]
        self.default_from_name = config.get("from_name", "LaborForge")
        
        self.client = SendGridAPIClient(self.api_key)
        self.is_configured = True
        
        logger.info("SendGrid provider configured")
    
    async def send_email(self, message: EmailMessage) -> EmailResult:
        """Send email via SendGrid API"""
        try:
            is_valid, error_msg = await self.validate_message(message)
            if not is_valid:
                return EmailResult(success=False, error_message=error_msg)
            
            # Build SendGrid Mail object
            from_email = message.from_address or self.default_from_address
            mail = Mail(
                from_email=from_email,
                to_emails=message.to,
                subject=message.subject,
                plain_text_content=message.body,
                html_content=message.body_html
            )
            
            # Add CC/BCC
            if message.cc:
                for cc_email in message.cc:
                    mail.add_cc(cc_email)
            if message.bcc:
                for bcc_email in message.bcc:
                    mail.add_bcc(bcc_email)
            
            # Add attachments
            for attachment in message.attachments:
                import base64
                encoded = base64.b64encode(attachment.content).decode()
                mail.add_attachment(
                    filename=attachment.filename,
                    content=encoded,
                    type=attachment.content_type
                )
            
            # Send
            response = self.client.send(mail)
            
            return EmailResult(
                success=True,
                message_id=response.headers.get("X-Message-Id"),
                provider_response={"status_code": response.status_code}
            )
            
        except Exception as e:
            logger.error(f"SendGrid send failed: {e}")
            return EmailResult(success=False, error_message=str(e))
    
    async def send_bulk(self, messages: List[EmailMessage]) -> List[EmailResult]:
        """Send multiple emails"""
        results = []
        for message in messages:
            result = await self.send_email(message)
            results.append(result)
        return results
    
    async def verify_email(self, email: str) -> bool:
        """Basic email validation"""
        return self._validate_email_address(email)
    
    # ==================== INBOUND SUPPORT ====================
    
    async def supports_inbound(self) -> bool:
        """SendGrid supports inbound via Inbound Parse webhook"""
        return True
    
    async def setup_inbound(self, inbound_config: Dict[str, Any]) -> Dict[str, Any]:
        """
        Setup SendGrid Inbound Parse.
        
        Returns instructions for user to configure at SendGrid.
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

1. Log in to SendGrid dashboard
2. Go to Settings → Inbound Parse
3. Click "Add Host & URL"
4. Enter:
   - Domain: Your domain (e.g., acme-corp.laborforge)
   - URL: {full_webhook_url}
   - Check "POST the raw, full MIME message"
5. Configure MX records for your domain:
   - MX Record: mx.sendgrid.net (Priority 10)
6. Test by sending email to: any-agent@your-domain.com

Your agents will receive emails automatically!
            """.strip(),
            "mx_records": [
                {"type": "MX", "host": "@", "value": "mx.sendgrid.net", "priority": 10}
            ]
        }
    
    async def parse_inbound_webhook(self, request: Request) -> InboundEmail:
        """
        Parse SendGrid Inbound Parse webhook.
        
        Payload structure:
        {
            "to": "agent@domain.com",
            "from": "user@example.com",
            "subject": "Help request",
            "text": "Plain text body",
            "html": "<p>HTML body</p>",
            "attachments": "2",
            "attachment1": {...},
            "attachment2": {...}
        }
        """
        form_data = await request.form()
        
        # Extract core fields
        from_email = form_data.get("from", "")
        to_email = form_data.get("to", "")
        subject = form_data.get("subject", "")
        body_text = form_data.get("text", "")
        body_html = form_data.get("html")
        
        # Parse attachments
        attachments = []
        attachment_count = int(form_data.get("attachments", 0))
        for i in range(1, attachment_count + 1):
            att_key = f"attachment{i}"
            if att_key in form_data:
                att_data = form_data[att_key]
                attachments.append(EmailAttachment(
                    filename=att_data.filename,
                    content=await att_data.read(),
                    content_type=att_data.content_type
                ))
        
        # Extract headers
        message_id = form_data.get("headers", {}).get("Message-ID")
        in_reply_to = form_data.get("headers", {}).get("In-Reply-To")
        
        return InboundEmail(
            from_email=from_email,
            to_email=to_email,
            subject=subject,
            body_text=body_text,
            body_html=body_html,
            message_id=message_id,
            in_reply_to=in_reply_to,
            attachments=attachments,
            provider_name="sendgrid",
            provider_metadata=dict(form_data)
        )
    
    async def validate_inbound_webhook(self, request: Request) -> bool:
        """
        Validate SendGrid webhook signature.
        
        SendGrid signs webhooks with ECDSA (if configured).
        """
        # For MVP: trust all requests from SendGrid IPs
        # For production: implement ECDSA signature verification
        return True
```

---

### **Implementation 2: SMTP with IMAP Polling**

```python
# modules/email/smtp.py (ENHANCE EXISTING)

class SMTPEmailProvider(BaseEmailProvider):
    """SMTP email provider with IMAP inbound support"""
    
    # ... existing send_email() code stays the same ...
    
    # ==================== NEW INBOUND SUPPORT ====================
    
    async def supports_inbound(self) -> bool:
        """SMTP supports inbound via IMAP polling"""
        return True
    
    async def setup_inbound(self, inbound_config: Dict[str, Any]) -> Dict[str, Any]:
        """Setup IMAP polling for inbound emails"""
        return {
            "method": "imap",
            "instructions": """
IMAP Inbound Setup:

1. Enable IMAP on your email server
2. Create a catch-all inbox (e.g., inbox@your-domain.com)
3. Configure email forwarding:
   - Forward all agent emails to the catch-all inbox
4. Provide IMAP credentials below
5. System will poll for new emails every 60 seconds

Supported providers:
- Gmail (imap.gmail.com:993, use App Password)
- Office 365 (outlook.office365.com:993)
- Any IMAP server
            """.strip()
        }
    
    async def poll_inbound_emails(self, inbound_config: Dict[str, Any]) -> List[InboundEmail]:
        """
        Poll IMAP server for new emails.
        
        Called by scheduled task every N seconds.
        """
        import imaplib
        import email
        from email.header import decode_header
        
        imap_host = inbound_config["imap_host"]
        imap_port = inbound_config.get("imap_port", 993)
        imap_username = inbound_config["imap_username"]
        imap_password = inbound_config["imap_password"]
        
        # Connect to IMAP server
        imap = imaplib.IMAP4_SSL(imap_host, imap_port)
        imap.login(imap_username, imap_password)
        imap.select("INBOX")
        
        # Search for UNSEEN emails
        status, messages = imap.search(None, "UNSEEN")
        email_ids = messages[0].split()
        
        inbound_emails = []
        
        for email_id in email_ids:
            status, msg_data = imap.fetch(email_id, "(RFC822)")
            raw_email = msg_data[0][1]
            msg = email.message_from_bytes(raw_email)
            
            # Parse email
            from_email = msg["From"]
            to_email = msg["To"]
            subject = msg["Subject"]
            
            # Get body
            body_text = ""
            body_html = None
            attachments = []
            
            if msg.is_multipart():
                for part in msg.walk():
                    content_type = part.get_content_type()
                    
                    if content_type == "text/plain":
                        body_text = part.get_payload(decode=True).decode()
                    elif content_type == "text/html":
                        body_html = part.get_payload(decode=True).decode()
                    elif part.get_content_disposition() == "attachment":
                        attachments.append(EmailAttachment(
                            filename=part.get_filename(),
                            content=part.get_payload(decode=True),
                            content_type=content_type
                        ))
            else:
                body_text = msg.get_payload(decode=True).decode()
            
            inbound_email = InboundEmail(
                from_email=from_email,
                to_email=to_email,
                subject=subject,
                body_text=body_text,
                body_html=body_html,
                message_id=msg["Message-ID"],
                in_reply_to=msg.get("In-Reply-To"),
                attachments=attachments,
                provider_name="smtp",
                provider_metadata={}
            )
            
            inbound_emails.append(inbound_email)
        
        imap.close()
        imap.logout()
        
        return inbound_emails
```

---

## 🌐 **API Endpoints** (New)

### **Webhook Endpoint**

```python
# modules/api/email_webhooks.py (NEW FILE)

from fastapi import APIRouter, Request, Depends, HTTPException
from sqlalchemy.orm import Session
from modules.database import get_db
from modules.models import EmailProvider, Agent
from modules.email.factory import EmailProviderFactory
import logging

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/webhooks/email/{ecosystem_id}/{provider_name}")
async def receive_inbound_email(
    ecosystem_id: int,
    provider_name: str,
    request: Request,
    db: Session = Depends(get_db)
):
    """
    Universal webhook endpoint for inbound emails.
    
    Provider-specific parsing handled by provider class.
    """
    try:
        # Get provider configuration
        provider_config = db.query(EmailProvider).filter(
            EmailProvider.ecosystem_id == ecosystem_id,
            EmailProvider.provider_name == provider_name,
            EmailProvider.supports_inbound == True,
            EmailProvider.is_active == True
        ).first()
        
        if not provider_config:
            raise HTTPException(status_code=404, detail="Inbound provider not configured")
        
        # Get provider instance
        provider = EmailProviderFactory.get_provider(
            provider_name,
            provider_config.provider_config
        )
        
        # Validate webhook (signature verification)
        is_valid = await provider.validate_inbound_webhook(request)
        if not is_valid:
            logger.warning(f"Invalid webhook signature from {provider_name}")
            raise HTTPException(status_code=403, detail="Invalid signature")
        
        # Parse inbound email
        inbound_email = await provider.parse_inbound_webhook(request)
        
        logger.info(f"Received inbound email: {inbound_email.from_email} → {inbound_email.to_email}")
        
        # Find agent by email
        agent = db.query(Agent).filter(
            Agent.email == inbound_email.to_email,
            Agent.ecosystem_id == ecosystem_id,
            Agent.enabled == True
        ).first()
        
        if not agent:
            logger.warning(f"No agent found for email: {inbound_email.to_email}")
            return {"status": "no_agent", "message": "No agent configured for this email"}
        
        # Process inbound email (create conversation, trigger agent response)
        from modules.services.inbound_email_service import InboundEmailService
        
        email_service = InboundEmailService(db, ecosystem_id)
        conversation = await email_service.process_inbound_email(agent, inbound_email)
        
        return {
            "status": "received",
            "conversation_id": conversation.id,
            "agent_id": agent.id
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Webhook processing failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Webhook processing failed")
```

---

## 🔄 **Scheduled Task** (IMAP Polling)

```python
# modules/scheduler/inbound_email_polling.py (NEW FILE)

from modules.database import SessionLocal
from modules.models import EmailProvider
from modules.email.factory import EmailProviderFactory
from modules.services.inbound_email_service import InboundEmailService
import logging

logger = logging.getLogger(__name__)


async def poll_inbound_emails_job():
    """
    Poll IMAP servers for new emails.
    
    Runs every 60 seconds (configurable per provider).
    """
    db = SessionLocal()
    try:
        # Get all IMAP-based inbound providers
        providers = db.query(EmailProvider).filter(
            EmailProvider.supports_inbound == True,
            EmailProvider.is_active == True
        ).all()
        
        for provider_config in providers:
            inbound_config = provider_config.inbound_config
            
            # Only process IMAP providers
            if inbound_config.get("method") != "imap":
                continue
            
            try:
                # Get provider instance
                provider = EmailProviderFactory.get_provider(
                    provider_config.provider_name,
                    provider_config.provider_config
                )
                
                # Poll for new emails
                inbound_emails = await provider.poll_inbound_emails(inbound_config)
                
                if inbound_emails:
                    logger.info(f"Found {len(inbound_emails)} new emails for ecosystem {provider_config.ecosystem_id}")
                
                # Process each email
                email_service = InboundEmailService(db, provider_config.ecosystem_id)
                
                for inbound_email in inbound_emails:
                    # Find agent
                    from modules.models import Agent
                    agent = db.query(Agent).filter(
                        Agent.email == inbound_email.to_email,
                        Agent.ecosystem_id == provider_config.ecosystem_id
                    ).first()
                    
                    if agent:
                        await email_service.process_inbound_email(agent, inbound_email)
                    else:
                        logger.warning(f"No agent for {inbound_email.to_email}")
                
                # Update last poll time
                from datetime import datetime
                inbound_config["last_poll_at"] = datetime.utcnow().isoformat()
                provider_config.inbound_config = inbound_config
                db.commit()
                
            except Exception as e:
                logger.error(f"IMAP polling failed for provider {provider_config.id}: {e}")
                continue
    
    finally:
        db.close()


# Register with scheduler
def register_inbound_email_polling(scheduler):
    """Register the polling task"""
    from apscheduler.triggers.interval import IntervalTrigger
    
    scheduler.add_job(
        poll_inbound_emails_job,
        trigger=IntervalTrigger(seconds=60),  # Every 60 seconds
        id="poll_inbound_emails",
        name="Poll Inbound Emails (IMAP)",
        replace_existing=True
    )
    
    logger.info("Registered inbound email polling task (60s interval)")
```

---

## 🎯 **Streamlined Implementation Steps**

### **Phase 1: Foundation** (1 day)

1. ✅ Add `InboundEmail` dataclass to `modules/email/base.py`
2. ✅ Add inbound methods to `BaseEmailProvider` (with defaults)
3. ✅ Add `supports_inbound` and `inbound_config` columns to `EmailProvider` model
4. ✅ Run Alembic migration

### **Phase 2: Webhook Support** (1 day)

1. ✅ Create `modules/email/sendgrid.py` with full send + receive
2. ✅ Create `modules/api/email_webhooks.py` endpoint
3. ✅ Register SendGrid in factory
4. ✅ Test with SendGrid Inbound Parse

### **Phase 3: IMAP Support** (1 day)

1. ✅ Add `poll_inbound_emails()` to `SMTPEmailProvider`
2. ✅ Create `modules/scheduler/inbound_email_polling.py`
3. ✅ Register polling task
4. ✅ Test with Gmail IMAP

### **Phase 4: Processing Logic** (1 day)

1. ✅ Create `InboundEmailService` to handle:
   - Find or create conversation
   - Add email as message
   - Trigger agent response
   - Send reply via outbound provider
2. ✅ Test end-to-end flow

### **Phase 5: UI** (1 day)

1. ✅ Add "Enable Inbound" toggle to Email Provider settings
2. ✅ Show setup instructions when enabled
3. ✅ Add inbound activity log
4. ✅ Add "Send Test Email" feature

**Total: 5 days**

---

## 📦 **Package Requirements**

**Check what's already installed:**
```bash
docker-compose exec api pip list | grep -E "sendgrid|boto3|requests"
```

**Add if needed:**
```txt
# docker/requirements.txt
sendgrid>=6.11.0  # For SendGrid provider
boto3>=1.34.0     # Already installed (for AWS SES in future)
requests>=2.31.0  # Already installed (for Mailgun/Postmark)
```

**No new heavyweight dependencies - all lightweight!**

---

## ✅ **Benefits of This Approach**

1. **No duplication**: Use existing provider architecture
2. **Gradual rollout**: Add inbound per-provider as needed
3. **Backward compatible**: Existing providers still work
4. **Optional**: Providers without inbound just return `False`
5. **Testable**: Each provider is independent
6. **Maintainable**: Single source of truth per provider

---

## 🎯 **TL;DR**

**What We're Doing**:
- Extend `BaseEmailProvider` with optional inbound methods
- Add `InboundEmail` dataclass for parsed emails
- Add `supports_inbound` + `inbound_config` to `EmailProvider` model
- Implement inbound in each provider (SendGrid webhook, SMTP IMAP)
- Create webhook endpoint + polling task
- Wire up conversation creation + agent response

**What We're NOT Doing**:
- ❌ Building a separate inbound system
- ❌ Creating new tables for email conversations (use existing)
- ❌ Adding complex authentication systems (trust provider signatures)
- ❌ Reinventing email parsing (use provider SDKs)

**Effort**: 5 days, streamlined and clean.

---

**Document Version**: 1.0  
**Last Updated**: 2025-10-18  
**Status**: 📋 Ready to Implement  
**Estimated Effort**: 5 days

