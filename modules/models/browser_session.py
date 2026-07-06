"""Browser session persistence.

Backs ``BrowserSessionService`` and the optional ``session_id`` parameter
on the browser MCP's tool surface. A ``BrowserSession`` row is a *logical
handle* the platform keeps around so multi-step browser flows (login →
publish, sign-up → verify, etc.) can carry state across tool calls.

The actual browser state (cookies, localStorage, viewport, current URL)
lives in whichever backend the session was opened against:

- Browserbase: the row's ``backend_session_id`` is the Browserbase
  session id; subsequent tool calls pass that through to the
  ``browserbase_*`` MCP tools.
- Playwright (local): ``backend_session_id`` may be a user-data-dir
  hash or ``None`` if persistent sessions aren't enabled. In the latter
  case, the row is bookkeeping only — useful for audit and lifecycle
  tracking, but doesn't actually carry browser state across calls.
- Future backends (remote Chrome instances, custom drivers): same
  pattern. The ``backend`` column distinguishes; ``backend_session_id``
  identifies.

Why a row at all if some backends can't use it: the lifecycle and
auditability are the same regardless of backend. An operator looking
at "what browser sessions does my ecosystem have open" gets the same
answer for Playwright as Browserbase. The persistence question
("does this session actually retain cookies") is orthogonal and lives
in the backend's own implementation.

Tenant isolation: every row carries ``ecosystem_id`` and lifecycle
operations enforce it (cross-ecosystem access raises). Optional
``agent_id`` and ``conversation_id`` attribution makes per-agent +
per-conversation session ownership queries cheap.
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


class BrowserSession(Base):
    """Logical browser session — a handle the platform keeps for
    multi-step browser flows.

    Lifecycle states (``status``):

    - ``active``: created and considered usable. Default on insert.
    - ``closed``: cleanly closed by the agent (``browser_close_session``)
      or by a TTL sweep. Reads still allowed for audit; writes refused.
    - ``expired``: ``expires_at`` passed without a touch. Same as closed
      for read purposes; the status distinction lets ops dashboards
      differentiate "deliberately closed" from "TTL'd out."
    - ``failed``: backend reported a fatal error. ``last_error``
      carries the message.

    Sessions are not deleted on close — the rows stay around for audit
    + analytics (cost attribution, session-length stats). A background
    cleanup task purges rows past ``retention_window`` after closure.
    """

    __tablename__ = "browser_sessions"
    __table_args__ = (
        Index("ix_browser_sessions_session_id", "session_id", unique=True),
        Index("ix_browser_sessions_ecosystem_status", "ecosystem_id", "status"),
        Index("ix_browser_sessions_agent_status", "agent_id", "status"),
        Index("ix_browser_sessions_expires_at", "expires_at"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Public session handle. Opaque to callers; UUIDv4 in the default
    # service path. Indexed-unique so lookups by handle are O(log n).
    session_id = Column(String(64), nullable=False)

    # Multi-tenancy. Sessions are ecosystem-scoped; cross-ecosystem
    # use is rejected at the service layer.
    ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Optional attribution. ``agent_id`` lets per-agent dashboards
    # show "Eric has 1 active browser session." ``conversation_id``
    # ties the session to the conversation it was opened in, useful
    # for per-task lifecycle management.
    agent_id = Column(
        Integer,
        ForeignKey("agents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    conversation_id = Column(
        Integer,
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Which backend opened this session. Strings (not an enum) so
    # adding a future backend doesn't need a migration; the service
    # layer validates against its known-backends set.
    backend = Column(String(32), nullable=False)

    # Backend-specific session identifier (Browserbase session id,
    # Playwright user-data-dir hash, remote-Chrome instance id, etc.).
    # Can be NULL when a backend has no persistent-session concept
    # (vanilla Playwright sandbox): the row still tracks lifecycle,
    # but tool calls won't be able to carry browser state.
    backend_session_id = Column(String(512), nullable=True)

    # Lifecycle state. See class docstring for values.
    status = Column(String(16), nullable=False, default="active")

    # Free-form session state — current URL, cookie snapshot summary,
    # whatever the service / backend wants to remember. Should be
    # small (<10 KB) since this is read on every tool call that
    # threads the session.
    state = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))

    # Last error message if status moved to ``failed``. Plaintext so
    # operators can read it directly.
    last_error = Column(Text, nullable=True)

    # Timestamps.
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    last_used_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    # TTL — set at creation; the cleanup sweep moves status→expired
    # when this passes.
    expires_at = Column(DateTime(timezone=True), nullable=True)
    # Set when status moves to closed/expired/failed. Lifecycle
    # transition timestamp, distinct from updated_at.
    closed_at = Column(DateTime(timezone=True), nullable=True)

    class Config:
        from_attributes = True
