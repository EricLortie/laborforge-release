"""Browser session lifecycle management.

Owns ``BrowserSession`` rows. Browser MCP tools that thread a session
across calls go through this service to create / look up / touch /
close sessions. Tenant isolation is enforced at every operation —
every call requires an ``ecosystem_id`` and rows from other ecosystems
are invisible.

Design constraints:

- **Stateless service.** The service holds no in-memory cache; every
  call hits the DB. The MCP framework re-instantiates services on
  every tool invocation, so any in-process cache would be useless
  AND would drift from the DB as a source of truth. If a cache is
  ever needed it goes through the shared credential-cache-style
  Redis layer, not in-process state.
- **Lifecycle is explicit.** Sessions don't auto-expire on access;
  expiry happens via the ``expires_at`` column and the cleanup sweep.
  Calls to ``get_session`` on an expired row return None and
  optionally flip the status (``mark_expired_on_read=True``), but
  they don't lazy-delete — the row stays for audit.
- **Backend-agnostic.** The service knows about ``backend`` /
  ``backend_session_id`` as opaque strings; it doesn't talk to
  Playwright or Browserbase directly. That's the MCP tool's job.
- **Cross-ecosystem isolation enforced.** Even an admin asking for
  a session row must specify the ecosystem; the service won't let
  a tenant peek into another tenant's sessions.

Adding a new backend: pass a different ``backend`` string at
``create_session`` time. No service change required.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import Agent, BrowserSession, Conversation

logger = logging.getLogger(__name__)


# Default session TTL. Tunable per-call; this is the value used when
# the caller doesn't specify one. Two hours is the operational sweet
# spot — long enough for multi-step flows (sign up → confirm email →
# complete profile), short enough that abandoned sessions don't pile
# up forever.
DEFAULT_SESSION_TTL = timedelta(hours=2)

# How long to keep closed/expired/failed rows around for audit before
# the cleanup sweep can purge them. Decoupled from TTL: a session
# closed 5 minutes ago is still useful for "what just happened?"
# audit queries.
DEFAULT_AUDIT_RETENTION = timedelta(days=7)


class BrowserSessionError(RuntimeError):
    """Base class for browser-session lifecycle errors."""


class BrowserSessionNotFound(BrowserSessionError):
    """No active session matches the given ``session_id`` + ecosystem."""


class BrowserSessionWrongEcosystem(BrowserSessionError):
    """Session exists but in a different ecosystem — tenant isolation rejected the lookup."""


@dataclass
class BrowserSessionInfo:
    """Plain-data view of a browser session.

    Returned by service operations so callers can serialize without
    touching ORM rows. Same pattern as ``AgentInboxInfo``.
    """

    session_id: str
    ecosystem_id: int
    backend: str
    backend_session_id: Optional[str]
    status: str
    state: Dict[str, Any]
    agent_id: Optional[int]
    conversation_id: Optional[int]
    created_at: Optional[str]  # ISO-8601
    updated_at: Optional[str]
    last_used_at: Optional[str]
    expires_at: Optional[str]
    closed_at: Optional[str]
    last_error: Optional[str]

    @classmethod
    def from_row(cls, row: BrowserSession) -> "BrowserSessionInfo":
        return cls(
            session_id=row.session_id,
            ecosystem_id=int(row.ecosystem_id),
            backend=row.backend,
            backend_session_id=row.backend_session_id,
            status=row.status,
            state=dict(row.state or {}),
            agent_id=int(row.agent_id) if row.agent_id else None,
            conversation_id=int(row.conversation_id) if row.conversation_id else None,
            created_at=row.created_at.isoformat() if row.created_at else None,
            updated_at=row.updated_at.isoformat() if row.updated_at else None,
            last_used_at=row.last_used_at.isoformat() if row.last_used_at else None,
            expires_at=row.expires_at.isoformat() if row.expires_at else None,
            closed_at=row.closed_at.isoformat() if row.closed_at else None,
            last_error=row.last_error,
        )


class BrowserSessionService:
    """Create / look up / touch / close browser sessions.

    Usage::

        svc = BrowserSessionService(db, ecosystem_id=42)
        info = svc.create_session(backend="browserbase", agent_id=10)
        # ... agent uses session_id across multiple tool calls ...
        svc.touch_session(info.session_id, state_updates={"current_url": "https://..."})
        # ... when done ...
        svc.close_session(info.session_id)
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = int(ecosystem_id)

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------
    def create_session(
        self,
        *,
        backend: str,
        backend_session_id: Optional[str] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        ttl: Optional[timedelta] = None,
        initial_state: Optional[Dict[str, Any]] = None,
    ) -> BrowserSessionInfo:
        """Create a new active session row and return its info.

        Args:
            backend: Backend name (e.g. ``"browserbase"``, ``"playwright"``).
                Free-form string; the service doesn't validate against
                a closed enum so future backends drop in without code
                changes.
            backend_session_id: Upstream session handle, if the backend
                has one. ``None`` is fine for backends with no
                persistent-session concept.
            agent_id: Optional attribution. Validated to belong to this
                ecosystem if provided.
            conversation_id: Same.
            ttl: How long the session is considered active. Defaults
                to ``DEFAULT_SESSION_TTL`` (2 hours).
            initial_state: Free-form state blob (current URL, etc).

        Returns:
            ``BrowserSessionInfo`` for the new row.
        """
        if not backend or not backend.strip():
            raise BrowserSessionError("backend is required")

        if agent_id is not None:
            self._verify_agent_in_ecosystem(agent_id)
        if conversation_id is not None:
            self._verify_conversation_in_ecosystem(conversation_id)

        now = datetime.now(timezone.utc)
        expires_at = now + (ttl or DEFAULT_SESSION_TTL)
        session_id = uuid.uuid4().hex

        row = BrowserSession(
            session_id=session_id,
            ecosystem_id=self.ecosystem_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            backend=backend.strip(),
            backend_session_id=backend_session_id,
            status="active",
            state=dict(initial_state or {}),
            last_used_at=now,
            expires_at=expires_at,
        )
        self.db.add(row)
        self.db.flush()
        self.db.commit()

        logger.info(
            "Opened browser session %s on backend=%s for ecosystem=%d (agent=%s, conversation=%s)",
            session_id, backend, self.ecosystem_id, agent_id, conversation_id,
        )
        return BrowserSessionInfo.from_row(row)

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------
    def get_session(
        self,
        session_id: str,
        *,
        include_inactive: bool = False,
        mark_expired_on_read: bool = True,
    ) -> Optional[BrowserSessionInfo]:
        """Look up a session by handle.

        Args:
            session_id: The opaque session handle.
            include_inactive: If False (default), returns None for any
                row whose status isn't ``active``. If True, returns the
                row regardless — useful for audit / lifecycle UIs.
            mark_expired_on_read: If True, when an active row whose
                ``expires_at`` has passed is read, its status is flipped
                to ``expired`` as a side effect. Avoids racing with the
                background cleanup sweep on hot rows.

        Returns:
            ``BrowserSessionInfo`` if found and (active OR include_inactive),
            else None.

        Raises:
            BrowserSessionWrongEcosystem: row exists but in a different
                ecosystem. Distinct error so the caller can distinguish
                "missing" from "leaking cross-tenant."
        """
        row = self._load_row(session_id, allow_wrong_ecosystem=False)
        if row is None:
            return None

        now = datetime.now(timezone.utc)
        if (
            row.status == "active"
            and row.expires_at is not None
            and row.expires_at <= now
        ):
            if mark_expired_on_read:
                row.status = "expired"
                row.closed_at = now
                self.db.commit()
            if not include_inactive:
                return None

        if row.status != "active" and not include_inactive:
            return None

        return BrowserSessionInfo.from_row(row)

    def list_active_sessions(
        self,
        *,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        limit: int = 100,
    ) -> List[BrowserSessionInfo]:
        """List active sessions in this ecosystem, optionally filtered.

        Read-only — never mutates. Returns up to ``limit`` rows ordered
        by ``last_used_at`` descending so the most-recently-active
        sessions surface first.
        """
        q = self.db.query(BrowserSession).filter(
            BrowserSession.ecosystem_id == self.ecosystem_id,
            BrowserSession.status == "active",
        )
        if agent_id is not None:
            q = q.filter(BrowserSession.agent_id == agent_id)
        if conversation_id is not None:
            q = q.filter(BrowserSession.conversation_id == conversation_id)
        rows = q.order_by(BrowserSession.last_used_at.desc()).limit(int(limit)).all()
        return [BrowserSessionInfo.from_row(r) for r in rows]

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------
    def touch_session(
        self,
        session_id: str,
        *,
        state_updates: Optional[Dict[str, Any]] = None,
        backend_session_id: Optional[str] = None,
    ) -> BrowserSessionInfo:
        """Mark the session as just-used; optionally merge state updates.

        Re-raises if the session doesn't exist, has been closed, or has
        expired — touching a dead session is a programming error worth
        surfacing, not a silent no-op.

        Args:
            session_id: The session handle.
            state_updates: Dict to *merge* into the existing state
                (not overwrite — partial updates are the common case).
            backend_session_id: If the backend reissues its session
                id (Browserbase does this on reconnect), pass the new
                one to keep the row aligned with reality.
        """
        row = self._load_row(session_id)
        if row is None:
            raise BrowserSessionNotFound(f"Session {session_id} not found in ecosystem {self.ecosystem_id}")

        now = datetime.now(timezone.utc)
        if row.status != "active":
            raise BrowserSessionError(
                f"Session {session_id} is {row.status!r}; cannot touch a non-active session"
            )
        if row.expires_at is not None and row.expires_at <= now:
            row.status = "expired"
            row.closed_at = now
            self.db.commit()
            raise BrowserSessionError(f"Session {session_id} expired at {row.expires_at.isoformat()}")

        if state_updates:
            merged = dict(row.state or {})
            merged.update(state_updates)
            row.state = merged
        if backend_session_id is not None:
            row.backend_session_id = backend_session_id

        row.last_used_at = now
        self.db.commit()
        return BrowserSessionInfo.from_row(row)

    def extend_session(
        self,
        session_id: str,
        *,
        extension: Optional[timedelta] = None,
    ) -> BrowserSessionInfo:
        """Push the session's ``expires_at`` further into the future.

        Useful when an agent is doing a long-running multi-step flow
        and wants to lock in another window of validity. Default
        extension is ``DEFAULT_SESSION_TTL``.
        """
        row = self._load_row(session_id)
        if row is None:
            raise BrowserSessionNotFound(f"Session {session_id} not found")
        if row.status != "active":
            raise BrowserSessionError(f"Session {session_id} is {row.status!r}; cannot extend")

        now = datetime.now(timezone.utc)
        # Extend from now, not from the existing expires_at. An agent
        # that just touched the session is signaling fresh activity;
        # extending from a stale expires_at would short-change them.
        row.expires_at = now + (extension or DEFAULT_SESSION_TTL)
        self.db.commit()
        return BrowserSessionInfo.from_row(row)

    # ------------------------------------------------------------------
    # Close
    # ------------------------------------------------------------------
    def close_session(
        self,
        session_id: str,
        *,
        reason: Optional[str] = None,
    ) -> bool:
        """Mark the session closed. Idempotent — already-closed returns False, no error.

        Returns True if the session was active and we closed it now,
        False if it was already closed/expired/failed. The reason
        (if provided) lands in the state blob under
        ``state["close_reason"]`` so post-mortem queries can see why.
        """
        row = self._load_row(session_id)
        if row is None:
            return False
        if row.status != "active":
            return False

        now = datetime.now(timezone.utc)
        row.status = "closed"
        row.closed_at = now
        if reason:
            merged = dict(row.state or {})
            merged["close_reason"] = reason
            merged["closed_at_iso"] = now.isoformat()
            row.state = merged
        self.db.commit()
        logger.info("Closed browser session %s (reason=%s)", session_id, reason)
        return True

    def fail_session(
        self,
        session_id: str,
        *,
        error: str,
    ) -> bool:
        """Mark the session failed and record the error. Idempotent.

        Distinct from ``close_session`` so the lifecycle counters can
        distinguish "agent finished cleanly" from "backend blew up."
        """
        if not error or not error.strip():
            raise BrowserSessionError("error message is required for fail_session")
        row = self._load_row(session_id)
        if row is None:
            return False
        if row.status not in ("active",):
            return False

        now = datetime.now(timezone.utc)
        row.status = "failed"
        row.closed_at = now
        row.last_error = error.strip()
        self.db.commit()
        logger.warning("Failed browser session %s: %s", session_id, error)
        return True

    # ------------------------------------------------------------------
    # Maintenance (callable from a Celery sweep task)
    # ------------------------------------------------------------------
    def sweep_expired(
        self,
        *,
        as_of: Optional[datetime] = None,
        limit: int = 500,
    ) -> int:
        """Mark expired sessions whose ``expires_at`` has passed.

        Designed to be called from a background Celery task on a short
        interval (every 1-2 minutes). Doesn't delete rows — just flips
        the status so they stop counting as active. Audit retention is
        a separate concern; see ``purge_old_closed_sessions``.

        Returns the number of rows marked.
        """
        now = as_of or datetime.now(timezone.utc)
        rows = (
            self.db.query(BrowserSession)
            .filter(
                BrowserSession.ecosystem_id == self.ecosystem_id,
                BrowserSession.status == "active",
                BrowserSession.expires_at <= now,
            )
            .order_by(BrowserSession.expires_at.asc())
            .limit(int(limit))
            .all()
        )
        for row in rows:
            row.status = "expired"
            row.closed_at = now
        if rows:
            self.db.commit()
        return len(rows)

    def purge_old_closed_sessions(
        self,
        *,
        older_than: Optional[timedelta] = None,
        as_of: Optional[datetime] = None,
        limit: int = 500,
    ) -> int:
        """Delete closed/expired/failed rows older than the retention window.

        Default retention is ``DEFAULT_AUDIT_RETENTION`` (7 days from
        closed_at). Hard-delete because by this point the row is past
        operational usefulness and the audit window has passed.

        Returns the number of rows deleted.
        """
        now = as_of or datetime.now(timezone.utc)
        cutoff = now - (older_than or DEFAULT_AUDIT_RETENTION)
        rows = (
            self.db.query(BrowserSession)
            .filter(
                BrowserSession.ecosystem_id == self.ecosystem_id,
                BrowserSession.status.in_(("closed", "expired", "failed")),
                BrowserSession.closed_at.isnot(None),
                BrowserSession.closed_at <= cutoff,
            )
            .order_by(BrowserSession.closed_at.asc())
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
    def _load_row(
        self,
        session_id: str,
        *,
        allow_wrong_ecosystem: bool = False,
    ) -> Optional[BrowserSession]:
        """Fetch the row by session_id, enforcing tenant isolation.

        If the row exists but in a different ecosystem, raise
        ``BrowserSessionWrongEcosystem`` rather than return None —
        the caller's intent ("there's no such session here") and the
        attack-ish intent ("am I leaking a cross-tenant session?")
        are different concerns and the service should differentiate.

        ``allow_wrong_ecosystem`` is a back door for admin/operator
        tooling that explicitly needs cross-tenant access; the public
        service methods all leave it False.
        """
        if not session_id:
            return None
        row = (
            self.db.query(BrowserSession)
            .filter(BrowserSession.session_id == session_id)
            .first()
        )
        if row is None:
            return None
        if int(row.ecosystem_id) != self.ecosystem_id and not allow_wrong_ecosystem:
            raise BrowserSessionWrongEcosystem(
                f"Session {session_id} belongs to ecosystem {row.ecosystem_id}, "
                f"not {self.ecosystem_id}"
            )
        return row

    def _verify_agent_in_ecosystem(self, agent_id: int) -> None:
        agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        if agent is None:
            raise BrowserSessionError(f"Agent {agent_id} not found")
        if agent.ecosystem_id is not None and int(agent.ecosystem_id) != self.ecosystem_id:
            raise BrowserSessionError(
                f"Agent {agent_id} belongs to ecosystem {agent.ecosystem_id}, "
                f"not {self.ecosystem_id}"
            )

    def _verify_conversation_in_ecosystem(self, conversation_id: int) -> None:
        conv = self.db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if conv is None:
            raise BrowserSessionError(f"Conversation {conversation_id} not found")
        if int(conv.ecosystem_id) != self.ecosystem_id:
            raise BrowserSessionError(
                f"Conversation {conversation_id} belongs to ecosystem {conv.ecosystem_id}, "
                f"not {self.ecosystem_id}"
            )
