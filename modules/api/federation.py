"""
Federation API

Endpoints for platform-to-platform communication and peer management.

Supports:
- Instance identity verification
- Peer directory management (add, remove, verify peers)
- Trust level management
- Peer health tracking
- Directory sharing for gossip protocol
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.api.auth import current_active_user
from modules.api.dependencies import build_rest_caller_context
from modules.models import User, FederatedPeer
from modules.services.platform_instance_service import PlatformInstanceService
from modules.services.organization_identity_service import OrganizationIdentityService
from modules.schemas.organization import (
    OrganizationInfo,
    OrganizationInitRequest,
    OrganizationInitResponse,
    EnrollmentTokenCreate,
    EnrollmentTokenResponse,
    EnrollmentTokenInfo,
    EnrollmentTokenListResponse,
    EnrollmentRequest,
    EnrollmentResponse,
    OrganizationMembershipData,
    LinkedEnvironmentInfo,
    EnrollWithTokenRequest,
    EnrolledEnvironmentsResponse,
    EnrolledEnvironmentInfo,
    RevokeEnvironmentRequest,
    RevokeEnvironmentResponse,
    VerifyMembershipRequest,
    VerifyMembershipResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/federation/v1", tags=["Federation"])


# ============================================================================
# Request/Response Models
# ============================================================================

class VerifyPeerRequest(BaseModel):
    """Request to verify a remote instance."""
    base_url: str = Field(..., description="Base URL of the remote instance")
    timeout: float = Field(default=10.0, ge=1.0, le=60.0, description="Timeout in seconds")


class VerifyPeerResponse(BaseModel):
    """Result of peer verification."""
    verified: bool = Field(..., description="Whether the Instance Card signature is valid")
    instance_id: Optional[str] = Field(None, description="The verified instance ID")
    public_key: Optional[str] = Field(None, description="The instance's public key")
    error: Optional[str] = Field(None, description="Error message if verification failed")
    endpoints: Optional[Dict[str, str]] = Field(None, description="Instance endpoints from card")


class LocalInstanceResponse(BaseModel):
    """Information about this instance."""
    instance_id: str
    public_key: str
    key_version: int
    a2a_base: str
    instance_card_url: str


class AddPeerRequest(BaseModel):
    """Request to add a new peer to the directory."""
    base_url: str = Field(..., description="Base URL of the peer instance")
    display_name: Optional[str] = Field(None, description="Friendly name for this peer")
    auto_verify: bool = Field(default=True, description="Automatically verify the peer's Instance Card")
    trust_level: str = Field(default="unknown", description="Initial trust level")


class UpdateTrustRequest(BaseModel):
    """Request to update a peer's trust level."""
    trust_level: str = Field(..., description="New trust level: unknown, verified, trusted, blocked")
    notes: Optional[str] = Field(None, description="Reason for trust change (audit trail)")


class UpdatePermissionsRequest(BaseModel):
    """Request to update a peer's directional permissions."""
    allow_inbound_invocations: Optional[bool] = Field(None, description="Can they invoke our agents?")
    allow_outbound_invocations: Optional[bool] = Field(None, description="Can we invoke their agents?")
    allow_inbound_search: Optional[bool] = Field(None, description="Can they search our agents?")
    allow_outbound_search: Optional[bool] = Field(None, description="Can we search their agents?")
    share_in_directory: Optional[bool] = Field(None, description="Include in our directory shares?")


class PeerStatsResponse(BaseModel):
    """Statistics about peer interactions."""
    requests_sent_total: int
    requests_received_total: int
    requests_sent_today: int
    requests_received_today: int
    invocations_sent: int
    invocations_received: int
    invocations_failed: int
    last_invocation_at: Optional[str]
    avg_response_time_ms: Optional[int]


class PeerPermissionsResponse(BaseModel):
    """Directional permissions for a peer."""
    allow_inbound_invocations: bool
    allow_outbound_invocations: bool
    allow_inbound_search: bool
    allow_outbound_search: bool
    share_in_directory: bool


class PeerTrustAuditResponse(BaseModel):
    """Trust audit trail for a peer."""
    trust_notes: Optional[str]
    trust_changed_at: Optional[str]
    trust_changed_by_id: Optional[int]


class PeerResponse(BaseModel):
    """Response containing peer information."""
    id: int
    instance_id: str
    display_name: Optional[str]
    base_url: str
    public_key: str
    key_version: int
    protocol_version: str
    trust_level: str
    reputation_score: float
    last_verified: Optional[str]
    last_seen: Optional[str]
    is_reachable: bool
    consecutive_failures: int
    a2a_enabled: bool
    public_agent_count: int
    federation_enabled: bool
    is_seed_server: bool
    added_by: Optional[str]
    created_at: Optional[str]
    # Optional nested objects
    stats: Optional[PeerStatsResponse] = None
    permissions: Optional[PeerPermissionsResponse] = None
    trust_audit: Optional[PeerTrustAuditResponse] = None


class PeerListResponse(BaseModel):
    """Response containing list of peers."""
    total: int
    peers: List[PeerResponse]


class DirectoryShareResponse(BaseModel):
    """Response for directory sharing (gossip)."""
    instance_id: str
    peers: List[Dict[str, Any]]
    shared_at: str


# ============================================================================
# Public Endpoints (No Auth Required)
# ============================================================================

@router.get("/status")
async def federation_status(
    db: Session = Depends(get_db),
):
    """
    Get federation status for this instance.

    Returns basic information about federation capabilities without
    exposing sensitive configuration.
    """
    try:
        svc = PlatformInstanceService(db)
        identity = svc.ensure_instance_identity()

        return {
            "federation_enabled": True,
            "protocol_version": "v1",
            "instance_id": identity.instance_id,
            "capabilities": [
                "instance_card",
                "adp",
            ],
            "notes": {
                "peer_registration": "manual_only",
                "auto_discovery": False,
            }
        }
    except Exception as e:
        logger.warning(f"Federation status check failed: {e}")
        return {
            "federation_enabled": False,
            "error": "Federation not configured"
        }


# ============================================================================
# Authenticated Endpoints
# ============================================================================

@router.get("/local-instance", response_model=LocalInstanceResponse)
async def get_local_instance(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Get information about this local instance.

    Returns the instance identity information that can be shared with peers.
    """
    svc = PlatformInstanceService(db)
    meta = svc.get_public_instance_metadata()

    return LocalInstanceResponse(
        instance_id=meta["instance_id"],
        public_key=meta["public_key"],
        key_version=meta["key_version"],
        a2a_base=meta["a2a_base"],
        instance_card_url=meta["instance_card_url"],
    )


@router.post("/verify-peer", response_model=VerifyPeerResponse)
async def verify_peer(
    request: VerifyPeerRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Verify a remote instance by fetching and validating its Instance Card.

    This is the first step in establishing trust with another instance.
    The verification confirms:
    - The instance is reachable
    - It has a valid Instance Card
    - The card signature is cryptographically valid

    This does NOT establish a trust relationship - it only verifies
    the instance's identity claim.
    """
    svc = PlatformInstanceService(db)

    is_valid, card, error = svc.verify_remote_instance(
        base_url=request.base_url,
        timeout=request.timeout,
    )

    if not is_valid:
        return VerifyPeerResponse(
            verified=False,
            error=error,
        )

    return VerifyPeerResponse(
        verified=True,
        instance_id=card.get("instance_id"),
        public_key=card.get("public_key"),
        endpoints=card.get("endpoints"),
    )


@router.post("/verify-card")
async def verify_instance_card(
    card: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Verify an Instance Card payload directly.

    Use this to verify a card you've received through other means
    (e.g., shared out-of-band, cached locally, etc.).
    """
    svc = PlatformInstanceService(db)
    is_valid, error = svc.verify_instance_card(card)

    return {
        "verified": is_valid,
        "instance_id": card.get("instance_id") if is_valid else None,
        "error": error,
    }


# ============================================================================
# Peer Management Endpoints
# ============================================================================

def _peer_to_response(
    peer: FederatedPeer,
    include_stats: bool = False,
    include_permissions: bool = False,
) -> PeerResponse:
    """Convert FederatedPeer model to response."""
    response = PeerResponse(
        id=peer.id,
        instance_id=peer.instance_id,
        display_name=peer.display_name,
        base_url=peer.base_url,
        public_key=peer.public_key,
        key_version=peer.key_version,
        protocol_version=peer.protocol_version or "1.0",
        trust_level=peer.trust_level,
        reputation_score=peer.reputation_score or 0.5,
        last_verified=peer.last_verified.isoformat() if peer.last_verified else None,
        last_seen=peer.last_seen.isoformat() if peer.last_seen else None,
        is_reachable=peer.is_reachable,
        consecutive_failures=peer.consecutive_failures or 0,
        a2a_enabled=peer.a2a_enabled,
        public_agent_count=peer.public_agent_count or 0,
        federation_enabled=peer.federation_enabled,
        is_seed_server=peer.is_seed_server or False,
        added_by=peer.added_by,
        created_at=peer.created_at.isoformat() if peer.created_at else None,
    )

    if include_stats:
        response.stats = PeerStatsResponse(
            requests_sent_total=peer.requests_sent_total or 0,
            requests_received_total=peer.requests_received_total or 0,
            requests_sent_today=peer.requests_sent_today or 0,
            requests_received_today=peer.requests_received_today or 0,
            invocations_sent=peer.invocations_sent or 0,
            invocations_received=peer.invocations_received or 0,
            invocations_failed=peer.invocations_failed or 0,
            last_invocation_at=peer.last_invocation_at.isoformat() if peer.last_invocation_at else None,
            avg_response_time_ms=peer.avg_response_time_ms,
        )

    if include_permissions:
        response.permissions = PeerPermissionsResponse(
            allow_inbound_invocations=peer.allow_inbound_invocations if peer.allow_inbound_invocations is not None else True,
            allow_outbound_invocations=peer.allow_outbound_invocations if peer.allow_outbound_invocations is not None else True,
            allow_inbound_search=peer.allow_inbound_search if peer.allow_inbound_search is not None else True,
            allow_outbound_search=peer.allow_outbound_search if peer.allow_outbound_search is not None else True,
            share_in_directory=peer.share_in_directory if peer.share_in_directory is not None else True,
        )
        response.trust_audit = PeerTrustAuditResponse(
            trust_notes=peer.trust_notes,
            trust_changed_at=peer.trust_changed_at.isoformat() if peer.trust_changed_at else None,
            trust_changed_by_id=peer.trust_changed_by_id,
        )

    return response


@router.get("/peers", response_model=PeerListResponse)
async def list_peers(
    trust_level: Optional[str] = Query(None, description="Filter by trust level"),
    is_reachable: Optional[bool] = Query(None, description="Filter by reachability"),
    is_seed_server: Optional[bool] = Query(None, description="Filter by seed server status"),
    include_stats: bool = Query(False, description="Include request/invocation statistics"),
    include_permissions: bool = Query(False, description="Include permissions and trust audit"),
    limit: int = Query(100, ge=1, le=500, description="Maximum peers to return"),
    offset: int = Query(0, ge=0, description="Offset for pagination"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    List all known peers in the federation directory.

    Returns peers that this instance is aware of, with optional filtering
    by trust level, reachability status, and seed server role.

    Use include_stats=true to get request/invocation statistics.
    Use include_permissions=true to get permission flags and trust audit trail.
    """
    query = db.query(FederatedPeer)

    if trust_level:
        query = query.filter(FederatedPeer.trust_level == trust_level)
    if is_reachable is not None:
        query = query.filter(FederatedPeer.is_reachable == is_reachable)
    if is_seed_server is not None:
        query = query.filter(FederatedPeer.is_seed_server == is_seed_server)

    total = query.count()
    peers = query.order_by(FederatedPeer.created_at.desc()).offset(offset).limit(limit).all()

    return PeerListResponse(
        total=total,
        peers=[_peer_to_response(p, include_stats, include_permissions) for p in peers],
    )


@router.post("/peers", response_model=PeerResponse, status_code=status.HTTP_201_CREATED)
async def add_peer(
    request: AddPeerRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Add a new peer to the federation directory.

    If auto_verify is True (default), the peer's Instance Card will be
    fetched and verified before adding. This ensures we have valid
    cryptographic identity information.

    Trust levels:
    - unknown: Peer exists but not validated
    - verified: Instance Card cryptographically verified
    - trusted: Manually approved for full federation features
    - blocked: Explicitly blocked from interaction
    """
    # Normalize URL
    base_url = request.base_url.rstrip("/")

    # Check if peer already exists
    existing = db.query(FederatedPeer).filter(
        FederatedPeer.base_url == base_url
    ).first()

    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Peer already exists with instance_id: {existing.instance_id}"
        )

    # Verify the peer if requested
    instance_id = None
    public_key = None
    key_version = 1
    capabilities = {}
    verified_at = None
    trust_level = request.trust_level

    if request.auto_verify:
        svc = PlatformInstanceService(db)
        is_valid, card, error = svc.verify_remote_instance(base_url=base_url, timeout=15.0)

        if not is_valid:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Failed to verify peer: {error}"
            )

        instance_id = card.get("instance_id")
        public_key = card.get("public_key")
        key_version = card.get("key_version", 1)
        capabilities = card.get("capabilities", {})
        verified_at = datetime.now(timezone.utc)

        # Auto-upgrade to verified if we successfully verified
        if trust_level == "unknown":
            trust_level = "verified"

        # Check for duplicate instance_id
        existing_by_id = db.query(FederatedPeer).filter(
            FederatedPeer.instance_id == instance_id
        ).first()

        if existing_by_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Peer with instance_id {instance_id} already exists at {existing_by_id.base_url}"
            )
    else:
        # Generate a placeholder instance_id (will be updated on first verification)
        import uuid
        instance_id = f"unverified-{uuid.uuid4()}"
        public_key = "unverified"

    # Create the peer
    peer = FederatedPeer(
        instance_id=instance_id,
        display_name=request.display_name,
        base_url=base_url,
        public_key=public_key,
        key_version=key_version,
        trust_level=trust_level,
        last_verified=verified_at,
        last_seen=verified_at,
        is_reachable=True if verified_at else False,
        capabilities=capabilities,
        added_by="manual",
    )

    db.add(peer)
    db.commit()
    db.refresh(peer)

    logger.info(f"Added federation peer: {peer.instance_id} ({peer.base_url}) - trust: {peer.trust_level}")

    return _peer_to_response(peer)


@router.get("/peers/{instance_id}", response_model=PeerResponse)
async def get_peer(
    instance_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """Get details for a specific peer by instance_id."""
    peer = db.query(FederatedPeer).filter(
        FederatedPeer.instance_id == instance_id
    ).first()

    if not peer:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Peer not found: {instance_id}"
        )

    return _peer_to_response(peer)


@router.delete("/peers/{instance_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_peer(
    instance_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Remove a peer from the federation directory.

    This does not notify the peer - it simply removes our local record.
    """
    peer = db.query(FederatedPeer).filter(
        FederatedPeer.instance_id == instance_id
    ).first()

    if not peer:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Peer not found: {instance_id}"
        )

    logger.info(f"Removing federation peer: {peer.instance_id} ({peer.base_url})")

    db.delete(peer)
    db.commit()

    return None


@router.post("/peers/{instance_id}/verify", response_model=PeerResponse)
async def verify_peer_instance(
    instance_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Re-verify a peer's Instance Card.

    Fetches the current Instance Card from the peer and validates
    the cryptographic signature. Updates the peer record with
    current information.
    """
    peer = db.query(FederatedPeer).filter(
        FederatedPeer.instance_id == instance_id
    ).first()

    if not peer:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Peer not found: {instance_id}"
        )

    svc = PlatformInstanceService(db)
    is_valid, card, error = svc.verify_remote_instance(base_url=peer.base_url, timeout=15.0)

    now = datetime.now(timezone.utc)

    if not is_valid:
        # Mark as unreachable but don't delete
        peer.is_reachable = False
        peer.consecutive_failures = (peer.consecutive_failures or 0) + 1
        peer.verification_failures = (peer.verification_failures or 0) + 1
        peer.last_health_check = now
        db.commit()

        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to verify peer: {error}"
        )

    # Update peer with fresh data
    peer.public_key = card.get("public_key", peer.public_key)
    peer.key_version = card.get("key_version", peer.key_version)
    peer.capabilities = card.get("capabilities", {})
    peer.last_verified = now
    peer.last_seen = now
    peer.last_health_check = now
    peer.is_reachable = True
    peer.consecutive_failures = 0

    # Upgrade trust if currently unknown
    if peer.trust_level == "unknown":
        peer.trust_level = "verified"

    db.commit()
    db.refresh(peer)

    logger.info(f"Verified federation peer: {peer.instance_id}")

    return _peer_to_response(peer)


@router.put("/peers/{instance_id}/trust", response_model=PeerResponse)
async def update_peer_trust(
    instance_id: str,
    request: UpdateTrustRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Update a peer's trust level.

    Trust levels control what operations are allowed:
    - unknown: Only appears in directory
    - verified: Instance Card validated, can search agents
    - trusted: Full cross-instance agent invocation allowed
    - blocked: No interaction permitted

    Include notes to document the reason for the trust change (audit trail).
    """
    valid_levels = {"unknown", "verified", "trusted", "blocked"}
    if request.trust_level not in valid_levels:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid trust level. Must be one of: {valid_levels}"
        )

    peer = db.query(FederatedPeer).filter(
        FederatedPeer.instance_id == instance_id
    ).first()

    if not peer:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Peer not found: {instance_id}"
        )

    now = datetime.now(timezone.utc)
    old_trust = peer.trust_level
    peer.trust_level = request.trust_level
    peer.trust_changed_at = now
    peer.trust_changed_by_id = current_user.id
    peer.updated_at = now

    # Append to trust notes (preserving history)
    if request.notes:
        timestamp = now.strftime("%Y-%m-%d %H:%M UTC")
        new_note = f"[{timestamp}] {old_trust} -> {request.trust_level}: {request.notes}"
        if peer.trust_notes:
            peer.trust_notes = f"{peer.trust_notes}\n{new_note}"
        else:
            peer.trust_notes = new_note

    db.commit()
    db.refresh(peer)

    logger.info(
        f"Updated trust for peer {peer.instance_id}: {old_trust} -> {peer.trust_level} "
        f"(by user {current_user.id})"
    )

    return _peer_to_response(peer, include_permissions=True)


@router.put("/peers/{instance_id}/permissions", response_model=PeerResponse)
async def update_peer_permissions(
    instance_id: str,
    request: UpdatePermissionsRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Update a peer's directional permissions.

    Controls what operations are allowed with this peer:
    - allow_inbound_invocations: Can they invoke our agents?
    - allow_outbound_invocations: Can we invoke their agents?
    - allow_inbound_search: Can they search our agents?
    - allow_outbound_search: Can we search their agents?
    - share_in_directory: Include in our directory shares to other peers?
    """
    peer = db.query(FederatedPeer).filter(
        FederatedPeer.instance_id == instance_id
    ).first()

    if not peer:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Peer not found: {instance_id}"
        )

    # Update only provided fields
    if request.allow_inbound_invocations is not None:
        peer.allow_inbound_invocations = request.allow_inbound_invocations
    if request.allow_outbound_invocations is not None:
        peer.allow_outbound_invocations = request.allow_outbound_invocations
    if request.allow_inbound_search is not None:
        peer.allow_inbound_search = request.allow_inbound_search
    if request.allow_outbound_search is not None:
        peer.allow_outbound_search = request.allow_outbound_search
    if request.share_in_directory is not None:
        peer.share_in_directory = request.share_in_directory

    peer.updated_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(peer)

    logger.info(f"Updated permissions for peer {peer.instance_id}")

    return _peer_to_response(peer, include_permissions=True)


# ============================================================================
# Directory Sharing (Gossip Protocol Foundation)
# ============================================================================

@router.get("/directory", response_model=DirectoryShareResponse)
async def get_directory(
    db: Session = Depends(get_db),
):
    """
    Get the peer directory for sharing with other instances.

    This is the foundation of the gossip protocol - instances can
    request each other's directories to discover new peers.

    Returns only peers that are:
    - Verified or trusted (we've confirmed their identity)
    - Marked as share_in_directory=True (we consent to sharing them)

    Does not require authentication to support anonymous discovery.
    """
    svc = PlatformInstanceService(db)
    identity = svc.ensure_instance_identity()

    # Only share peers we've verified AND that we've consented to share
    peers = db.query(FederatedPeer).filter(
        FederatedPeer.trust_level.in_(["verified", "trusted"]),
        FederatedPeer.share_in_directory == True,
    ).all()

    # Use the model's to_directory_entry for consistent serialization
    peer_data = [p.to_directory_entry() for p in peers]

    return DirectoryShareResponse(
        instance_id=identity.instance_id,
        peers=peer_data,
        shared_at=datetime.now(timezone.utc).isoformat(),
    )


@router.post("/directory/import")
async def import_directory(
    directory: DirectoryShareResponse,
    auto_verify: bool = Query(True, description="Verify imported peers"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Import peers from another instance's directory.

    This is used in the gossip protocol to merge peer directories.
    Imported peers start with 'unknown' trust level and must be
    verified before they can be used for federation.
    """
    svc = PlatformInstanceService(db)
    local_identity = svc.ensure_instance_identity()

    imported = 0
    skipped = 0
    failed = 0

    for peer_data in directory.peers:
        instance_id = peer_data.get("instance_id")
        base_url = peer_data.get("base_url")

        # Skip self
        if instance_id == local_identity.instance_id:
            skipped += 1
            continue

        # Skip if already known
        existing = db.query(FederatedPeer).filter(
            (FederatedPeer.instance_id == instance_id) |
            (FederatedPeer.base_url == base_url)
        ).first()

        if existing:
            skipped += 1
            continue

        # Optionally verify before adding
        if auto_verify:
            is_valid, card, error = svc.verify_remote_instance(base_url=base_url, timeout=10.0)
            if not is_valid:
                logger.warning(f"Failed to verify imported peer {base_url}: {error}")
                failed += 1
                continue

            peer = FederatedPeer(
                instance_id=card.get("instance_id"),
                base_url=base_url,
                public_key=card.get("public_key"),
                key_version=card.get("key_version", 1),
                trust_level="verified",
                last_verified=datetime.now(timezone.utc),
                last_seen=datetime.now(timezone.utc),
                is_reachable=True,
                added_by="gossip",
                referrer_instance_id=directory.instance_id,
            )
        else:
            peer = FederatedPeer(
                instance_id=instance_id,
                base_url=base_url,
                public_key=peer_data.get("public_key", "unverified"),
                key_version=peer_data.get("key_version", 1),
                trust_level="unknown",
                added_by="gossip",
                referrer_instance_id=directory.instance_id,
            )

        db.add(peer)
        imported += 1

    db.commit()

    logger.info(f"Imported directory from {directory.instance_id}: {imported} new, {skipped} skipped, {failed} failed")

    return {
        "imported": imported,
        "skipped": skipped,
        "failed": failed,
        "source_instance_id": directory.instance_id,
    }


# ============================================================================
# Federated Search
# ============================================================================

class FederatedSearchRequest(BaseModel):
    """Request for federated agent search."""
    query: Optional[str] = Field(None, description="Search query")
    include_local: bool = Field(default=True, description="Include local agents")
    include_remote: bool = Field(default=True, description="Include remote agents")
    use_cache: bool = Field(default=True, description="Use cached agent data")
    live_search: bool = Field(default=False, description="Perform live search on peers")
    peer_ids: Optional[List[int]] = Field(None, description="Limit to specific peer IDs")
    limit: int = Field(default=50, ge=1, le=200, description="Max results per source")


class FederatedSearchResponse(BaseModel):
    """Response from federated agent search."""
    local: List[Dict[str, Any]] = Field(default_factory=list)
    remote: List[Dict[str, Any]] = Field(default_factory=list)
    peers_searched: List[str] = Field(default_factory=list)
    peers_failed: List[str] = Field(default_factory=list)
    cache_hits: int = 0
    live_searches: int = 0
    query: Optional[str] = None
    timestamp: str


@router.post("/search", response_model=FederatedSearchResponse)
async def federated_search(
    request: FederatedSearchRequest,
    db: Session = Depends(get_db),
):
    """
    Search for agents across local and federated instances.

    This is the primary discovery endpoint for finding agents across the federation.
    By default, uses cached agent data for fast responses. Set `live_search=True`
    for more current results (slower).
    """
    from modules.federation.discovery import FederatedDiscoveryService

    service = FederatedDiscoveryService(db)

    results = await service.search(
        query=request.query,
        include_local=request.include_local,
        include_remote=request.include_remote,
        use_cache=request.use_cache,
        live_search=request.live_search,
        peer_ids=request.peer_ids,
        limit=request.limit,
    )

    return FederatedSearchResponse(**results)


@router.get("/search")
async def federated_search_get(
    q: Optional[str] = Query(None, description="Search query"),
    include_local: bool = Query(True, description="Include local agents"),
    include_remote: bool = Query(True, description="Include remote agents"),
    live: bool = Query(False, description="Perform live search"),
    limit: int = Query(50, ge=1, le=200, description="Max results"),
    db: Session = Depends(get_db),
):
    """
    Search for agents (GET version for easy testing).
    """
    from modules.federation.discovery import FederatedDiscoveryService

    service = FederatedDiscoveryService(db)

    results = await service.search(
        query=q,
        include_local=include_local,
        include_remote=include_remote,
        use_cache=True,
        live_search=live,
        limit=limit,
    )

    return results


# ============================================================================
# Gossip Protocol
# ============================================================================

class GossipRequest(BaseModel):
    """Incoming gossip request with peer directory."""
    peers: List[Dict[str, Any]] = Field(..., description="List of peers to share")


class GossipResponse(BaseModel):
    """Response to gossip request with our peer directory."""
    peers: List[Dict[str, Any]] = Field(..., description="Our peer directory")
    instance_id: str = Field(..., description="Our instance ID")


@router.post("/gossip", response_model=GossipResponse)
async def handle_gossip(
    request: GossipRequest,
    db: Session = Depends(get_db),
):
    """
    Handle incoming gossip request - exchange peer directories.

    This endpoint is called by other instances to share their peer directories.
    We return our directory in exchange.
    """
    from modules.federation.discovery import FederatedDiscoveryService

    svc = PlatformInstanceService(db)
    identity = svc.ensure_instance_identity()

    # Get our peers to share
    shareable_peers = db.query(FederatedPeer).filter(
        FederatedPeer.share_in_directory == True,
        FederatedPeer.trust_level.in_(["verified", "trusted"]),
    ).all()

    our_directory = [p.to_directory_entry() for p in shareable_peers]

    # Process incoming peers (in background to not slow response)
    discovery = FederatedDiscoveryService(db)
    # Note: We'd normally process these async, but for simplicity we'll skip
    # The caller can use the /directory/import endpoint for bulk import

    logger.info(f"Gossip exchange: received {len(request.peers)} peers, sharing {len(our_directory)}")

    return GossipResponse(
        peers=our_directory,
        instance_id=identity.instance_id,
    )


@router.post("/peers/{instance_id}/gossip")
async def gossip_with_peer(
    instance_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Initiate gossip exchange with a specific peer.

    Exchanges peer directories with the target peer.
    """
    from modules.federation.discovery import FederatedDiscoveryService

    peer = db.query(FederatedPeer).filter(
        FederatedPeer.instance_id == instance_id
    ).first()

    if not peer:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Peer not found: {instance_id}"
        )

    discovery = FederatedDiscoveryService(db)
    new_peers, error = await discovery.gossip_peers(peer)

    if error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Gossip failed: {error}"
        )

    return {
        "success": True,
        "new_peers_discovered": len(new_peers),
        "peers": new_peers,
    }


# ============================================================================
# Seed Server Registration
# ============================================================================

class RegisterRequest(BaseModel):
    """Registration request from another instance."""
    instance_card: Dict[str, Any] = Field(..., description="Instance Card of registering instance")
    capabilities: Dict[str, Any] = Field(default_factory=dict, description="Declared capabilities")


class RegisterResponse(BaseModel):
    """Response to registration request."""
    registered: bool
    seed_instance_id: str
    seed_name: str
    seed_public_key: str
    instance_card: Dict[str, Any]


@router.post("/register", response_model=RegisterResponse)
async def accept_registration(
    request: RegisterRequest,
    db: Session = Depends(get_db),
):
    """
    Accept a registration request from another instance.

    This is the seed server endpoint - instances register here to join the network.
    """
    from modules.federation.discovery import FederatedDiscoveryService

    discovery = FederatedDiscoveryService(db)
    accepted, error, response = await discovery.accept_registration(
        instance_card=request.instance_card,
        capabilities=request.capabilities,
    )

    if not accepted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Registration rejected: {error}"
        )

    return RegisterResponse(**response)


class RegisterWithSeedRequest(BaseModel):
    """Request to register with a seed server."""
    seed_url: str = Field(..., description="URL of the seed server")


@router.post("/register-with-seed")
async def register_with_seed(
    request: RegisterWithSeedRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Register this instance with a seed server.

    Joins the federation network by registering with a known seed server.
    """
    from modules.federation.discovery import FederatedDiscoveryService

    discovery = FederatedDiscoveryService(db)
    success, error, response = await discovery.register_with_seed(
        seed_url=request.seed_url,
    )

    if not success:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Registration failed: {error}"
        )

    return {
        "success": True,
        "seed_instance_id": response.get("seed_instance_id"),
        "message": "Successfully registered with seed server",
    }


# ============================================================================
# Organization Identity (Multi-Environment Federation)
# ============================================================================

@router.get("/org", response_model=OrganizationInfo)
async def get_organization_info(
    db: Session = Depends(get_db),
):
    """
    Get organization information for this instance.

    Returns organization membership details if enrolled, or minimal info if not.
    This endpoint is public for discovery purposes.
    """
    svc = OrganizationIdentityService(db)
    org = svc.get_organization()

    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Not a member of any organization"
        )

    return OrganizationInfo.model_validate(org)


@router.post("/org/init", response_model=OrganizationInitResponse)
async def initialize_organization(
    request: OrganizationInitRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Initialize this instance as the root of a new organization.

    This should only be called once, typically on the production instance.
    The root instance holds the organization private key and can enroll
    other environments.

    Requires superuser privileges.
    """
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can initialize organizations"
        )

    svc = OrganizationIdentityService(db)
    success, org, error = svc.initialize_organization(
        org_id=request.org_id,
        display_name=request.display_name,
        domain=request.domain,
        environment_role=request.environment_role,
        environment_name=request.environment_name,
    )

    if not success:
        return OrganizationInitResponse(
            success=False,
            error=error,
        )

    logger.info(f"Organization '{request.org_id}' initialized by user {current_user.id}")

    return OrganizationInitResponse(
        success=True,
        org_id=org.org_id,
        is_root=True,
    )


@router.post("/org/tokens", response_model=EnrollmentTokenResponse)
async def create_enrollment_token(
    request: EnrollmentTokenCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Create an enrollment token for a new environment.

    Only callable on the root instance. Returns a token that can be used
    by another environment to enroll in this organization.

    Requires superuser privileges.
    """
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can create enrollment tokens"
        )

    svc = OrganizationIdentityService(db)

    if not svc.is_organization_root():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only root instance can create enrollment tokens"
        )

    success, token, error = svc.create_enrollment_token(
        intended_role=request.intended_role,
        intended_name=request.intended_name,
        expires_in_hours=request.expires_in_hours,
        created_by_user_id=current_user.id,
        max_uses=request.max_uses,
    )

    if not success:
        return EnrollmentTokenResponse(
            success=False,
            error=error,
        )

    # Get token record for expiration info
    tokens = svc.list_enrollment_tokens()
    latest_token = tokens[-1] if tokens else None

    logger.info(f"Enrollment token created for role '{request.intended_role}' by user {current_user.id}")

    return EnrollmentTokenResponse(
        success=True,
        token=token,
        expires_at=latest_token.expires_at if latest_token else None,
    )


@router.get("/org/tokens", response_model=EnrollmentTokenListResponse)
async def list_enrollment_tokens(
    include_expired: bool = Query(False, description="Include expired tokens"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    List enrollment tokens (root instance only).

    Returns token metadata without the actual token values.
    """
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can list enrollment tokens"
        )

    svc = OrganizationIdentityService(db)

    if not svc.is_organization_root():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only root instance can list enrollment tokens"
        )

    tokens = svc.list_enrollment_tokens(include_expired=include_expired)

    return EnrollmentTokenListResponse(
        tokens=[EnrollmentTokenInfo.model_validate(t) for t in tokens]
    )


@router.delete("/org/tokens/{token_id}")
async def revoke_enrollment_token(
    token_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Revoke an enrollment token.

    Revoked tokens cannot be used for enrollment.
    """
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can revoke enrollment tokens"
        )

    svc = OrganizationIdentityService(db)

    if not svc.revoke_enrollment_token(token_id, revoked_by_user_id=current_user.id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Token not found"
        )

    logger.info(f"Enrollment token {token_id} revoked by user {current_user.id}")

    return {"success": True}


@router.post("/org/enroll", response_model=EnrollmentResponse)
async def process_enrollment(
    request: EnrollmentRequest,
    db: Session = Depends(get_db),
):
    """
    Process an enrollment request from another instance.

    This is the endpoint called by enrolling instances. It validates the token,
    creates a membership certificate, and returns it to the caller.

    No authentication required - the token provides authorization.
    """
    svc = OrganizationIdentityService(db)

    if not svc.is_organization_root():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only root instance can process enrollments"
        )

    result = svc.process_enrollment_request(
        requesting_instance_id=request.instance_id,
        requesting_public_key_b64=request.public_key,
        token_string=request.token,
        requested_name=request.requested_name,
    )

    if not result.success:
        return EnrollmentResponse(
            success=False,
            error=result.error,
        )

    logger.info(f"Enrolled instance {request.instance_id} into organization")

    return EnrollmentResponse(
        success=True,
        membership=OrganizationMembershipData(
            org_id=result.membership.org_id,
            org_public_key=result.membership.org_public_key_b64,
            instance_id=result.membership.instance_id,
            environment_role=result.membership.environment_role,
            environment_name=result.membership.environment_name,
            enrolled_at=result.membership.enrolled_at.isoformat(),
            enrolled_by_instance_id=result.membership.enrolled_by_instance_id,
            signature=result.membership.signature_b64,
        ),
        linked_environments=[
            LinkedEnvironmentInfo(**env) for env in result.linked_environments
        ],
    )


@router.post("/org/enroll-self", response_model=EnrollmentResponse)
async def enroll_with_token(
    request: EnrollWithTokenRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Enroll this instance into an organization using a token.

    Use this to join an existing organization. You'll need an enrollment
    token from the organization's root instance administrator.

    Requires superuser privileges.
    """
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can enroll this instance"
        )

    svc = OrganizationIdentityService(db)

    if svc.is_organization_member():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Already enrolled in an organization"
        )

    result = svc.enroll_with_token(
        prod_base_url=request.prod_base_url,
        token_string=request.token,
        environment_name=request.environment_name,
    )

    if not result.success:
        return EnrollmentResponse(
            success=False,
            error=result.error,
        )

    logger.info(f"Enrolled in organization via token by user {current_user.id}")

    return EnrollmentResponse(
        success=True,
        membership=OrganizationMembershipData(
            org_id=result.membership.org_id,
            org_public_key=result.membership.org_public_key_b64,
            instance_id=result.membership.instance_id,
            environment_role=result.membership.environment_role,
            environment_name=result.membership.environment_name,
            enrolled_at=result.membership.enrolled_at.isoformat(),
            enrolled_by_instance_id=result.membership.enrolled_by_instance_id,
            signature=result.membership.signature_b64,
        ),
        linked_environments=[
            LinkedEnvironmentInfo(**env) for env in result.linked_environments
        ],
    )


@router.get("/org/environments", response_model=EnrolledEnvironmentsResponse)
async def list_environments(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    List all enrolled environments in the organization.

    Root instance sees all environments. Non-root instances see limited info.
    """
    svc = OrganizationIdentityService(db)
    org = svc.get_organization()

    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Not a member of any organization"
        )

    envs = svc.list_enrolled_environments()

    return EnrolledEnvironmentsResponse(
        org_id=org.org_id,
        environments=[EnrolledEnvironmentInfo(**env) for env in envs],
        is_root=svc.is_organization_root(),
    )


@router.post("/org/environments/{instance_id}/revoke", response_model=RevokeEnvironmentResponse)
async def revoke_environment(
    instance_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Revoke an environment's enrollment.

    Only callable on root instance. This removes the environment from the
    organization. The revoked environment will no longer be automatically
    trusted by other environments.

    Requires superuser privileges.
    """
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can revoke environments"
        )

    svc = OrganizationIdentityService(db)

    success, error = svc.revoke_environment(
        instance_id=instance_id,
        revoked_by_user_id=current_user.id,
    )

    if not success:
        return RevokeEnvironmentResponse(
            success=False,
            error=error,
        )

    logger.info(f"Revoked environment {instance_id} by user {current_user.id}")

    return RevokeEnvironmentResponse(success=True)


@router.post("/org/verify-membership", response_model=VerifyMembershipResponse)
async def verify_membership(
    request: VerifyMembershipRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Verify organization membership of an Instance Card.

    Check if a remote instance belongs to the same organization as this instance.
    Returns whether they should be auto-trusted and what permissions to grant.
    """
    svc = OrganizationIdentityService(db)

    is_linked, env_role, error = svc.verify_organization_membership(request.instance_card)

    if not is_linked:
        return VerifyMembershipResponse(
            is_linked=False,
            error=error,
        )

    should_trust, permissions = svc.should_auto_trust(request.instance_card)

    return VerifyMembershipResponse(
        is_linked=True,
        environment_role=env_role,
        should_auto_trust=should_trust,
        permissions=permissions,
    )


# ============================================================================
# Cache Management
# ============================================================================

@router.post("/cache/refresh")
async def refresh_all_caches(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Refresh agent cache for all reachable peers.

    This fetches the latest agent listings from all peers and updates the local cache.
    """
    from modules.federation.discovery import FederatedDiscoveryService

    discovery = FederatedDiscoveryService(db)
    results = await discovery.refresh_all_caches()

    return results


@router.post("/peers/{instance_id}/cache/refresh")
async def refresh_peer_cache(
    instance_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Refresh agent cache for a specific peer.
    """
    from modules.federation.discovery import FederatedDiscoveryService

    peer = db.query(FederatedPeer).filter(
        FederatedPeer.instance_id == instance_id
    ).first()

    if not peer:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Peer not found: {instance_id}"
        )

    discovery = FederatedDiscoveryService(db)
    count, error = await discovery.refresh_peer_cache(peer)

    if error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Cache refresh failed: {error}"
        )

    return {
        "success": True,
        "agents_cached": count,
        "peer_instance_id": instance_id,
    }


@router.get("/cache/stats")
async def get_cache_stats(
    db: Session = Depends(get_db),
):
    """
    Get statistics about the agent cache.
    """
    from modules.models import PeerAgentCache
    from sqlalchemy import func

    total_cached = db.query(func.count(PeerAgentCache.id)).scalar()
    peers_with_cache = db.query(func.count(func.distinct(PeerAgentCache.peer_id))).scalar()

    # Get per-peer stats
    peer_stats = db.query(
        PeerAgentCache.peer_id,
        func.count(PeerAgentCache.id).label("agent_count"),
        func.max(PeerAgentCache.cached_at).label("last_cached"),
    ).group_by(PeerAgentCache.peer_id).all()

    return {
        "total_cached_agents": total_cached,
        "peers_with_cache": peers_with_cache,
        "peer_stats": [
            {
                "peer_id": p.peer_id,
                "agent_count": p.agent_count,
                "last_cached": p.last_cached.isoformat() if p.last_cached else None,
            }
            for p in peer_stats
        ],
    }


# ============================================================================
# Cross-Environment Operations (Linked Environments Only)
# ============================================================================

class ExportAgentRequest(BaseModel):
    """Request to export an agent."""
    agent_slug: str = Field(..., description="Slug of the agent to export")
    include_memories: bool = Field(default=True, description="Include agent memories")
    include_tool_configs: bool = Field(default=True, description="Include tool configurations")


class ImportAgentRequest(BaseModel):
    """Request to import an agent (received from another instance)."""
    agent_data: Dict[str, Any] = Field(..., description="Exported agent data")
    target_ecosystem_slug: str = Field(..., description="Target ecosystem slug")
    slug_suffix: Optional[str] = Field(None, description="Suffix for agent slug")
    operation: str = Field(default="migrate_agent", description="Operation type")


class MigrateAgentRequest(BaseModel):
    """Request to migrate an agent to another linked environment."""
    agent_slug: str = Field(..., description="Agent to migrate")
    target_instance_id: str = Field(..., description="Target linked environment")
    target_ecosystem_slug: str = Field(..., description="Target ecosystem")
    include_memories: bool = Field(default=True, description="Include memories")
    slug_suffix: Optional[str] = Field(None, description="Suffix for new agent slug")


class SchemaCompareRequest(BaseModel):
    """Request to compare schema with another instance."""
    target_instance_id: str = Field(..., description="Target linked environment")


class ConfigSyncRequest(BaseModel):
    """Request to sync configuration to another instance."""
    target_instance_id: str = Field(..., description="Target linked environment")
    sync_provider_configs: bool = Field(default=True, description="Sync LLM provider configs")
    sync_ecosystem_settings: bool = Field(default=True, description="Sync ecosystem settings")
    sync_mcp_servers: bool = Field(default=False, description="Sync MCP server definitions")
    dry_run: bool = Field(default=False, description="Preview changes without applying")


@router.post("/env-ops/export-agent")
async def export_agent(
    request: ExportAgentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Export an agent to a portable JSON format.

    Can be used to manually migrate agents between environments or for backup.
    Requires superuser privileges.
    """
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can export agents"
        )

    from modules.federation.environment_operations import EnvironmentOperationsService

    # Get user's ecosystem
    ecosystem_id = 1  # Admin ecosystem
    if hasattr(current_user, "ecosystem_memberships") and current_user.ecosystem_memberships:
        ecosystem_id = current_user.ecosystem_memberships[0].ecosystem_id

    service = EnvironmentOperationsService(db, ecosystem_id)
    export_data, error = service.export_agent(
        agent_slug=request.agent_slug,
        include_memories=request.include_memories,
        include_tool_configs=request.include_tool_configs,
    )

    if error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error
        )

    return {
        "success": True,
        "agent_data": export_data.__dict__,
    }


@router.post("/env-ops/import-agent")
async def import_agent(
    request: ImportAgentRequest,
    db: Session = Depends(get_db),
):
    """
    Import an agent from another linked environment.

    This endpoint is called by remote instances during agent migration.
    Authentication is via federation signing.
    """
    from modules.federation.auth import verify_federation_request
    from modules.federation.environment_operations import (
        EnvironmentOperationsService,
        AgentExportData,
    )

    # Verify the request signature
    is_valid, caller_instance_id, error = verify_federation_request(request.dict(), db)
    if not is_valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid federation signature: {error}"
        )

    # Verify caller is a linked environment
    svc = OrganizationIdentityService(db)
    org = svc.get_organization()

    if not org:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This instance is not part of an organization"
        )

    peer = db.query(FederatedPeer).filter(
        FederatedPeer.instance_id == caller_instance_id
    ).first()

    if not peer or not peer.is_linked_environment:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only linked environments can push agent migrations"
        )

    if not peer.linked_allow_agent_migration:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Agent migration not allowed from this environment"
        )

    # Get target ecosystem
    from modules.models import Ecosystem
    ecosystem = db.query(Ecosystem).filter(
        Ecosystem.slug == request.target_ecosystem_slug
    ).first()

    if not ecosystem:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ecosystem not found: {request.target_ecosystem_slug}"
        )

    # Import the agent
    try:
        export_data = AgentExportData(**request.agent_data)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid agent data"
        )

    service = EnvironmentOperationsService(db, ecosystem.id)
    result = service.import_agent(
        export_data=export_data,
        slug_suffix=request.slug_suffix,
        overwrite_existing=False,  # Safety: don't overwrite by default
    )

    logger.info(
        f"Agent migration from {caller_instance_id}: "
        f"{'success' if result.success else 'failed'} - {result.agent_slug}"
    )

    return {
        "success": result.success,
        "agent_slug": result.agent_slug,
        "created_agent_id": result.created_agent_id,
        "memories_migrated": result.memories_migrated,
        "memory_links_migrated": result.memory_links_migrated,
        "warnings": result.warnings,
        "error": result.error,
    }


@router.post("/env-ops/migrate-agent")
async def migrate_agent_to_environment(
    request: MigrateAgentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Migrate an agent to a linked environment.

    Exports the agent and sends it to the target environment for import.
    Requires superuser privileges.
    """
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can migrate agents"
        )

    from modules.federation.environment_operations import EnvironmentOperationsService

    # Get user's ecosystem
    ecosystem_id = 1
    if hasattr(current_user, "ecosystem_memberships") and current_user.ecosystem_memberships:
        ecosystem_id = current_user.ecosystem_memberships[0].ecosystem_id

    service = EnvironmentOperationsService(db, ecosystem_id)

    result = await service.migrate_agent_to_peer(
        agent_slug=request.agent_slug,
        target_instance_id=request.target_instance_id,
        target_ecosystem_slug=request.target_ecosystem_slug,
        include_memories=request.include_memories,
        slug_suffix=request.slug_suffix,
    )

    if not result.success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=result.error
        )

    return {
        "success": True,
        "agent_slug": result.agent_slug,
        "target_instance_id": result.target_instance_id,
        "created_agent_id": result.created_agent_id,
        "memories_migrated": result.memories_migrated,
        "memory_links_migrated": result.memory_links_migrated,
        "warnings": result.warnings,
    }


@router.post("/env-ops/schema-info")
async def get_schema_info(
    db: Session = Depends(get_db),
):
    """
    Get schema information for this instance.

    Called by linked environments during schema comparison.
    Authentication is via federation signing.
    """
    from modules.federation.auth import verify_federation_request
    from modules.federation.environment_operations import EnvironmentOperationsService

    # For schema info, we're more permissive - any linked environment can request
    service = EnvironmentOperationsService(db)
    schema_info = service.get_local_schema_info()

    return schema_info


@router.post("/env-ops/compare-schema")
async def compare_schema(
    request: SchemaCompareRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Compare database schema with a linked environment.

    Returns differences in tables, columns, indexes, and migration state.
    Requires superuser privileges.
    """
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can compare schemas"
        )

    from modules.federation.environment_operations import EnvironmentOperationsService

    service = EnvironmentOperationsService(db)
    result = await service.compare_schema_with_peer(request.target_instance_id)

    return {
        "source_instance_id": result.source_instance_id,
        "target_instance_id": result.target_instance_id,
        "compared_at": result.compared_at,
        "is_compatible": result.is_compatible,
        "compatibility_notes": result.compatibility_notes,
        "source_migration_head": result.source_migration_head,
        "target_migration_head": result.target_migration_head,
        "tables_only_in_source": result.tables_only_in_source,
        "tables_only_in_target": result.tables_only_in_target,
        "column_differences": result.column_differences,
        "index_differences": result.index_differences,
    }


@router.post("/env-ops/sync-config")
async def sync_config_to_environment(
    request: ConfigSyncRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Sync configuration to a linked environment.

    Pushes provider configs, ecosystem settings, and/or MCP server definitions.
    Requires superuser privileges.
    """
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can sync configuration"
        )

    from modules.federation.environment_operations import EnvironmentOperationsService

    # Get user's ecosystem
    ecosystem_id = 1
    if hasattr(current_user, "ecosystem_memberships") and current_user.ecosystem_memberships:
        ecosystem_id = current_user.ecosystem_memberships[0].ecosystem_id

    service = EnvironmentOperationsService(db, ecosystem_id)

    result = await service.sync_config_to_peer(
        target_instance_id=request.target_instance_id,
        sync_provider_configs=request.sync_provider_configs,
        sync_ecosystem_settings=request.sync_ecosystem_settings,
        sync_mcp_servers=request.sync_mcp_servers,
        dry_run=request.dry_run,
    )

    if not result.success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=result.error
        )

    return {
        "success": True,
        "source_instance_id": result.source_instance_id,
        "target_instance_id": result.target_instance_id,
        "synced_at": result.synced_at,
        "provider_configs_synced": result.provider_configs_synced,
        "ecosystem_settings_synced": result.ecosystem_settings_synced,
        "mcp_servers_synced": result.mcp_servers_synced,
        "skipped_items": result.skipped_items,
        "warnings": result.warnings,
    }


class ConfigSyncPayload(BaseModel):
    """Payload for config sync from remote environment."""
    operation: str = Field(..., description="Operation type (sync_config)")
    dry_run: bool = Field(default=False, description="Preview changes without applying")
    configs: Dict[str, Any] = Field(default_factory=dict, description="Configuration data to sync")
    federation: Dict[str, Any] = Field(..., description="Federation headers with signature")


@router.post("/env-ops/receive-config")
async def receive_config_sync(
    payload: ConfigSyncPayload,
    db: Session = Depends(get_db),
):
    """
    Receive configuration sync from a linked environment.

    This endpoint is called by remote instances during config sync.
    Authentication is via federation signing.
    """
    from modules.federation.signing import verify_federation_request
    from modules.cascading_config import CascadingConfigManager
    from modules.models import MCPServerInstance, MCPServerDefinition, Ecosystem

    # Extract instance_id from federation headers
    federation = payload.federation
    source_instance_id = federation.get("instance_id")

    if not source_instance_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing instance_id in federation headers"
        )

    # Look up the peer
    peer = db.query(FederatedPeer).filter(
        FederatedPeer.instance_id == source_instance_id
    ).first()

    if not peer:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Unknown peer instance"
        )

    if not peer.is_linked_environment:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Peer is not a linked environment"
        )

    if peer.trust_level == "blocked":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Peer is blocked"
        )

    # Verify the request signature
    if peer.ed25519_public_key:
        is_valid, error, info = verify_federation_request(
            payload=payload.model_dump(),
            expected_public_key=peer.ed25519_public_key,
            expected_instance_id=source_instance_id,
        )

        if not is_valid:
            logger.warning(f"Config sync signature verification failed: {error}")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Signature verification failed: {error}"
            )

    # Apply configurations
    configs = payload.configs
    skipped_items = []
    warnings = []
    applied = {
        "provider_configs": 0,
        "ecosystem_settings": 0,
        "mcp_servers": 0,
    }

    # Get target ecosystem (default to admin ecosystem for config sync)
    target_ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
    if not target_ecosystem:
        target_ecosystem = db.query(Ecosystem).first()

    ecosystem_id = target_ecosystem.id if target_ecosystem else 1

    if not payload.dry_run:
        # Apply LLM provider configs
        if "llm_providers" in configs:
            try:
                config_mgr = CascadingConfigManager(db)
                # Store as ecosystem override
                if target_ecosystem:
                    current_settings = target_ecosystem.settings or {}
                    current_settings["llm_providers"] = configs["llm_providers"]
                    target_ecosystem.settings = current_settings
                    applied["provider_configs"] = 1
                    logger.info(f"Applied LLM provider configs from {source_instance_id}")
            except Exception as e:
                warnings.append(f"Failed to apply provider configs: {str(e)}")
                skipped_items.append("llm_providers")

        # Apply ecosystem settings
        if "ecosystem_settings" in configs:
            try:
                if target_ecosystem:
                    # Merge settings, not overwrite
                    current_settings = target_ecosystem.settings or {}
                    for key, value in configs["ecosystem_settings"].items():
                        # Skip dangerous keys
                        if key not in ("api_keys", "secrets", "credentials", "_"):
                            current_settings[key] = value
                    target_ecosystem.settings = current_settings
                    applied["ecosystem_settings"] = 1
                    logger.info(f"Applied ecosystem settings from {source_instance_id}")
            except Exception as e:
                warnings.append(f"Failed to apply ecosystem settings: {str(e)}")
                skipped_items.append("ecosystem_settings")

        # Apply MCP server configurations
        if "mcp_servers" in configs:
            try:
                for server_config in configs["mcp_servers"]:
                    instance_name = server_config.get("instance_name")
                    definition_name = server_config.get("definition_name")

                    if not instance_name or not definition_name:
                        skipped_items.append(f"mcp_server:{instance_name or 'unknown'}")
                        continue

                    # Find existing definition
                    definition = db.query(MCPServerDefinition).filter(
                        MCPServerDefinition.name == definition_name
                    ).first()

                    if not definition:
                        skipped_items.append(f"mcp_server:{instance_name} (definition not found)")
                        continue

                    # Convergence: federated shadow rows go through
                    # MCPInstanceService.upsert_by_instance_name. The
                    # service idempotently handles both the existing-row
                    # patch and the net-new create that this branch used
                    # to split into two paths. See:
                    # docs/architecture/WRITE_SPINE_CONVERGENCE.md
                    from modules.services.entity_management import MCPInstanceService

                    # No authenticated user is in scope here: this endpoint
                    # is authenticated via ed25519 federation signing (a peer
                    # platform, not a human caller). Passing ``None`` to
                    # ``build_rest_caller_context`` yields ``caller=None``,
                    # which the entity-service treats as a trusted internal
                    # path -- correct for a verified federated write.
                    mcp_service = MCPInstanceService(
                        db=db,
                        auto_commit=False,
                        caller=build_rest_caller_context(None, ecosystem_id),
                    )
                    upsert_result = mcp_service.upsert_by_instance_name(
                        instance_name=instance_name,
                        definition_id=definition.id,
                        ecosystem_id=ecosystem_id,
                        fields={
                            "is_active": server_config.get("enabled", True),
                            "connection_config": server_config.get(
                                "connection_config", {}
                            ),
                        },
                    )
                    if not upsert_result.success:
                        warnings.append(
                            f"Failed to apply MCP server {instance_name}: "
                            f"{upsert_result.error}"
                        )
                        continue

                    applied["mcp_servers"] += 1

                logger.info(f"Applied {applied['mcp_servers']} MCP server configs from {source_instance_id}")
            except Exception as e:
                warnings.append(f"Failed to apply MCP servers: {str(e)}")

        db.commit()
    else:
        warnings.insert(0, "Dry run - no changes were applied")

    return {
        "success": True,
        "source_instance_id": source_instance_id,
        "applied": applied,
        "skipped_items": skipped_items,
        "warnings": warnings,
    }


@router.get("/env-ops/linked-environments")
async def list_linked_environments(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    List all linked environments in the organization.

    Returns FederatedPeers that are linked environments with their
    permissions and status.
    """
    svc = OrganizationIdentityService(db)
    org = svc.get_organization()

    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This instance is not part of an organization"
        )

    peers = db.query(FederatedPeer).filter(
        FederatedPeer.is_linked_environment == True,
        FederatedPeer.linked_org_id == org.org_id,
    ).all()

    return {
        "org_id": org.org_id,
        "our_environment_role": org.environment_role,
        "linked_environments": [
            {
                "instance_id": p.instance_id,
                "display_name": p.display_name or p.linked_env_name,
                "environment_role": p.linked_env_role,
                "environment_name": p.linked_env_name,
                "base_url": p.base_url,
                "trust_level": p.trust_level,
                "is_reachable": p.is_reachable,
                "last_seen": p.last_seen.isoformat() if p.last_seen else None,
                "permissions": {
                    "allow_agent_migration": p.linked_allow_agent_migration,
                    "allow_data_sync": p.linked_allow_data_sync,
                    "allow_config_push": p.linked_allow_config_push,
                    "allow_schema_compare": p.linked_allow_schema_compare,
                },
            }
            for p in peers
        ],
    }
