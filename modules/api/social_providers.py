"""Social Publishing Providers API — config surface for outbound syndication.

Lets an ecosystem admin connect / verify / test / disconnect a social account
(Mastodon today; X/LinkedIn as their OAuth apps land), mirroring the established
email / messaging / communication settings paradigm.

Design:
- Backed directly by ``SocialPublishingAccount`` (the same row ``syndicate_post``
  reads). The access token is stored ENCRYPTED via ``UnifiedCredentialService``
  under the account's ``credential_key_prefix`` — never in the row's config.
- ``_SOCIAL_PROVIDER_TYPES`` is the catalog the UI renders (config fields per
  network). Admin-only (``STRICT_ADMIN_ROLE``), matching the other provider kinds.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from modules.api._provider_kinds.kind_config import AdminPolicy
from modules.api._provider_kinds.policy_helpers import require_admin_or_superuser
from modules.api.agents import get_current_ecosystem_id
from modules.api.auth import current_active_user
from modules.api.social_schemas import (
    SocialProviderCreate,
    SocialProviderRead,
    SocialProviderType,
    SocialProviderTypesResponse,
    SocialProviderUpdate,
    TestSocialRequest,
    TestSocialResponse,
)
from modules.database import get_db
from modules.models import SocialPublishingAccount, User
from modules.services.credential_service import UnifiedCredentialService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/social-providers", tags=["social-providers"])


# ---------------------------------------------------------------------------
# Network catalog — what the UI offers + what connect() accepts.
# Mastodon is the launch network; others ship as their OAuth apps are added.
# ---------------------------------------------------------------------------

_SOCIAL_PROVIDER_TYPES: Dict[str, Dict[str, Any]] = {
    "mastodon": {
        "display_name": "Mastodon",
        "description": (
            "Post to a Mastodon account. Create a token at Preferences → "
            "Development → New application (scopes read:accounts + write:statuses), "
            "then paste it here — no OAuth app approval needed."
        ),
        "config_fields": [
            {"key": "instance_url", "label": "Instance URL", "type": "text", "required": True,
             "help": "Your Mastodon server, e.g. https://mastodon.social"},
            {"key": "access_token", "label": "Access token", "type": "password", "required": True,
             "help": "From your Mastodon app — 'Your access token'"},
            {"key": "handle", "label": "Handle (optional)", "type": "text", "required": False,
             "help": "e.g. @you@mastodon.social — display only"},
        ],
        "available": True,
    },
}

# Config keys that are secret and must never land in the row's provider_config.
_SECRET_CONFIG_KEYS = ("access_token", "refresh_token")


def _is_secret_key(key: str) -> bool:
    return key in _SECRET_CONFIG_KEYS or str(key).endswith(("_token", "_secret", "_key"))


def _non_secret_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in (cfg or {}).items() if not _is_secret_key(k) and v not in (None, "")}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _enforce_admin(user: User, ecosystem_id: int, db: Session) -> None:
    require_admin_or_superuser(
        user=user,
        ecosystem_id=ecosystem_id,
        db=db,
        policy=AdminPolicy.STRICT_ADMIN_ROLE,
        detail_strict="Only ecosystem administrators can manage social accounts",
    )


def _get_or_404(account_id: int, ecosystem_id: int, db: Session) -> SocialPublishingAccount:
    acct = (
        db.query(SocialPublishingAccount)
        .filter(
            SocialPublishingAccount.id == account_id,
            SocialPublishingAccount.ecosystem_id == ecosystem_id,
        )
        .first()
    )
    if acct is None:
        raise HTTPException(status_code=404, detail="Social account not found")
    return acct


def _credential_key(acct: SocialPublishingAccount) -> str:
    """The UnifiedCredentialService key the factory reads the token back from."""
    return str(acct.credential_key_prefix).replace("oauth:", "", 1)


def _has_credentials(acct: SocialPublishingAccount, db: Session) -> bool:
    try:
        tokens = UnifiedCredentialService(db, int(acct.ecosystem_id)).get_oauth_tokens(_credential_key(acct))
        return bool(tokens and tokens.access_token)
    except Exception:
        return False


def _serialize(acct: SocialPublishingAccount, db: Session) -> SocialProviderRead:
    return SocialProviderRead(
        id=int(acct.id),
        ecosystem_id=int(acct.ecosystem_id),
        provider=str(acct.provider_name),
        display_name=acct.display_name,
        config=_non_secret_config(acct.provider_config or {}),
        enabled=bool(acct.is_active),
        is_default=bool(acct.is_default),
        verification_status=str(acct.verification_status or "unverified"),
        has_credentials=_has_credentials(acct, db),
        agent_id=int(acct.agent_id) if acct.agent_id is not None else None,
        created_at=acct.created_at.isoformat() if acct.created_at else None,
        updated_at=acct.updated_at.isoformat() if acct.updated_at else None,
    )


def _store_token(acct: SocialPublishingAccount, token: str, db: Session) -> None:
    UnifiedCredentialService(db, int(acct.ecosystem_id)).store_oauth_tokens(
        provider=_credential_key(acct),
        access_token=str(token),
        scope="read:accounts write:statuses",
    )


async def _verify(acct: SocialPublishingAccount, db: Session) -> bool:
    """Best-effort live credential check via the provider factory."""
    from modules.social_publishing.factory import get_social_publishing_client

    try:
        client = get_social_publishing_client(
            str(acct.provider_name), int(acct.ecosystem_id), db,
            agent_id=acct.agent_id, account_id=int(acct.id),
        )
        return bool(await client.verify_credentials())
    except Exception as exc:  # noqa: BLE001
        logger.info("[SOCIAL] verify failed for account %s: %s", acct.id, exc)
        return False


def _unset_other_defaults(acct: SocialPublishingAccount, db: Session) -> None:
    (
        db.query(SocialPublishingAccount)
        .filter(
            SocialPublishingAccount.ecosystem_id == acct.ecosystem_id,
            SocialPublishingAccount.provider_name == acct.provider_name,
            SocialPublishingAccount.id != acct.id,
        )
        .update({SocialPublishingAccount.is_default: False}, synchronize_session=False)
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/available/types", response_model=SocialProviderTypesResponse)
async def list_provider_types(
    _user: User = Depends(current_active_user),
) -> SocialProviderTypesResponse:
    """Static catalog of connectable networks for the settings form."""
    providers = [
        SocialProviderType(
            provider=key,
            display_name=spec["display_name"],
            description=spec["description"],
            config_fields=spec["config_fields"],
            available=bool(spec.get("available", True)),
        )
        for key, spec in _SOCIAL_PROVIDER_TYPES.items()
    ]
    return SocialProviderTypesResponse(providers=providers)


@router.get("", response_model=List[SocialProviderRead])
async def list_social_providers(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> List[SocialProviderRead]:
    _enforce_admin(user, ecosystem_id, db)
    rows = (
        db.query(SocialPublishingAccount)
        .filter(SocialPublishingAccount.ecosystem_id == ecosystem_id)
        .order_by(SocialPublishingAccount.created_at)
        .all()
    )
    return [_serialize(r, db) for r in rows]


@router.post("", response_model=SocialProviderRead, status_code=201)
async def connect_social_provider(
    payload: SocialProviderCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> SocialProviderRead:
    _enforce_admin(user, ecosystem_id, db)

    provider = (payload.provider or "").strip().lower()
    spec = _SOCIAL_PROVIDER_TYPES.get(provider)
    if spec is None or not spec.get("available", True):
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported network {provider!r}. Supported: {sorted(_SOCIAL_PROVIDER_TYPES)}",
        )

    cfg = dict(payload.config or {})
    required = [f["key"] for f in spec["config_fields"] if f.get("required")]
    missing = [k for k in required if not cfg.get(k)]
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing required config: {missing}")

    agent_id = int(payload.agent_id) if payload.agent_id is not None else None
    dup = (
        db.query(SocialPublishingAccount)
        .filter(
            SocialPublishingAccount.ecosystem_id == ecosystem_id,
            SocialPublishingAccount.provider_name == provider,
            SocialPublishingAccount.agent_id == agent_id,
        )
        .first()
    )
    if dup is not None:
        raise HTTPException(
            status_code=409,
            detail=f"A {provider} account is already connected — edit or disconnect it first.",
        )

    token = cfg.get("access_token")
    acct = SocialPublishingAccount(
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        provider_name=provider,
        display_name=cfg.get("handle") or spec["display_name"],
        provider_config=_non_secret_config(cfg),
        is_default=bool(payload.is_default),
        is_active=bool(payload.enabled),
        oauth_status="not_required",
        verification_status="unverified",
    )
    db.add(acct)
    db.flush()  # assign id → credential_key_prefix

    _store_token(acct, token, db)
    acct.verification_status = "verified" if await _verify(acct, db) else "failed"
    if acct.is_default:
        _unset_other_defaults(acct, db)

    db.commit()
    db.refresh(acct)
    return _serialize(acct, db)


@router.get("/{account_id}", response_model=SocialProviderRead)
async def get_social_provider(
    account_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> SocialProviderRead:
    _enforce_admin(user, ecosystem_id, db)
    return _serialize(_get_or_404(account_id, ecosystem_id, db), db)


@router.put("/{account_id}", response_model=SocialProviderRead)
async def update_social_provider(
    account_id: int,
    payload: SocialProviderUpdate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> SocialProviderRead:
    _enforce_admin(user, ecosystem_id, db)
    acct = _get_or_404(account_id, ecosystem_id, db)

    if payload.config is not None:
        cfg = dict(payload.config or {})
        # Merge non-secret config; only rotate the token if a new one is supplied.
        merged = {**(acct.provider_config or {}), **_non_secret_config(cfg)}
        acct.provider_config = merged
        if cfg.get("handle"):
            acct.display_name = cfg.get("handle")
        new_token = cfg.get("access_token")
        if new_token:
            _store_token(acct, new_token, db)
            acct.verification_status = "verified" if await _verify(acct, db) else "failed"

    if payload.enabled is not None:
        acct.is_active = bool(payload.enabled)
    if payload.is_default is not None:
        acct.is_default = bool(payload.is_default)
        if acct.is_default:
            _unset_other_defaults(acct, db)

    db.commit()
    db.refresh(acct)
    return _serialize(acct, db)


@router.delete("/{account_id}", status_code=204)
async def disconnect_social_provider(
    account_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> None:
    _enforce_admin(user, ecosystem_id, db)
    acct = _get_or_404(account_id, ecosystem_id, db)
    # Purge the encrypted token before the row is gone (best-effort).
    try:
        UnifiedCredentialService(db, ecosystem_id).delete_oauth_tokens(_credential_key(acct))
    except Exception as exc:  # noqa: BLE001
        logger.info("[SOCIAL] token purge failed for account %s: %s", account_id, exc)
    db.delete(acct)
    db.commit()


@router.post("/{account_id}/test", response_model=TestSocialResponse)
async def test_social_provider(
    account_id: int,
    req: TestSocialRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> TestSocialResponse:
    """Verify credentials (dry_run) or publish a real test post."""
    _enforce_admin(user, ecosystem_id, db)
    acct = _get_or_404(account_id, ecosystem_id, db)

    from modules.social_publishing.base import OutboundSocialPost
    from modules.social_publishing.factory import get_social_publishing_client

    try:
        client = get_social_publishing_client(
            str(acct.provider_name), ecosystem_id, db,
            agent_id=acct.agent_id, account_id=int(acct.id),
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"Account unavailable: {exc}")

    if req.dry_run:
        ok = await client.verify_credentials()
        acct.verification_status = "verified" if ok else "failed"
        db.commit()
        return TestSocialResponse(success=ok, error=None if ok else "Credential check failed.")

    try:
        result = await client.publish(OutboundSocialPost(text=req.text, visibility="public"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("[SOCIAL] test publish raised for account %s: %s", account_id, exc)
        return TestSocialResponse(success=False, error=str(exc))

    if result.success:
        acct.verification_status = "verified"
        db.commit()
    return TestSocialResponse(
        success=bool(result.success),
        external_url=result.external_url,
        error=result.error_message,
    )
