"""
Internal Communication API Endpoints

Internal endpoints for email sending and notification operations.
Called by Communication MCP Server.

Requires JWT authentication with internal scopes.
"""

import hashlib
import logging
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Header, status
from pydantic import BaseModel, Field, EmailStr
from sqlalchemy.orm import Session

from modules.comms.instrumented_send import instrumented_send
from modules.database import get_db
from modules.models import EmailProvider, Agent, Ecosystem, User, UserEcosystemMembership
from modules.constants import UserEcosystemRole
from modules.models import PhoneNumberBinding, PhoneProvider, PhoneSession, PhoneMessage
from modules.api.internal_auth import verify_internal_jwt
from modules.services.email_provider_runtime import get_email_provider_instance_for_record
from modules.services.phone_provider_service import PhoneProviderService
from modules.phone_providers.base import OutboundCallRequest, OutboundSmsRequest

logger = logging.getLogger(__name__)
# NOTE: All internal routers are mounted in `runtime/api.py` under prefix="/api".
# Keep this router's prefix consistent with other internal routers (e.g., /internal/content).
router = APIRouter(prefix="/internal/communication", tags=["internal-communication"])


# ============================================================================
# Pydantic Models
# ============================================================================

class SendNotificationRequest(BaseModel):
    """Request to send email notification."""
    to_email: EmailStr
    subject: str
    message: str
    agent_id: Optional[int] = None


class SendNotificationResponse(BaseModel):
    """Response after sending notification."""
    success: bool
    message: str


class SendBulkNotificationsRequest(BaseModel):
    """Request to send bulk email notifications."""
    to_emails: List[EmailStr]
    subject: str
    message: str
    agent_id: Optional[int] = None


class SendBulkNotificationsResponse(BaseModel):
    """Response after sending bulk notifications."""
    success: bool
    sent_count: int
    failed_count: int
    message: str


class NotifyEcosystemAdminRequest(BaseModel):
    """Request to notify ecosystem administrator."""
    subject: str
    message: str
    agent_id: Optional[int] = None


class NotifyEcosystemAdminResponse(BaseModel):
    """Response after notifying admin."""
    success: bool
    message: str


class GetEmailProviderStatsRequest(BaseModel):
    """Request to get email provider statistics."""
    pass  # No additional parameters needed


class GetEmailProviderStatsResponse(BaseModel):
    """Email provider statistics."""
    success: bool
    provider_name: str
    provider_type: str
    is_configured: bool
    supports_sending: bool
    supports_receiving: bool
    stats: Dict[str, Any]


class SendSmsRequest(BaseModel):
    """Request to send an SMS message."""
    to_number_e164: str = Field(..., description="Recipient phone number in E.164 format")
    body: str = Field(..., description="SMS body text")
    from_number_e164: Optional[str] = Field(None, description="Sender phone number in E.164 format (optional)")


class SendSmsResponse(BaseModel):
    success: bool
    message: str
    provider_message_id: Optional[str] = None


class MakePhoneCallRequest(BaseModel):
    """Request to place an outbound phone call."""
    to_number_e164: str = Field(..., description="Recipient phone number in E.164 format")
    from_number_e164: Optional[str] = Field(None, description="Caller ID in E.164 format (optional)")


class MakePhoneCallResponse(BaseModel):
    success: bool
    message: str
    provider_call_id: Optional[str] = None
    phone_session_id: Optional[int] = None


# ============================================================================
# Internal Endpoints (JWT Required)
# ============================================================================

@router.post("/send-notification", response_model=SendNotificationResponse)
async def send_notification(
    request: SendNotificationRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Send an email notification to a single recipient.
    
    Internal endpoint for MCP Communication Server.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        
        # Get email provider configuration for ecosystem
        email_provider_config = db.query(EmailProvider).filter(
            EmailProvider.ecosystem_id == ecosystem_id,
            EmailProvider.is_active == True
        ).first()
        
        # Email is optional in dev/MVP. If no active provider is configured, skip gracefully.
        if not email_provider_config:
            logger.info(
                "Email notification skipped (no active email provider configured) | ecosystem_id=%s | agent_id=%s",
                ecosystem_id,
                request.agent_id,
            )
            return SendNotificationResponse(
                success=True,
                message="Email provider not configured (skipped)"
            )
        
        # Get provider instance
        email_provider = await get_email_provider_instance_for_record(
            db,
            ecosystem_id,
            email_provider_config,
        )
        
        # Send email
        await email_provider.send_email(
            to_emails=[request.to_email],
            subject=request.subject,
            body=request.message
        )
        
        logger.info(
            f"Sent email notification to {request.to_email} "
            f"(agent: {request.agent_id}, ecosystem: {ecosystem_id})"
        )
        
        return SendNotificationResponse(
            success=True,
            message=f"Email sent successfully to {request.to_email}"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to send notification: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to send email"
        )


@router.post("/send-bulk-notifications", response_model=SendBulkNotificationsResponse)
async def send_bulk_notifications(
    request: SendBulkNotificationsRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Send email notifications to multiple recipients.
    
    Internal endpoint for MCP Communication Server.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        
        # Get email provider configuration
        email_provider_config = db.query(EmailProvider).filter(
            EmailProvider.ecosystem_id == ecosystem_id,
            EmailProvider.is_active == True
        ).first()
        
        # Email is optional in dev/MVP. If no active provider is configured, skip gracefully.
        if not email_provider_config:
            logger.info(
                "Bulk email notification skipped (no active email provider configured) | ecosystem_id=%s | agent_id=%s",
                ecosystem_id,
                request.agent_id,
            )
            return SendBulkNotificationsResponse(
                success=True,
                sent_count=0,
                failed_count=0,
                message="Email provider not configured (skipped)",
            )
        
        # Get provider instance
        email_provider = await get_email_provider_instance_for_record(
            db,
            ecosystem_id,
            email_provider_config,
        )
        
        # Send emails (attempt all, track failures)
        sent_count = 0
        failed_count = 0
        
        for to_email in request.to_emails:
            try:
                await email_provider.send_email(
                    to_emails=[to_email],
                    subject=request.subject,
                    body=request.message
                )
                sent_count += 1
            except Exception as e:
                logger.warning(f"Failed to send email to {to_email}: {e}")
                failed_count += 1
        
        logger.info(
            f"Sent bulk notifications: {sent_count} successful, {failed_count} failed "
            f"(agent: {request.agent_id}, ecosystem: {ecosystem_id})"
        )
        
        return SendBulkNotificationsResponse(
            success=(failed_count == 0),
            sent_count=sent_count,
            failed_count=failed_count,
            message=f"Sent {sent_count}/{len(request.to_emails)} emails successfully"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to send bulk notifications: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to send bulk emails"
        )


@router.post("/notify-ecosystem-admin", response_model=NotifyEcosystemAdminResponse)
async def notify_ecosystem_admin(
    request: NotifyEcosystemAdminRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Send an email notification to the ecosystem administrator.
    
    Internal endpoint for MCP Communication Server.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        
        # Get ecosystem for validation / context
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Ecosystem {ecosystem_id} not found"
            )

        # Role-based targeting (no ecosystem.admin_user_id field).
        # Prefer owners/admins for admin-level notifications.
        admin_user_ids = (
            db.query(UserEcosystemMembership.user_id)
            .filter(
                UserEcosystemMembership.ecosystem_id == ecosystem_id,
                UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles()),
            )
            .all()
        )
        admin_user_ids = [r[0] for r in admin_user_ids if r and r[0] is not None]

        if not admin_user_ids:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No ecosystem admin/owner users found for this ecosystem"
            )

        admin_emails = (
            db.query(User.email)
            .filter(User.id.in_(admin_user_ids), User.email.isnot(None))
            .all()
        )
        admin_emails = [r[0] for r in admin_emails if r and r[0]]

        if not admin_emails:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Ecosystem admin/owner users have no email addresses configured"
            )
        
        # Get email provider configuration
        email_provider_config = db.query(EmailProvider).filter(
            EmailProvider.ecosystem_id == ecosystem_id,
            EmailProvider.is_active == True
        ).first()
        
        # Email is optional in dev/MVP. If no active provider is configured, skip gracefully.
        if not email_provider_config:
            logger.info(
                "Admin email notification skipped (no active email provider configured) | ecosystem_id=%s | agent_id=%s",
                ecosystem_id,
                request.agent_id,
            )
            return NotifyEcosystemAdminResponse(
                success=True,
                message="Email provider not configured (skipped)",
            )
        
        # Get provider instance
        email_provider = await get_email_provider_instance_for_record(
            db,
            ecosystem_id,
            email_provider_config,
        )
        
        # Add agent context to subject if agent_id provided
        subject = request.subject
        if request.agent_id:
            agent = db.query(Agent).filter(Agent.id == request.agent_id).first()
            if agent:
                subject = f"[Agent: {agent.name}] {request.subject}"
        
        # Send email to all ecosystem admins/owners
        await email_provider.send_email(
            to_emails=sorted(set(admin_emails)),
            subject=subject,
            body=request.message
        )

        logger.info(
            "Notified ecosystem admins (count=%d) (agent: %s, ecosystem: %s)",
            len(set(admin_emails)),
            request.agent_id,
            ecosystem_id,
        )
        
        return NotifyEcosystemAdminResponse(
            success=True,
            message=f"Admin notification sent to {len(set(admin_emails))} recipients"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to notify admin: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to notify admin"
        )


@router.post("/get-email-provider-stats", response_model=GetEmailProviderStatsResponse)
async def get_email_provider_stats(
    request: GetEmailProviderStatsRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Get statistics about the configured email provider.
    
    Internal endpoint for MCP Communication Server.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        
        # Get email provider configuration
        email_provider_config = db.query(EmailProvider).filter(
            EmailProvider.ecosystem_id == ecosystem_id,
            EmailProvider.is_active == True
        ).first()
        
        if not email_provider_config:
            return GetEmailProviderStatsResponse(
                success=False,
                provider_name="none",
                provider_type="none",
                is_configured=False,
                supports_sending=False,
                supports_receiving=False,
                stats={"error": "No email provider configured"}
            )
        
        # Get provider instance
        email_provider = await get_email_provider_instance_for_record(
            db,
            ecosystem_id,
            email_provider_config,
        )
        
        # Check capabilities
        supports_sending = hasattr(email_provider, 'send_email') and callable(email_provider.send_email)
        supports_receiving = await email_provider.supports_inbound() if hasattr(email_provider, 'supports_inbound') else False
        
        return GetEmailProviderStatsResponse(
            success=True,
            provider_name=email_provider_config.provider_name,
            provider_type=email_provider_config.provider_type,
            is_configured=True,
            supports_sending=supports_sending,
            supports_receiving=supports_receiving,
            stats={
                "ecosystem_id": ecosystem_id,
                "is_active": email_provider_config.is_active,
                "display_name": email_provider_config.display_name
            }
        )
        
    except Exception as e:
        logger.error(f"Failed to get email provider stats: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get provider stats"
        )


@router.post("/send-sms", response_model=SendSmsResponse)
async def send_sms(
    request: SendSmsRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
):
    """Send an SMS using the configured phone provider for the ecosystem."""
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id

        phone_service = PhoneProviderService(db, ecosystem_id)
        provider, provider_cfg = await phone_service.get_provider_instance()

        # Optional rate limiting (config-driven)
        rate_limits = (provider_cfg.provider_config or {}).get("rate_limits") or {}
        sms_per_minute = rate_limits.get("sms_per_minute")
        if sms_per_minute:
            window_start = datetime.now(timezone.utc) - timedelta(seconds=60)
            recent_sms = db.query(PhoneMessage).filter(
                PhoneMessage.ecosystem_id == ecosystem_id,
                PhoneMessage.direction == "outbound",
                PhoneMessage.created_at >= window_start,
            ).count()
            if recent_sms >= int(sms_per_minute):
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"SMS rate limit exceeded ({sms_per_minute}/minute)",
                )

        # Choose a from number if not supplied: first active ecosystem binding
        from_number = request.from_number_e164
        if not from_number:
            binding = db.query(PhoneNumberBinding).filter(
                PhoneNumberBinding.ecosystem_id == ecosystem_id,
                PhoneNumberBinding.binding_type == "ecosystem",
                PhoneNumberBinding.is_active == True,
            ).order_by(PhoneNumberBinding.created_at.asc()).first()
            if not binding:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="No ecosystem phone binding configured; provide from_number_e164 explicitly or create a binding",
                )
            from_number = binding.phone_number_e164

        public_base_url = (provider_cfg.provider_config or {}).get("public_base_url")
        status_callback_url = f"{str(public_base_url).rstrip('/')}/api/phone/webhook/twilio/status" if public_base_url else None

        # Track outbound message (provider_message_id filled after send)
        binding_for_from = db.query(PhoneNumberBinding).filter(
            PhoneNumberBinding.ecosystem_id == ecosystem_id,
            PhoneNumberBinding.phone_number_e164 == from_number,
        ).first()
        phone_msg = PhoneMessage(
            ecosystem_id=ecosystem_id,
            provider_id=provider_cfg.id,
            binding_id=binding_for_from.id if binding_for_from else None,
            direction="outbound",
            from_number_e164=from_number,
            to_number_e164=request.to_number_e164,
            body=request.body,
            provider_message_id=None,
            status="sending",
            message_metadata={},
        )
        db.add(phone_msg)
        db.commit()
        db.refresh(phone_msg)

        sms_request = OutboundSmsRequest(
            to_number_e164=request.to_number_e164,
            from_number_e164=from_number,
            body=request.body,
            status_callback_url=status_callback_url,
        )
        # Stable idempotency key — DB-row id makes "same logical send"
        # naturally unique without hashing recipient details.
        idem_key = f"sms:{phone_msg.id}"

        outcome = await instrumented_send(
            db=db,
            ecosystem_id=ecosystem_id,
            channel="sms",
            provider_name=provider_cfg.provider_name,
            idempotency_key=idem_key,
            payload={
                "phone_msg_id": phone_msg.id,
                "to": request.to_number_e164,
                "from": from_number,
                "body": request.body,
                "status_callback_url": status_callback_url,
            },
            send_coro=lambda: provider.send_sms(sms_request),
            recipient=request.to_number_e164,
        )
        if outcome.status == "breaker_open":
            phone_msg.status = "failed"
            phone_msg.message_metadata = {
                "provider_response": None,
                "error": (
                    f"Provider {provider_cfg.provider_name} circuit "
                    f"breaker is open; send skipped."
                ),
            }
            db.commit()
            return SendSmsResponse(
                success=False,
                message=phone_msg.message_metadata["error"],
                provider_message_id=None,
            )
        result = outcome.result
        if result is None:
            phone_msg.status = "failed"
            phone_msg.message_metadata = {
                "provider_response": None,
                "error": outcome.last_error or "send failed",
                "dlq_enqueued": outcome.enqueued_to_dlq,
            }
            db.commit()
            return SendSmsResponse(
                success=False,
                message=outcome.last_error or "SMS failed",
                provider_message_id=None,
            )

        phone_msg.provider_message_id = result.provider_id
        phone_msg.status = "sent" if result.success else "failed"
        phone_msg.message_metadata = {"provider_response": result.provider_response, "error": result.error_message}
        db.commit()

        return SendSmsResponse(
            success=result.success,
            message="SMS sent" if result.success else (result.error_message or "SMS failed"),
            provider_message_id=result.provider_id,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to send SMS: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to send SMS")


@router.post("/make-phone-call", response_model=MakePhoneCallResponse)
async def make_phone_call(
    request: MakePhoneCallRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
):
    """Place an outbound call and connect it to the configured agent via Twilio Media Streams."""
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id

        phone_service = PhoneProviderService(db, ecosystem_id)
        provider, provider_cfg = await phone_service.get_provider_instance()

        # Optional rate limiting (config-driven)
        rate_limits = (provider_cfg.provider_config or {}).get("rate_limits") or {}
        calls_per_minute = rate_limits.get("calls_per_minute")
        if calls_per_minute:
            window_start = datetime.now(timezone.utc) - timedelta(seconds=60)
            recent_calls = db.query(PhoneSession).filter(
                PhoneSession.ecosystem_id == ecosystem_id,
                PhoneSession.direction == "outbound",
                PhoneSession.created_at >= window_start,
            ).count()
            if recent_calls >= int(calls_per_minute):
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Call rate limit exceeded ({calls_per_minute}/minute)",
                )

        public_base_url = (provider_cfg.provider_config or {}).get("public_base_url")
        if not public_base_url:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Phone provider missing provider_config.public_base_url (public https URL required for outbound calls)",
            )
        public_base_url = str(public_base_url).rstrip("/")

        # Determine from number
        from_number = request.from_number_e164
        binding = None
        if not from_number:
            binding = db.query(PhoneNumberBinding).filter(
                PhoneNumberBinding.ecosystem_id == ecosystem_id,
                PhoneNumberBinding.binding_type == "ecosystem",
                PhoneNumberBinding.is_active == True,
            ).order_by(PhoneNumberBinding.created_at.asc()).first()
            if not binding:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="No ecosystem phone binding configured; provide from_number_e164 explicitly or create a binding",
                )
            from_number = binding.phone_number_e164

        # Create a phone session first (call SID filled in after provider call creation)
        session = PhoneSession(
            ecosystem_id=ecosystem_id,
            provider_id=provider_cfg.id,
            binding_id=binding.id if binding else None,
            agent_id=binding.agent_id if (binding and binding.binding_type == "agent") else None,
            conversation_id=None,
            direction="outbound",
            from_number_e164=from_number,
            to_number_e164=request.to_number_e164,
            provider_call_id="pending",
            provider_stream_id=None,
            status="initiated",
            session_metadata={},
        )
        db.add(session)
        db.commit()
        db.refresh(session)

        answer_url = f"{public_base_url}/api/phone/webhook/twilio/outbound-answer/{session.id}"
        status_url = f"{public_base_url}/api/phone/webhook/twilio/status"

        result = await provider.start_outbound_call(
            OutboundCallRequest(
                to_number_e164=request.to_number_e164,
                from_number_e164=from_number,
                answer_url=answer_url,
                status_callback_url=status_url,
            )
        )

        if result.success and result.provider_id:
            session.provider_call_id = result.provider_id
            session.status = "created"
            db.commit()

        return MakePhoneCallResponse(
            success=result.success,
            message="Call started" if result.success else (result.error_message or "Call failed"),
            provider_call_id=result.provider_id,
            phone_session_id=session.id,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to place call: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to place call")

