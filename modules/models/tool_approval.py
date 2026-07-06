"""Tool-approval request persistence.

Backs ``ApprovalGateService`` — the platform primitive that lets an
operator (or an approval-policy rule) grant or deny a specific tool
call before the agent's call actually runs. A row here represents one
pending or decided gate evaluation. The graph executor reads recent
decisions to know what to do; the approval UI / chat replies / agent
self-approval all write to this same table.

Why one row per call (vs in-memory queue):

- Survives process restarts. An approval pending across a worker
  reboot doesn't get lost — the row stays, polling resumes.
- Full audit trail. Every gate evaluation is queryable after the
  fact: who was asked, what they decided, why, how long it took.
- Multiple deciders. A long-running flow can have its approval gate
  fielded by different operators on different shifts; the row holds
  the canonical state.
- Tenant isolation enforced at the DB layer the same way every other
  tenant-scoped table works (RLS-compatible).

Status lifecycle:

  pending  ──approve──►  approved
     │                      │
     │   ──deny──►       denied
     │                      │
     │   ──timeout──►   timed_out
     │                      │
     │   ──error──►       errored
     │                      │
     ▼                      ▼
  (terminal — no further transitions)

Rows are never deleted on decision; closed rows stay for the audit
retention window (default 30 days for approvals — they're often
needed for compliance lookback longer than browser sessions).
"""

from __future__ import annotations

from sqlalchemy import (
    Boolean,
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


class ToolApprovalRequest(Base):
    """One row per gated tool-call evaluation.

    The dispatch helper (``modules.services.approval_gate_service.gate_tool_call``)
    creates the row, fires the notification, and polls for status to
    transition out of ``pending``. The approval UI / agent commands /
    auto-rules write the decision back to the row via
    ``ApprovalGateService.record_decision()``.
    """

    __tablename__ = "tool_approval_requests"
    __table_args__ = (
        Index("ix_tool_approval_requests_request_id", "request_id", unique=True),
        Index("ix_tool_approval_requests_ecosystem_status", "ecosystem_id", "status"),
        Index("ix_tool_approval_requests_agent_status", "agent_id", "status"),
        Index("ix_tool_approval_requests_conversation", "conversation_id"),
        Index("ix_tool_approval_requests_expires_at", "expires_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Public handle. UUIDv4 hex; opaque to callers. Indexed unique so
    # lookups by handle are O(log n).
    request_id = Column(String(64), nullable=False)

    # Multi-tenancy. Approvals are always ecosystem-scoped.
    ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Who's asking. Agent making the gated call; required.
    agent_id = Column(
        Integer,
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Where the gate fired. Conversation row the agent was running in
    # when the gate triggered. Nullable because some agent activities
    # (scheduled jobs, background workflows) don't carry a
    # conversation_id.
    conversation_id = Column(
        Integer,
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
    )

    # The tool being gated. Identified by its declared MCP name (e.g.
    # ``"publish_post"``) plus the server name (``"social-mcp-server"``).
    # Two columns instead of one combined name because the framework
    # already keeps them separate everywhere else; combining here would
    # only make routing-decision queries awkward.
    tool_name = Column(String(255), nullable=False)
    server_name = Column(String(255), nullable=True)

    # Tool arguments at the moment of the call. JSONB so admin UIs can
    # render structured diffs. The service may redact sensitive fields
    # (passwords, tokens) before persistence; downstream renderers
    # should treat any "[REDACTED]" sentinel as opaque.
    tool_args = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))

    # Human-readable framing of the gate. From the decorator's
    # ``approval_context`` argument or a service-default. Shown verbatim
    # to the approver. Keep concise — "Publish to substack.com on
    # behalf of agent@example.org" — not a full LLM prompt.
    approval_context = Column(Text, nullable=True)

    # Lifecycle.
    status = Column(String(16), nullable=False, server_default="pending")

    # Who/what decided, when, and why.
    approver_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Distinguishes UI-button vs chat-reply vs auto-rule. Lets the
    # audit query "show me all manual approvals" or "show me all
    # auto-approved by policy" run as a single column filter.
    decision_source = Column(String(32), nullable=True)
    decision_reason = Column(Text, nullable=True)

    # Timing fields. ``decided_at`` is set on any terminal transition.
    requested_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    decided_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)

    # If the platform sent a notification to surface the request,
    # the notification id is stored here so the audit UI can link back
    # to it ("notification 1234 → approval 5678").
    notification_id = Column(String(128), nullable=True)

    # Tags for filterable lookups (audit dashboards). Free-form JSON
    # array of strings. Common tags: "browser", "publish", "email_send",
    # "destructive". Set by the decorator's ``approval_tags`` arg.
    tags = Column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))

    # Updated_at for change-tracking.
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    class Config:
        from_attributes = True
