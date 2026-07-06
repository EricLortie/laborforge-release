"""
SMTP Email Provider

Standard SMTP implementation for sending emails. Suitable for:
- Local development with MailHog/Mailpit
- Self-hosted SMTP servers
- Gmail/Office365 with app passwords
"""

import asyncio
import re
import smtplib
import ssl
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email import encoders
from typing import Dict, Any, List, Optional, Pattern
import logging

from modules.email_providers.base import (
    BaseEmailProvider,
    EmailMessage,
    EmailResult,
    EmailAttachment,
    EmailPriority
)

logger = logging.getLogger(__name__)


class SMTPEmailProvider(BaseEmailProvider):
    """SMTP email provider implementation"""
    
    def __init__(self, config: Dict[str, Any] = None):
        super().__init__()
        self.smtp_host = None
        self.smtp_port = None
        self.smtp_user = None
        self.smtp_password = None
        self.use_tls = True
        self.use_ssl = False
        self.default_from_address = None
        self.default_from_name = None
        
        # Configure capabilities
        self.supports_html = True
        self.supports_attachments = True
        self.supports_inline_images = True
        self.supports_bulk_send = True
        self.max_recipients_per_message = 100
        self.max_attachment_size_mb = 25
        
        # Configuration is applied lazily via BaseEmailProvider.ensure_configured()
        # to avoid race conditions between configure() and send_email().
        if isinstance(config, dict) and config:
            self.config = config
    
    async def configure(self, config: Dict[str, Any]) -> None:
        """Configure SMTP provider"""
        self.config = config
        
        # Validate required configuration
        required_keys = ["smtp_host", "smtp_port"]
        self._validate_config(required_keys)
        
        self.smtp_host = config.get("smtp_host")
        self.smtp_port = int(config.get("smtp_port", 587))
        self.smtp_user = config.get("smtp_user")
        self.smtp_password = config.get("smtp_password")
        self.use_tls = config.get("use_tls", True)
        self.use_ssl = config.get("use_ssl", False)
        self.default_from_address = config.get("from_address", self.smtp_user)
        self.default_from_name = config.get("from_name", "LaborForge")
        
        # Override capabilities if specified
        self.max_recipients_per_message = config.get("max_recipients", 100)
        self.timeout = config.get("timeout", 30)
        
        self.is_configured = True
        logger.info(f"SMTP provider configured: {self.smtp_host}:{self.smtp_port}")
    
    async def send_email(self, message: EmailMessage) -> EmailResult:
        """Send a single email via SMTP"""
        self._start_operation()
        
        try:
            # Validate message
            is_valid, error_msg = await self.validate_message(message)
            if not is_valid:
                return EmailResult(success=False, error_message=error_msg)
            
            # Build MIME message
            mime_msg = await self._build_mime_message(message)
            
            # Send via SMTP
            await self._send_via_smtp(mime_msg, message.to + message.cc + message.bcc)
            
            self._end_operation(success=True)
            
            return EmailResult(
                success=True,
                message_id=self.request_id,
                provider_response={"smtp_host": self.smtp_host}
            )
            
        except Exception as e:
            self._end_operation(success=False)
            logger.error(f"Failed to send email via SMTP: {e}")
            return EmailResult(
                success=False,
                error_message=str(e)
            )
    
    async def send_bulk(self, messages: List[EmailMessage]) -> List[EmailResult]:
        """Send multiple emails"""
        results = []
        for message in messages:
            result = await self.send_email(message)
            results.append(result)
            
            # Simple rate limiting
            if self.rate_limit_per_second:
                await asyncio.sleep(1.0 / self.rate_limit_per_second)
        
        return results
    
    async def verify_email(self, email: str) -> bool:
        """Basic email validation (SMTP doesn't support verification)"""
        return self._validate_email_address(email)
    
    async def _build_mime_message(self, message: EmailMessage) -> MIMEMultipart:
        """Build MIME message from EmailMessage"""
        # Create multipart message
        if message.attachments or message.body_html:
            mime_msg = MIMEMultipart("alternative" if message.body_html and not message.attachments else "mixed")
        else:
            mime_msg = MIMEMultipart()
        
        # Set headers
        from_address = message.from_address or self.default_from_address
        from_name = message.from_name or self.default_from_name
        
        if from_name:
            mime_msg["From"] = f"{from_name} <{from_address}>"
        else:
            mime_msg["From"] = from_address
        
        mime_msg["To"] = ", ".join(message.to)
        if message.cc:
            mime_msg["Cc"] = ", ".join(message.cc)
        mime_msg["Subject"] = message.subject
        
        if message.reply_to:
            mime_msg["Reply-To"] = message.reply_to
        
        # Add custom headers
        for key, value in message.headers.items():
            mime_msg[key] = value
        
        # Add priority header
        if message.priority != EmailPriority.NORMAL:
            priority_map = {
                EmailPriority.LOW: "5",
                EmailPriority.HIGH: "2",
                EmailPriority.URGENT: "1"
            }
            mime_msg["X-Priority"] = priority_map.get(message.priority, "3")
        
        # Add message body
        if message.body:
            text_part = MIMEText(message.body, "plain", "utf-8")
            mime_msg.attach(text_part)
        
        if message.body_html:
            html_part = MIMEText(message.body_html, "html", "utf-8")
            mime_msg.attach(html_part)
        
        # Add attachments
        for attachment in message.attachments:
            mime_part = MIMEBase("application", "octet-stream")
            mime_part.set_payload(attachment.content)
            encoders.encode_base64(mime_part)
            
            if attachment.inline and attachment.content_id:
                mime_part.add_header("Content-Disposition", "inline", filename=attachment.filename)
                mime_part.add_header("Content-ID", f"<{attachment.content_id}>")
            else:
                mime_part.add_header("Content-Disposition", "attachment", filename=attachment.filename)
            
            if attachment.content_type:
                mime_part.set_type(attachment.content_type)
            
            mime_msg.attach(mime_part)
        
        return mime_msg
    
    async def _send_via_smtp(self, mime_msg: MIMEMultipart, recipients: List[str]) -> None:
        """Send MIME message via SMTP connection"""
        # Run blocking SMTP operations in thread pool
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self._smtp_send, mime_msg, recipients)
    
    def _smtp_send(self, mime_msg: MIMEMultipart, recipients: List[str]) -> None:
        """Blocking SMTP send operation"""
        try:
            # Create SMTP connection
            if self.use_ssl:
                context = ssl.create_default_context()
                server = smtplib.SMTP_SSL(self.smtp_host, self.smtp_port, timeout=self.timeout, context=context)
            else:
                server = smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=self.timeout)
            
            try:
                # Use TLS if configured
                if self.use_tls and not self.use_ssl:
                    context = ssl.create_default_context()
                    server.starttls(context=context)
                
                # Authenticate if credentials provided
                if self.smtp_user and self.smtp_password:
                    server.login(self.smtp_user, self.smtp_password)
                
                # Send email
                server.send_message(mime_msg, to_addrs=recipients)
                
                logger.info(f"Email sent successfully via SMTP to {len(recipients)} recipients")
                
            finally:
                server.quit()
                
        except smtplib.SMTPException as e:
            logger.error(f"SMTP error: {e}")
            raise
        except Exception as e:
            logger.error(f"Failed to send email: {e}")
            raise
    
    async def health_check(self) -> bool:
        """Check SMTP server connectivity"""
        try:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, self._test_smtp_connection)
            return True
        except Exception as e:
            logger.error(f"SMTP health check failed: {e}")
            return False
    
    def _test_smtp_connection(self) -> None:
        """Test SMTP connection (blocking)"""
        if self.use_ssl:
            context = ssl.create_default_context()
            server = smtplib.SMTP_SSL(self.smtp_host, self.smtp_port, timeout=5, context=context)
        else:
            server = smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=5)
        
        try:
            if self.use_tls and not self.use_ssl:
                context = ssl.create_default_context()
                server.starttls(context=context)
            
            if self.smtp_user and self.smtp_password:
                server.login(self.smtp_user, self.smtp_password)
            
            server.noop()
        finally:
            server.quit()
    
    # ==================== INBOUND SUPPORT (IMAP) ====================
    
    async def supports_inbound(self) -> bool:
        """SMTP provider supports inbound via IMAP polling"""
        return True
    
    async def setup_inbound(self, inbound_config: Dict[str, Any]) -> Dict[str, Any]:
        """
        Setup IMAP polling for inbound emails.
        
        Returns instructions for configuring IMAP credentials.
        """
        ecosystem_id = inbound_config.get("ecosystem_id")
        
        return {
            "method": "imap",
            "polling_interval": 60,  # Default: check every 60 seconds
            "instructions": """
IMAP Inbound Setup:

1. Enable IMAP on your email server
2. Create a dedicated inbox for agent emails (recommended)
3. Configure email forwarding rules (optional):
   - Forward all agent emails to a catch-all inbox
   - Or: Set up individual IMAP credentials per agent
4. Provide IMAP credentials below:
   - IMAP Host: e.g., imap.gmail.com, outlook.office365.com
   - IMAP Port: Usually 993 (SSL) or 143 (TLS)
   - Username: Email address or IMAP username
   - Password: App password (for Gmail) or account password
5. System will poll for new emails every 60 seconds

Supported email providers:
- Gmail (imap.gmail.com:993, requires App Password)
- Office 365 (outlook.office365.com:993)
- Any IMAP-compliant server

For Gmail:
1. Enable 2-Factor Authentication
2. Generate App Password: https://myaccount.google.com/apppasswords
3. Use App Password for IMAP authentication
            """.strip(),
            "fields": [
                {"name": "imap_host", "label": "IMAP Host", "type": "text", "required": True, "placeholder": "imap.gmail.com"},
                {"name": "imap_port", "label": "IMAP Port", "type": "number", "required": True, "default": 993},
                {"name": "imap_username", "label": "IMAP Username", "type": "email", "required": True, "placeholder": "inbox@domain.com"},
                {"name": "imap_password", "label": "IMAP Password", "type": "password", "required": True, "placeholder": "App Password or Account Password"},
                {"name": "use_ssl", "label": "Use SSL", "type": "boolean", "default": True},
                {"name": "polling_interval", "label": "Polling Interval (seconds)", "type": "number", "default": 60, "min": 30}
            ]
        }
    
    # ------------------------------------------------------------------
    # Inbound-poll configuration helpers
    #
    # The IMAP poller historically only looked at ``INBOX`` and accepted
    # every message it found. Real mail flows need broader capture:
    # Gmail's tab system routes transactional mail (login codes, magic
    # links, account notices) to ``[Gmail]/All Mail`` or category labels
    # like ``Updates`` and ``Promotions``, so an INBOX-only poller will
    # silently miss them. And a busy inbox needs sender-side filtering
    # to keep dispatch noise low.
    #
    # The poller now reads two optional keys from ``inbound_config``:
    #   - ``imap_folders``: list of folder names to SELECT in order.
    #     Defaults to ``["INBOX"]`` (legacy behaviour preserved).
    #   - ``from_patterns``: list of regex patterns matched against the
    #     parsed ``from_email`` address. Empty / missing means accept
    #     every sender (legacy behaviour preserved).
    #
    # Both keys live in the existing JSONB ``inbound_config`` column —
    # no schema migration required.
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve_imap_folders(inbound_config: Dict[str, Any]) -> List[str]:
        """Return the list of IMAP folders to poll.

        Defaults to ``["INBOX"]`` if ``imap_folders`` is absent, not a
        list, or empty after coercion. Non-string entries are coerced
        to ``str`` and empties dropped.
        """
        folders = inbound_config.get("imap_folders")
        if isinstance(folders, list):
            cleaned = [str(f) for f in folders if f]
            if cleaned:
                return cleaned
        return ["INBOX"]

    @staticmethod
    def _compile_from_patterns(inbound_config: Dict[str, Any]) -> List[Pattern]:
        """Compile ``from_patterns`` from ``inbound_config``.

        Patterns are Python ``re`` regex strings compiled case-insensitively.
        Invalid regex are skipped with a warning rather than failing the
        whole poll (one bad pattern shouldn't blackhole every other
        sender filter).

        Returns an empty list when no patterns are configured, which the
        caller treats as "accept every sender".
        """
        patterns = inbound_config.get("from_patterns") or []
        if not isinstance(patterns, list):
            logger.warning(
                "Ignoring inbound_config.from_patterns: expected list, got %s",
                type(patterns).__name__,
            )
            return []
        compiled: List[Pattern] = []
        for raw in patterns:
            if not raw:
                continue
            try:
                compiled.append(re.compile(str(raw), re.IGNORECASE))
            except re.error as e:
                logger.warning(
                    "Skipping invalid from_pattern %r: %s", raw, e
                )
                continue
        return compiled

    @staticmethod
    def _matches_from_patterns(from_email: str, patterns: List[Pattern]) -> bool:
        """Return True if no patterns (= accept-all) or any pattern matches.

        Patterns search the parsed sender address (already unquoted and
        lowercased by ``poll_inbound_emails``). An empty ``from_email``
        is rejected when any pattern is configured — silent header
        loss shouldn't slip past a filter list.
        """
        if not patterns:
            return True
        if not from_email:
            return False
        return any(p.search(from_email) for p in patterns)

    async def poll_inbound_emails(self, inbound_config: Dict[str, Any]) -> List:
        """
        Poll IMAP server for new emails across one or more folders.

        Called by scheduled task to fetch unread emails. Iterates over
        every folder named in ``imap_folders`` (default ``["INBOX"]``)
        and optionally filters by ``from_patterns`` post-fetch.

        Args:
            inbound_config: IMAP configuration
                - imap_host: IMAP server host
                - imap_port: IMAP port (default 993)
                - imap_username: IMAP username
                - imap_password: IMAP password
                - use_ssl: Whether to use SSL (default True)
                - imap_folders: list[str] of folder names to poll
                  (default ``["INBOX"]``). For Gmail, common useful
                  additions are ``"[Gmail]/All Mail"``, ``"Updates"``,
                  ``"Promotions"``.
                - from_patterns: list[str] of regex patterns. If
                  present, only senders matching at least one pattern
                  are kept. Case-insensitive. Empty/missing = accept
                  every sender.

        Returns:
            List of InboundEmail objects from every polled folder,
            deduplicated by ``Message-ID``.
        """
        import imaplib
        import email as email_lib
        from email.header import decode_header
        from modules.email_providers.base import InboundEmail, EmailAttachment

        imap_host = inbound_config.get("imap_host")
        imap_port = inbound_config.get("imap_port", 993)
        imap_username = inbound_config.get("imap_username")
        imap_password = inbound_config.get("imap_password")
        use_ssl = inbound_config.get("use_ssl", True)
        folders = self._resolve_imap_folders(inbound_config)
        from_patterns_compiled = self._compile_from_patterns(inbound_config)

        if not all([imap_host, imap_username, imap_password]):
            missing = []
            if not imap_host:
                missing.append("imap_host")
            if not imap_username:
                missing.append("imap_username")
            if not imap_password:
                missing.append("imap_password")
            logger.warning("IMAP configuration incomplete (missing: %s)", missing)
            return []

        inbound_emails: List[InboundEmail] = []
        seen_message_ids: set = set()

        try:
            # Connect to IMAP server
            if use_ssl:
                imap = imaplib.IMAP4_SSL(imap_host, imap_port, timeout=10)
            else:
                imap = imaplib.IMAP4(imap_host, imap_port, timeout=10)

            # Login
            imap.login(imap_username, imap_password)

            for folder in folders:
                # Select folder. Per RFC 3501, mailbox names containing
                # spaces or other special characters must be wrapped in
                # double quotes — but ``imaplib.IMAP4.select`` does not
                # auto-quote, it sends the raw bytes. So Gmail folders
                # like ``[Gmail]/All Mail`` must be hand-quoted here;
                # otherwise the server returns ``BAD [Could not parse
                # command]``. Folders without spaces (``INBOX``,
                # ``Updates``) work either way; quoting unconditionally
                # is the safe move.
                if folder.startswith('"') and folder.endswith('"'):
                    folder_arg = folder
                else:
                    folder_arg = f'"{folder}"'
                try:
                    select_status, _ = imap.select(folder_arg)
                except Exception as e:
                    logger.warning(
                        "Could not select IMAP folder %r: %s", folder, e
                    )
                    continue
                if select_status != "OK":
                    logger.warning(
                        "IMAP SELECT %r returned status %s; skipping folder",
                        folder,
                        select_status,
                    )
                    continue

                # Search for UNSEEN (unread) emails
                status, messages = imap.search(None, "UNSEEN")

                if status != "OK":
                    logger.warning(
                        "IMAP search failed in folder %r: %s", folder, status
                    )
                    continue

                email_ids = messages[0].split()

                if not email_ids:
                    logger.debug("No new emails found in folder %r", folder)
                    continue

                logger.info(
                    "Found %d new email(s) in IMAP folder %r",
                    len(email_ids),
                    folder,
                )

                # Fetch and parse each email
                for email_id in email_ids:
                    try:
                        # Fetch email
                        status, msg_data = imap.fetch(email_id, "(RFC822)")

                        if status != "OK":
                            logger.warning(f"Failed to fetch email {email_id}")
                            continue

                        # Parse email
                        raw_email = msg_data[0][1]
                        msg = email_lib.message_from_bytes(raw_email)

                        # Decode headers
                        def decode_mime_header(header):
                            if header is None:
                                return ""
                            decoded = decode_header(header)
                            parts = []
                            for content, charset in decoded:
                                if isinstance(content, bytes):
                                    parts.append(content.decode(charset or "utf-8", errors="ignore"))
                                else:
                                    parts.append(content)
                            return " ".join(parts)

                        from_email = decode_mime_header(msg.get("From", ""))
                        to_email = decode_mime_header(msg.get("To", ""))
                        subject = decode_mime_header(msg.get("Subject", ""))
                        message_id = msg.get("Message-ID")
                        in_reply_to = msg.get("In-Reply-To")
                        references_str = msg.get("References", "")
                        references = [ref.strip() for ref in references_str.split() if ref.strip()]

                        # Parse from name
                        from_name = None
                        if "<" in from_email:
                            from_name = from_email.split("<")[0].strip().strip('"')
                            from_email = from_email.split("<")[1].split(">")[0].strip()

                        # Extract to email (clean up)
                        if "<" in to_email:
                            to_email = to_email.split("<")[1].split(">")[0].strip()

                        # Cross-folder dedup. Gmail exposes the same
                        # message under both INBOX and ``[Gmail]/All Mail``
                        # (and any label folder); the Message-ID is
                        # stable across all of them. Skip on second
                        # sighting so the dispatcher doesn't see the
                        # same email twice in a single poll pass.
                        if message_id and message_id in seen_message_ids:
                            logger.debug(
                                "Skipping duplicate Message-ID %s in folder %r",
                                message_id,
                                folder,
                            )
                            continue

                        # Sender allow-list. ``from_patterns_compiled``
                        # is empty when no filter is configured, in
                        # which case ``_matches_from_patterns`` is
                        # accept-all (legacy behaviour).
                        if not self._matches_from_patterns(
                            from_email, from_patterns_compiled
                        ):
                            logger.debug(
                                "Sender %r did not match from_patterns; dropping",
                                from_email,
                            )
                            continue

                        # Parse CC
                        cc_header = msg.get("Cc", "")
                        cc = [email.strip() for email in cc_header.split(",") if email.strip()]

                        # Get email body and attachments
                        body_text = ""
                        body_html = None
                        attachments = []

                        if msg.is_multipart():
                            for part in msg.walk():
                                content_type = part.get_content_type()
                                content_disposition = part.get("Content-Disposition")

                                try:
                                    if content_type == "text/plain" and not content_disposition:
                                        payload = part.get_payload(decode=True)
                                        charset = part.get_content_charset() or "utf-8"
                                        body_text = payload.decode(charset, errors="ignore")

                                    elif content_type == "text/html" and not content_disposition:
                                        payload = part.get_payload(decode=True)
                                        charset = part.get_content_charset() or "utf-8"
                                        body_html = payload.decode(charset, errors="ignore")

                                    elif content_disposition and "attachment" in content_disposition.lower():
                                        filename = part.get_filename()
                                        if filename:
                                            filename = decode_mime_header(filename)
                                            payload = part.get_payload(decode=True)
                                            attachments.append(EmailAttachment(
                                                filename=filename,
                                                content=payload,
                                                content_type=content_type
                                            ))
                                except Exception as e:
                                    logger.warning(f"Failed to parse email part: {e}")
                                    continue
                        else:
                            # Single part email
                            try:
                                payload = msg.get_payload(decode=True)
                                charset = msg.get_content_charset() or "utf-8"
                                body_text = payload.decode(charset, errors="ignore")
                            except Exception as e:
                                logger.warning(f"Failed to decode email body: {e}")
                                body_text = str(msg.get_payload())

                        # Create InboundEmail object
                        inbound_email = InboundEmail(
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
                            provider_name="smtp",
                            provider_metadata={
                                "imap_host": imap_host,
                                "email_id": email_id.decode(),
                                "imap_folder": folder,
                            }
                        )

                        if message_id:
                            seen_message_ids.add(message_id)
                        inbound_emails.append(inbound_email)
                        logger.info(
                            "Parsed email from folder %r: %s → %s (subject: %s)",
                            folder,
                            from_email,
                            to_email,
                            subject,
                        )

                    except Exception as e:
                        logger.error(f"Failed to parse email {email_id}: {e}", exc_info=True)
                        continue

            # Close and logout. ``close`` requires a selected mailbox;
            # the last ``select`` call leaves us in one (or nothing was
            # selected, in which case ``close`` no-ops).
            try:
                imap.close()
            except imaplib.IMAP4.error:
                pass
            imap.logout()

            logger.info(
                "Successfully fetched %d email(s) from IMAP across %d folder(s)",
                len(inbound_emails),
                len(folders),
            )
            return inbound_emails
            
        except imaplib.IMAP4.error as e:
            logger.error(f"IMAP error: {e}")
            return []
        except Exception as e:
            logger.error(f"Failed to poll IMAP inbox: {e}", exc_info=True)
            return []

