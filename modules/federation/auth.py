"""
Federation Authentication

FastAPI dependencies for authenticating federation requests.
"""

import logging
from datetime import datetime, timezone
from typing import Optional, Tuple, Any, Dict
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import FederatedPeer, FederatedInvocationTrace, User
from modules.api.auth import get_current_user_optional
from modules.federation.signing import verify_federation_request, MAX_HOP_COUNT

logger = logging.getLogger(__name__)


@dataclass
class FederationContext:
    """Context for an authenticated federation request."""
    peer: FederatedPeer
    instance_id: str
    trace_id: str
    hop_number: int
    timestamp: str

    def create_trace(
        self,
        db: Session,
        ecosystem_slug: str,
        agent_slug: str,
        message_preview: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> FederatedInvocationTrace:
        """
        Create an invocation trace record for this request.

        Applies redaction to the message preview based on ecosystem settings.

        Args:
            db: Database session
            ecosystem_slug: Target ecosystem slug
            agent_slug: Target agent slug
            message_preview: Optional message preview to log
            ecosystem_id: Optional ecosystem ID for redaction config

        Returns:
            Created trace record
        """
        redacted_preview = None
        redaction_applied = []

        if message_preview:
            # Apply redaction to protect sensitive data in traces
            try:
                from modules.federation.redaction import (
                    get_redactor_for_ecosystem,
                    get_redactor,
                )

                if ecosystem_id:
                    redactor = get_redactor_for_ecosystem(ecosystem_id, db)
                else:
                    redactor = get_redactor()

                redacted_preview, redaction_applied = redactor.redact(message_preview)
            except Exception as e:
                # Fallback to simple truncation if redaction fails
                logger.warning(f"[Federation] Redaction failed, using simple truncation: {e}")
                redacted_preview = message_preview[:500] if message_preview else None
                redaction_applied = []

        trace = FederatedInvocationTrace(
            trace_id=self.trace_id,
            origin_instance_id=self.instance_id if self.hop_number == 0 else self.instance_id,
            from_instance_id=self.instance_id,
            hop_number=self.hop_number,
            to_ecosystem_slug=ecosystem_slug,
            to_agent_slug=agent_slug,
            request_message_preview=redacted_preview,
            redaction_applied=redaction_applied if redaction_applied else [],
            received_at=datetime.now(timezone.utc),
            status="pending",
        )
        db.add(trace)
        return trace


@dataclass
class InvokerIdentity:
    """
    Unified identity for invoke requests.

    Either a local user OR a federated peer, never both.
    """
    user: Optional[User] = None
    federation: Optional[FederationContext] = None

    @property
    def is_federated(self) -> bool:
        return self.federation is not None

    @property
    def is_local_user(self) -> bool:
        return self.user is not None

    @property
    def display_name(self) -> str:
        if self.user:
            return self.user.email or f"User#{self.user.id}"
        elif self.federation:
            return f"Instance:{self.federation.instance_id[:8]}..."
        return "Unknown"


def extract_federation_from_body(body: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Extract federation headers from request body."""
    return body.get("federation")


class FederationAuthError(Exception):
    """Raised when federation authentication fails for a request that claims to be federated."""

    def __init__(self, message: str, instance_id: Optional[str] = None):
        self.message = message
        self.instance_id = instance_id
        super().__init__(message)


async def get_federation_context(
    request: Request,
    db: Session = Depends(get_db),
) -> Optional[FederationContext]:
    """
    Try to extract and verify federation context from request.

    Checks for federation headers in the request body and verifies
    the signature against the claimed peer's public key.

    SECURITY: If a request explicitly claims to be federated (has federation block)
    but fails verification, it is REJECTED with an exception. This prevents
    attackers from sending requests with invalid federation headers that might
    fall through to local user authentication.

    Returns:
        FederationContext if valid federation request, None if not a federation request

    Raises:
        FederationAuthError: If request claims federation but verification fails
    """
    try:
        # Try to get body (may fail for non-JSON requests)
        body = await request.json()
    except Exception:
        return None

    federation = extract_federation_from_body(body)
    if not federation:
        return None

    # At this point, request CLAIMS to be federated - we must verify or reject
    instance_id = federation.get("instance_id")
    if not instance_id:
        logger.warning("[Federation] Request has federation block but no instance_id")
        raise FederationAuthError(
            "Federation request missing instance_id",
            instance_id=None,
        )

    # Look up the peer
    peer = db.query(FederatedPeer).filter(
        FederatedPeer.instance_id == instance_id
    ).first()

    if not peer:
        logger.warning(f"[Federation] Unknown instance_id in request: {instance_id[:16]}...")
        raise FederationAuthError(
            f"Unknown federation instance: {instance_id[:16]}...",
            instance_id=instance_id,
        )

    if peer.trust_level == "blocked":
        logger.warning(f"[Federation] Blocked peer attempted request: {instance_id[:16]}...")
        raise FederationAuthError(
            "Federation peer is blocked",
            instance_id=instance_id,
        )

    # Verify the signature - CRITICAL security check
    is_valid, error, info = verify_federation_request(
        payload=body,
        expected_public_key=peer.public_key,
        expected_instance_id=instance_id,
    )

    if not is_valid:
        logger.warning(f"[Federation] Signature verification failed for {instance_id[:16]}...: {error}")
        raise FederationAuthError(
            f"Signature verification failed: {error}",
            instance_id=instance_id,
        )

    # Check hop count
    hop = info.get("hop", 0)
    if hop >= MAX_HOP_COUNT:
        logger.warning(f"[Federation] Max hop count exceeded: {hop}")
        return None

    # Check if peer allows inbound invocations
    if not peer.allow_inbound_invocations:
        logger.warning(f"[Federation] Peer {instance_id[:16]}... has inbound invocations disabled")
        return None

    # Update peer stats
    peer.record_request_received()
    peer.last_seen = datetime.now(timezone.utc)

    logger.info(f"[Federation] Verified request from {instance_id[:16]}... (hop={hop})")

    return FederationContext(
        peer=peer,
        instance_id=instance_id,
        trace_id=info.get("trace_id", ""),
        hop_number=hop,
        timestamp=info.get("timestamp", ""),
    )


async def get_invoker_identity(
    request: Request,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
) -> InvokerIdentity:
    """
    Get the identity of the invoker - either local user or federated peer.

    This is the main dependency for invoke endpoints that support both
    local and federated invocations.

    Priority:
    1. If valid federation headers present, use federation auth
    2. If federation auth FAILS (invalid signature), REJECT the request
    3. If no federation headers, fall back to local user auth

    SECURITY: A request that claims to be federated (has federation block)
    but fails verification will be REJECTED. It will NOT fall through to
    local user auth, preventing signature bypass attacks.

    Returns:
        InvokerIdentity with either user or federation context

    Raises:
        HTTPException 401 if neither auth method succeeds
        HTTPException 401 if federation auth explicitly fails
    """
    # Try federation auth first (from body)
    try:
        federation_ctx = await get_federation_context(request, db)
        if federation_ctx:
            return InvokerIdentity(federation=federation_ctx)
    except FederationAuthError as e:
        # Request claimed to be federated but failed verification
        # DO NOT fall through to local auth - this is a security violation
        logger.warning(f"[Federation] Auth failed, blocking request: {e.message}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Federation authentication failed: {e.message}",
        )

    # No federation headers - fall back to local user auth
    if current_user:
        return InvokerIdentity(user=current_user)

    # Neither worked
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required (user token or federation signature)",
    )


async def require_federation_or_user(
    invoker: InvokerIdentity = Depends(get_invoker_identity),
) -> InvokerIdentity:
    """
    Require either federation or user auth.

    Same as get_invoker_identity but with a clearer name for use in endpoints.
    """
    return invoker


async def require_trusted_federation(
    request: Request,
    db: Session = Depends(get_db),
) -> FederationContext:
    """
    Require a trusted federation request (no user auth fallback).

    Use this for endpoints that should ONLY be called by federated peers.

    Raises:
        HTTPException 401 if not a valid federation request
        HTTPException 401 if federation auth fails (invalid signature)
        HTTPException 403 if peer is not trusted
    """
    try:
        federation_ctx = await get_federation_context(request, db)
    except FederationAuthError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Federation authentication failed: {e.message}",
        )

    if not federation_ctx:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Federation authentication required",
        )

    if federation_ctx.peer.trust_level != "trusted":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Peer trust level '{federation_ctx.peer.trust_level}' insufficient (requires 'trusted')",
        )

    return federation_ctx


def check_loop_detection(
    db: Session,
    trace_id: str,
    current_instance_id: str,
) -> Tuple[bool, Optional[str]]:
    """
    Check if this trace_id has already been processed by this instance.

    Used to detect routing loops in multi-hop invocations.

    Args:
        db: Database session
        trace_id: The trace ID to check
        current_instance_id: Our instance ID

    Returns:
        Tuple of (is_loop, error_message)
    """
    # Check if we've seen this trace before
    existing = db.query(FederatedInvocationTrace).filter(
        FederatedInvocationTrace.trace_id == trace_id,
        FederatedInvocationTrace.origin_instance_id != current_instance_id,  # Not our own origin
    ).first()

    if existing:
        return True, f"Loop detected: trace {trace_id} already processed (hop {existing.hop_number})"

    return False, None
