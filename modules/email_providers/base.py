"""
Base Email Provider Interface

Defines the core interface and data structures for email providers.
All email providers must implement this interface.
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import logging

logger = logging.getLogger(__name__)


class EmailPriority(Enum):
    """Email priority levels"""
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


@dataclass
class EmailAttachment:
    """Email attachment data"""
    filename: str
    content: bytes
    content_type: str
    inline: bool = False  # For inline images
    content_id: Optional[str] = None  # For referencing inline images


@dataclass
class EmailMessage:
    """Email message structure"""
    to: List[str]  # Recipient email addresses
    subject: str
    body: str
    body_html: Optional[str] = None  # HTML version of body
    from_address: Optional[str] = None  # Override default sender
    from_name: Optional[str] = None  # Sender display name
    reply_to: Optional[str] = None
    cc: List[str] = field(default_factory=list)
    bcc: List[str] = field(default_factory=list)
    attachments: List[EmailAttachment] = field(default_factory=list)
    headers: Dict[str, str] = field(default_factory=dict)
    priority: EmailPriority = EmailPriority.NORMAL
    tags: List[str] = field(default_factory=list)  # For tracking/categorization
    metadata: Dict[str, Any] = field(default_factory=dict)  # Provider-specific data


@dataclass
class EmailResult:
    """Result of an email send operation"""
    success: bool
    message_id: Optional[str] = None
    provider_response: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    rejected_recipients: List[str] = field(default_factory=list)


@dataclass
class InboundEmail:
    """
    Parsed inbound email data (provider-agnostic).
    
    All email providers parse their inbound webhooks/IMAP into this format.
    """
    # Core required fields (no defaults)
    from_email: str
    to_email: str  # Which agent email received this
    subject: str
    body_text: str
    
    # Optional core fields (with defaults)
    from_name: Optional[str] = None
    body_html: Optional[str] = None
    
    # Headers and metadata for threading (all optional)
    message_id: Optional[str] = None  # Email Message-ID header
    in_reply_to: Optional[str] = None  # For threading (replies)
    references: List[str] = field(default_factory=list)  # Email thread chain
    cc: List[str] = field(default_factory=list)
    
    # Attachments (optional)
    attachments: List[EmailAttachment] = field(default_factory=list)
    
    # Provider metadata (all optional with defaults)
    provider_name: str = ""  # "sendgrid", "smtp", "mailgun", etc.
    provider_metadata: Dict[str, Any] = field(default_factory=dict)
    received_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    
    # Email quality/spam indicators (all optional)
    spam_score: Optional[float] = None
    spf_result: Optional[str] = None  # "pass", "fail", "neutral"
    dkim_result: Optional[str] = None  # "pass", "fail"


class BaseEmailProvider(ABC):
    """Base interface for all email providers"""
    
    def __init__(self):
        self.name = self.__class__.__name__
        self.is_configured = False
        self.config = {}
        
        # Provider capabilities
        self.supports_html = True
        self.supports_attachments = True
        self.supports_inline_images = False
        self.supports_bulk_send = False
        self.supports_templates = False
        self.supports_tracking = False
        self.max_recipients_per_message = 50
        self.max_attachment_size_mb = 25
        self.daily_sending_limit = None  # None = unlimited
        
        # Performance settings
        self.timeout = 30  # seconds
        self.retry_attempts = 3
        self.rate_limit_per_second = None  # None = no rate limit
        
        # Monitoring
        self.request_id = None
        self.operation_start = None

    async def ensure_configured(self) -> None:
        """
        Ensure this provider is configured before use.

        Several call sites historically instantiated providers and scheduled `configure()`
        asynchronously, which can race with `send_email()` and lead to partially-initialized
        provider state.
        """
        if self.is_configured:
            return
        if not isinstance(self.config, dict) or not self.config:
            raise ValueError(f"Email provider {self.name} is not configured (missing config)")
        await self.configure(self.config)
    
    @abstractmethod
    async def configure(self, config: Dict[str, Any]) -> None:
        """
        Configure the email provider with connection details.
        
        Args:
            config: Provider-specific configuration dictionary
        """
        pass
    
    @abstractmethod
    async def send_email(self, message: EmailMessage) -> EmailResult:
        """
        Send a single email message.
        
        Args:
            message: EmailMessage instance with message details
            
        Returns:
            EmailResult with send status and details
        """
        pass
    
    @abstractmethod
    async def send_bulk(self, messages: List[EmailMessage]) -> List[EmailResult]:
        """
        Send multiple email messages (if supported).
        
        Args:
            messages: List of EmailMessage instances
            
        Returns:
            List of EmailResult for each message
        """
        pass
    
    @abstractmethod
    async def verify_email(self, email: str) -> bool:
        """
        Verify if an email address is valid (if supported).
        
        Args:
            email: Email address to verify
            
        Returns:
            True if valid, False otherwise
        """
        pass
    
    # ==================== INBOUND EMAIL METHODS ====================
    # Optional - implement these if provider supports receiving emails
    
    async def supports_inbound(self) -> bool:
        """
        Does this provider support receiving emails?
        
        Returns:
            True if inbound is supported, False otherwise
        """
        return False
    
    async def setup_inbound(self, inbound_config: Dict[str, Any]) -> Dict[str, Any]:
        """
        Setup inbound email handling for this provider.
        
        Args:
            inbound_config: Configuration for inbound setup
                - ecosystem_id: Ecosystem ID
                - webhook_url: Base webhook URL (e.g., https://your-domain.com)
                - imap_host: IMAP server host (for IMAP providers)
                - imap_username: IMAP username
                - imap_password: IMAP password
        
        Returns:
            Dict with setup instructions and configuration
            {
                "method": "webhook" | "imap",
                "webhook_url": "https://...",
                "instructions": "Step-by-step setup guide...",
                "mx_records": [{"type": "MX", "value": "..."}]
            }
        """
        raise NotImplementedError(f"Inbound not supported for {self.name}")
    
    async def parse_inbound_webhook(self, request) -> InboundEmail:
        """
        Parse provider-specific webhook payload into InboundEmail.
        
        Called by the webhook endpoint when provider sends inbound email.
        
        Args:
            request: FastAPI Request object with webhook payload
            
        Returns:
            InboundEmail with parsed data
        """
        raise NotImplementedError(f"Webhook inbound not supported for {self.name}")
    
    async def validate_inbound_webhook(self, request) -> bool:
        """
        Validate webhook signature/authentication.

        Prevents spam and spoofing by verifying webhook came from provider.

        Args:
            request: FastAPI Request object with webhook payload

        Returns:
            True if webhook is valid, False otherwise
        """
        # Default: trust all webhooks (override for production)
        return True

    def _get_client_ip(self, request) -> str:
        """
        Extract the real client IP from request, handling proxies.

        Checks X-Forwarded-For and X-Real-IP headers before falling back
        to the direct client IP.
        """
        # Check for forwarded headers (behind load balancer/proxy)
        forwarded_for = request.headers.get("X-Forwarded-For")
        if forwarded_for:
            # Take the first IP in the chain (original client)
            return forwarded_for.split(",")[0].strip()

        real_ip = request.headers.get("X-Real-IP")
        if real_ip:
            return real_ip.strip()

        # Fall back to direct client IP
        if hasattr(request, "client") and request.client:
            return request.client.host

        return ""

    def _validate_ip_allowlist(self, request, allowed_ips: list) -> bool:
        """
        Validate that the request comes from an allowed IP address.

        This is a fallback validation method for providers that don't
        support webhook signatures (like Postmark inbound webhooks).

        Args:
            request: FastAPI Request object
            allowed_ips: List of allowed IP addresses or CIDR ranges

        Returns:
            True if client IP is in allowlist, False otherwise
        """
        import ipaddress

        client_ip = self._get_client_ip(request)
        if not client_ip:
            logger.warning("Could not determine client IP for webhook validation")
            return False

        try:
            client_addr = ipaddress.ip_address(client_ip)
        except ValueError:
            logger.warning(f"Invalid client IP address: {client_ip}")
            return False

        for allowed in allowed_ips:
            try:
                # Check if it's a CIDR range
                if "/" in allowed:
                    if client_addr in ipaddress.ip_network(allowed, strict=False):
                        return True
                else:
                    if client_addr == ipaddress.ip_address(allowed):
                        return True
            except ValueError:
                logger.warning(f"Invalid IP in allowlist: {allowed}")
                continue

        logger.warning(f"Webhook from unauthorized IP: {client_ip}")
        return False
    
    async def poll_inbound_emails(self, inbound_config: Dict[str, Any]) -> List[InboundEmail]:
        """
        Poll for new inbound emails (for IMAP-based providers).
        
        Called by scheduled task to fetch new emails from IMAP server.
        
        Args:
            inbound_config: IMAP configuration
                - imap_host: IMAP server host
                - imap_port: IMAP port (default 993)
                - imap_username: IMAP username
                - imap_password: IMAP password
                - use_ssl: Whether to use SSL (default True)
        
        Returns:
            List of InboundEmail objects for new emails
        """
        raise NotImplementedError(f"IMAP polling not supported for {self.name}")
    
    # ==================== END INBOUND METHODS ====================
    
    # Optional methods with default implementations
    async def get_sending_stats(self) -> Dict[str, Any]:
        """Get sending statistics (if supported)"""
        return {
            "provider": self.name,
            "daily_limit": self.daily_sending_limit,
            "daily_sent": None,
            "rate_limit_per_second": self.rate_limit_per_second
        }
    
    async def validate_message(self, message: EmailMessage) -> tuple[bool, Optional[str]]:
        """
        Validate an email message before sending.
        
        Returns:
            Tuple of (is_valid, error_message)
        """
        # Validate recipients
        if not message.to:
            return False, "At least one recipient required"
        
        if len(message.to) + len(message.cc) + len(message.bcc) > self.max_recipients_per_message:
            return False, f"Too many recipients (max: {self.max_recipients_per_message})"
        
        # Validate subject and body
        if not message.subject:
            return False, "Subject required"
        
        if not message.body and not message.body_html:
            return False, "Message body required"
        
        # Validate attachments
        if message.attachments:
            if not self.supports_attachments:
                return False, f"Provider {self.name} does not support attachments"
            
            total_size_mb = sum(len(att.content) for att in message.attachments) / (1024 * 1024)
            if total_size_mb > self.max_attachment_size_mb:
                return False, f"Total attachment size exceeds {self.max_attachment_size_mb}MB"
        
        # Validate HTML support
        if message.body_html and not self.supports_html:
            return False, f"Provider {self.name} does not support HTML emails"
        
        return True, None
    
    async def send_template_email(self, template_id: str, to: List[str], 
                                  template_data: Dict[str, Any]) -> EmailResult:
        """Send email using provider's template system (if supported)"""
        if not self.supports_templates:
            return EmailResult(
                success=False,
                error_message=f"Provider {self.name} does not support templates"
            )
        
        raise NotImplementedError(f"Template email not implemented for {self.name}")
    
    # Utility methods
    def _generate_request_id(self) -> str:
        """Generate a unique request ID for tracking"""
        import uuid
        return str(uuid.uuid4())
    
    def _start_operation(self) -> None:
        """Start timing an operation"""
        self.operation_start = datetime.now(timezone.utc)
        self.request_id = self._generate_request_id()
        logger.debug(f"Started operation {self.request_id} for {self.name}")
    
    def _end_operation(self, success: bool = True) -> None:
        """End timing an operation"""
        if self.operation_start:
            duration = (datetime.now(timezone.utc) - self.operation_start).total_seconds()
            status = "success" if success else "failed"
            logger.debug(f"Operation {self.request_id} completed with {status} in {duration:.3f}s")
    
    def _validate_config(self, required_keys: List[str]) -> None:
        """Validate that required configuration keys are present"""
        missing_keys = [key for key in required_keys if key not in self.config]
        if missing_keys:
            raise ValueError(f"Missing required configuration keys: {missing_keys}")
    
    def _validate_email_address(self, email: str) -> bool:
        """Basic email address validation"""
        import re
        pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
        return re.match(pattern, email) is not None
    
    async def health_check(self) -> bool:
        """Check if the email provider is healthy and accessible"""
        try:
            # Try to verify a test email address
            return await self.verify_email("test@example.com")
        except Exception as e:
            logger.error(f"Health check failed for {self.name}: {e}")
            return False
    
    def get_capabilities(self) -> Dict[str, Any]:
        """Get provider capabilities and configuration"""
        return {
            "name": self.name,
            "supports_html": self.supports_html,
            "supports_attachments": self.supports_attachments,
            "supports_inline_images": self.supports_inline_images,
            "supports_bulk_send": self.supports_bulk_send,
            "supports_templates": self.supports_templates,
            "supports_tracking": self.supports_tracking,
            "max_recipients_per_message": self.max_recipients_per_message,
            "max_attachment_size_mb": self.max_attachment_size_mb,
            "daily_sending_limit": self.daily_sending_limit,
            "timeout": self.timeout,
            "retry_attempts": self.retry_attempts,
            "rate_limit_per_second": self.rate_limit_per_second,
            "is_configured": self.is_configured
        }

