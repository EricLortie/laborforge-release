"""Payment-gate service — parallel to ``ApprovalGateService``.

When an MCP tool is flagged ``@mcp_tool(payment_required=True, ...)``
(or a tool calls the in-process inner-gate helper mid-execution), the
platform must route the call through a payment moment before
proceeding. ``PaymentGateService`` is the layer that:

1. **Resolves** the gate amount via the cascading config →
   ProviderModel → action_costs → decorator default cascade.
2. **Records** the request as a ``PaymentGateRequest`` row (audit
   trail, financial record, survives restarts, tenant-isolated).
3. **Surfaces** the request to the user via the SSE
   ``payment_gate`` event (emitted by the graph executor — this
   service stays UI-agnostic).
4. **Awaits** a decision when running outside placeholder mode —
   long-poll on the row's status. In placeholder mode the service
   short-circuits: the row is created already-terminal as
   ``placeholder_acknowledged``, no awaiting.
5. **Returns** a structured :class:`PaymentOutcome` the dispatcher
   acts on.

Design constraints:

- **Stateless service.** Every method takes a fresh DB session; no
  in-process cache. Payments are slow events (user clicking through
  a Stripe checkout in Phase 2 takes minutes); in-memory state
  would be useless and lossy.
- **Tenant isolation enforced at every method.** ``ecosystem_id`` is
  required and validated against the row.
- **Fail-closed defaults.** Timeouts → cancelled. Service errors →
  errored. Never silently let a paid action through.
- **Anonymous-safe.** ``user_id`` and ``guest_session_id`` are both
  optional but the service requires at least one. The two columns
  let the same row survive guest-to-user conversion via
  :class:`GuestAccountLinker` mid-flow without losing history.
- **Idempotent decision recording.** Recording a decision on an
  already-decided row returns the existing decision rather than
  overwriting — protects against double-acknowledge races (button
  + automatic acknowledgment landing within milliseconds).

Out of scope for this primitive (separate concerns, future PRs):

- Stripe Checkout integration for ``placeholder_only=False`` runs
  (Phase 2 — webhook handler in ``modules/api/stripe_webhooks.py``).
- Guest credit ledger (``GuestSessionCredit`` model) — let users
  pre-pay a session balance instead of one-shot Checkout flows.
- Tenant-side payouts via Stripe Connect (Phase 2+).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    Conversation,
    PaymentGateRequest,
    PAYMENT_GATE_ALLOWED_STATES,
    PAYMENT_GATE_TERMINAL_STATES,
)

logger = logging.getLogger(__name__)


# Time the gate will wait for a decision before timing out, when running
# in real (non-placeholder) mode. Placeholder mode never awaits.
# Defaults to 10 minutes — long enough for a user to click through
# Stripe Checkout on a slow connection, short enough that an abandoned
# pay window doesn't pin worker resources for hours.
DEFAULT_PAYMENT_TIMEOUT = timedelta(seconds=600)

# Audit retention for resolved rows. Payments are financial records;
# tenants will want to look up acknowledgements weeks later for
# "what tools have my users been pinged about paying for?" analytics.
DEFAULT_PAYMENT_AUDIT_RETENTION = timedelta(days=90)


class PaymentGateError(RuntimeError):
    """Base class for payment-gate failures."""


class PaymentRequestNotFound(PaymentGateError):
    """No payment-gate request matches the given ID for this ecosystem."""


class PaymentRequestWrongEcosystem(PaymentGateError):
    """Request exists but in a different ecosystem (tenant isolation rejected)."""


class PaymentAlreadyDecided(PaymentGateError):
    """A second decision attempt arrived after the first one landed."""


# ---------------------------------------------------------------------------
# Public dataclasses
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PaymentOutcome:
    """The verdict the tool dispatcher acts on.

    ``allowed`` is the at-a-glance "did the gate let this through?"
    answer. Tests and production code branch on it directly:

        if outcome.allowed:
            ... proceed with tool call ...
        else:
            ... return outcome.as_error_response() to the agent ...
    """

    allowed: bool
    status: str
    request_id: Optional[str]
    amount_cents: Optional[int]
    currency_code: Optional[str]
    basis: Optional[str]
    basis_detail: Optional[str]
    placeholder_only: bool
    decided_at_iso: Optional[str]
    reason: Optional[str] = None

    def as_error_response(self, *, tool_name: str) -> Dict[str, Any]:
        """Project into an ``{"status": "error", ...}``-shaped MCP response.

        Returned by the dispatcher when ``allowed=False`` so the agent
        sees a clean structured error and can decide whether to retry,
        propose a smaller action, or surface the cancellation to the
        user.
        """
        return {
            "status": "error",
            "error": f"Tool call '{tool_name}' was not paid ({self.status})",
            "payment_status": self.status,
            "payment_request_id": self.request_id,
            "payment_reason": self.reason,
            "payment_amount_cents": self.amount_cents,
            "payment_currency": self.currency_code,
        }


@dataclass(frozen=True)
class PaymentRequestInfo:
    """Plain-data view of a ``PaymentGateRequest`` row."""

    request_id: str
    ecosystem_id: int
    agent_id: Optional[int]
    conversation_id: Optional[int]
    user_id: Optional[int]
    guest_session_id: Optional[str]
    tool_name: Optional[str]
    server_name: Optional[str]
    output_key: Optional[str]
    description: Optional[str]
    amount_cents: int
    currency_code: str
    basis: str
    basis_detail: Optional[str]
    status: str
    decision_source: Optional[str]
    decision_reason: Optional[str]
    payment_provider: Optional[str]
    payment_provider_reference: Optional[str]
    payment_received_cents: Optional[int]
    requested_at_iso: Optional[str]
    decided_at_iso: Optional[str]
    expires_at_iso: Optional[str]
    tags: List[str]
    payment_metadata: Dict[str, Any]

    @classmethod
    def from_row(cls, row: PaymentGateRequest) -> "PaymentRequestInfo":
        return cls(
            request_id=row.request_id,
            ecosystem_id=int(row.ecosystem_id),
            agent_id=int(row.agent_id) if row.agent_id else None,
            conversation_id=int(row.conversation_id) if row.conversation_id else None,
            user_id=int(row.user_id) if row.user_id else None,
            guest_session_id=row.guest_session_id,
            tool_name=row.tool_name,
            server_name=row.server_name,
            output_key=row.output_key,
            description=row.description,
            amount_cents=int(row.amount_cents),
            currency_code=row.currency_code,
            basis=row.basis,
            basis_detail=row.basis_detail,
            status=row.status,
            decision_source=row.decision_source,
            decision_reason=row.decision_reason,
            payment_provider=row.payment_provider,
            payment_provider_reference=row.payment_provider_reference,
            payment_received_cents=row.payment_received_cents,
            requested_at_iso=row.requested_at.isoformat() if row.requested_at else None,
            decided_at_iso=row.decided_at.isoformat() if row.decided_at else None,
            expires_at_iso=row.expires_at.isoformat() if row.expires_at else None,
            tags=list(row.tags or []),
            payment_metadata=dict(row.payment_metadata or {}),
        )


# ---------------------------------------------------------------------------
# Cost resolver
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ResolvedCost:
    """The "based on Y" provenance trail the placeholder card displays."""

    amount_cents: int
    currency_code: str
    basis: str
    basis_detail: str


def resolve_payment_cost(
    db: Session,
    *,
    ecosystem_id: int,
    tool_name: Optional[str],
    output_key: Optional[str],
    decorator_cents: Optional[int],
    decorator_currency: Optional[str],
    decorator_basis: Optional[str],
    override_cents: Optional[int] = None,
    override_currency: Optional[str] = None,
    override_description: Optional[str] = None,
) -> ResolvedCost:
    """Resolve the gate amount + provenance for a single payment moment.

    Resolution order (highest wins):

    1. Caller's explicit ``override_cents`` — the inner-gate helper
       passes this when the tool already knows the cost (e.g. "the
       LLM completion just returned X tokens, charge for that").
    2. Cascading config ``payments.tools.<tool_name>.cents`` /
       ``payments.actions.<output_key>.cents`` for ecosystem-level
       overrides.
    3. Decorator default ``payment_cents``.
    4. ``action_costs.py`` static table for the named tool.
    5. Zero, with a basis of ``"flat"`` and a detail explaining the
       fallback so operators see the gap.

    The currency cascade is the same shape (caller → ecosystem
    override → decorator default → ``payments.default_currency``).
    """
    from modules.cascading_config import CascadingConfigManager
    from modules.resource_management.action_costs import DEFAULT_TOOL_COSTS

    cfg, _, _ = CascadingConfigManager(db).get_payments_config(ecosystem_id)
    default_currency = (cfg.get("default_currency") or "usd").strip().lower()
    min_cents = cfg.get("min_cents")
    max_cents = cfg.get("max_cents")
    markup_pct = float(cfg.get("markup_pct") or 0)

    tool_overrides = cfg.get("tools") or {}
    action_overrides = cfg.get("actions") or {}

    # Layer 1 — explicit override from the caller (inner-gate path).
    if override_cents is not None:
        cents = int(override_cents)
        currency = (
            (override_currency or decorator_currency or default_currency).strip().lower()
        )
        basis_detail = "caller override"
        return _finalize_cost(
            cents=cents,
            currency=currency,
            basis="dynamic",
            basis_detail=basis_detail,
            markup_pct=markup_pct,
            min_cents=min_cents,
            max_cents=max_cents,
        )

    # Layer 2 — cascading-config tool/action override.
    tool_cfg = tool_overrides.get(tool_name) if tool_name else None
    action_cfg = action_overrides.get(output_key) if output_key else None
    cfg_chosen: Optional[Dict[str, Any]] = None
    cfg_kind: Optional[str] = None
    if isinstance(tool_cfg, dict) and tool_cfg.get("cents") is not None:
        cfg_chosen = tool_cfg
        cfg_kind = f"tool:{tool_name}"
    elif isinstance(action_cfg, dict) and action_cfg.get("cents") is not None:
        cfg_chosen = action_cfg
        cfg_kind = f"action:{output_key}"
    if cfg_chosen is not None:
        cents = int(cfg_chosen.get("cents"))
        currency = (
            (cfg_chosen.get("currency") or decorator_currency or default_currency)
            .strip()
            .lower()
        )
        basis = cfg_chosen.get("basis") or decorator_basis or "flat"
        return _finalize_cost(
            cents=cents,
            currency=currency,
            basis=basis,
            basis_detail=f"ecosystem cascading_config override ({cfg_kind})",
            markup_pct=markup_pct,
            min_cents=min_cents,
            max_cents=max_cents,
        )

    # Layer 3 — decorator default.
    if decorator_cents is not None:
        currency = (decorator_currency or default_currency).strip().lower()
        return _finalize_cost(
            cents=int(decorator_cents),
            currency=currency,
            basis=(decorator_basis or "decorator_default"),
            basis_detail="decorator default",
            markup_pct=markup_pct,
            min_cents=min_cents,
            max_cents=max_cents,
        )

    # Layer 4 — action_costs.py static table (per-tool action points).
    # The table is in points, not cents; we treat 1 point ~ $0.01 as a
    # rough fallback. The point of this fallback is to give operators a
    # visible non-zero placeholder, not to make economic sense.
    if tool_name and tool_name in DEFAULT_TOOL_COSTS:
        points = int(DEFAULT_TOOL_COSTS[tool_name])
        return _finalize_cost(
            cents=points,  # 1 point → 1 cent fallback
            currency=default_currency,
            basis="tool_cost",
            basis_detail=f"action_costs.py default ({points} points → {points}¢)",
            markup_pct=markup_pct,
            min_cents=min_cents,
            max_cents=max_cents,
        )

    # Layer 5 — final fallback, zero with explicit provenance.
    return _finalize_cost(
        cents=0,
        currency=default_currency,
        basis="flat",
        basis_detail="no pricing data — fallback to $0.00",
        markup_pct=0,  # don't multiply zero
        min_cents=min_cents,
        max_cents=max_cents,
    )


def _finalize_cost(
    *,
    cents: int,
    currency: str,
    basis: str,
    basis_detail: str,
    markup_pct: float,
    min_cents: Optional[int],
    max_cents: Optional[int],
) -> ResolvedCost:
    """Apply markup + min/max bounds + currency normalization."""
    final = int(round(cents * (1.0 + markup_pct / 100.0)))
    detail = basis_detail
    if markup_pct:
        detail = f"{detail} + {markup_pct:g}% markup"
    if min_cents is not None and final < int(min_cents):
        detail = f"{detail} (bumped to min ${int(min_cents) / 100:.2f})"
        final = int(min_cents)
    if max_cents is not None and final > int(max_cents):
        detail = f"{detail} (capped at max ${int(max_cents) / 100:.2f})"
        final = int(max_cents)
    return ResolvedCost(
        amount_cents=max(0, int(final)),
        currency_code=currency.strip().lower() or "usd",
        basis=basis or "flat",
        basis_detail=detail,
    )


# ---------------------------------------------------------------------------
# The service
# ---------------------------------------------------------------------------


class PaymentGateService:
    """Create, deliver, and resolve payment-gate requests.

    Usage by the dispatcher (placeholder mode)::

        svc = PaymentGateService(db, ecosystem_id=42)
        info = svc.create_request(
            agent_id=10,
            tool_name="generate_report",
            amount_cents=500,
            currency_code="usd",
            basis="tool_cost",
            basis_detail="action_costs.py default",
            description="Generate the full Q3 sales report",
            user_id=user.id,
            placeholder_only=True,
        )
        # In placeholder mode the row lands already-acknowledged;
        # await_decision returns immediately.
        outcome = await svc.await_decision(info.request_id)

    Usage by the acknowledge / cancel REST endpoints::

        svc.record_decision(
            request_id=...,
            decision="placeholder_acknowledged" or "cancelled",
            decision_source="user_ui_button",
            reason="User clicked Continue",
        )
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
    ):
        self.db = db
        self.ecosystem_id = int(ecosystem_id)

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------
    def create_request(
        self,
        *,
        agent_id: Optional[int],
        amount_cents: int,
        currency_code: str = "usd",
        basis: str = "flat",
        basis_detail: Optional[str] = None,
        description: Optional[str] = None,
        tool_name: Optional[str] = None,
        server_name: Optional[str] = None,
        output_key: Optional[str] = None,
        conversation_id: Optional[int] = None,
        user_id: Optional[int] = None,
        guest_session_id: Optional[str] = None,
        timeout: Optional[timedelta] = None,
        tags: Optional[List[str]] = None,
        payment_metadata: Optional[Dict[str, Any]] = None,
        placeholder_only: bool = True,
    ) -> PaymentRequestInfo:
        """Create a payment-gate row.

        In placeholder mode the row lands already-terminal
        (``status="placeholder_acknowledged"``) so the dispatcher
        proceeds without awaiting. In real mode the row starts at
        ``status="pending"`` and the caller awaits via
        :meth:`await_decision`.

        Args:
            agent_id: Calling agent — validated to belong to this
                ecosystem. Nullable because some background flows
                (system maintenance, scheduled jobs) can render
                placeholder pay-gates without an explicit agent.
            amount_cents: Resolved amount in minor units. Caller is
                expected to have already run :func:`resolve_payment_cost`.
            currency_code: ISO 4217 lowercase. Defaults to USD.
            basis: How the amount was derived — drives the "based on Y"
                line in the placeholder card.
            basis_detail: Human-readable provenance.
            description: Description shown verbatim to the user.
            tool_name: When dispatch-level, the MCP tool name.
            server_name: MCP server hosting the tool.
            output_key: When inner-gate-level, an output discriminator
                ("preview" vs "full_report") so the same tool can have
                multiple distinct gates.
            conversation_id: Conversation context.
            user_id: Authenticated user, when present.
            guest_session_id: GuestSession.session_id, when no user.
                Exactly one of (user_id, guest_session_id) must be set.
            timeout: Decision window for non-placeholder mode. Honored
                via ``expires_at``; the sweep task marks expired rows.
            tags: Free-form audit tags.
            payment_metadata: Arbitrary JSON metadata persisted on the
                row for admin inspection.
            placeholder_only: When True (v1 default), the row lands
                already-acknowledged. When False (Phase 2), the row is
                created pending and the caller awaits a real decision.

        Returns:
            :class:`PaymentRequestInfo`.
        """
        if amount_cents is None or int(amount_cents) < 0:
            raise PaymentGateError("amount_cents must be a non-negative integer")
        if not currency_code or not isinstance(currency_code, str):
            raise PaymentGateError("currency_code is required")
        if user_id is None and not guest_session_id:
            raise PaymentGateError(
                "at least one of user_id or guest_session_id must be set"
            )
        if agent_id is not None:
            self._verify_agent_in_ecosystem(agent_id)
        if conversation_id is not None:
            self._verify_conversation_in_ecosystem(conversation_id)

        now = datetime.now(timezone.utc)
        expires_at = now + (timeout or DEFAULT_PAYMENT_TIMEOUT)
        request_id = uuid.uuid4().hex

        starting_status = (
            "placeholder_acknowledged" if placeholder_only else "pending"
        )
        decided_at = now if placeholder_only else None
        decision_source = (
            "placeholder_autoacknowledged" if placeholder_only else None
        )
        decision_reason = (
            "Placeholder mode — gate displayed but no payment required"
            if placeholder_only
            else None
        )

        row = PaymentGateRequest(
            request_id=request_id,
            ecosystem_id=self.ecosystem_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            user_id=user_id,
            guest_session_id=guest_session_id,
            tool_name=tool_name,
            server_name=server_name,
            output_key=output_key,
            description=description,
            amount_cents=int(amount_cents),
            currency_code=currency_code.strip().lower(),
            basis=basis or "flat",
            basis_detail=basis_detail,
            status=starting_status,
            decision_source=decision_source,
            decision_reason=decision_reason,
            requested_at=now,
            decided_at=decided_at,
            expires_at=expires_at,
            tags=list(tags or []),
            payment_metadata=dict(payment_metadata or {}),
        )
        self.db.add(row)
        self.db.commit()

        logger.info(
            "Opened payment-gate request %s: tool=%s amount=%d %s "
            "ecosystem=%d placeholder=%s status=%s",
            request_id, tool_name, int(amount_cents),
            currency_code, self.ecosystem_id, placeholder_only, starting_status,
        )
        return PaymentRequestInfo.from_row(row)

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------
    def get_request(self, request_id: str) -> Optional[PaymentRequestInfo]:
        row = self._load_row(request_id)
        if row is None:
            return None
        return PaymentRequestInfo.from_row(row)

    def list_pending(
        self,
        *,
        agent_id: Optional[int] = None,
        user_id: Optional[int] = None,
        guest_session_id: Optional[str] = None,
        limit: int = 100,
    ) -> List[PaymentRequestInfo]:
        """List pending requests in this ecosystem. Powers admin
        dashboards + user "outstanding paywalls" views."""
        q = self.db.query(PaymentGateRequest).filter(
            PaymentGateRequest.ecosystem_id == self.ecosystem_id,
            PaymentGateRequest.status == "pending",
        )
        if agent_id is not None:
            q = q.filter(PaymentGateRequest.agent_id == agent_id)
        if user_id is not None:
            q = q.filter(PaymentGateRequest.user_id == user_id)
        if guest_session_id is not None:
            q = q.filter(PaymentGateRequest.guest_session_id == guest_session_id)
        rows = (
            q.order_by(PaymentGateRequest.requested_at.asc())
            .limit(int(limit))
            .all()
        )
        return [PaymentRequestInfo.from_row(r) for r in rows]

    # ------------------------------------------------------------------
    # Decide
    # ------------------------------------------------------------------
    def record_decision(
        self,
        request_id: str,
        *,
        decision: str,
        decision_source: str = "user_ui_button",
        reason: Optional[str] = None,
        payment_provider: Optional[str] = None,
        payment_provider_reference: Optional[str] = None,
        payment_received_cents: Optional[int] = None,
    ) -> PaymentRequestInfo:
        """Land a decision on a pending request.

        Idempotent on terminal-state rows: a second decision attempt
        raises ``PaymentAlreadyDecided`` rather than overwriting. The
        first decision wins.

        Args:
            decision: One of ``"paid"``, ``"placeholder_acknowledged"``,
                or ``"cancelled"``.
            decision_source: How the decision was made. Common values:
                ``"user_ui_button"``, ``"stripe_webhook"``,
                ``"placeholder_autoacknowledged"``,
                ``"agent_cancel"`` (tool gave up).
            reason: Free-text rationale (audit).
            payment_provider: For ``decision="paid"``, the provider
                that landed the charge.
            payment_provider_reference: Provider-side reference id
                (Stripe charge id, etc.) — surfaces in admin views.
            payment_received_cents: Actual cents received. May differ
                from ``amount_cents`` if Phase 2 supports
                tip-on-top / partial-payment flows.
        """
        if decision not in ("paid", "placeholder_acknowledged", "cancelled"):
            raise PaymentGateError(
                "decision must be 'paid', 'placeholder_acknowledged', "
                f"or 'cancelled', got {decision!r}"
            )
        row = self._load_row(request_id)
        if row is None:
            raise PaymentRequestNotFound(
                f"Payment request {request_id} not found in "
                f"ecosystem {self.ecosystem_id}"
            )
        if row.status != "pending":
            raise PaymentAlreadyDecided(
                f"Payment request {request_id} is already {row.status!r}; "
                f"original decision wins"
            )

        now = datetime.now(timezone.utc)
        row.status = decision
        row.decision_source = decision_source
        row.decision_reason = reason
        row.decided_at = now
        if payment_provider:
            row.payment_provider = payment_provider
        if payment_provider_reference:
            row.payment_provider_reference = payment_provider_reference
        if payment_received_cents is not None:
            row.payment_received_cents = int(payment_received_cents)
        self.db.commit()

        logger.info(
            "Payment request %s decided: %s source=%s",
            request_id, decision, decision_source,
        )
        return PaymentRequestInfo.from_row(row)

    def mark_expired(self, request_id: str) -> PaymentRequestInfo:
        """Mark a pending row as ``expired``. Called by the timeout
        sweep + the await-loop when its deadline elapses."""
        row = self._load_row(request_id)
        if row is None:
            raise PaymentRequestNotFound(
                f"Payment request {request_id} not found"
            )
        if row.status != "pending":
            return PaymentRequestInfo.from_row(row)

        now = datetime.now(timezone.utc)
        row.status = "expired"
        row.decision_source = row.decision_source or "timeout_sweep"
        row.decided_at = now
        self.db.commit()
        return PaymentRequestInfo.from_row(row)

    # ------------------------------------------------------------------
    # Await (long-poll)
    # ------------------------------------------------------------------
    async def await_decision(
        self,
        request_id: str,
        *,
        timeout: Optional[timedelta] = None,
        poll_interval: timedelta = timedelta(seconds=2),
    ) -> PaymentOutcome:
        """Block until the request transitions out of ``pending`` or
        the timeout passes.

        In placeholder mode the row is already terminal at creation,
        so the first poll returns immediately. In real mode this
        long-polls.
        """
        import asyncio

        row = self._load_row(request_id)
        if row is None:
            raise PaymentRequestNotFound(
                f"Payment request {request_id} not found"
            )
        if row.status != "pending":
            return self._outcome_from_row(row)

        row_expires = row.expires_at
        now = datetime.now(timezone.utc)
        candidates = []
        if timeout is not None:
            candidates.append(now + timeout)
        if row_expires is not None:
            candidates.append(row_expires)
        if not candidates:
            candidates.append(now + DEFAULT_PAYMENT_TIMEOUT)
        deadline = min(candidates)

        poll_seconds = max(0.25, min(10.0, poll_interval.total_seconds()))

        while True:
            row = self._load_row(request_id)
            if row is None:
                return PaymentOutcome(
                    allowed=False,
                    status="errored",
                    request_id=request_id,
                    amount_cents=None,
                    currency_code=None,
                    basis=None,
                    basis_detail=None,
                    placeholder_only=False,
                    decided_at_iso=None,
                    reason="payment request row disappeared",
                )

            if row.status != "pending":
                return self._outcome_from_row(row)

            now = datetime.now(timezone.utc)
            if now >= deadline:
                info = self.mark_expired(request_id)
                return PaymentOutcome(
                    allowed=False,
                    status="expired",
                    request_id=request_id,
                    amount_cents=info.amount_cents,
                    currency_code=info.currency_code,
                    basis=info.basis,
                    basis_detail=info.basis_detail,
                    placeholder_only=False,
                    decided_at_iso=info.decided_at_iso,
                    reason="payment gate expired without decision",
                )

            sleep_for = min(
                poll_seconds, max(0.05, (deadline - now).total_seconds())
            )
            await asyncio.sleep(sleep_for)

    @staticmethod
    def _outcome_from_row(row: PaymentGateRequest) -> PaymentOutcome:
        status = row.status
        placeholder_only = status == "placeholder_acknowledged"
        return PaymentOutcome(
            allowed=status in PAYMENT_GATE_ALLOWED_STATES,
            status=status,
            request_id=row.request_id,
            amount_cents=int(row.amount_cents),
            currency_code=row.currency_code,
            basis=row.basis,
            basis_detail=row.basis_detail,
            placeholder_only=placeholder_only,
            decided_at_iso=row.decided_at.isoformat() if row.decided_at else None,
            reason=row.decision_reason,
        )

    # ------------------------------------------------------------------
    # Maintenance
    # ------------------------------------------------------------------
    def sweep_expired(
        self,
        *,
        as_of: Optional[datetime] = None,
        limit: int = 500,
    ) -> int:
        """Mark expired pending rows as ``expired``. Designed for a
        Celery beat task running every minute."""
        now = as_of or datetime.now(timezone.utc)
        rows = (
            self.db.query(PaymentGateRequest)
            .filter(
                PaymentGateRequest.ecosystem_id == self.ecosystem_id,
                PaymentGateRequest.status == "pending",
                PaymentGateRequest.expires_at <= now,
            )
            .order_by(PaymentGateRequest.expires_at.asc())
            .limit(int(limit))
            .all()
        )
        for row in rows:
            row.status = "expired"
            row.decided_at = now
            row.decision_source = row.decision_source or "timeout_sweep"
        if rows:
            self.db.commit()
        return len(rows)

    def purge_old_resolved(
        self,
        *,
        older_than: Optional[timedelta] = None,
        as_of: Optional[datetime] = None,
        limit: int = 500,
    ) -> int:
        """Hard-delete resolved rows older than retention window."""
        now = as_of or datetime.now(timezone.utc)
        cutoff = now - (older_than or DEFAULT_PAYMENT_AUDIT_RETENTION)
        rows = (
            self.db.query(PaymentGateRequest)
            .filter(
                PaymentGateRequest.ecosystem_id == self.ecosystem_id,
                PaymentGateRequest.status.in_(tuple(PAYMENT_GATE_TERMINAL_STATES)),
                PaymentGateRequest.decided_at.isnot(None),
                PaymentGateRequest.decided_at <= cutoff,
            )
            .order_by(PaymentGateRequest.decided_at.asc())
            .limit(int(limit))
            .all()
        )
        for row in rows:
            self.db.delete(row)
        if rows:
            self.db.commit()
        return len(rows)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _load_row(self, request_id: str) -> Optional[PaymentGateRequest]:
        if not request_id:
            return None
        row = (
            self.db.query(PaymentGateRequest)
            .filter(PaymentGateRequest.request_id == request_id)
            .first()
        )
        if row is None:
            return None
        if int(row.ecosystem_id) != self.ecosystem_id:
            raise PaymentRequestWrongEcosystem(
                f"Payment request {request_id} belongs to "
                f"ecosystem {row.ecosystem_id}, not {self.ecosystem_id}"
            )
        return row

    def _verify_agent_in_ecosystem(self, agent_id: int) -> None:
        agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        if agent is None:
            raise PaymentGateError(f"Agent {agent_id} not found")
        if (
            agent.ecosystem_id is not None
            and int(agent.ecosystem_id) != self.ecosystem_id
        ):
            raise PaymentGateError(
                f"Agent {agent_id} belongs to ecosystem {agent.ecosystem_id}, "
                f"not {self.ecosystem_id}"
            )

    def _verify_conversation_in_ecosystem(self, conversation_id: int) -> None:
        conv = (
            self.db.query(Conversation)
            .filter(Conversation.id == conversation_id)
            .first()
        )
        if conv is None:
            raise PaymentGateError(f"Conversation {conversation_id} not found")
        if int(conv.ecosystem_id) != self.ecosystem_id:
            raise PaymentGateError(
                f"Conversation {conversation_id} belongs to "
                f"ecosystem {conv.ecosystem_id}, not {self.ecosystem_id}"
            )


# ---------------------------------------------------------------------------
# High-level dispatcher entry point
# ---------------------------------------------------------------------------


# Per-call event emitter: a hook the dispatcher / inner-gate helper
# can pass in to receive structured "the gate fired" notifications.
# The MCP dispatcher passes a callable that converts these to SSE
# payment_gate events for the streaming UI; tests inject a no-op.
PaymentEventEmitter = Callable[[Dict[str, Any]], None]


async def gate_payment_call(
    db: Session,
    *,
    ecosystem_id: int,
    agent_id: Optional[int],
    tool_name: Optional[str] = None,
    server_name: Optional[str] = None,
    output_key: Optional[str] = None,
    conversation_id: Optional[int] = None,
    user_id: Optional[int] = None,
    guest_session_id: Optional[str] = None,
    decorator_required: bool = False,
    decorator_cents: Optional[int] = None,
    decorator_currency: Optional[str] = None,
    decorator_description: Optional[str] = None,
    decorator_basis: Optional[str] = None,
    decorator_tags: Optional[List[str]] = None,
    override_cents: Optional[int] = None,
    override_currency: Optional[str] = None,
    override_description: Optional[str] = None,
    payment_metadata: Optional[Dict[str, Any]] = None,
    event_emitter: Optional[PaymentEventEmitter] = None,
) -> PaymentOutcome:
    """Single entry point the dispatcher (and inner-gate helper) calls.

    Composes :func:`resolve_payment_cost` with :class:`PaymentGateService`
    and the cascading-config policy resolution into one outcome.

    The function honors the platform's per-ecosystem configuration:

      * ``payments.enabled = False`` — gate is muted entirely; the
        call is allowed with status ``"passthrough"``. The infra is
        live but no rows are written and no events fire.
      * ``payments.placeholder_only = True`` (v1 default) — emit the
        event and write a row already-terminal as
        ``placeholder_acknowledged``. Caller is unblocked. Used for
        launch: users see what *would* have been gated without any
        payment friction.
      * ``payments.placeholder_only = False`` (Phase 2) — open a
        pending row, emit the event, long-poll until the
        ``acknowledge`` / ``cancel`` REST endpoint (or Stripe
        webhook) lands a decision.

    Args:
        db: SQLAlchemy session bound to the request.
        ecosystem_id: Tenant scope. Required.
        agent_id: Calling agent. Nullable for system flows.
        tool_name: Tool being gated, if dispatch-level.
        server_name: MCP server hosting the tool.
        output_key: Discriminator for inner-gate calls (lets the same
            tool gate multiple distinct outputs).
        conversation_id: Conversation context.
        user_id: Authenticated user, if present.
        guest_session_id: Guest session id, if no user. Exactly one
            of user_id / guest_session_id must be set.
        decorator_*: Values read from the ``@mcp_tool`` decorator
            metadata at the dispatch layer. Used as the layer-3
            fallback in :func:`resolve_payment_cost`.
        override_*: Values the caller wants to force, e.g. the
            inner-gate helper passing "charge this much for the
            output we just computed."
        payment_metadata: Arbitrary JSON metadata persisted on the
            row for admin inspection.
        event_emitter: Optional callable that receives a structured
            event dict per gate fire. The MCP dispatcher passes a
            wrapper that converts these to SSE payment_gate events.

    Returns:
        :class:`PaymentOutcome`. ``outcome.allowed`` is the verdict.
    """
    from modules.cascading_config import CascadingConfigManager

    cfg, _, _ = CascadingConfigManager(db).get_payments_config(ecosystem_id)
    if not cfg.get("enabled", True):
        return PaymentOutcome(
            allowed=True,
            status="passthrough",
            request_id=None,
            amount_cents=None,
            currency_code=None,
            basis=None,
            basis_detail=None,
            placeholder_only=False,
            decided_at_iso=None,
            reason="payments.enabled=False",
        )

    # Should we even gate? Three paths can light the gate up:
    #
    #   1. ``decorator_required`` from the @mcp_tool decorator (synced
    #      to MCPDiscoveredTool.payment_required at discovery time).
    #   2. Caller passed an explicit ``override_cents`` (the inner-gate
    #      helper knows it wants to gate this output).
    #   3. The cascading config has a per-tool / per-action entry for
    #      this name with a non-null ``cents`` field. This is the
    #      operator's escape hatch: pay-gate ANY tool by adding
    #      ``ecosystems.settings.payments.tools.<name>.cents: N`` —
    #      no code edit required. Powers testability + per-tenant
    #      monetization without touching the MCP server code.
    #
    # If none of these are present, return passthrough — no row, no
    # event, hot-path stays cheap.
    tool_cfg_entry = (cfg.get("tools") or {}).get(tool_name) if tool_name else None
    action_cfg_entry = (cfg.get("actions") or {}).get(output_key) if output_key else None
    config_has_override = (
        isinstance(tool_cfg_entry, dict)
        and tool_cfg_entry.get("cents") is not None
    ) or (
        isinstance(action_cfg_entry, dict)
        and action_cfg_entry.get("cents") is not None
    )
    should_gate = (
        bool(decorator_required)
        or override_cents is not None
        or config_has_override
    )
    if not should_gate:
        return PaymentOutcome(
            allowed=True,
            status="passthrough",
            request_id=None,
            amount_cents=None,
            currency_code=None,
            basis=None,
            basis_detail=None,
            placeholder_only=False,
            decided_at_iso=None,
            reason=None,
        )

    placeholder_only = bool(cfg.get("placeholder_only", True))
    timeout = timedelta(seconds=int(cfg.get("timeout_seconds") or 600))

    resolved = resolve_payment_cost(
        db,
        ecosystem_id=ecosystem_id,
        tool_name=tool_name,
        output_key=output_key,
        decorator_cents=decorator_cents,
        decorator_currency=decorator_currency,
        decorator_basis=decorator_basis,
        override_cents=override_cents,
        override_currency=override_currency,
        override_description=override_description,
    )
    description = (
        override_description
        or decorator_description
        or (f"Pay for {tool_name}" if tool_name else "Pay to continue")
    )

    # Default at least one identity. Some background flows hit the
    # gate with neither (e.g. a system task placeholder); accept a
    # synthetic guest id rather than rejecting.
    if user_id is None and not guest_session_id:
        guest_session_id = f"system:{uuid.uuid4().hex}"

    service = PaymentGateService(db, ecosystem_id=ecosystem_id)
    info = service.create_request(
        agent_id=agent_id,
        tool_name=tool_name,
        server_name=server_name,
        output_key=output_key,
        conversation_id=conversation_id,
        user_id=user_id,
        guest_session_id=guest_session_id,
        amount_cents=resolved.amount_cents,
        currency_code=resolved.currency_code,
        basis=resolved.basis,
        basis_detail=resolved.basis_detail,
        description=description,
        tags=list(decorator_tags or []),
        timeout=timeout,
        payment_metadata=payment_metadata,
        placeholder_only=placeholder_only,
    )

    # Emit the structured event so the streaming UI can render the
    # card. We emit *after* the row exists so the frontend can call
    # the acknowledge endpoint immediately on user click.
    if event_emitter is not None:
        try:
            event_emitter(_build_event_payload(info, placeholder_only=placeholder_only))
        except Exception as exc:
            logger.warning(
                "payment_gate event emitter raised for %s: %s",
                info.request_id, exc,
            )

    if placeholder_only:
        # Row is already terminal — short-circuit the wait.
        row = service._load_row(info.request_id)
        return service._outcome_from_row(row) if row else PaymentOutcome(
            allowed=False,
            status="errored",
            request_id=info.request_id,
            amount_cents=info.amount_cents,
            currency_code=info.currency_code,
            basis=info.basis,
            basis_detail=info.basis_detail,
            placeholder_only=True,
            decided_at_iso=info.decided_at_iso,
            reason="row vanished post-create",
        )

    return await service.await_decision(info.request_id, timeout=timeout)


def _build_event_payload(
    info: PaymentRequestInfo,
    *,
    placeholder_only: bool,
) -> Dict[str, Any]:
    """Shape the SSE ``payment_gate`` event payload.

    The streaming layer wraps this with the standard envelope
    (``conversation_id``, ``conversation_type``); the fields here are
    payment-specific. Mirrors the shape the frontend renderer expects
    in :file:`frontend/src/components/chat/PaymentGateCard.tsx`.
    """
    return {
        "type": "payment_gate",
        "request_id": info.request_id,
        "amount_cents": info.amount_cents,
        "currency_code": info.currency_code,
        "description": info.description,
        "basis": info.basis,
        "basis_detail": info.basis_detail,
        "placeholder_only": placeholder_only,
        "status": info.status,
        "tool_name": info.tool_name,
        "server_name": info.server_name,
        "output_key": info.output_key,
        "expires_at_iso": info.expires_at_iso,
        "tags": list(info.tags or []),
        "ui_resource_uri": "ui://payment/gate",
    }
