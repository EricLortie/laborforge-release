"""
Donations API endpoints.

Provides REST access to donation configuration and management including:
- Public config retrieval for donation page
- Admin CRUD for tiers and providers
- Event tracking
"""

from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.auth import current_active_user, get_current_user_optional
from modules.api.dependencies import get_current_ecosystem_id, get_request_ecosystem_id
from modules.database import get_db
from modules.log_handlers_utils import get_logger
from modules.models import Ecosystem, User
from modules.schemas.user import PublicEntityLink
from modules.services.donation_campaign_service import DonationCampaignService
from modules.services.donation_checkout_service import (
    CheckoutError,
    create_donation_checkout_session,
)
from modules.services.donation_donor_service import DonationDonorService
from modules.services.donation_ledger_service import DonationLedgerService
from modules.services.donation_service import DonationService
from modules.middleware import rate_limit_public_endpoint

router = APIRouter(prefix="/donations", tags=["donations"])
logger = get_logger(__name__)


# =============================================================================
# SCHEMAS
# =============================================================================


class DonationConfigResponse(BaseModel):
    """Public donation configuration."""
    page_title: str
    header_text: str
    subheader_text: Optional[str] = None
    disclaimer_text: Optional[str] = None
    show_countdown: bool = True
    show_credit_counter: bool = True
    theme_color: Optional[str] = None
    thank_you_title: Optional[str] = None
    thank_you_message: Optional[str] = None


class DonationTierResponse(BaseModel):
    """Donation tier for public display."""
    id: int
    slug: str
    name: str
    amount: float
    currency: str
    description: Optional[str] = None
    tagline: Optional[str] = None
    icon: str
    color: str
    is_popular: bool
    payment_url: Optional[str] = None
    sort_order: int
    # once | monthly | yearly | weekly. The public donate page renders only
    # "once" tiers at launch (recurring donations deferred — see
    # docs/architecture/PAYMENTS_GO_LIVE_PLAN.md decision D5). Sourced from
    # DonationTier.to_dict(), which always includes it.
    recurrence_interval: str = "once"


class PaymentProviderResponse(BaseModel):
    """Payment provider for public display."""
    id: int
    provider_type: str
    name: str
    payment_url: Optional[str] = None
    icon: Optional[str] = None
    color: Optional[str] = None
    button_text: Optional[str] = None


class CryptoAddressResponse(BaseModel):
    """A crypto wallet a donor can send to directly (no processor in the loop).

    These are public, per-ecosystem PaymentProvider rows that carry a wallet
    address, so a tenant can take crypto donations without Stripe Connect.
    """
    id: int
    provider_type: str
    name: str
    wallet_address: str
    wallet_chain: Optional[str] = None
    qr_code_uri: Optional[str] = None
    icon: Optional[str] = None
    color: Optional[str] = None
    button_text: Optional[str] = None


class PublicDonationConfigResponse(BaseModel):
    """Complete public donation page configuration."""
    config: DonationConfigResponse
    tiers: List[DonationTierResponse]
    providers: List[PaymentProviderResponse]
    crypto_addresses: List[CryptoAddressResponse] = []
    # External "ways to support" links (Ko-fi, Patreon, Open Collective,
    # Liberapay, Kickstarter, itch.io, …), modeled as ecosystem entity_links —
    # distinct from crypto wallets + Stripe providers above.
    support_links: List[PublicEntityLink] = []


class AdminConfigResponse(BaseModel):
    """Admin view of donation config."""
    id: int
    ecosystem_id: int
    is_enabled: bool
    page_title: str
    header_text: str
    subheader_text: Optional[str] = None
    disclaimer_text: Optional[str] = None
    show_countdown: bool
    show_credit_counter: bool
    theme_color: Optional[str] = None
    thank_you_title: Optional[str] = None
    thank_you_message: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class ConfigUpdateRequest(BaseModel):
    """Request to update donation config."""
    is_enabled: Optional[bool] = None
    page_title: Optional[str] = None
    header_text: Optional[str] = None
    subheader_text: Optional[str] = None
    disclaimer_text: Optional[str] = None
    show_countdown: Optional[bool] = None
    show_credit_counter: Optional[bool] = None
    theme_color: Optional[str] = None
    thank_you_title: Optional[str] = None
    thank_you_message: Optional[str] = None


class TierCreateRequest(BaseModel):
    """Request to create a donation tier."""
    slug: str = Field(..., min_length=1, max_length=50)
    name: str = Field(..., min_length=1, max_length=100)
    amount: float = Field(..., gt=0)
    currency: str = Field(default="USD", max_length=3)
    description: Optional[str] = None
    tagline: Optional[str] = None
    icon: str = Field(default="coin", max_length=50)
    color: str = Field(default="#CD7F32", max_length=20)
    is_popular: bool = False
    payment_url: Optional[str] = None
    stripe_price_id: Optional[str] = None
    sort_order: int = 0


class TierUpdateRequest(BaseModel):
    """Request to update a donation tier."""
    slug: Optional[str] = None
    name: Optional[str] = None
    amount: Optional[float] = None
    currency: Optional[str] = None
    description: Optional[str] = None
    tagline: Optional[str] = None
    icon: Optional[str] = None
    color: Optional[str] = None
    is_popular: Optional[bool] = None
    payment_url: Optional[str] = None
    stripe_price_id: Optional[str] = None
    sort_order: Optional[int] = None
    is_enabled: Optional[bool] = None


class AdminTierResponse(BaseModel):
    """Admin view of donation tier."""
    id: int
    config_id: int
    slug: str
    name: str
    amount: float
    currency: str
    description: Optional[str] = None
    tagline: Optional[str] = None
    icon: str
    color: str
    is_popular: bool
    payment_url: Optional[str] = None
    stripe_price_id: Optional[str] = None
    sort_order: int
    is_enabled: bool
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class ProviderCreateRequest(BaseModel):
    """Request to create a payment provider."""
    provider_type: str = Field(..., min_length=1, max_length=50)
    name: str = Field(..., min_length=1, max_length=100)
    payment_url: Optional[str] = None
    icon: Optional[str] = None
    color: Optional[str] = None
    button_text: Optional[str] = None
    is_primary: bool = False
    sort_order: int = 0


class ProviderUpdateRequest(BaseModel):
    """Request to update a payment provider."""
    provider_type: Optional[str] = None
    name: Optional[str] = None
    payment_url: Optional[str] = None
    icon: Optional[str] = None
    color: Optional[str] = None
    button_text: Optional[str] = None
    is_primary: Optional[bool] = None
    sort_order: Optional[int] = None
    is_enabled: Optional[bool] = None


class AdminProviderResponse(BaseModel):
    """Admin view of payment provider."""
    id: int
    config_id: int
    provider_type: str
    name: str
    payment_url: Optional[str] = None
    icon: Optional[str] = None
    color: Optional[str] = None
    button_text: Optional[str] = None
    is_primary: bool
    sort_order: int
    is_enabled: bool
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class EventTrackRequest(BaseModel):
    """Request to track a donation event."""
    event_type: str = Field(..., min_length=1, max_length=50)
    tier_id: Optional[int] = None
    provider_id: Optional[int] = None
    session_id: Optional[str] = None
    referrer: Optional[str] = None
    utm_source: Optional[str] = None
    utm_medium: Optional[str] = None
    utm_campaign: Optional[str] = None


class EventStatsResponse(BaseModel):
    """Donation event statistics."""
    total_events: int
    event_counts: dict
    total_donations: int
    total_amount: float


# =============================================================================
# PUBLIC ENDPOINTS
# =============================================================================


def _resolve_public_ecosystem_id(
    db: Session,
    header_ecosystem_id: Optional[int],
    ecosystem_slug: Optional[str],
) -> int:
    """
    Public-route helper: pick the ecosystem to surface donations for.

    Resolution order:
      1. explicit `?ecosystem_slug=` query param (used by per-tenant public pages)
      2. header-derived ecosystem_id (subdomain / X-Ecosystem-ID)
      3. admin ecosystem (ID 1) as the platform-level fallback

    Returns the resolved id; falls back to 1 silently rather than 404 so the
    arcade page never goes blank — the frontend will still get an empty config
    if donations are disabled for that ecosystem.
    """
    if ecosystem_slug:
        eco = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
        if eco:
            return eco.id
    if header_ecosystem_id:
        return header_ecosystem_id
    return 1


def _public_donation_rate_limit(interaction_type: str = "view"):
    """Rate-limit dependency factory for public donation endpoints.

    Resolves the target ecosystem the same way the endpoints do, then applies
    that ecosystem's public rate limit (429 on exceed). Read endpoints use the
    default "view" limit; the checkout POST uses the stricter "interact" limit.
    """
    async def _dep(
        request: Request,
        ecosystem_slug: Optional[str] = Query(default=None),
        db: Session = Depends(get_db),
        ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
    ) -> None:
        eco_id = _resolve_public_ecosystem_id(db, ecosystem_id, ecosystem_slug)
        await rate_limit_public_endpoint(
            request,
            resource_type="ecosystem",
            resource_id=eco_id,
            interaction_type=interaction_type,
        )

    return _dep


@router.get(
    "/public/config",
    response_model=Optional[PublicDonationConfigResponse],
    dependencies=[Depends(_public_donation_rate_limit())],
)
async def get_public_donation_config(
    request: Request,
    ecosystem_slug: Optional[str] = Query(default=None, description="Public ecosystem slug for per-tenant donation pages"),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
):
    """
    Get public donation configuration for the donation page.

    Returns None if donations are disabled for this ecosystem.
    No authentication required.

    Resolution: ?ecosystem_slug= → header → admin (1).
    """
    effective_ecosystem_id = _resolve_public_ecosystem_id(db, ecosystem_id, ecosystem_slug)
    service = DonationService(db, effective_ecosystem_id)
    config = service.get_public_config()

    if not config:
        return None

    return PublicDonationConfigResponse(
        config=DonationConfigResponse(**config["config"]),
        tiers=[DonationTierResponse(**t) for t in config["tiers"]],
        providers=[PaymentProviderResponse(**p) for p in config["providers"]],
        crypto_addresses=[CryptoAddressResponse(**c) for c in config.get("crypto_addresses", [])],
        support_links=[PublicEntityLink(**l) for l in config.get("support_links", [])],
    )


@router.post(
    "/public/track",
    dependencies=[Depends(_public_donation_rate_limit())],
)
async def track_donation_event(
    request: Request,
    data: EventTrackRequest,
    ecosystem_slug: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
    user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Track a donation-related event.

    Used by the frontend to track page views, tier clicks, etc.
    No authentication required (but will associate with user if logged in).
    """
    effective_ecosystem_id = _resolve_public_ecosystem_id(db, ecosystem_id, ecosystem_slug)
    service = DonationService(db, effective_ecosystem_id, user.id if user else None)

    # Get client info
    ip_address = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    event = service.track_event(
        event_type=data.event_type,
        tier_id=data.tier_id,
        provider_id=data.provider_id,
        session_id=data.session_id,
        referrer=data.referrer,
        utm_source=data.utm_source,
        utm_medium=data.utm_medium,
        utm_campaign=data.utm_campaign,
        ip_address=ip_address,
        user_agent=user_agent,
    )

    return {"success": True, "event_id": event.id}


# =============================================================================
# ADMIN CONFIG ENDPOINTS
# =============================================================================


@router.get("/admin/config", response_model=AdminConfigResponse)
def get_admin_donation_config(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get admin view of donation configuration.

    Requires ecosystem membership or superuser.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = DonationService(db, ecosystem_id, user.id)
    config = service.get_or_create_config()

    return AdminConfigResponse(**config.to_dict())


@router.put("/admin/config", response_model=AdminConfigResponse)
def update_donation_config(
    data: ConfigUpdateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Update donation configuration.

    Requires ecosystem membership or superuser.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = DonationService(db, ecosystem_id, user.id)
    update_data = data.model_dump(exclude_unset=True)
    config = service.update_config(**update_data)

    return AdminConfigResponse(**config.to_dict())


# =============================================================================
# ADMIN TIER ENDPOINTS
# =============================================================================


@router.get("/admin/tiers", response_model=List[AdminTierResponse])
def list_donation_tiers(
    include_disabled: bool = Query(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    List all donation tiers.

    Requires ecosystem membership or superuser.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = DonationService(db, ecosystem_id, user.id)
    tiers = service.list_tiers(include_disabled=include_disabled)

    return [AdminTierResponse(**t.to_dict()) for t in tiers]


@router.post("/admin/tiers", response_model=AdminTierResponse, status_code=status.HTTP_201_CREATED)
def create_donation_tier(
    data: TierCreateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Create a new donation tier.

    Requires ecosystem membership or superuser.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = DonationService(db, ecosystem_id, user.id)
    tier = service.create_tier(
        slug=data.slug,
        name=data.name,
        amount=Decimal(str(data.amount)),
        currency=data.currency,
        description=data.description,
        tagline=data.tagline,
        icon=data.icon,
        color=data.color,
        is_popular=data.is_popular,
        payment_url=data.payment_url,
        stripe_price_id=data.stripe_price_id,
        sort_order=data.sort_order,
    )

    return AdminTierResponse(**tier.to_dict())


@router.get("/admin/tiers/{tier_id}", response_model=AdminTierResponse)
def get_donation_tier(
    tier_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get a specific donation tier.

    Requires ecosystem membership or superuser.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = DonationService(db, ecosystem_id, user.id)
    tier = service.get_tier(tier_id)

    if not tier:
        raise HTTPException(status_code=404, detail="Tier not found")

    return AdminTierResponse(**tier.to_dict())


@router.put("/admin/tiers/{tier_id}", response_model=AdminTierResponse)
def update_donation_tier(
    tier_id: int,
    data: TierUpdateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Update a donation tier.

    Requires ecosystem membership or superuser.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = DonationService(db, ecosystem_id, user.id)
    update_data = data.model_dump(exclude_unset=True)

    # Convert amount to Decimal if present
    if "amount" in update_data:
        update_data["amount"] = Decimal(str(update_data["amount"]))

    tier = service.update_tier(tier_id, **update_data)

    if not tier:
        raise HTTPException(status_code=404, detail="Tier not found")

    return AdminTierResponse(**tier.to_dict())


@router.delete("/admin/tiers/{tier_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_donation_tier(
    tier_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Delete a donation tier.

    Requires ecosystem membership or superuser.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = DonationService(db, ecosystem_id, user.id)
    deleted = service.delete_tier(tier_id)

    if not deleted:
        raise HTTPException(status_code=404, detail="Tier not found")


# =============================================================================
# ADMIN PROVIDER ENDPOINTS
# =============================================================================


@router.get("/admin/providers", response_model=List[AdminProviderResponse])
def list_payment_providers(
    include_disabled: bool = Query(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    List all payment providers.

    Requires ecosystem membership or superuser.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = DonationService(db, ecosystem_id, user.id)
    providers = service.list_providers(include_disabled=include_disabled)

    return [AdminProviderResponse(**p.to_dict()) for p in providers]


@router.post("/admin/providers", response_model=AdminProviderResponse, status_code=status.HTTP_201_CREATED)
def create_payment_provider(
    data: ProviderCreateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Create a new payment provider.

    Requires ecosystem membership or superuser.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = DonationService(db, ecosystem_id, user.id)
    provider = service.create_provider(
        provider_type=data.provider_type,
        name=data.name,
        payment_url=data.payment_url,
        icon=data.icon,
        color=data.color,
        button_text=data.button_text,
        is_primary=data.is_primary,
        sort_order=data.sort_order,
    )

    return AdminProviderResponse(**provider.to_dict())


@router.put("/admin/providers/{provider_id}", response_model=AdminProviderResponse)
def update_payment_provider(
    provider_id: int,
    data: ProviderUpdateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Update a payment provider.

    Requires ecosystem membership or superuser.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = DonationService(db, ecosystem_id, user.id)
    update_data = data.model_dump(exclude_unset=True)
    provider = service.update_provider(provider_id, **update_data)

    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")

    return AdminProviderResponse(**provider.to_dict())


@router.delete("/admin/providers/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_payment_provider(
    provider_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Delete a payment provider.

    Requires ecosystem membership or superuser.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = DonationService(db, ecosystem_id, user.id)
    deleted = service.delete_provider(provider_id)

    if not deleted:
        raise HTTPException(status_code=404, detail="Provider not found")


# =============================================================================
# ADMIN STATS ENDPOINTS
# =============================================================================


@router.get("/admin/stats", response_model=EventStatsResponse)
def get_donation_stats(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get donation event statistics.

    Requires ecosystem membership or superuser.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    service = DonationService(db, ecosystem_id, user.id)
    stats = service.get_event_stats()

    return EventStatsResponse(**stats)


# =============================================================================
# CAMPAIGNS / DONORS / LEDGER / CREDITS — schemas
# =============================================================================


class CampaignResponse(BaseModel):
    id: int
    ecosystem_id: int
    slug: str
    name: str
    description: Optional[str] = None
    image_url: Optional[str] = None
    target_amount: Optional[float] = None
    currency: str
    starts_at: Optional[str] = None
    ends_at: Optional[str] = None
    theme_color: Optional[str] = None
    is_active: bool
    is_featured: bool
    sort_order: int
    stretch_goals: List[dict] = Field(default_factory=list)
    total_raised: float
    donor_count: int
    last_donation_at: Optional[str] = None


class CampaignCreateRequest(BaseModel):
    slug: str = Field(..., min_length=1, max_length=80)
    name: str = Field(..., min_length=1, max_length=200)
    description: Optional[str] = None
    image_url: Optional[str] = None
    target_amount: Optional[float] = Field(default=None, gt=0)
    currency: str = Field(default="USD", max_length=3)
    starts_at: Optional[str] = None  # ISO 8601
    ends_at: Optional[str] = None
    theme_color: Optional[str] = None
    stretch_goals: Optional[List[dict]] = None
    is_featured: bool = False
    sort_order: int = 0


class CampaignUpdateRequest(BaseModel):
    slug: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    image_url: Optional[str] = None
    target_amount: Optional[float] = None
    currency: Optional[str] = None
    starts_at: Optional[str] = None
    ends_at: Optional[str] = None
    theme_color: Optional[str] = None
    stretch_goals: Optional[List[dict]] = None
    is_active: Optional[bool] = None
    is_featured: Optional[bool] = None
    sort_order: Optional[int] = None


class CampaignProgressResponse(BaseModel):
    campaign_id: int
    slug: str
    raised_usd: float
    target_usd: Optional[float] = None
    currency: str
    percent: Optional[float] = None
    donor_count: int
    ends_at: Optional[str] = None
    stretch_goals: List[dict] = Field(default_factory=list)


class PublicDonorEntry(BaseModel):
    id: int
    display_name: str
    message: Optional[str] = None
    total_donated_usd: Optional[float] = None
    donation_count: int
    first_donation_at: Optional[str] = None
    last_donation_at: Optional[str] = None


class DonorWallResponse(BaseModel):
    donors: List[PublicDonorEntry]


class CreditCounterResponse(BaseModel):
    scope: str
    ecosystem_id: int
    credits_remaining_usd: float
    label: str
    providers: List[dict] = Field(default_factory=list)
    is_low: bool
    is_critical: bool


class LedgerEntryResponse(BaseModel):
    id: int
    ecosystem_id: int
    donor_id: Optional[int] = None
    campaign_id: Optional[int] = None
    tier_id: Optional[int] = None
    provider_id: Optional[int] = None
    provider_type: str
    external_transaction_id: str
    gross_amount: Optional[float] = None
    currency: str
    gross_amount_usd: Optional[float] = None
    provider_fee_usd: float = 0.0
    platform_fee_usd: float = 0.0
    tenant_payout_usd: float = 0.0
    is_recurring: bool
    state: str
    settled_at: Optional[str] = None
    refunded_at: Optional[str] = None
    receipt_number: Optional[str] = None
    created_at: Optional[str] = None


class LedgerSummaryResponse(BaseModel):
    settlement_count: int
    refund_count: int
    total_settled_usd: float
    total_refunded_usd: float
    total_provider_fees_usd: float
    total_platform_fees_usd: float
    total_tenant_payout_usd: float
    unique_donors: int
    by_provider: dict


class DonorOptInRequest(BaseModel):
    """Public payload — anyone can submit. Used to attach attribution before
    donation completes (the resulting donor_id is encoded into provider metadata)."""
    display_name: Optional[str] = Field(default=None, max_length=120)
    email: Optional[str] = Field(default=None, max_length=255)
    message: Optional[str] = Field(default=None, max_length=1000)
    public_attribution: bool = False
    show_amount: bool = True
    wants_tax_receipt: bool = False


class DonorOptInResponse(BaseModel):
    donor_id: int


# =============================================================================
# PUBLIC CAMPAIGN / DONOR-WALL / CREDITS ENDPOINTS
# =============================================================================


@router.get(
    "/public/campaigns",
    response_model=List[CampaignResponse],
    dependencies=[Depends(_public_donation_rate_limit())],
)
async def list_public_campaigns(
    ecosystem_slug: Optional[str] = Query(default=None),
    active_only: bool = Query(default=True),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
):
    """List active fundraising campaigns for an ecosystem."""
    eco_id = _resolve_public_ecosystem_id(db, ecosystem_id, ecosystem_slug)
    service = DonationCampaignService(db, eco_id)
    campaigns = service.list_campaigns(active_only=active_only, include_past=False)
    return [CampaignResponse(**c.to_dict()) for c in campaigns]


@router.get("/public/campaigns/{slug}", response_model=CampaignResponse)
async def get_public_campaign(
    slug: str,
    ecosystem_slug: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
):
    eco_id = _resolve_public_ecosystem_id(db, ecosystem_id, ecosystem_slug)
    service = DonationCampaignService(db, eco_id)
    campaign = service.get_campaign_by_slug(slug)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return CampaignResponse(**campaign.to_dict())


@router.get("/public/campaigns/{slug}/progress", response_model=CampaignProgressResponse)
async def get_public_campaign_progress(
    slug: str,
    ecosystem_slug: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
):
    eco_id = _resolve_public_ecosystem_id(db, ecosystem_id, ecosystem_slug)
    service = DonationCampaignService(db, eco_id)
    campaign = service.get_campaign_by_slug(slug)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    progress = service.get_progress(campaign.id)
    return CampaignProgressResponse(**progress)


@router.get(
    "/public/donor-wall",
    response_model=DonorWallResponse,
    dependencies=[Depends(_public_donation_rate_limit())],
)
async def get_public_donor_wall(
    ecosystem_slug: Optional[str] = Query(default=None),
    campaign_id: Optional[int] = Query(default=None),
    order: str = Query(default="amount", pattern="^(amount|recent)$"),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
):
    """
    High-score donor wall for the arcade page.

    Only includes donors who opted into public_attribution. Default ordering
    is by total donated (high score); pass order=recent for a chronological feed.
    """
    eco_id = _resolve_public_ecosystem_id(db, ecosystem_id, ecosystem_slug)
    service = DonationDonorService(db, eco_id)
    donors = service.get_donor_wall(limit=limit, order=order, campaign_id=campaign_id)
    return DonorWallResponse(donors=[PublicDonorEntry(**d) for d in donors])


@router.get(
    "/public/credits",
    response_model=CreditCounterResponse,
    dependencies=[Depends(_public_donation_rate_limit())],
)
async def get_public_credit_counter(
    ecosystem_slug: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
):
    """
    Live "CREDITS REMAINING" payload for the arcade page.

    Platform/admin: aggregates LLM provider credit balances.
    Tenants: returns total settled donations as their funding pool.
    """
    eco_id = _resolve_public_ecosystem_id(db, ecosystem_id, ecosystem_slug)
    service = DonationService(db, eco_id)
    payload = await service.get_credit_counter()
    return CreditCounterResponse(**payload)


class PublicCheckoutRequest(BaseModel):
    """Body for ``POST /donations/public/checkout``.

    Accepts EITHER ``tier_slug`` (use the tier's configured amount) OR
    ``amount_cents`` (custom amount); validation lives in
    :func:`create_donation_checkout_session`.
    """
    tier_slug: Optional[str] = Field(default=None, max_length=50)
    amount_cents: Optional[int] = Field(default=None, gt=0)
    currency: str = Field(default="usd", max_length=3)
    donor_id: Optional[int] = None
    donor_email: Optional[str] = Field(default=None, max_length=200)
    donor_display_name: Optional[str] = Field(default=None, max_length=200)
    campaign_id: Optional[int] = None
    success_url: Optional[str] = Field(default=None, max_length=500)
    cancel_url: Optional[str] = Field(default=None, max_length=500)


class PublicCheckoutResponse(BaseModel):
    checkout_url: str
    session_id: str
    amount_cents: int
    currency: str


@router.post(
    "/public/checkout",
    response_model=PublicCheckoutResponse,
    responses={
        400: {"description": "Validation error (bad amount, unknown tier, etc.)"},
        404: {"description": "Ecosystem not found / donations disabled"},
        503: {"description": "Stripe integration unavailable"},
    },
    dependencies=[Depends(_public_donation_rate_limit("interact"))],
)
async def public_donation_checkout(
    request: Request,
    data: PublicCheckoutRequest,
    ecosystem_slug: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
):
    """Create a Stripe Checkout session for a one-time donation.

    The donate page calls this when a donor either picks a tier
    without a pre-configured ``payment_url`` Payment Link, OR enters
    a custom amount via the "other amount" form. The response
    ``checkout_url`` should be ``window.location.href``-redirected
    to from the browser; Stripe handles the payment flow from there
    and POSTs to ``/api/webhooks/stripe/donation`` on settlement.

    Anonymous-safe (no auth required). The donor's identity is
    threaded via the optional ``donor_id`` (obtained from a prior
    ``/donations/public/donor-opt-in`` call), ``donor_email``, and
    ``donor_display_name``.

    Resolution: ``?ecosystem_slug=`` → header → admin ecosystem (1)
    — matches the public/config / public/donor-wall pattern.

    Tier validation, amount validation, Stripe call all happen in
    :func:`create_donation_checkout_session`. Errors surface here
    as 400 / 503 with structured ``detail``.
    """
    effective_ecosystem_id = _resolve_public_ecosystem_id(
        db, ecosystem_id, ecosystem_slug
    )

    # Best-effort request origin for default success/cancel URLs.
    # The page can also override these explicitly.
    origin = request.headers.get("origin") or request.headers.get("referer")
    if origin:
        # Strip any path from a referer to leave just scheme+host
        from urllib.parse import urlparse
        parsed = urlparse(origin)
        if parsed.scheme and parsed.netloc:
            origin = f"{parsed.scheme}://{parsed.netloc}"

    try:
        result = create_donation_checkout_session(
            db,
            ecosystem_id=effective_ecosystem_id,
            tier_slug=data.tier_slug,
            amount_cents=data.amount_cents,
            currency=data.currency,
            donor_id=data.donor_id,
            donor_email=data.donor_email,
            donor_display_name=data.donor_display_name,
            campaign_id=data.campaign_id,
            success_url=data.success_url,
            cancel_url=data.cancel_url,
            request_origin=origin,
        )
    except CheckoutError as exc:
        msg = str(exc)
        # Distinguish "Stripe not configured" from validation errors
        # so the frontend can give a clearer message ("set up Stripe
        # in admin" vs "amount too low").
        if "STRIPE_SECRET_KEY" in msg or "Stripe integration not installed" in msg:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=msg,
            )
        if "not enabled" in msg or "not found" in msg:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=msg,
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=msg,
        )

    return PublicCheckoutResponse(**result)


@router.post("/public/donor-opt-in", response_model=DonorOptInResponse)
async def public_donor_opt_in(
    data: DonorOptInRequest,
    ecosystem_slug: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
    user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Create or update a donor record before checkout.

    The frontend posts this when a donor fills in name/email/message on the
    donation page; the returned donor_id is then attached to the payment
    provider's metadata (Stripe `client_reference_id`, etc.) so the webhook
    can link the resulting ledger entry back to this donor.
    """
    eco_id = _resolve_public_ecosystem_id(db, ecosystem_id, ecosystem_slug)
    if not (data.display_name or data.email or (user and user.id)):
        raise HTTPException(status_code=400, detail="display_name or email required")
    service = DonationDonorService(db, eco_id, user.id if user else None)
    donor = service.get_or_create(
        display_name=data.display_name,
        email=data.email,
        user_id=user.id if user else None,
        message=data.message,
        public_attribution=data.public_attribution,
        show_amount=data.show_amount,
        wants_tax_receipt=data.wants_tax_receipt,
    )
    if not donor:
        raise HTTPException(status_code=400, detail="Could not create donor")
    return DonorOptInResponse(donor_id=donor.id)


# =============================================================================
# ADMIN CAMPAIGN ENDPOINTS
# =============================================================================


def _parse_iso(value: Optional[str]):
    """Best-effort ISO 8601 parser for FastAPI string input."""
    if not value:
        return None
    from datetime import datetime as _dt
    try:
        return _dt.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid datetime: {value}")


@router.get("/admin/campaigns", response_model=List[CampaignResponse])
def list_admin_campaigns(
    active_only: bool = Query(default=False),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    service = DonationCampaignService(db, ecosystem_id, user.id)
    return [CampaignResponse(**c.to_dict()) for c in service.list_campaigns(active_only=active_only)]


@router.post("/admin/campaigns", response_model=CampaignResponse, status_code=status.HTTP_201_CREATED)
def create_admin_campaign(
    data: CampaignCreateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    service = DonationCampaignService(db, ecosystem_id, user.id)
    if service.get_campaign_by_slug(data.slug):
        raise HTTPException(status_code=409, detail=f"Campaign slug '{data.slug}' already exists")
    campaign = service.create_campaign(
        slug=data.slug,
        name=data.name,
        description=data.description,
        image_url=data.image_url,
        target_amount=Decimal(str(data.target_amount)) if data.target_amount else None,
        currency=data.currency,
        starts_at=_parse_iso(data.starts_at),
        ends_at=_parse_iso(data.ends_at),
        theme_color=data.theme_color,
        stretch_goals=data.stretch_goals,
        is_featured=data.is_featured,
        sort_order=data.sort_order,
    )
    return CampaignResponse(**campaign.to_dict())


@router.get("/admin/campaigns/{campaign_id}", response_model=CampaignResponse)
def get_admin_campaign(
    campaign_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    service = DonationCampaignService(db, ecosystem_id, user.id)
    campaign = service.get_campaign(campaign_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return CampaignResponse(**campaign.to_dict())


@router.put("/admin/campaigns/{campaign_id}", response_model=CampaignResponse)
def update_admin_campaign(
    campaign_id: int,
    data: CampaignUpdateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    service = DonationCampaignService(db, ecosystem_id, user.id)
    update_kwargs = data.model_dump(exclude_unset=True)
    if "target_amount" in update_kwargs and update_kwargs["target_amount"] is not None:
        update_kwargs["target_amount"] = Decimal(str(update_kwargs["target_amount"]))
    if "starts_at" in update_kwargs:
        update_kwargs["starts_at"] = _parse_iso(update_kwargs["starts_at"])
    if "ends_at" in update_kwargs:
        update_kwargs["ends_at"] = _parse_iso(update_kwargs["ends_at"])
    campaign = service.update_campaign(campaign_id, **update_kwargs)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return CampaignResponse(**campaign.to_dict())


@router.delete("/admin/campaigns/{campaign_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_admin_campaign(
    campaign_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    service = DonationCampaignService(db, ecosystem_id, user.id)
    if not service.delete_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="Campaign not found")


# =============================================================================
# ADMIN LEDGER ENDPOINTS
# =============================================================================


@router.get("/admin/ledger", response_model=List[LedgerEntryResponse])
def list_admin_ledger(
    campaign_id: Optional[int] = Query(default=None),
    donor_id: Optional[int] = Query(default=None),
    state: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    service = DonationLedgerService(db, ecosystem_id)
    entries = service.list_entries(
        campaign_id=campaign_id, donor_id=donor_id, state=state, limit=limit, offset=offset
    )
    return [LedgerEntryResponse(**e.to_dict()) for e in entries]


@router.get("/admin/ledger/summary", response_model=LedgerSummaryResponse)
def get_admin_ledger_summary(
    campaign_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    service = DonationLedgerService(db, ecosystem_id)
    return LedgerSummaryResponse(**service.get_summary(campaign_id=campaign_id))


@router.post("/admin/ledger/{entry_id}/refund", response_model=LedgerEntryResponse)
def refund_admin_ledger_entry(
    entry_id: int,
    reason: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Mark a ledger entry as refunded.

    Note: this records the *ledger* refund. Issuing the actual refund with the
    payment provider is a separate step (and intentionally so — manual entries,
    crypto, and Ko-fi don't have a uniform refund API).
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    service = DonationLedgerService(db, ecosystem_id)
    entry = service.mark_refunded(entry_id, reason=reason)
    if not entry:
        raise HTTPException(status_code=404, detail="Ledger entry not found")
    return LedgerEntryResponse(**entry.to_dict())


class ReissueReceiptResponse(BaseModel):
    """Result of operator-initiated receipt re-issuance."""
    ledger_entry_id: int
    receipt_number: str
    receipt_issued_at: Optional[str] = None


@router.post(
    "/admin/ledger/{entry_id}/reissue-receipt",
    response_model=ReissueReceiptResponse,
    responses={
        404: {"description": "Ledger entry not found in this ecosystem"},
        409: {"description": "Entry not in 'settled' state — cannot issue receipt"},
        500: {"description": "Sequencer failure (rare; see logs)"},
    },
)
def reissue_admin_receipt(
    entry_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Re-issue the receipt number on a ledger entry.

    Operator action for donor support — a donor reports they didn't
    get a receipt, or asks for a corrected one. Forces
    ``DonationReceiptService.assign_receipt_number(force=True)``,
    which burns the next integer in the per-ecosystem yearly
    sequence and stamps a fresh ``receipt_number`` +
    ``receipt_issued_at`` on the row.

    The previous receipt_number is overwritten (the issued integer
    is NOT re-used by the sequencer — gap-detect tooling will
    surface the orphaned prior number as a deletion-style
    irregularity, which matches the compliance semantics: re-issued
    receipts are a discrete operator action with audit trail).

    Triggering an email re-send is a separate concern handled by
    the donor support runbook + the receipt-email service (see
    ``docs/runbooks/DONATION_OPS.md``).

    Permissions: ecosystem membership or superuser.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    # Tenant-scoped lookup — match the rest of the admin/ledger surface.
    from modules.models import DonationLedgerEntry
    from modules.services.donation_receipt_service import (
        DonationReceiptError,
        DonationReceiptService,
    )

    entry = (
        db.query(DonationLedgerEntry)
        .filter(
            DonationLedgerEntry.id == entry_id,
            DonationLedgerEntry.ecosystem_id == ecosystem_id,
        )
        .first()
    )
    if not entry:
        raise HTTPException(status_code=404, detail="Ledger entry not found")

    if entry.state != "settled":
        raise HTTPException(
            status_code=409,
            detail=(
                f"Entry id={entry_id} state={entry.state!r}; receipts "
                f"only issue for settled entries"
            ),
        )

    service = DonationReceiptService(db, ecosystem_id=ecosystem_id)
    try:
        receipt_number = service.assign_receipt_number(entry, force=True)
        db.commit()
    except DonationReceiptError as exc:
        # Operator-actionable — surface the detail. Sequencer failures
        # are rare but the message tells ops what to investigate.
        raise HTTPException(status_code=500, detail=str(exc))

    logger.info(
        "Operator %s (user_id=%d) re-issued receipt for ledger entry %d "
        "in ecosystem %d: new receipt_number=%s",
        user.email or user.id, user.id, entry_id, ecosystem_id, receipt_number,
    )

    return ReissueReceiptResponse(
        ledger_entry_id=entry.id,
        receipt_number=receipt_number,
        receipt_issued_at=(
            entry.receipt_issued_at.isoformat()
            if entry.receipt_issued_at
            else None
        ),
    )


# =============================================================================
# ADMIN DONOR ENDPOINTS
# =============================================================================


class AdminDonorResponse(BaseModel):
    id: int
    ecosystem_id: int
    display_name: Optional[str] = None
    email: Optional[str] = None
    user_id: Optional[int] = None
    message: Optional[str] = None
    public_attribution: bool
    show_amount: bool
    wants_tax_receipt: bool
    total_donated_usd: float
    donation_count: int
    first_donation_at: Optional[str] = None
    last_donation_at: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


@router.get("/admin/donors", response_model=List[AdminDonorResponse])
def list_admin_donors(
    public_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    service = DonationDonorService(db, ecosystem_id, user.id)
    donors = service.list_admin_donors(limit=limit, offset=offset, public_only=public_only)
    return [AdminDonorResponse(**d.to_admin_dict()) for d in donors]
