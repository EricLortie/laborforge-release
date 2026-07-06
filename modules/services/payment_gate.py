"""Payment-gate dispatch helpers — sibling to ``approval_gate.py``.

Two entry points:

- :func:`gate_tool_call` — the dispatch-level wrapper. Reads
  ``_mcp_payment_*`` metadata off a decorated tool callable and runs
  the gate before the tool body executes. Mirrors the approval-gate's
  dispatch helper.
- :func:`gate_payment_for_tool` — the **opt-in inner gate**. Lets a
  tool's own body fire the gate mid-execution (after rendering a
  preview, say) by passing the tool's ``MCPContext`` plus the
  amount/basis the tool wants to charge. The tool then includes the
  returned summary in its result so the user sees the card alongside
  the preview.

The two paths share the underlying :class:`PaymentGateService` —
they only differ in *who* makes the resolve-cost-and-fire decision:
the dispatcher (acting on decorator metadata) vs the tool itself
(passing in dynamic values).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.services.payment_gate_service import (
    PaymentEventEmitter,
    PaymentGateError,
    PaymentOutcome,
    gate_payment_call,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Dispatch-level: read decorator metadata, gate the call before tool runs.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ToolPaymentMetadata:
    """Subset of ``@mcp_tool`` metadata the pay-gate needs.

    Mirrors :class:`ToolMetadata` in ``approval_gate.py`` — defined as
    its own dataclass so tests can construct fixtures without the
    whole decorator stack, and so future field additions don't ripple
    through every call site.
    """

    tool_name: str
    server_name: Optional[str] = None
    payment_required: bool = False
    payment_cents: Optional[int] = None
    payment_currency: Optional[str] = None
    payment_description: Optional[str] = None
    payment_basis: Optional[str] = None
    payment_tags: Optional[List[str]] = None


def extract_payment_metadata(
    tool_callable: Callable,
    *,
    server_name: Optional[str] = None,
) -> ToolPaymentMetadata:
    """Read decorator-stamped pay-gate metadata off a tool callable.

    Tolerates undecorated callables (returns defaults) so the gate can
    be safely called on any tool without prior knowledge of whether
    it's flagged.
    """
    return ToolPaymentMetadata(
        tool_name=(
            getattr(tool_callable, "_mcp_name", None)
            or getattr(tool_callable, "__name__", "unknown_tool")
        ),
        server_name=server_name,
        payment_required=bool(
            getattr(tool_callable, "_mcp_payment_required", False)
        ),
        payment_cents=getattr(tool_callable, "_mcp_payment_cents", None),
        payment_currency=getattr(tool_callable, "_mcp_payment_currency", None),
        payment_description=getattr(
            tool_callable, "_mcp_payment_description", None
        ),
        payment_basis=getattr(tool_callable, "_mcp_payment_basis", None),
        payment_tags=list(
            getattr(tool_callable, "_mcp_payment_tags", None) or []
        ),
    )


def _passthrough_outcome() -> PaymentOutcome:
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


async def gate_tool_call(
    *,
    db: Session,
    ecosystem_id: int,
    agent_id: Optional[int],
    tool_callable: Callable,
    server_name: Optional[str] = None,
    conversation_id: Optional[int] = None,
    user_id: Optional[int] = None,
    guest_session_id: Optional[str] = None,
    event_emitter: Optional[PaymentEventEmitter] = None,
    payment_metadata: Optional[Dict[str, Any]] = None,
) -> PaymentOutcome:
    """Evaluate the pay-gate for a single tool call (dispatch level).

    Tools NOT flagged with ``payment_required=True`` return the
    passthrough outcome immediately, with zero DB writes and zero
    events. This is the hot path and must stay cheap.
    """
    metadata = extract_payment_metadata(tool_callable, server_name=server_name)

    # Note: previously we short-circuited here when
    # ``payment_required=False``. Keep going instead — the
    # cascading-config force-gate path inside ``gate_payment_call``
    # may still want to fire on a not-decorated tool (operator
    # added an entry to ``payments.tools.<name>``). The underlying
    # function returns a passthrough outcome if no path triggers.

    try:
        return await gate_payment_call(
            db,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            tool_name=metadata.tool_name,
            server_name=metadata.server_name,
            conversation_id=conversation_id,
            user_id=user_id,
            guest_session_id=guest_session_id,
            decorator_required=metadata.payment_required,
            decorator_cents=metadata.payment_cents,
            decorator_currency=metadata.payment_currency,
            decorator_description=metadata.payment_description,
            decorator_basis=metadata.payment_basis,
            decorator_tags=metadata.payment_tags,
            payment_metadata=payment_metadata,
            event_emitter=event_emitter,
        )
    except PaymentGateError as e:
        logger.warning(
            "Pay-gate failed to fire for %s: %s",
            metadata.tool_name, e,
        )
        return PaymentOutcome(
            allowed=False,
            status="errored",
            request_id=None,
            amount_cents=None,
            currency_code=None,
            basis=None,
            basis_detail=None,
            placeholder_only=False,
            decided_at_iso=None,
            reason=str(e),
        )
    except Exception as e:
        logger.exception(
            "Unexpected error in pay-gate for %s",
            metadata.tool_name,
        )
        return PaymentOutcome(
            allowed=False,
            status="errored",
            request_id=None,
            amount_cents=None,
            currency_code=None,
            basis=None,
            basis_detail=None,
            placeholder_only=False,
            decided_at_iso=None,
            reason=f"pay-gate failed to open: {e}",
        )


# ---------------------------------------------------------------------------
# Inner gate: tool author calls this from inside the tool body.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class InnerGateSummary:
    """Compact summary the inner-gate helper returns to tool authors.

    Designed to be drop-in mergable into a tool's return dict, plus a
    ``ui_payload()`` method that renders the gate card inline via the
    existing ``_meta.ui`` channel (no SSE needed for the inner path —
    the tool's result carries the card).
    """

    allowed: bool
    status: str
    request_id: Optional[str]
    amount_cents: Optional[int]
    currency_code: Optional[str]
    basis: Optional[str]
    basis_detail: Optional[str]
    placeholder_only: bool
    description: Optional[str]
    decided_at_iso: Optional[str]
    reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Plain-data view — drop into a tool's structured result."""
        return {
            "allowed": self.allowed,
            "status": self.status,
            "request_id": self.request_id,
            "amount_cents": self.amount_cents,
            "currency_code": self.currency_code,
            "basis": self.basis,
            "basis_detail": self.basis_detail,
            "placeholder_only": self.placeholder_only,
            "description": self.description,
            "decided_at_iso": self.decided_at_iso,
            "reason": self.reason,
        }

    def ui_payload(self) -> Dict[str, Any]:
        """``_meta.ui`` envelope the framework's UIResourceRenderer
        unpacks. The frontend resolves ``ui://payment/gate`` against
        the ecosystem_ui MCP server, which serves the platform-default
        HTML with the gate data passed via URL params (the helper
        appends them when emitting the SSE event in the dispatch path;
        the inner-gate path doesn't have the SSE channel so the
        renderer falls back to dereferencing the resource).

        For Phase 1 placeholder mode, prefer ``to_dict()`` (the
        frontend's MessageRenderer can render the placeholder card
        natively from the structured data without a UI resource fetch
        round-trip).
        """
        return {
            "ui": {
                "resourceUri": "ui://payment/gate",
                "metadata": self.to_dict(),
            }
        }


async def gate_payment_for_tool(
    *,
    ctx: Any,
    amount_cents: int,
    description: Optional[str] = None,
    currency: Optional[str] = None,
    basis: str = "dynamic",
    basis_detail: Optional[str] = None,
    output_key: Optional[str] = None,
    tool_name: Optional[str] = None,
    server_name: Optional[str] = None,
    tags: Optional[List[str]] = None,
    payment_metadata: Optional[Dict[str, Any]] = None,
    db: Optional[Session] = None,
) -> InnerGateSummary:
    """Opt-in inner pay-gate for tool authors.

    Use when a tool wants to render a preview before gating the full
    output, or when the tool has dynamic cost information (LLM tokens
    just consumed, image generation size selected, etc.) the
    dispatch-level decorator can't know in advance.

    Args:
        ctx: The tool's ``MCPContext`` — provides ecosystem_id,
            agent_id, user_id, conversation_id.
        amount_cents: How much to charge. The cost resolver still
            applies (markup, min/max bounds, currency normalization)
            but this value is the primary signal.
        description: Free-text description shown verbatim on the card.
        currency: ISO 4217 lowercase. Defaults to the ecosystem
            payments.default_currency.
        basis: Provenance label. Common values: ``"dynamic"``,
            ``"llm_cost"``, ``"tool_cost"``.
        basis_detail: Free-form provenance detail.
        output_key: Discriminator when the same tool can render
            multiple distinct paid outputs (preview vs full, summary
            vs deep-report).
        tool_name: When called from a non-decorated entry point. If
            None, falls back to ``ctx`` context.
        server_name: MCP server name for audit.
        tags: Free-form audit tags.
        payment_metadata: Arbitrary metadata on the row.
        db: Optional DB session override. Defaults to a fresh
            ``SessionLocal``. Mostly used by tests.

    Returns:
        :class:`InnerGateSummary` — the tool author drops the
        ``to_dict()`` or ``ui_payload()`` projection into its return
        structure.
    """
    from modules.database import SessionLocal

    ecosystem_id = getattr(ctx, "ecosystem_id", None)
    if not ecosystem_id:
        return InnerGateSummary(
            allowed=False,
            status="errored",
            request_id=None,
            amount_cents=None,
            currency_code=None,
            basis=None,
            basis_detail=None,
            placeholder_only=False,
            description=description,
            decided_at_iso=None,
            reason="MCPContext has no ecosystem_id — cannot gate",
        )

    agent_id = getattr(ctx, "agent_id", None)
    user_id = getattr(ctx, "user_id", None)
    conversation_id = getattr(ctx, "conversation_id", None)
    guest_session_id = (
        getattr(ctx, "guest_session_id", None)
        or (getattr(ctx, "raw_headers", {}) or {}).get("x-guest-session-id")
    )

    close_db = False
    if db is None:
        db = SessionLocal()
        close_db = True
    try:
        outcome = await gate_payment_call(
            db,
            ecosystem_id=int(ecosystem_id),
            agent_id=int(agent_id) if agent_id else None,
            tool_name=tool_name,
            server_name=server_name,
            output_key=output_key,
            conversation_id=int(conversation_id) if conversation_id else None,
            user_id=int(user_id) if user_id else None,
            guest_session_id=guest_session_id,
            override_cents=int(amount_cents),
            override_currency=currency,
            override_description=description,
            decorator_basis=basis,
            decorator_tags=tags,
            payment_metadata=payment_metadata,
            # Inner-gate emits no SSE event from the tool process —
            # the tool's result is expected to carry the card via
            # ``ui_payload()`` / ``to_dict()``. Dispatch-level callers
            # are the ones that hook an event_emitter.
            event_emitter=None,
        )
    finally:
        if close_db:
            db.close()

    return InnerGateSummary(
        allowed=outcome.allowed,
        status=outcome.status,
        request_id=outcome.request_id,
        amount_cents=outcome.amount_cents,
        currency_code=outcome.currency_code,
        basis=outcome.basis or basis,
        basis_detail=outcome.basis_detail or basis_detail,
        placeholder_only=outcome.placeholder_only,
        description=description,
        decided_at_iso=outcome.decided_at_iso,
        reason=outcome.reason,
    )
