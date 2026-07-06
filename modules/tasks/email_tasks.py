"""
Email Processing Tasks

Background tasks for sending emails and polling inbound email providers.
Uses LLM priority system for email response generation.
"""
import asyncio
import logging
from typing import Dict, Any

from modules.celery_app import celery_app, celery_llm_priority_context
from modules.tasks.base import DatabaseTask

logger = logging.getLogger(__name__)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.email_tasks.send_email',
    max_retries=3,
    default_retry_delay=120,
    acks_late=True
)
def send_email(
    self,
    recipient: str,
    subject: str,
    body: str,
    ecosystem_id: int,
    **kwargs
) -> Dict[str, Any]:
    """
    Send an email via configured email provider.
    
    LLM Priority: HIGH (via 'high_priority' queue)
    - Email sending is time-sensitive
    - May involve LLM for response generation
    
    Args:
        recipient: Recipient email address
        subject: Email subject
        body: Email body (HTML or plain text)
        ecosystem_id: Ecosystem ID for provider lookup
        **kwargs: Additional email parameters (cc, bcc, attachments, etc.)
    
    Returns:
        Dict with success status and message ID
    """
    # Set LLM priority to HIGH for email operations
    with celery_llm_priority_context('high_priority'):
        try:
            logger.info(f"[EMAIL] Sending email to {recipient}: {subject} (priority: HIGH)")
            
            # Import email service
            from modules.services.email_service import EmailService
            email_service = EmailService(self.db, ecosystem_id)
            
            # Send email (async operation)
            result = asyncio.run(email_service.send_email(
                recipient=recipient,
                subject=subject,
                body=body,
                **kwargs
            ))
            
            if result.get('success'):
                logger.info(f"[EMAIL] Email sent successfully: message_id={result.get('message_id')}")
            else:
                logger.error(f"[EMAIL] Failed to send email: {result.get('error')}")
                raise RuntimeError(result.get('error'))
            
            return result
            
        except Exception as e:
            logger.error(f"[EMAIL] Email sending failed: {e}")
            raise self.retry(exc=e)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.email_tasks.poll_inbound_emails',
    max_retries=0,  # Don't retry polling errors (next poll will happen soon)
    soft_time_limit=55,  # Must complete before next 60s schedule
    time_limit=58
)
def poll_inbound_emails(self) -> Dict[str, Any]:
    """
    Poll all configured IMAP providers for new inbound emails.
    
    This runs every 60 seconds via Celery Beat.
    Processes new emails and routes them to appropriate agents.
    
    LLM Priority: NORMAL (via 'default' queue)
    - Email polling is regular background work
    - Processing may trigger agent responses (which use their own priority)
    
    Returns:
        Dict with polling results
    """
    # Set LLM priority to NORMAL for email polling
    with celery_llm_priority_context('default'):
        try:
            logger.debug("[EMAIL] Polling inbound email providers (priority: NORMAL)")
            
            # Use existing APScheduler polling logic
            from modules.scheduler.inbound_email_polling import poll_inbound_emails_job
            
            # Run the async polling job
            asyncio.run(poll_inbound_emails_job())
            
            logger.debug("[EMAIL] Inbound email polling completed")
            
            return {'success': True}
            
        except Exception as e:
            logger.error(f"[EMAIL] Inbound email polling failed: {e}")
            # Mark the task as failed so Monitoring + logs reflect the issue immediately.
            # Next scheduled poll will still run in ~60 seconds.
            raise
