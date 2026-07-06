"""
Subscriptions API endpoints.

Provides REST access to subscription management including:
- Public tier listing
- Subscription status and usage
- Stripe checkout and billing portal
- Admin tier management
"""

from decimal import Decimal
from typing import List, Optional, Dict, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.auth import current_active_user, get_current_superuser
from modules.api.dependencies import get_current_ecosystem_id
from modules.database import get_db
from modules.log_handlers_utils import get_logger
from modules.models import User
from modules.services.subscription_service import SubscriptionService
from modules.services.stripe_subscription_service import StripeSubscriptionService
from modules.services.subscription_enforcement_service import SubscriptionEnforcementService

router = APIRouter(prefix="/subscriptions", tags=["subscriptions"])
logger = get_logger(__name__)


# =============================================================================
# SCHEMAS
# =============================================================================


class SubscriptionTierResponse(BaseModel):
    """Public tier information."""
    id: int
    slug: str
    name: str
    description: Optional[str] = None
    price_monthly_usd: Optional[float] = None
    price_yearly_usd: Optional[float] = None
    max_agents: Optional[int] = None
    llm_budget_monthly_usd: Optional[float] = None
    vm_hours_monthly: Optional[float] = None
    platform_agent_calls_monthly: Optional[int] = None
    max_mcp_servers: Optional[int] = None
    max_members: Optional[int] = None
    features: Dict[str, Any] = Field(default_factory=dict)
    sort_order: int = 0
    is_popular: bool = False
    is_custom: bool = False


class CurrentSubscriptionResponse(BaseModel):
    """Current subscription status."""
    has_subscription: bool
    tier_slug: Optional[str] = None
    tier_name: Optional[str] = None
    status: Optional[str] = None
    billing_interval: Optional[str] = None
    current_period_start: Optional[str] = None
    current_period_end: Optional[str] = None
    canceled_at: Optional[str] = None


class UsageResponse(BaseModel):
    """Current period usage."""
    has_subscription: bool
    tier_slug: Optional[str] = None
    status: Optional[str] = None
    llm_spend_usd: float = 0
    llm_budget_usd: Optional[float] = None
    llm_usage_pct: Optional[float] = None
    vm_hours_used: float = 0
    vm_hours_limit: Optional[float] = None
    vm_usage_pct: Optional[float] = None
    platform_agent_calls: int = 0
    platform_agent_calls_limit: Optional[int] = None
    platform_agent_usage_pct: Optional[float] = None
    overage_charges_usd: float = 0


class LimitsResponse(BaseModel):
    """Effective resource limits."""
    has_subscription: bool
    tier_slug: Optional[str] = None
    tier_name: Optional[str] = None
    max_agents: Optional[int] = None
    llm_budget_monthly_usd: Optional[float] = None
    vm_hours_monthly: Optional[float] = None
    platform_agent_calls_monthly: Optional[int] = None
    max_mcp_servers: Optional[int] = None
    max_members: Optional[int] = None
    features: Dict[str, Any] = Field(default_factory=dict)


class CheckoutRequest(BaseModel):
    """Request to create checkout session."""
    tier_slug: str = Field(..., min_length=1)
    billing_interval: str = Field(default="monthly", pattern="^(monthly|yearly)$")
    success_url: Optional[str] = None
    cancel_url: Optional[str] = None
    customer_email: Optional[str] = None


class CheckoutResponse(BaseModel):
    """Checkout session response."""
    checkout_url: str
    session_id: str


class PortalResponse(BaseModel):
    """Billing portal response."""
    portal_url: str


class TierCreateRequest(BaseModel):
    """Request to create a subscription tier (admin)."""
    slug: str = Field(..., min_length=1, max_length=50)
    name: str = Field(..., min_length=1, max_length=100)
    description: Optional[str] = None
    price_monthly_usd: Optional[float] = None
    price_yearly_usd: Optional[float] = None
    max_agents: Optional[int] = None
    llm_budget_monthly_usd: Optional[float] = None
    vm_hours_monthly: Optional[float] = None
    platform_agent_calls_monthly: Optional[int] = None
    max_mcp_servers: Optional[int] = None
    max_members: Optional[int] = None
    features: Dict[str, Any] = Field(default_factory=dict)
    sort_order: int = 0
    is_popular: bool = False
    is_custom: bool = False


class TierUpdateRequest(BaseModel):
    """Request to update a subscription tier (admin)."""
    name: Optional[str] = None
    description: Optional[str] = None
    price_monthly_usd: Optional[float] = None
    price_yearly_usd: Optional[float] = None
    max_agents: Optional[int] = None
    llm_budget_monthly_usd: Optional[float] = None
    vm_hours_monthly: Optional[float] = None
    platform_agent_calls_monthly: Optional[int] = None
    max_mcp_servers: Optional[int] = None
    max_members: Optional[int] = None
    features: Optional[Dict[str, Any]] = None
    sort_order: Optional[int] = None
    is_popular: Optional[bool] = None
    is_custom: Optional[bool] = None
    is_active: Optional[bool] = None
    stripe_product_id: Optional[str] = None
    stripe_price_monthly_id: Optional[str] = None
    stripe_price_yearly_id: Optional[str] = None


class AssignSubscriptionRequest(BaseModel):
    """Request to manually assign subscription (admin)."""
    ecosystem_id: int
    tier_slug: str
    billing_interval: str = "monthly"


# =============================================================================
# PUBLIC ENDPOINTS
# =============================================================================


@router.get("/tiers", response_model=List[SubscriptionTierResponse])
async def list_subscription_tiers(
    include_inactive: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    """
    List available subscription tiers.

    Public endpoint - no authentication required.
    """
    from modules.models import SubscriptionTier

    query = db.query(SubscriptionTier)

    if not include_inactive:
        query = query.filter(SubscriptionTier.is_active == True)

    tiers = query.order_by(SubscriptionTier.sort_order, SubscriptionTier.price_monthly_usd).all()

    return [
        SubscriptionTierResponse(
            id=t.id,
            slug=t.slug,
            name=t.name,
            description=t.description,
            price_monthly_usd=float(t.price_monthly_usd) if t.price_monthly_usd is not None else None,
            price_yearly_usd=float(t.price_yearly_usd) if t.price_yearly_usd is not None else None,
            max_agents=t.max_agents,
            llm_budget_monthly_usd=float(t.llm_budget_monthly_usd) if t.llm_budget_monthly_usd is not None else None,
            vm_hours_monthly=float(t.vm_hours_monthly) if t.vm_hours_monthly is not None else None,
            platform_agent_calls_monthly=t.platform_agent_calls_monthly,
            max_mcp_servers=t.max_mcp_servers,
            max_members=t.max_members,
            features=t.features or {},
            sort_order=t.sort_order,
            is_popular=t.is_popular,
            is_custom=t.is_custom,
        )
        for t in tiers
    ]


# =============================================================================
# MEMBER ENDPOINTS
# =============================================================================


@router.get("/current", response_model=CurrentSubscriptionResponse)
def get_current_subscription(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get current subscription for ecosystem.

    Requires ecosystem membership.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = SubscriptionService(db, ecosystem_id, user.id)
    subscription = service.get_active_subscription()

    if not subscription:
        return CurrentSubscriptionResponse(has_subscription=False)

    tier = subscription.tier

    return CurrentSubscriptionResponse(
        has_subscription=True,
        tier_slug=tier.slug if tier else None,
        tier_name=tier.name if tier else None,
        status=subscription.status,
        billing_interval=subscription.billing_interval,
        current_period_start=subscription.current_period_start.isoformat() if subscription.current_period_start else None,
        current_period_end=subscription.current_period_end.isoformat() if subscription.current_period_end else None,
        canceled_at=subscription.canceled_at.isoformat() if subscription.canceled_at else None,
    )


@router.get("/usage", response_model=UsageResponse)
def get_subscription_usage(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get current period usage.

    Requires ecosystem membership.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = SubscriptionService(db, ecosystem_id, user.id)
    usage = service.get_current_usage()

    return UsageResponse(**usage)


@router.get("/limits", response_model=LimitsResponse)
def get_subscription_limits(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get effective resource limits.

    Requires ecosystem membership.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = SubscriptionService(db, ecosystem_id, user.id)
    limits = service.get_effective_limits()

    return LimitsResponse(**limits)


@router.post("/checkout", response_model=CheckoutResponse)
def create_checkout_session(
    data: CheckoutRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Create Stripe checkout session.

    Requires ecosystem membership.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    stripe_service = StripeSubscriptionService(db, ecosystem_id)

    result = stripe_service.create_checkout_session(
        tier_slug=data.tier_slug,
        billing_interval=data.billing_interval,
        success_url=data.success_url or "/settings/billing?success=true",
        cancel_url=data.cancel_url or "/settings/billing?canceled=true",
        customer_email=data.customer_email or user.email,
    )

    if not result:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Failed to create checkout session. Check Stripe configuration.",
        )

    return CheckoutResponse(**result)


@router.post("/portal", response_model=PortalResponse)
def create_billing_portal(
    return_url: str = Query(default="/settings/billing"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Create Stripe billing portal session.

    Requires ecosystem membership.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    stripe_service = StripeSubscriptionService(db, ecosystem_id)
    portal_url = stripe_service.create_portal_session(return_url=return_url)

    if not portal_url:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Failed to create billing portal. No active subscription found.",
        )

    return PortalResponse(portal_url=portal_url)


# =============================================================================
# ADMIN ENDPOINTS
# =============================================================================


@router.post("/admin/stripe/test")
def test_stripe_config(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser),
):
    """
    Verify the platform Stripe configuration without moving any money.

    Reads ``STRIPE_SECRET_KEY`` from the environment and performs a single
    read-only ``Account.retrieve()`` call. Returns ``{success, error, details}``.
    The secret key is never returned or logged; ``livemode`` in the details lets
    an operator confirm whether a test or live key is wired up.

    Superuser only.
    """
    import os

    details: Dict[str, Any] = {}
    if not (os.getenv("STRIPE_SECRET_KEY") or "").strip():
        return {"success": False, "error": "STRIPE_SECRET_KEY is not set in the environment", "details": details}

    try:
        import stripe  # noqa: WPS433 (lazy import — optional dependency)
    except ImportError:
        return {"success": False, "error": "The stripe library is not installed", "details": details}

    try:
        stripe.api_key = os.getenv("STRIPE_SECRET_KEY")
        acct = stripe.Account.retrieve()
        details = {
            "account_id": getattr(acct, "id", None),
            "livemode": bool(getattr(acct, "livemode", False)),
            "country": getattr(acct, "country", None),
            "charges_enabled": bool(getattr(acct, "charges_enabled", False)),
            "details_submitted": bool(getattr(acct, "details_submitted", False)),
        }
        return {"success": True, "error": None, "details": details}
    except Exception as e:  # noqa: BLE001
        logger.warning("Stripe config test failed: %s", type(e).__name__)
        return {"success": False, "error": f"{type(e).__name__}: {e}", "details": details}


@router.post("/admin/tiers", response_model=SubscriptionTierResponse, status_code=status.HTTP_201_CREATED)
def create_subscription_tier(
    data: TierCreateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser),
):
    """
    Create a new subscription tier.

    Superuser only.
    """
    from modules.models import SubscriptionTier

    # Check slug uniqueness
    existing = db.query(SubscriptionTier).filter(SubscriptionTier.slug == data.slug).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Tier with slug '{data.slug}' already exists",
        )

    tier = SubscriptionTier(
        slug=data.slug,
        name=data.name,
        description=data.description,
        price_monthly_usd=Decimal(str(data.price_monthly_usd)) if data.price_monthly_usd is not None else None,
        price_yearly_usd=Decimal(str(data.price_yearly_usd)) if data.price_yearly_usd is not None else None,
        max_agents=data.max_agents,
        llm_budget_monthly_usd=Decimal(str(data.llm_budget_monthly_usd)) if data.llm_budget_monthly_usd is not None else None,
        vm_hours_monthly=Decimal(str(data.vm_hours_monthly)) if data.vm_hours_monthly is not None else None,
        platform_agent_calls_monthly=data.platform_agent_calls_monthly,
        max_mcp_servers=data.max_mcp_servers,
        max_members=data.max_members,
        features=data.features,
        sort_order=data.sort_order,
        is_popular=data.is_popular,
        is_custom=data.is_custom,
        is_active=True,
    )
    db.add(tier)
    db.commit()
    db.refresh(tier)

    logger.info(f"Created subscription tier: {tier.slug}")

    return SubscriptionTierResponse(**tier.to_dict())


@router.put("/admin/tiers/{tier_id}", response_model=SubscriptionTierResponse)
def update_subscription_tier(
    tier_id: int,
    data: TierUpdateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser),
):
    """
    Update a subscription tier.

    Superuser only.
    """
    from modules.models import SubscriptionTier

    tier = db.query(SubscriptionTier).filter(SubscriptionTier.id == tier_id).first()
    if not tier:
        raise HTTPException(status_code=404, detail="Tier not found")

    update_data = data.model_dump(exclude_unset=True)

    # Convert decimal fields
    decimal_fields = ["price_monthly_usd", "price_yearly_usd", "llm_budget_monthly_usd", "vm_hours_monthly"]
    for field in decimal_fields:
        if field in update_data and update_data[field] is not None:
            update_data[field] = Decimal(str(update_data[field]))

    for key, value in update_data.items():
        setattr(tier, key, value)

    db.commit()
    db.refresh(tier)

    logger.info(f"Updated subscription tier: {tier.slug}")

    return SubscriptionTierResponse(**tier.to_dict())


@router.post("/admin/assign")
def assign_subscription(
    data: AssignSubscriptionRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_superuser),
):
    """
    Manually assign subscription to ecosystem.

    Superuser only. Bypasses Stripe payment.
    """
    service = SubscriptionService(db, data.ecosystem_id, user.id)

    # Get tier
    tier = service.get_tier_by_slug(data.tier_slug)
    if not tier:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tier not found: {data.tier_slug}",
        )

    # Check if already has subscription
    existing = service.get_active_subscription()
    if existing:
        # Update existing
        subscription = service.change_tier(tier.id)
    else:
        # Create new
        subscription = service.create_subscription(
            tier_id=tier.id,
            billing_interval=data.billing_interval,
        )

    logger.info(
        f"Admin assigned subscription: ecosystem={data.ecosystem_id}, "
        f"tier={data.tier_slug}, by={user.id}"
    )

    return {
        "status": "success",
        "subscription_id": subscription.id,
        "tier": tier.slug,
    }
