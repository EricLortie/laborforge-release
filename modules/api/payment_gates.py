"""Pay-gate REST endpoints.

Anonymous-safe — every endpoint accepts both authenticated users and
guest sessions. Identity check: the caller must be the same user (or
guest session) the row was opened for. Cross-user / cross-session
access is rejected with 403 even within the same ecosystem.

Endpoints:

* ``POST /api/payment-gates/{request_id}/acknowledge`` — user
  confirms. In v1's placeholder_only mode this is the "got it" click
  on the informational card. In Phase 2 it's the post-Stripe-Checkout
  return path: the webhook lands the actual ``paid`` status; the
  acknowledge endpoint is then a no-op for already-decided rows.
* ``POST /api/payment-gates/{request_id}/cancel`` — user backs out.
* ``GET /api/payment-gates/{request_id}`` — status read for the
  frontend to poll in Phase 2's real mode.

These endpoints live outside the ``/api/internal/*`` namespace because
the chat surface (including embeds + the discovery surface) calls
them directly from the browser.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from modules.api.auth import get_current_user_optional
from modules.database import get_db
from modules.log_handlers_utils import get_logger
from modules.models import PaymentGateRequest, User
from modules.security.guest_sessions import GuestSessionManager
from modules.services.payment_gate_service import (
    PaymentAlreadyDecided,
    PaymentGateError,
    PaymentGateService,
    PaymentRequestInfo,
    PaymentRequestNotFound,
)

router = APIRouter(prefix="/payment-gates", tags=["payment-gates"])
logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------


class PaymentGateView(BaseModel):
    """Plain JSON view of a payment-gate row.

    Mirrors :class:`PaymentRequestInfo` but kept as a Pydantic model
    because FastAPI's OpenAPI schema generation can introspect it.
    """

    request_id: str
    ecosystem_id: int
    agent_id: Optional[int] = None
    conversation_id: Optional[int] = None
    user_id: Optional[int] = None
    guest_session_id: Optional[str] = None
    tool_name: Optional[str] = None
    server_name: Optional[str] = None
    output_key: Optional[str] = None
    description: Optional[str] = None
    amount_cents: int
    currency_code: str
    basis: str
    basis_detail: Optional[str] = None
    status: str
    decision_source: Optional[str] = None
    decision_reason: Optional[str] = None
    placeholder_only: bool
    requested_at_iso: Optional[str] = None
    decided_at_iso: Optional[str] = None
    expires_at_iso: Optional[str] = None
    tags: list[str] = []


def _to_view(info: PaymentRequestInfo) -> PaymentGateView:
    return PaymentGateView(
        request_id=info.request_id,
        ecosystem_id=info.ecosystem_id,
        agent_id=info.agent_id,
        conversation_id=info.conversation_id,
        user_id=info.user_id,
        guest_session_id=info.guest_session_id,
        tool_name=info.tool_name,
        server_name=info.server_name,
        output_key=info.output_key,
        description=info.description,
        amount_cents=info.amount_cents,
        currency_code=info.currency_code,
        basis=info.basis,
        basis_detail=info.basis_detail,
        status=info.status,
        decision_source=info.decision_source,
        decision_reason=info.decision_reason,
        placeholder_only=info.status == "placeholder_acknowledged",
        requested_at_iso=info.requested_at_iso,
        decided_at_iso=info.decided_at_iso,
        expires_at_iso=info.expires_at_iso,
        tags=list(info.tags or []),
    )


# ---------------------------------------------------------------------------
# Identity check
# ---------------------------------------------------------------------------


def _resolve_caller(
    request: Request,
    response: Response,
    viewer: Optional[User],
) -> tuple[Optional[int], Optional[str]]:
    """Return (user_id, guest_session_id) tuple identifying the caller.

    Authenticated users always take precedence; anonymous callers get
    a guest-session-backed identity that survives signup via
    :class:`GuestAccountLinker`.
    """
    if viewer is not None and getattr(viewer, "id", None):
        return int(viewer.id), None

    mgr = GuestSessionManager()
    try:
        identity, _ = mgr.get_or_create_session(request, response)
    except Exception as exc:
        logger.warning("Failed to resolve guest session for pay-gate: %s", exc)
        return None, None
    return None, getattr(identity, "session_id", None)


def _assert_caller_owns_row(
    row: PaymentGateRequest,
    *,
    user_id: Optional[int],
    guest_session_id: Optional[str],
) -> None:
    """403 unless the caller is the user / guest the row was opened for.

    Superusers and platform service tokens bypass this — but those
    paths don't go through these endpoints; they use the internal
    service-to-service routes.
    """
    if user_id is not None and row.user_id is not None and int(row.user_id) == int(user_id):
        return
    if (
        guest_session_id
        and row.guest_session_id
        and str(row.guest_session_id) == str(guest_session_id)
    ):
        return
    # Allow an authed user to acknowledge a row that was opened in a
    # guest session they have since converted, by checking the guest
    # session linker side. For v1 we keep this strict — the linker
    # rewrites ``user_id`` on the row at sign-up time, so a row with
    # ``user_id is None`` after a sign-up means the link hasn't run
    # yet. Phase 2 may relax this.
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="payment-gate request does not belong to this caller",
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/{request_id}", response_model=PaymentGateView)
def get_payment_gate(
    request_id: str,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
) -> PaymentGateView:
    """Read a pay-gate row by handle.

    Available to the row's owner (user or guest session). Frontend
    polls this in Phase 2 to learn when a Stripe webhook has landed
    a ``paid`` status without an explicit acknowledge click.
    """
    row = (
        db.query(PaymentGateRequest)
        .filter(PaymentGateRequest.request_id == request_id)
        .first()
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="payment-gate request not found",
        )
    user_id, guest_session_id = _resolve_caller(request, response, viewer)
    _assert_caller_owns_row(
        row, user_id=user_id, guest_session_id=guest_session_id
    )

    service = PaymentGateService(db, ecosystem_id=int(row.ecosystem_id))
    info = service.get_request(request_id)
    assert info is not None  # row exists; service-level isolation passed
    return _to_view(info)


@router.post("/{request_id}/acknowledge", response_model=PaymentGateView)
def acknowledge_payment_gate(
    request_id: str,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
) -> PaymentGateView:
    """Land an acknowledgement on a pending request.

    Behavior depends on the row's existing state:

    * Already terminal (``placeholder_acknowledged`` / ``paid`` /
      ``cancelled`` / ``expired``) — return the row as-is. Idempotent.
    * Pending — transition to ``placeholder_acknowledged`` (v1) or
      ``paid`` (Phase 2 once Stripe is wired up). The decision
      source is recorded so admin audit can distinguish a
      user-clicked Acknowledge from a Stripe webhook landing.
    """
    row = (
        db.query(PaymentGateRequest)
        .filter(PaymentGateRequest.request_id == request_id)
        .first()
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="payment-gate request not found",
        )
    user_id, guest_session_id = _resolve_caller(request, response, viewer)
    _assert_caller_owns_row(
        row, user_id=user_id, guest_session_id=guest_session_id
    )

    service = PaymentGateService(db, ecosystem_id=int(row.ecosystem_id))

    # Idempotent on terminal rows.
    if row.status != "pending":
        info = service.get_request(request_id)
        assert info is not None
        return _to_view(info)

    # The placeholder vs real distinction is encoded in the existing
    # cascading config at gate-fire time — by row-creation time the
    # status is already either ``placeholder_acknowledged`` (no work
    # for us) or ``pending``. If we got here, the row is real-mode
    # pending; record a ``paid`` decision. Phase 2 will replace this
    # with a Stripe-webhook-driven path; for v1 the same code path
    # cleanly handles both.
    try:
        info = service.record_decision(
            request_id,
            decision="paid",
            decision_source="user_acknowledge_endpoint",
            reason="User clicked Acknowledge",
        )
    except PaymentRequestNotFound:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="payment-gate request not found",
        )
    except PaymentAlreadyDecided:
        info = service.get_request(request_id)
        assert info is not None
    except PaymentGateError as exc:
        logger.warning("acknowledge_payment_gate failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    return _to_view(info)


@router.post("/{request_id}/cancel", response_model=PaymentGateView)
def cancel_payment_gate(
    request_id: str,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
) -> PaymentGateView:
    """Land a cancellation on a pending request.

    Idempotent on terminal rows — returns the row as-is.
    """
    row = (
        db.query(PaymentGateRequest)
        .filter(PaymentGateRequest.request_id == request_id)
        .first()
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="payment-gate request not found",
        )
    user_id, guest_session_id = _resolve_caller(request, response, viewer)
    _assert_caller_owns_row(
        row, user_id=user_id, guest_session_id=guest_session_id
    )

    service = PaymentGateService(db, ecosystem_id=int(row.ecosystem_id))

    if row.status != "pending":
        info = service.get_request(request_id)
        assert info is not None
        return _to_view(info)

    try:
        info = service.record_decision(
            request_id,
            decision="cancelled",
            decision_source="user_cancel_endpoint",
            reason="User clicked Cancel",
        )
    except PaymentRequestNotFound:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="payment-gate request not found",
        )
    except PaymentAlreadyDecided:
        info = service.get_request(request_id)
        assert info is not None
    except PaymentGateError as exc:
        logger.warning("cancel_payment_gate failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    return _to_view(info)
