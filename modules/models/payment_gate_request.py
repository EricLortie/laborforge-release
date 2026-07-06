"""Payment-gate request persistence.

Backs ``PaymentGateService`` — the platform primitive that lets an
agent (or the MCP tool dispatcher) interrupt execution at a publicly-
visible step and require payment (or a placeholder acknowledgement)
before proceeding.

The shape parallels :class:`ToolApprovalRequest` on purpose: payment
is a structural twin of approval — gate, audit, decide, resume. The
two systems run side-by-side (payment gate first, approval gate second
in the dispatcher) so a paid action can still require operator review.

Status lifecycle:

  pending  ──pay──►            paid
     │                          │
     │   ──ack──►   placeholder_acknowledged
     │                          │
     │   ──cancel──►          cancelled
     │                          │
     │   ──timeout──►         expired
     │                          │
     │   ──error──►            errored
     │                          │
     ▼                          ▼
  (terminal — no further transitions)

``placeholder_acknowledged`` is the launch-mode terminal state: when
``payments.placeholder_only=True`` (platform default for v1), the
gate emits a "this action would have cost X based on Y" card and the
user clicks Continue. The row records that the user saw and
acknowledged the would-be charge; nothing was actually charged.

Why a separate table from ``tool_approval_requests``:

- Different lifecycle (paid/placeholder/cancelled vs approved/denied).
- Different audit retention (payments are financial records;
  approvals are operator decisions).
- Different decision sources (Stripe webhook, guest acknowledgement,
  signed-in user, vs operator UI / chat reply).
- Different visibility (a tenant operator should be able to inspect
  every payment in their ecosystem without seeing approval-row
  PII like sensitive tool args).

Rows are never deleted on decision; closed rows stay for the audit
retention window (longer for paid rows than placeholder ones — set
in :class:`PaymentGateService`).
"""

from __future__ import annotations

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from modules.models.base import Base


class PaymentGateRequest(Base):
    """One row per gated payment evaluation.

    Created at gate-fire time by ``PaymentGateService.create_request``,
    awaited via long-poll on the row's status, decided by:
      - the placeholder-acknowledge REST endpoint (placeholder mode),
      - the Stripe webhook (real payment, Phase 2),
      - the cancel REST endpoint (user backed out),
      - the timeout sweep task (no decision in window).
    """

    __tablename__ = "payment_gate_requests"
    __table_args__ = (
        Index("ix_payment_gate_requests_request_id", "request_id", unique=True),
        Index(
            "ix_payment_gate_requests_ecosystem_status", "ecosystem_id", "status"
        ),
        Index("ix_payment_gate_requests_agent_status", "agent_id", "status"),
        Index("ix_payment_gate_requests_conversation", "conversation_id"),
        Index("ix_payment_gate_requests_user", "user_id"),
        Index("ix_payment_gate_requests_guest", "guest_session_id"),
        Index("ix_payment_gate_requests_expires_at", "expires_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Public handle. UUIDv4 hex; opaque to callers. Surfaced in the
    # SSE ``payment_gate`` event payload so the frontend can call
    # ``POST /api/payment-gates/{request_id}/acknowledge``.
    request_id = Column(String(64), nullable=False)

    # Multi-tenancy. Payments are always ecosystem-scoped.
    ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Who's asking. Nullable because some background flows (cron jobs,
    # system tasks) can render a placeholder pay-gate without an
    # explicit agent context. Real agent-driven gates set this.
    agent_id = Column(
        Integer,
        ForeignKey("agents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Where the gate fired.
    conversation_id = Column(
        Integer,
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Whose money. Exactly one of (user_id, guest_session_id) is set
    # at the time the gate fires. For authed users we record the
    # user id; for anonymous/public flows we record the guest session
    # id (matches the GuestSession cookie). On signup mid-flow,
    # ``GuestAccountLinker`` transfers ownership: user_id is set and
    # guest_session_id is cleared.
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    guest_session_id = Column(String(128), nullable=True)

    # The thing being gated. ``tool_name`` is the MCP tool name when
    # the gate is dispatch-level (parallel to ToolApprovalRequest);
    # for inner-gate calls a tool may set a more specific
    # ``output_key`` to differentiate previews of the same tool
    # ("preview" vs "full_report").
    tool_name = Column(String(255), nullable=True)
    server_name = Column(String(255), nullable=True)
    output_key = Column(String(255), nullable=True)

    # Human-readable description shown verbatim on the pay card.
    # Mirrors the decorator's ``payment_description`` arg or whatever
    # the inner-gate helper passed.
    description = Column(Text, nullable=True)

    # Monetary amount. Cents-and-currency-code per request: keeps
    # multi-currency a Phase-2 turn-on rather than a Phase-2 migration.
    amount_cents = Column(Integer, nullable=False)
    currency_code = Column(String(8), nullable=False, server_default="usd")

    # Resolution provenance — "based on Y" surfaced in the placeholder
    # card. ``basis`` is one of: tool_cost, llm_cost, flat, dynamic,
    # decorator_default. ``basis_detail`` is a free-text human label
    # ("ecosystem override $0.05 → +20% markup", "OpenRouter actual
    # spend on gpt-4o").
    basis = Column(String(32), nullable=False, server_default="flat")
    basis_detail = Column(Text, nullable=True)

    # Lifecycle.
    # pending|paid|placeholder_acknowledged|cancelled|expired|errored
    status = Column(String(32), nullable=False, server_default="pending")

    # Decision metadata.
    decision_source = Column(String(32), nullable=True)
    decision_reason = Column(Text, nullable=True)

    # Real-payment hooks (Phase 2 — columns are here so we don't have
    # to migrate again to wire Stripe up). Populated by webhook
    # handler when status transitions to ``paid``.
    payment_provider = Column(String(32), nullable=True)
    payment_provider_reference = Column(String(255), nullable=True)
    payment_received_cents = Column(Integer, nullable=True)

    # Timing fields. ``decided_at`` is set on any terminal transition.
    requested_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    decided_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)

    # Free-form audit tags (matches ToolApprovalRequest.tags shape).
    # Common tags: "output", "action", "preview", "tenant:hipster",
    # "tool:generate_image".
    tags = Column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))

    # Resolver bookkeeping the dispatcher fills in at create time.
    # Shapes parallel ToolApprovalRequest.tool_args — useful for an
    # admin diff view of "what would have been charged for this call".
    payment_metadata = Column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )

    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    class Config:
        from_attributes = True


# Terminal states a row can land in. Service-layer guards against
# decisions on terminal rows by checking against this set.
PAYMENT_GATE_TERMINAL_STATES = frozenset({
    "paid",
    "placeholder_acknowledged",
    "cancelled",
    "expired",
    "errored",
})

# States considered "allowed" by the dispatcher — the call proceeds.
# ``placeholder_acknowledged`` is the v1 launch-mode allow case;
# ``paid`` is the real-money case once Phase 2 wires Stripe up.
PAYMENT_GATE_ALLOWED_STATES = frozenset({
    "paid",
    "placeholder_acknowledged",
})
