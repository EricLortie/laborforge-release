"""Approval-gate dispatch helper.

The bridge between the MCP tool decorator's metadata (``_mcp_approval_required``)
and ``ApprovalGateService`` (which does the actual request + decision plumbing).

The dispatcher (today, eventually inside ``graph_executor.py``) calls
``gate_tool_call(...)`` immediately before invoking a tool's
implementation. The helper:

- Looks at the tool's decorator metadata.
- If ``_mcp_approval_required`` is False, returns a passthrough
  outcome (zero overhead, no DB write, no notification).
- If True, opens an approval request via the service, awaits the
  decision, and returns the outcome.

Why this lives in its own module (not inside ApprovalGateService):

- Keeps the service shape clean — service does data ops; this helper
  does the dispatcher integration.
- Lets the helper evolve (different surfaces for graph_executor vs
  ad-hoc tools vs background workflows) without bloating the service.
- Easier to test the metadata-reading branch independently of the
  request-creation branch.

Out of scope (separate PRs):

- The graph-executor wiring that calls this. We ship the helper so
  the wiring is a small mechanical change later.
- Auto-approval policy rules (read scope, recent-approval cache,
  per-tenant bypass for low-risk tools).
- REST API endpoint for the approval UI to land decisions.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.services.approval_gate_service import (
    DEFAULT_APPROVAL_TIMEOUT,
    ApprovalGateError,
    ApprovalGateService,
    ApprovalOutcome,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ToolMetadata:
    """Subset of ``@mcp_tool`` metadata the gate needs.

    Defined as its own dataclass rather than reading attributes off the
    callable directly so tests can construct fixtures without setting
    up the whole decorator stack, and so future metadata additions
    (read scope, recent-call cache key, etc.) don't ripple through
    every call site.
    """

    tool_name: str
    server_name: Optional[str] = None
    approval_required: bool = False
    approval_context: Optional[str] = None
    approval_tags: Optional[List[str]] = None


def extract_tool_metadata(
    tool_callable: Callable,
    *,
    server_name: Optional[str] = None,
) -> ToolMetadata:
    """Read decorator-stamped metadata off a tool callable.

    Tolerates callables that weren't decorated (returns defaults) so
    the gate can be safely called on any tool without prior knowledge
    of whether it's flagged. Missing-attribute defaults match the
    decorator's defaults (``False`` for ``approval_required``,
    ``None`` for context, ``[]`` for tags).
    """
    return ToolMetadata(
        tool_name=getattr(tool_callable, "_mcp_name", None)
            or getattr(tool_callable, "__name__", "unknown_tool"),
        server_name=server_name,
        approval_required=bool(getattr(tool_callable, "_mcp_approval_required", False)),
        approval_context=getattr(tool_callable, "_mcp_approval_context", None),
        approval_tags=list(getattr(tool_callable, "_mcp_approval_tags", []) or []),
    )


def _passthrough_outcome() -> ApprovalOutcome:
    """The 'no gate needed' outcome — short-circuits the dispatcher
    with a cheap allowed verdict and no DB write."""
    return ApprovalOutcome(
        allowed=True,
        status="passthrough",
        request_id=None,
        reason=None,
        approver_user_id=None,
        decided_at_iso=None,
    )


async def gate_tool_call(
    *,
    db: Session,
    ecosystem_id: int,
    agent_id: int,
    tool_callable: Callable,
    tool_args: Dict[str, Any],
    server_name: Optional[str] = None,
    conversation_id: Optional[int] = None,
    timeout: Optional[timedelta] = None,
    redactor: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
    service: Optional[ApprovalGateService] = None,
) -> ApprovalOutcome:
    """Evaluate the approval gate for a single tool call.

    Args:
        db: Active DB session. The helper opens an approval row in
            this session; the await-loop re-opens fresh sessions per
            poll (inside the service).
        ecosystem_id: Tenant context. Required.
        agent_id: The agent making the call. Required.
        tool_callable: The decorated method that will be invoked.
            Metadata is read off it via ``extract_tool_metadata``.
        tool_args: Arguments that will be passed to the tool. Passed
            into the audit row so reviewers can see exactly what
            would have happened. Pre-redact sensitive fields before
            calling, OR pass a ``redactor`` callable.
        server_name: MCP server hosting the tool. Recorded for audit.
        conversation_id: Conversation context — surfaces in the
            approval UI so reviewers see where the gate fired.
        timeout: Override the row's default expires_at window.
        redactor: Optional callable that returns a redacted view of
            ``tool_args`` for persistence. The original args are NOT
            mutated. Use when arguments contain secrets that must
            not land in the audit row.
        service: Override for the ApprovalGateService instance —
            primarily for tests. Production calls leave this None.

    Returns:
        ``ApprovalOutcome``. ``allowed=True`` → dispatcher proceeds.
        ``allowed=False`` → dispatcher returns
        ``outcome.as_error_response(tool_name=...)`` to the caller.

    Notes:
        - Tools NOT flagged with ``approval_required=True`` return the
          passthrough outcome immediately, with zero DB writes and
          zero notifications. This is the hot-path and must stay cheap.
        - Tools flagged but for which the gate fails to open (DB error,
          missing agent, etc.) return an ``errored`` outcome — the
          dispatcher should refuse the call rather than fall through
          to "no gate, proceed."
    """
    metadata = extract_tool_metadata(tool_callable, server_name=server_name)

    if not metadata.approval_required:
        return _passthrough_outcome()

    # The tool is flagged. From here on, every error path returns
    # an "errored" outcome with allowed=False so the dispatcher
    # fails closed.
    try:
        gate = service or ApprovalGateService(db, ecosystem_id=ecosystem_id)
        persisted_args = redactor(tool_args) if redactor else dict(tool_args)
        request = gate.create_request(
            agent_id=agent_id,
            tool_name=metadata.tool_name,
            server_name=metadata.server_name,
            tool_args=persisted_args,
            approval_context=metadata.approval_context,
            conversation_id=conversation_id,
            timeout=timeout,
            tags=metadata.approval_tags,
        )
    except ApprovalGateError as e:
        logger.warning("Failed to open approval request for %s: %s", metadata.tool_name, e)
        return ApprovalOutcome(
            allowed=False, status="errored",
            request_id=None, reason=str(e),
            approver_user_id=None, decided_at_iso=None,
        )
    except Exception as e:
        # Unexpected — log loudly but still fail closed.
        logger.exception("Unexpected error opening approval request for %s", metadata.tool_name)
        return ApprovalOutcome(
            allowed=False, status="errored",
            request_id=None,
            reason=f"approval gate failed to open: {e}",
            approver_user_id=None, decided_at_iso=None,
        )

    try:
        outcome = await gate.await_decision(request.request_id, timeout=timeout)
    except Exception as e:
        logger.exception("Approval gate await raised for %s", request.request_id)
        return ApprovalOutcome(
            allowed=False, status="errored",
            request_id=request.request_id,
            reason=f"approval gate await failed: {e}",
            approver_user_id=None, decided_at_iso=None,
        )

    return outcome
