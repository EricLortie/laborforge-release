"""
Email Webhook API

Universal webhook endpoint for receiving inbound emails from email providers.
Supports SendGrid, Mailgun, Postmark, and other providers via their webhooks.
"""

from fastapi import APIRouter, Request, Depends, HTTPException
from sqlalchemy.orm import Session
from modules.database import get_db
from modules.models import EmailProvider
from modules.services.email_provider_runtime import get_email_provider_instance_for_record
from modules.services.watch_event_dispatcher import WatchEventDispatcher
from modules.services.watch_subscription_service import WatchSubscriptionService
import logging

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/webhooks/email/{ecosystem_id}/{provider_name}")
async def receive_inbound_email_webhook(
    ecosystem_id: int,
    provider_name: str,
    request: Request,
    db: Session = Depends(get_db)
):
    """
    Universal webhook endpoint for inbound emails.
    
    Route: POST /api/webhooks/email/{ecosystem_id}/{provider_name}
    
    Provider-specific parsing is handled by the provider class.
    
    Flow:
    1. Validate provider configuration exists
    2. Get provider instance
    3. Validate webhook signature (if provider supports it)
    4. Parse webhook payload into InboundEmail
    5. Find agent by email address
    6. Create/update conversation
    7. Trigger agent response
    
    Args:
        ecosystem_id: Ecosystem ID (from URL)
        provider_name: Provider name (e.g., "sendgrid", "mailgun", "postmark")
        request: FastAPI Request object with webhook payload
        db: Database session
    
    Returns:
        JSON response with status
    """
    try:
        logger.info(f"Received inbound email webhook: ecosystem={ecosystem_id}, provider={provider_name}")
        
        # Get provider configuration
        provider_config = db.query(EmailProvider).filter(
            EmailProvider.ecosystem_id == ecosystem_id,
            EmailProvider.provider_name == provider_name,
            EmailProvider.supports_inbound == True,
            EmailProvider.is_active == True
        ).first()
        
        if not provider_config:
            logger.warning(f"No inbound provider configured: ecosystem={ecosystem_id}, provider={provider_name}")
            raise HTTPException(
                status_code=404,
                detail=f"Inbound email provider '{provider_name}' not configured for ecosystem {ecosystem_id}"
            )
        
        # Get provider instance
        try:
            provider = await get_email_provider_instance_for_record(
                db,
                ecosystem_id,
                provider_config,
            )
        except Exception as e:
            logger.error(f"Failed to create provider instance: {e}")
            raise HTTPException(
                status_code=500,
                detail="Failed to initialize email provider"
            )
        
        # Validate webhook signature (prevents spam/spoofing)
        is_valid = await provider.validate_inbound_webhook(request)
        if not is_valid:
            logger.warning(f"Invalid webhook signature from {provider_name} for ecosystem {ecosystem_id}")
            raise HTTPException(
                status_code=403,
                detail="Invalid webhook signature"
            )
        
        # Parse inbound email
        try:
            inbound_email = await provider.parse_inbound_webhook(request)
            logger.info(
                f"Parsed inbound email: from={inbound_email.from_email}, "
                f"to={inbound_email.to_email}, subject={inbound_email.subject}"
            )
        except Exception as e:
            logger.error(f"Failed to parse webhook payload: {e}", exc_info=True)
            raise HTTPException(
                status_code=400,
                detail="Failed to parse webhook payload"
            )
        
        watch_service = WatchSubscriptionService(db, ecosystem_id)
        watch = watch_service.ensure_email_provider_watch(provider_config)
        event = watch_service.record_inbound_email_event(
            watch=watch,
            provider=provider_config,
            inbound_email=inbound_email,
            delivery_mode="push",
            raw_payload={
                "provider_name": provider_name,
                "received_via": "webhook",
                "to_email": inbound_email.to_email,
                "subject": inbound_email.subject,
                "message_id": inbound_email.message_id,
            },
        )
        result = await WatchEventDispatcher(db).dispatch_event(event)

        logger.info("Successfully dispatched inbound email event %s", event.id)
        return {
            "status": "received",
            "event_id": event.id,
            "watch_id": watch.id,
            "result": result,
            "message": "Email processed successfully",
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Unexpected error in webhook processing: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Internal server error processing webhook"
        )


@router.get("/webhooks/email/{ecosystem_id}/{provider_name}/test")
async def test_inbound_webhook(
    ecosystem_id: int,
    provider_name: str,
    db: Session = Depends(get_db)
):
    """
    Test endpoint to verify inbound webhook configuration.
    
    Returns webhook URL and configuration status.
    """
    try:
        # Get provider configuration
        provider_config = db.query(EmailProvider).filter(
            EmailProvider.ecosystem_id == ecosystem_id,
            EmailProvider.provider_name == provider_name,
            EmailProvider.is_active == True
        ).first()
        
        if not provider_config:
            raise HTTPException(
                status_code=404,
                detail=f"Email provider '{provider_name}' not found for ecosystem {ecosystem_id}"
            )
        
        # Get provider instance to check inbound support
        provider = await get_email_provider_instance_for_record(
            db,
            ecosystem_id,
            provider_config,
        )
        
        supports_inbound = await provider.supports_inbound()
        
        return {
            "ecosystem_id": ecosystem_id,
            "provider_name": provider_name,
            "supports_inbound": supports_inbound,
            "inbound_enabled": provider_config.supports_inbound,
            "inbound_config": provider_config.inbound_config,
            "webhook_url": f"/api/webhooks/email/{ecosystem_id}/{provider_name}",
            "message": "Webhook endpoint is ready" if supports_inbound else "Provider does not support inbound"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error testing webhook: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Error testing webhook"
        )

