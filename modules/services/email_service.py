"""
Email Service

Provides unified email operations using configurable email providers.
Integrates with the agential workflows system.
"""

import hashlib
import logging
from typing import Dict, Any, Optional, List, Tuple
from datetime import date
from sqlalchemy.orm import Session
from modules.comms.compliance import OptOutService
from modules.comms.instrumented_send import instrumented_send
from modules.models import EmailProvider
from modules.email_providers.base import EmailMessage, EmailResult, EmailAttachment, EmailPriority
from modules.services.agent_email_routing_service import resolve_outbound_email_route
from modules.services.email_provider_runtime import get_email_provider_instance_for_record

logger = logging.getLogger(__name__)


def _email_idempotency_key(
    ecosystem_id: int, message: EmailMessage, provider_name: str
) -> str:
    """Stable per-send key for DLQ deduplication.

    Hash the recipient list + subject + body prefix so the same logical
    message hitting the wrapper twice (e.g. legacy retry path) doesn't
    create two DLQ rows.
    """
    h = hashlib.sha256()
    h.update(str(ecosystem_id).encode())
    h.update(b"|")
    h.update(provider_name.encode())
    h.update(b"|")
    h.update(",".join(sorted(message.to or [])).encode())
    h.update(b"|")
    h.update((message.subject or "").encode())
    h.update(b"|")
    h.update((message.body or "")[:500].encode())
    return f"email:{h.hexdigest()[:32]}"


def _split_opted_out(
    opt_out_svc: OptOutService,
    ecosystem_id: int,
    addresses: List[str],
) -> Tuple[List[str], List[str]]:
    """Partition ``addresses`` into (sendable, blocked) by opt-out state.

    Used by ``send_email`` to per-recipient filter rather than blocking
    the whole send when one address has opted out. Order is preserved
    inside each list so callers reasoning about position-dependent
    metadata (per-recipient personalization, etc.) keep their indices.

    Closes the per-recipient half of P0-1 in the comms hardening backlog.
    """
    sendable: List[str] = []
    blocked: List[str] = []
    for addr in addresses:
        if not addr:
            continue
        if opt_out_svc.is_opted_out(
            ecosystem_id=ecosystem_id, channel="email", recipient=addr,
        ):
            blocked.append(addr)
        else:
            sendable.append(addr)
    return sendable, blocked


def _email_dlq_payload(message: EmailMessage) -> Dict[str, Any]:
    """JSONB-safe replay payload — drops binary attachments since they
    rarely round-trip well. Phase 1+ retry handlers can re-fetch from
    the original source if needed."""
    return {
        "to": list(message.to or []),
        "subject": message.subject,
        "body": message.body,
        "body_html": message.body_html,
        "from_address": message.from_address,
        "from_name": message.from_name,
        "reply_to": message.reply_to,
        "cc": list(message.cc or []),
        "bcc": list(message.bcc or []),
        "attachment_count": len(message.attachments or []),
        "tags": list(message.tags or []),
        "headers": dict(message.headers or {}),
        "metadata": dict(message.metadata or {}),
    }


class EmailService:
    """Unified email service with provider abstraction"""
    
    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
    
    def _get_default_provider(self) -> EmailProvider:
        """Get the default email provider for this ecosystem"""
        provider = self.db.query(EmailProvider).filter(
            EmailProvider.ecosystem_id == self.ecosystem_id,
            EmailProvider.is_default == True,
            EmailProvider.is_active == True
        ).first()
        
        if not provider:
            # Email is optional in the MVP/dev stack.
            raise ValueError(f"No active default email provider configured for ecosystem {self.ecosystem_id}")
        
        return provider
    
    async def _get_email_provider_instance(
        self,
        provider_name: str = None,
        provider_id: Optional[int] = None,
    ):
        """Get configured email provider instance."""
        if provider_id is not None:
            provider_config = self.db.query(EmailProvider).filter(
                EmailProvider.id == provider_id,
                EmailProvider.ecosystem_id == self.ecosystem_id,
                EmailProvider.is_active == True
            ).first()
        elif provider_name:
            provider_config = self.db.query(EmailProvider).filter(
                EmailProvider.ecosystem_id == self.ecosystem_id,
                EmailProvider.provider_name == provider_name,
                EmailProvider.is_active == True
            ).order_by(EmailProvider.is_default.desc(), EmailProvider.created_at.asc()).first()
        else:
            provider_config = self._get_default_provider()
        
        if not provider_config:
            requested = f"id={provider_id}" if provider_id is not None else (provider_name or "default")
            raise ValueError(f"Email provider {requested} not found or inactive")
        
        # Check daily limit
        if provider_config.daily_limit:
            # Reset counter if needed
            today = date.today()
            if provider_config.last_reset_date != today:
                provider_config.daily_sent_count = 0
                provider_config.last_reset_date = today
                self.db.commit()
            
            # Check if limit exceeded
            if provider_config.daily_sent_count >= provider_config.daily_limit:
                raise ValueError(
                    f"Daily sending limit ({provider_config.daily_limit}) exceeded for provider {provider_config.provider_name}"
                )
        
        # Create provider instance
        provider_instance = await get_email_provider_instance_for_record(
            self.db,
            self.ecosystem_id,
            provider_config,
        )
        
        return provider_instance, provider_config
    
    async def send_email(
        self,
        to: List[str],
        subject: str,
        body: str,
        body_html: Optional[str] = None,
        from_address: Optional[str] = None,
        from_name: Optional[str] = None,
        reply_to: Optional[str] = None,
        cc: List[str] = None,
        bcc: List[str] = None,
        attachments: List[EmailAttachment] = None,
        priority: EmailPriority = EmailPriority.NORMAL,
        tags: List[str] = None,
        metadata: Dict[str, Any] = None,
        headers: Optional[Dict[str, str]] = None,
        provider_name: str = None,
        provider_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> EmailResult:
        """
        Send an email using the configured provider.
        
        Args:
            to: List of recipient email addresses
            subject: Email subject
            body: Plain text body
            body_html: Optional HTML body
            from_address: Override default from address
            from_name: Sender display name
            reply_to: Reply-to address
            cc: CC recipients
            bcc: BCC recipients
            attachments: List of attachments
            priority: Email priority
            tags: Tags for categorization
            metadata: Additional metadata
            provider_name: Specific provider type to use (uses default if None)
            provider_id: Specific configured provider record to use
        
        Returns:
            EmailResult with send status
        """
        try:
            # Get provider instance
            provider, provider_config = await self._get_email_provider_instance(
                provider_name=provider_name,
                provider_id=provider_id,
            )

            # ----- Per-recipient opt-out filtering (P0-1 final piece) -----
            # Multi-recipient email gets split: opted-out addresses are
            # filtered out BEFORE the send rather than blocking the whole
            # send when one address is opted out. Sends to the survivors;
            # the rejected list comes back in EmailResult.rejected_recipients
            # so callers can surface partial success.
            opt_out_svc = OptOutService(self.db)
            sendable_to, blocked_to = _split_opted_out(
                opt_out_svc, self.ecosystem_id, list(to or []),
            )
            sendable_cc, blocked_cc = _split_opted_out(
                opt_out_svc, self.ecosystem_id, list(cc or []),
            )
            sendable_bcc, blocked_bcc = _split_opted_out(
                opt_out_svc, self.ecosystem_id, list(bcc or []),
            )
            blocked_total = blocked_to + blocked_cc + blocked_bcc

            if not sendable_to:
                # Every primary recipient opted out — no send happens.
                # cc/bcc-only sends aren't a thing for transactional email
                # (RFC 5322 + most providers require a To); treat this
                # as a clean refusal rather than a partial.
                logger.info(
                    "Email send refused: all %d primary recipient(s) opted out "
                    "(ecosystem=%s, provider=%s, blocked=%s)",
                    len(to or []), self.ecosystem_id,
                    provider_config.provider_name, blocked_to,
                )
                return EmailResult(
                    success=False,
                    error_message=(
                        "all primary recipients have opted out of email from "
                        "this ecosystem"
                    ),
                    rejected_recipients=blocked_total,
                )

            # Build email message with the filtered recipient lists.
            message = EmailMessage(
                to=sendable_to,
                subject=subject,
                body=body,
                body_html=body_html,
                from_address=from_address,
                from_name=from_name,
                reply_to=reply_to,
                cc=sendable_cc,
                bcc=sendable_bcc,
                attachments=attachments or [],
                priority=priority,
                tags=tags or [],
                headers=headers or {},
                metadata=metadata or {},
            )

            # Send email through the Phase 0 reliability wrapper. Recipient
            # is left unset because we already filtered above — passing it
            # again would re-check the first sendable address (no-op but
            # wasteful).
            outcome = await instrumented_send(
                db=self.db,
                ecosystem_id=self.ecosystem_id,
                channel="email",
                provider_name=provider_config.provider_name,
                idempotency_key=_email_idempotency_key(
                    self.ecosystem_id, message, provider_config.provider_name
                ),
                payload=_email_dlq_payload(message),
                send_coro=lambda: provider.send_email(message),
                agent_id=agent_id,
            )
            # Translate outcome back into the legacy EmailResult shape so
            # downstream callers don't need to learn a new return type.
            if outcome.status == "breaker_open":
                return EmailResult(
                    success=False,
                    error_message=(
                        f"Provider {provider_config.provider_name} circuit "
                        f"breaker is open; send skipped."
                    ),
                    rejected_recipients=blocked_total,
                )
            result = outcome.result if outcome.result is not None else EmailResult(
                success=False, error_message=outcome.last_error or "send failed"
            )

            # Merge our opt-out-blocked recipients into the result's
            # rejected list so callers see partial-success faithfully.
            # (Provider can also reject some addresses; we union both.)
            if blocked_total:
                existing = list(getattr(result, "rejected_recipients", []) or [])
                # Preserve order, drop duplicates if the provider also flagged.
                seen = set(existing)
                for addr in blocked_total:
                    if addr not in seen:
                        existing.append(addr)
                        seen.add(addr)
                result.rejected_recipients = existing

            # Update daily sent count if successful
            if getattr(result, "success", False):
                provider_config.daily_sent_count += 1
                self.db.commit()
                logger.info(
                    "Email sent via %s to %d recipient(s); %d opted-out filtered "
                    "(ecosystem: %s)",
                    provider_config.provider_name, len(sendable_to),
                    len(blocked_total), self.ecosystem_id,
                )
            else:
                logger.error(
                    f"Failed to send email via {provider_config.provider_name}: "
                    f"{getattr(result, 'error_message', None) or outcome.last_error} "
                    f"(dlq_enqueued={outcome.enqueued_to_dlq})"
                )

            return result
            
        except Exception as e:
            # Email is optional; avoid spamming errors when no provider is configured.
            msg = str(e)
            if "not found or inactive" in msg or "No active default email provider" in msg:
                logger.info("Email send skipped: %s", msg)
                return EmailResult(success=False, error_message=msg)

            logger.error("Error sending email: %s", e)
            return EmailResult(success=False, error_message=msg)

    async def send_from_agent_binding(
        self,
        *,
        agent_id: int,
        to: List[str],
        subject: str,
        body: str,
        body_html: Optional[str] = None,
        binding_id: Optional[int] = None,
        mailbox_address: Optional[str] = None,
        mailbox_id: Optional[str] = None,
        from_name: Optional[str] = None,
        reply_to: Optional[str] = None,
        cc: List[str] = None,
        bcc: List[str] = None,
        attachments: List[EmailAttachment] = None,
        priority: EmailPriority = EmailPriority.NORMAL,
        tags: List[str] = None,
        metadata: Dict[str, Any] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> EmailResult:
        """
        Send email using an agent mailbox binding.

        This is the canonical runtime path for multi-mailbox agents because it
        resolves a concrete provider record, not just a provider type.
        """
        route = resolve_outbound_email_route(
            self.db,
            self.ecosystem_id,
            agent_id,
            binding_id=binding_id,
            mailbox_address=mailbox_address,
            mailbox_id=mailbox_id,
        )
        if not route:
            return EmailResult(
                success=False,
                error_message=f"No active email binding found for agent {agent_id}",
            )

        binding = route.binding
        sender_address = binding.email_address or binding.mailbox_id

        return await self.send_email(
            to=to,
            subject=subject,
            body=body,
            body_html=body_html,
            from_address=sender_address,
            from_name=from_name,
            reply_to=reply_to or sender_address,
            cc=cc,
            bcc=bcc,
            attachments=attachments,
            priority=priority,
            tags=tags,
            metadata=metadata,
            headers=headers,
            provider_id=route.provider.id,
            agent_id=agent_id,
        )
    
    async def send_bulk(
        self,
        messages: List[EmailMessage],
        provider_name: str = None
    ) -> List[EmailResult]:
        """
        Send multiple emails.
        
        Args:
            messages: List of EmailMessage instances
            provider_name: Specific provider to use (uses default if None)
        
        Returns:
            List of EmailResult for each message
        """
        try:
            # Get provider instance
            provider, provider_config = await self._get_email_provider_instance(provider_name)
            
            # Check daily limit for bulk
            if provider_config.daily_limit:
                remaining = provider_config.daily_limit - provider_config.daily_sent_count
                if len(messages) > remaining:
                    raise ValueError(
                        f"Bulk send would exceed daily limit. Remaining: {remaining}, Requested: {len(messages)}"
                    )
            
            # Send bulk
            results = await provider.send_bulk(messages)
            
            # Update daily sent count
            successful_sends = sum(1 for r in results if r.success)
            provider_config.daily_sent_count += successful_sends
            self.db.commit()
            
            logger.info(
                f"Bulk send completed: {successful_sends}/{len(messages)} successful "
                f"(ecosystem: {self.ecosystem_id}, provider: {provider_config.provider_name})"
            )
            
            return results
            
        except Exception as e:
            logger.error(f"Error sending bulk emails: {e}")
            return [EmailResult(success=False, error_message=str(e)) for _ in messages]
    
    async def get_provider_stats(self, provider_name: str = None) -> Dict[str, Any]:
        """Get statistics for a provider"""
        if provider_name:
            provider_config = self.db.query(EmailProvider).filter(
                EmailProvider.ecosystem_id == self.ecosystem_id,
                EmailProvider.provider_name == provider_name
            ).first()
        else:
            provider_config = self._get_default_provider()
        
        if not provider_config:
            raise ValueError(f"Provider {provider_name or 'default'} not found")
        
        # Reset counter if needed
        today = date.today()
        if provider_config.last_reset_date != today:
            provider_config.daily_sent_count = 0
            provider_config.last_reset_date = today
            self.db.commit()
        
        return {
            "provider_name": provider_config.provider_name,
            "is_active": provider_config.is_active,
            "is_default": provider_config.is_default,
            "daily_limit": provider_config.daily_limit,
            "daily_sent": provider_config.daily_sent_count,
            "daily_remaining": (
                provider_config.daily_limit - provider_config.daily_sent_count 
                if provider_config.daily_limit else None
            )
        }
    
    async def test_provider(self, provider_name: str = None) -> bool:
        """Test provider connectivity"""
        try:
            provider, _ = await self._get_email_provider_instance(provider_name)
            return await provider.health_check()
        except Exception as e:
            logger.error(f"Provider test failed: {e}")
            return False
    
    def get_available_providers(self) -> List[str]:
        """Get list of available providers"""
        return EmailProviderFactory.get_available_providers()
    
    def get_configured_providers(self) -> List[Dict[str, Any]]:
        """Get list of configured providers for this ecosystem"""
        providers = self.db.query(EmailProvider).filter(
            EmailProvider.ecosystem_id == self.ecosystem_id
        ).all()
        
        return [
            {
                "id": p.id,
                "provider_name": p.provider_name,
                "is_default": p.is_default,
                "is_active": p.is_active,
                "daily_limit": p.daily_limit,
                "daily_sent_count": p.daily_sent_count
            }
            for p in providers
        ]

