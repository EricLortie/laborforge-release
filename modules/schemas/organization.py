"""
Pydantic schemas for Organization Identity and Multi-Environment Federation.

These schemas define the API contracts for organization initialization,
enrollment token management, and environment enrollment operations.
"""

from datetime import datetime
from pydantic import BaseModel, Field
from typing import Dict, Any, Optional, List


# -----------------------------------------------------------------------------
# Organization Info
# -----------------------------------------------------------------------------

class OrganizationInfo(BaseModel):
    """Public organization information."""
    org_id: str
    display_name: Optional[str] = None
    domain: Optional[str] = None
    domain_verified: bool = False
    is_root_instance: bool = False
    our_env_role: Optional[str] = None
    our_env_name: Optional[str] = None
    enrolled_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class OrganizationInitRequest(BaseModel):
    """Request to initialize organization identity on root instance."""
    org_id: str = Field(..., min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9\-]+$")
    display_name: Optional[str] = Field(None, max_length=255)
    domain: Optional[str] = Field(None, max_length=255)
    environment_role: str = Field("production", pattern=r"^(development|staging|production)$")
    environment_name: str = Field("Production", max_length=255)


class OrganizationInitResponse(BaseModel):
    """Response from organization initialization."""
    success: bool
    org_id: Optional[str] = None
    error: Optional[str] = None
    is_root: bool = False


# -----------------------------------------------------------------------------
# Enrollment Tokens
# -----------------------------------------------------------------------------

class EnrollmentTokenCreate(BaseModel):
    """Request to create an enrollment token."""
    intended_role: str = Field(..., pattern=r"^(development|staging|production)$")
    intended_name: Optional[str] = Field(None, max_length=255)
    expires_in_hours: int = Field(24, ge=1, le=720)  # 1 hour to 30 days
    max_uses: int = Field(1, ge=1, le=100)


class EnrollmentTokenResponse(BaseModel):
    """Response with enrollment token."""
    success: bool
    token: Optional[str] = None
    error: Optional[str] = None
    expires_at: Optional[datetime] = None


class EnrollmentTokenInfo(BaseModel):
    """Information about an enrollment token (without the actual token)."""
    token_id: str
    intended_role: str
    intended_name: Optional[str] = None
    expires_at: datetime
    max_uses: int
    use_count: int
    is_revoked: bool = False
    created_at: datetime

    class Config:
        from_attributes = True


class EnrollmentTokenListResponse(BaseModel):
    """List of enrollment tokens."""
    tokens: List[EnrollmentTokenInfo]


# -----------------------------------------------------------------------------
# Enrollment Process
# -----------------------------------------------------------------------------

class EnrollmentRequest(BaseModel):
    """Request to enroll into an organization."""
    instance_id: str
    public_key: str
    token: str
    requested_name: Optional[str] = Field(None, max_length=255)


class OrganizationMembershipData(BaseModel):
    """Membership certificate data returned to enrolling instance."""
    org_id: str
    org_public_key: str
    instance_id: str
    environment_role: str
    environment_name: str
    enrolled_at: str  # ISO format
    enrolled_by_instance_id: str
    signature: str


class LinkedEnvironmentInfo(BaseModel):
    """Information about a linked environment."""
    instance_id: str
    role: str
    name: Optional[str] = None
    base_url: Optional[str] = None
    public_key: Optional[str] = None
    membership_signature: Optional[str] = None


class EnrollmentResponse(BaseModel):
    """Response from enrollment process."""
    success: bool
    membership: Optional[OrganizationMembershipData] = None
    linked_environments: List[LinkedEnvironmentInfo] = Field(default_factory=list)
    error: Optional[str] = None


class EnrollWithTokenRequest(BaseModel):
    """Request to enroll this instance using a token."""
    prod_base_url: str = Field(..., pattern=r"^https?://")
    token: str
    environment_name: Optional[str] = Field(None, max_length=255)


# -----------------------------------------------------------------------------
# Environment Management
# -----------------------------------------------------------------------------

class EnrolledEnvironmentInfo(BaseModel):
    """Information about an enrolled environment."""
    instance_id: str
    role: str
    name: str
    enrolled_at: Optional[datetime] = None
    enrollment_method: Optional[str] = None
    is_current: bool = False


class EnrolledEnvironmentsResponse(BaseModel):
    """List of enrolled environments."""
    org_id: Optional[str] = None
    environments: List[EnrolledEnvironmentInfo] = Field(default_factory=list)
    is_root: bool = False


class RevokeEnvironmentRequest(BaseModel):
    """Request to revoke an environment's enrollment."""
    instance_id: str


class RevokeEnvironmentResponse(BaseModel):
    """Response from environment revocation."""
    success: bool
    error: Optional[str] = None


# -----------------------------------------------------------------------------
# Organization Block (for Instance Card)
# -----------------------------------------------------------------------------

class OrganizationBlock(BaseModel):
    """Organization membership block for inclusion in Instance Cards."""
    org_id: str
    org_public_key: str
    environment_role: str
    environment_name: str
    enrolled_at: Optional[str] = None
    enrolled_by_instance: str
    org_signature: str
    linked_environments: Optional[List[Dict[str, Any]]] = None


# -----------------------------------------------------------------------------
# Verification
# -----------------------------------------------------------------------------

class VerifyMembershipRequest(BaseModel):
    """Request to verify organization membership of an Instance Card."""
    instance_card: Dict[str, Any]


class VerifyMembershipResponse(BaseModel):
    """Response from membership verification."""
    is_linked: bool
    environment_role: Optional[str] = None
    should_auto_trust: bool = False
    permissions: Dict[str, bool] = Field(default_factory=dict)
    error: Optional[str] = None
