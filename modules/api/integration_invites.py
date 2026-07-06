"""Admin API for issuing ``int_*`` integration-install invites.

A ``PendingIntegrationInvite`` row + ``int_*`` token authorises a
specific agent (or any agent in the ecosystem) to install one
integration kind via the ``integration_self`` MCP server. The raw
token is shown to the issuer **once** at creation; only the SHA-256
hash is persisted.

This module ships PR #7 of the Phase 1 sequence in
``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``. The companion
``accept_invite`` MCP tool lives on the ``integration_self`` server
and consumes the tokens issued here.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from modules.api.auth import current_active_user
from modules.api.dependencies import get_current_ecosystem_id
from modules.api.agent_invitations import check_ecosystem_access
from modules.database import get_db
from modules.models import (
    Agent,
    Ecosystem,
    PendingIntegrationInvite,
    User,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/integration-invites",
    tags=["integration_invites"],
)


# ---------------------------------------------------------------------------
# Request / response schemas
# ---------------------------------------------------------------------------


class IntegrationInviteIssueRequest(BaseModel):
    """Payload for ``POST /api/integration-invites/issue``."""

    kind: str = Field(
        ...,
        description=(
            "Provider-kind slug — must match a registered "
            "``ProviderKindConfig.kind``. Examples: 'communication', "
            "'calendar', 'email', 'project'."
        ),
        min_length=1,
        max_length=64,
    )
    target_agent_id: Optional[int] = Field(
        None,
        description=(
            "When set, only this specific agent can redeem the invite. "
            "When NULL, any agent in the ecosystem with the "
            "``integration.accept_invite`` capability can redeem."
        ),
    )
    expires_in_days: int = Field(
        7,
        description="Lifetime of the invite token, in days. Defaults to 7.",
        ge=1,
        le=90,
    )
    payload: Optional[Dict[str, Any]] = Field(
        None,
        description=(
            "Per-kind context the install ceremony needs at "
            "accept-invite time. Schema is kind-specific — see the "
            "kind's manifest. Examples: "
            "discord_bot: {'guild_id': '...', 'scopes': [...]}, "
            "slack_app: {'team_id': '...', 'scopes': [...]}."
        ),
    )

    @field_validator("kind")
    @classmethod
    def _validate_kind_format(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("kind cannot be blank")
        return v.strip()


class IntegrationInviteIssueResponse(BaseModel):
    """Response for ``POST /api/integration-invites/issue``.

    ``token`` is the raw ``int_*`` value shown exactly ONCE at issue
    time. Only the SHA-256 hash is persisted; if the caller doesn't
    capture the token immediately, they must revoke the invite and
    issue a new one.
    """

    id: int
    token: str  # SECURITY: shown once; never re-rendered by any endpoint
    kind: str
    ecosystem_id: int
    target_agent_id: Optional[int]
    expires_at: str  # ISO timestamp
    status: str


class IntegrationInviteRead(BaseModel):
    """Response for ``GET /api/integration-invites/{id}`` and friends —
    never includes the raw token."""

    id: int
    kind: str
    ecosystem_id: int
    target_agent_id: Optional[int]
    payload: Dict[str, Any]
    issued_by_user_id: Optional[int]
    issued_by_agent_id: Optional[int]
    status: str
    created_at: str
    expires_at: str
    accepted_at: Optional[str]
    accepted_proposal_id: Optional[int]
    is_valid: bool


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _check_kind_registered(kind: str) -> None:
    """Refuse to issue an invite for an unknown kind."""
    try:
        from modules.api._provider_kinds.registry import load_all_kinds

        kinds = load_all_kinds()
    except ImportError:
        # Phase 1 PR #2 hasn't shipped — let the issue through; the
        # ``accept_invite`` tool will catch the unknown kind at redeem
        # time. Logged so operators see the partial-deploy state.
        logger.warning(
            "Provider-kind registry not importable; skipping kind "
            "validation for integration-invite issue"
        )
        return
    if kind not in kinds:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Unknown provider kind: {kind!r}. Available: "
                f"{sorted(kinds.keys())}"
            ),
        )


def _check_target_agent_belongs(
    db: Session, ecosystem_id: int, target_agent_id: int
) -> None:
    """If a target_agent_id was specified, refuse if the agent isn't in
    the issuing ecosystem — otherwise an admin in one tenant could
    issue an invite that pulls another tenant's agent into installing
    something against their will."""
    agent = (
        db.query(Agent)
        .filter(Agent.id == target_agent_id, Agent.ecosystem_id == ecosystem_id)
        .first()
    )
    if agent is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"Target agent {target_agent_id} not found in ecosystem "
                f"{ecosystem_id}"
            ),
        )


def _serialise_invite(invite: PendingIntegrationInvite) -> IntegrationInviteRead:
    return IntegrationInviteRead(
        id=invite.id,
        kind=invite.kind,
        ecosystem_id=invite.ecosystem_id,
        target_agent_id=invite.target_agent_id,
        payload=invite.payload or {},
        issued_by_user_id=invite.issued_by_user_id,
        issued_by_agent_id=invite.issued_by_agent_id,
        status=invite.status,
        created_at=invite.created_at.isoformat() if invite.created_at else "",
        expires_at=invite.expires_at.isoformat() if invite.expires_at else "",
        accepted_at=(
            invite.accepted_at.isoformat() if invite.accepted_at else None
        ),
        accepted_proposal_id=invite.accepted_proposal_id,
        is_valid=invite.is_valid(),
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/issue",
    response_model=IntegrationInviteIssueResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Issue a one-shot int_* invite token",
)
def issue_integration_invite(
    request: IntegrationInviteIssueRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Issue a one-shot ``int_*`` invite token.

    The raw token is returned exactly once in this response. The
    issuing operator captures it (chat / email / paste into a wiki),
    hands it to a target agent via existing comms, and the agent
    redeems via ``integration_self.accept_invite``. Subsequent reads
    of the invite row (``GET /api/integration-invites/{id}``) never
    include the raw token.

    Requires ecosystem admin or superuser permissions — enforced by
    ``check_ecosystem_access``.
    """
    check_ecosystem_access(db, current_user, ecosystem_id)

    # 1. Provider-kind must be a registered one.
    _check_kind_registered(request.kind)

    # 2. If a target agent was specified, it must live in this ecosystem.
    if request.target_agent_id is not None:
        _check_target_agent_belongs(
            db, ecosystem_id, request.target_agent_id
        )

    # 3. Ecosystem must exist + be active.
    eco = (
        db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    )
    if eco is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ecosystem not found",
        )

    # 4. Generate the token + hash; persist only the hash.
    from modules.security.token_security import (
        generate_integration_invite_token,
    )

    raw_token, stored_hash = generate_integration_invite_token()
    expires_at = datetime.now(timezone.utc) + timedelta(
        days=request.expires_in_days
    )

    invite = PendingIntegrationInvite(
        registration_token_hash=stored_hash,
        kind=request.kind,
        ecosystem_id=ecosystem_id,
        target_agent_id=request.target_agent_id,
        issued_by_user_id=current_user.id,
        payload=request.payload or {},
        status="pending",
        expires_at=expires_at,
    )
    db.add(invite)
    db.flush()  # populate invite.id
    db.commit()

    logger.info(
        "Issued integration invite id=%s kind=%s eco=%s target_agent=%s "
        "expires=%s by user=%s",
        invite.id,
        request.kind,
        ecosystem_id,
        request.target_agent_id,
        expires_at.isoformat(),
        current_user.id,
    )

    return IntegrationInviteIssueResponse(
        id=invite.id,
        token=raw_token,  # SECURITY: one-shot reveal
        kind=invite.kind,
        ecosystem_id=invite.ecosystem_id,
        target_agent_id=invite.target_agent_id,
        expires_at=expires_at.isoformat(),
        status=invite.status,
    )


@router.get(
    "",
    response_model=List[IntegrationInviteRead],
    summary="List integration invites in this ecosystem",
)
def list_integration_invites(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    invite_status: Optional[str] = None,
):
    """Read-only list of invite rows for the current ecosystem. Never
    includes the raw token."""
    check_ecosystem_access(db, current_user, ecosystem_id)
    q = (
        db.query(PendingIntegrationInvite)
        .filter(PendingIntegrationInvite.ecosystem_id == ecosystem_id)
        .order_by(PendingIntegrationInvite.created_at.desc())
    )
    if invite_status:
        q = q.filter(PendingIntegrationInvite.status == invite_status)
    return [_serialise_invite(r) for r in q.all()]


@router.get(
    "/{invite_id}",
    response_model=IntegrationInviteRead,
    summary="Get one integration invite (token never included)",
)
def get_integration_invite(
    invite_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    check_ecosystem_access(db, current_user, ecosystem_id)
    invite = (
        db.query(PendingIntegrationInvite)
        .filter(
            PendingIntegrationInvite.id == invite_id,
            PendingIntegrationInvite.ecosystem_id == ecosystem_id,
        )
        .first()
    )
    if invite is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Invite {invite_id} not found in this ecosystem",
        )
    return _serialise_invite(invite)


@router.delete(
    "/{invite_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke a pending integration invite",
)
def revoke_integration_invite(
    invite_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Mark an invite as ``revoked``. Already-accepted or already-revoked
    invites are idempotent no-ops."""
    check_ecosystem_access(db, current_user, ecosystem_id)
    invite = (
        db.query(PendingIntegrationInvite)
        .filter(
            PendingIntegrationInvite.id == invite_id,
            PendingIntegrationInvite.ecosystem_id == ecosystem_id,
        )
        .first()
    )
    if invite is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Invite {invite_id} not found in this ecosystem",
        )
    if invite.status == "pending":
        invite.status = "revoked"
        db.commit()
        logger.info(
            "Revoked integration invite id=%s eco=%s by user=%s",
            invite.id,
            ecosystem_id,
            current_user.id,
        )
    # 204 No Content
    return None
