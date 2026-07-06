"""Donated LLM key pool — public intake + status (Phase 2).

The public "donate a key" form on the donation surface posts here. We validate
the key against the provider's own credential endpoint (deterministic, no LLM),
store it encrypted via ``UnifiedCredentialService``, and enqueue a pool row.

The SAME per-ecosystem toggle that gates failover *consumption*
(``settings.donated_keys.enabled``) gates *intake* — an ecosystem that hasn't
opted in does not accept donated keys. We only accept donations for providers
the failover can actually consume (``FAILOVER_PROVIDERS``).

Scoped exactly like the donations surface: ``?ecosystem_slug=`` → header →
admin (1). The platform is ecosystem 1; a tenant passes its own slug.

See docs/architecture/DONATED_KEY_POOL.md.
"""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.api.access import require_ecosystem_admin_or_superuser
from modules.api.auth import current_active_user
from modules.api.dependencies import get_current_ecosystem_id, get_request_ecosystem_id
from modules.auth.rate_limiter import RateLimit, enforce_rate_limit
from modules.database import get_db
from modules.log_handlers_utils import get_logger
from modules.models import Ecosystem, User
from modules.services.provider_key_pool_service import (
    FAILOVER_PROVIDERS,
    ProviderKeyPoolService,
)

router = APIRouter(prefix="/key-pool", tags=["key-pool"])
logger = get_logger(__name__)

# Public intake is a secret-bearing attack surface (anyone can POST a key, and a
# naive endpoint is a free key-validation oracle). Tight per-IP limit: donating
# a key is a rare, deliberate act, not a hot path.
_DONATE_RATE_LIMIT = RateLimit(limit=5, window_seconds=300)

# Selectable statuses mirror the engine's SELECTABLE_STATUSES — kept local so the
# status aggregate doesn't reach into engine internals.
_SELECTABLE = ("active", "untested")


def _resolve_public_ecosystem_id(
    db: Session,
    header_ecosystem_id: Optional[int],
    ecosystem_slug: Optional[str],
) -> int:
    """slug → header → admin(1). Mirrors donations.py exactly."""
    if ecosystem_slug:
        eco = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
        if eco:
            return eco.id
    if header_ecosystem_id:
        return header_ecosystem_id
    return 1


def _mask_key(api_key: str) -> str:
    """Confirmation echo only — never return the full key."""
    s = (api_key or "").strip()
    if len(s) <= 8:
        return "****"
    return f"{s[:5]}…{s[-4:]}"


def _validate_provider_key(provider: str, api_key: str):
    """Deterministic health check of a RAW (not-yet-stored) key → (ok, balance,
    error). No LLM. For OpenRouter the balance is the KEY's own remaining limit
    (via ``_probe_openrouter_key`` → /auth/key), NOT the donor's account total.
    OpenRouter is the launch example."""
    if provider == "openrouter":
        from modules.services.provider_key_pool_service import _probe_openrouter_key

        ok, balance = _probe_openrouter_key(api_key)
        if ok:
            return True, balance, None
        return False, None, "key rejected by provider (or no remaining credits)"
    return False, None, f"provider '{provider}' is not supported for donation yet"


# ---------------------------------------------------------------------------
# Public — status (aggregate; no secrets, no donor identity)
# ---------------------------------------------------------------------------


class KeyPoolStatusResponse(BaseModel):
    """Aggregate pool state for the donate page / tenant view."""
    enabled: bool
    supported_providers: List[str]
    key_count: int                          # selectable (active|untested) keys
    fallback_usd: Optional[float] = None    # ~total balance across selectable keys


@router.get("/public/status", response_model=KeyPoolStatusResponse)
async def get_public_key_pool_status(
    ecosystem_slug: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
):
    """Whether this (platform or tenant) ecosystem accepts donated keys, plus a
    count + total fallback balance. No secrets, no per-key donor detail.
    Resolution: ``?ecosystem_slug=`` → header → admin(1)."""
    eco_id = _resolve_public_ecosystem_id(db, ecosystem_id, ecosystem_slug)
    svc = ProviderKeyPoolService(db, eco_id)
    rows = [r for r in svc.list_pool() if r.status in _SELECTABLE]

    total = 0.0
    have_balance = False
    for r in rows:
        if r.balance_usd is not None:
            total += float(r.balance_usd)
            have_balance = True

    return KeyPoolStatusResponse(
        enabled=svc.is_enabled(),
        supported_providers=sorted(FAILOVER_PROVIDERS),
        key_count=len(rows),
        fallback_usd=round(total, 2) if have_balance else None,
    )


# ---------------------------------------------------------------------------
# Public — donate a key
# ---------------------------------------------------------------------------


class DonateKeyRequest(BaseModel):
    provider: str = Field(default="openrouter", max_length=50)
    api_key: str = Field(..., min_length=8, max_length=400)
    donor_label: Optional[str] = Field(default=None, max_length=120)


class DonateKeyResponse(BaseModel):
    success: bool
    provider: str
    masked_key: str
    balance_usd: Optional[float] = None
    pool_position: int          # selectable keys now in the pool for this provider
    message: str


@router.post(
    "/public/donate",
    response_model=DonateKeyResponse,
    responses={
        400: {"description": "Key failed validation / unsupported provider"},
        403: {"description": "This ecosystem is not accepting donated keys"},
        429: {"description": "Too many donation attempts"},
    },
)
async def donate_key(
    request: Request,
    data: DonateKeyRequest,
    ecosystem_slug: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
):
    """Donate a provider API key to the (platform or tenant) fallback pool.

    Validate (deterministic ``/credits`` probe — no LLM) → store encrypted →
    enqueue. Intake is gated by the same ``settings.donated_keys.enabled`` toggle
    as consumption. The key is never logged or echoed back (only a masked
    confirmation). Anonymous-safe; rate-limited by client IP.
    """
    # Rate-limit by client IP first (cheap, before any provider round-trip).
    client_ip = request.client.host if request.client else "unknown"
    enforce_rate_limit(f"key_pool_donate:{client_ip}", _DONATE_RATE_LIMIT)

    provider = (data.provider or "openrouter").strip().lower()
    eco_id = _resolve_public_ecosystem_id(db, ecosystem_id, ecosystem_slug)
    svc = ProviderKeyPoolService(db, eco_id)

    # Intake is gated by the same per-ecosystem toggle as consumption.
    if not svc.is_enabled():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This ecosystem is not currently accepting donated keys.",
        )

    if provider not in FAILOVER_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Provider '{provider}' is not supported for donation yet.",
        )

    # Validate BEFORE storing — never enqueue a dead key.
    ok, balance, err = _validate_provider_key(provider, data.api_key)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Key validation failed: {err}",
        )

    row = svc.record_donation(
        provider,
        data.api_key,
        donor_label=(data.donor_label or None),
        balance_usd=balance,
    )

    # Recovery: make the new key immediately visible to the LLM circuit-guard's
    # failover bypass, and lift this ecosystem's degraded posture so ambient
    # agent work resumes. Best-effort — never fails the donation.
    try:
        from modules.services.provider_key_pool_service import (
            clear_provider_degradation,
            invalidate_pool_failover_cache,
        )
        invalidate_pool_failover_cache(eco_id, provider)
        clear_provider_degradation(db, eco_id, provider)
    except Exception as e:  # noqa: BLE001
        logger.warning("[KEY_POOL] post-donation recovery skipped: %s", e)

    selectable = [r for r in svc.list_pool(provider=provider) if r.status in _SELECTABLE]

    logger.info(
        "[KEY_POOL] donated %s key accepted for ecosystem %s (pool_id=%s, balance=%s)",
        provider, eco_id, getattr(row, "id", "?"), balance,
    )

    return DonateKeyResponse(
        success=True,
        provider=provider,
        masked_key=_mask_key(data.api_key),
        balance_usd=balance,
        pool_position=len(selectable),
        message="Thank you — your key was validated and added to the fallback pool.",
    )


# ---------------------------------------------------------------------------
# Admin — pool management (list / re-test / revoke / reactivate)
# ---------------------------------------------------------------------------


class AdminPoolKey(BaseModel):
    """Admin view of a pool key — never the plaintext key, only a ref handle."""
    id: int
    provider: str
    status: str
    priority: Optional[int] = None
    balance_usd: Optional[float] = None
    donor_label: Optional[str] = None
    ref: Optional[str] = None
    last_checked_at: Optional[str] = None
    last_used_at: Optional[str] = None
    last_error: Optional[str] = None


@router.get("/admin/keys", response_model=List[AdminPoolKey])
def list_admin_pool_keys(
    provider: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """List this ecosystem's donated keys (masked) for the management view."""
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)
    svc = ProviderKeyPoolService(db, ecosystem_id)
    return [AdminPoolKey(**row) for row in svc.list_pool_masked(provider)]


@router.post("/admin/keys/{pool_id}/retest", response_model=AdminPoolKey)
def retest_admin_pool_key(
    pool_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Re-probe one key against the provider and reconcile its status/balance
    (reactivate on pass, demote on fail). Deterministic, no LLM."""
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)
    svc = ProviderKeyPoolService(db, ecosystem_id)
    row = svc.retest_key(pool_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Pool key not found")
    return AdminPoolKey(**row)


@router.post("/admin/keys/{pool_id}/revoke", response_model=AdminPoolKey)
def revoke_admin_pool_key(
    pool_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Revoke a donated key — drops it out of selection until reactivated. Use
    when a donor asks for their key back or after a refund."""
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)
    svc = ProviderKeyPoolService(db, ecosystem_id)
    if not svc.set_status(pool_id, "revoked"):
        raise HTTPException(status_code=404, detail="Pool key not found")
    logger.info("[KEY_POOL] admin user=%s revoked pool key %s (ecosystem=%s)", user.id, pool_id, ecosystem_id)
    return AdminPoolKey(**svc.get_key_masked(pool_id))


@router.post("/admin/keys/{pool_id}/reactivate", response_model=AdminPoolKey)
def reactivate_admin_pool_key(
    pool_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Reactivate a revoked/demoted key (admin override). The next failover or
    health-check probe re-validates it before it's actually served."""
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)
    svc = ProviderKeyPoolService(db, ecosystem_id)
    if not svc.set_status(pool_id, "active"):
        raise HTTPException(status_code=404, detail="Pool key not found")
    return AdminPoolKey(**svc.get_key_masked(pool_id))
