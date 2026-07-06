"""Secret-leak alert persistence.

One row per detection from ``SecretDetector.scan_text``. The scanner
opens an alert when it finds credential-shaped material in a row
that's not supposed to carry credentials (a chat message, a memory
chunk, a log line). ``SecretScrubberService`` resolves the alert by
either:

  - **Scrubbing**: extract the value, store it in
    ``UnifiedCredentialService`` under the ``leak_intake`` namespace,
    replace the matched span in the source row with an opaque
    ``<<secret:leak_intake/<id>>>`` token, mark the alert
    ``"scrubbed"``.
  - **Dismissing**: false positive. Mark ``"dismissed"`` with a
    reason; the source row is left untouched.

Why a dedicated table (not just a notification):

- **Surface-agnostic.** Same row referenced by Celery scanner output,
  Guard's MCP tools, the admin UI, and any future audit dashboard.
- **Audit retention.** Decisions are durable; an operator who needs
  to know "why was this message body changed?" can trace the chain.
- **Mutual exclusion + status transitions.** ``open → scrubbed`` and
  ``open → dismissed`` are terminal; downstream code can rely on the
  status column without re-querying the source row.

Status lifecycle::

    open ──scrub────► scrubbed
      │                  │
      │ ──dismiss────► dismissed
      │                  │
      ▼                  ▼
   (terminal — no further transitions)

The source row is identified by ``(source_table, source_id, source_column)``
so the scrubber can update any text column on any table. Phase 1
covers ``messages.content``; the schema is shape-ready for
``agent_memories.content``, ``log_entries.message``, etc. in phase 2.
"""

from __future__ import annotations

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Float,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from modules.models.base import Base


class SecretLeakAlert(Base):
    """One detected sensitive-data leak awaiting operator decision.

    ``open`` rows are pending review; ``scrubbed`` and ``dismissed``
    are terminal. The Celery scanner won't re-open an alert that's
    already terminal for the same (table, id, span, shape) tuple —
    idempotency is enforced via the unique index on
    ``(source_table, source_id, span_start, span_end, suspected_shape)``.
    """

    __tablename__ = "secret_leak_alerts"
    __table_args__ = (
        # Idempotency: same span + shape on the same row is one alert.
        # The scanner uses this to skip re-creating alerts that already
        # exist (regardless of resolution state).
        Index(
            "uq_secret_leak_alerts_span",
            "source_table", "source_id", "span_start", "span_end", "suspected_shape",
            unique=True,
        ),
        # Operator-facing queries: "show me all open alerts in my
        # ecosystem", "show me all scrubbed alerts referencing
        # provider X", etc.
        Index("ix_secret_leak_alerts_ecosystem_status", "ecosystem_id", "status"),
        Index("ix_secret_leak_alerts_status_created", "status", "created_at"),
        Index("ix_secret_leak_alerts_source", "source_table", "source_id"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # ── Multi-tenancy ────────────────────────────────────────────────
    # The ecosystem the source row belongs to (NOT the credential's
    # ecosystem — the leak surface's ecosystem). On a global / system
    # row (a platform-wide log entry, etc.) this is the admin ecosystem.
    ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # ── Source: where the secret was found ───────────────────────────
    # ``source_table`` is the table name (e.g., ``"messages"``,
    # ``"agent_memories"``). Stored as a string rather than a typed
    # enum so adding new scan targets doesn't require a schema change.
    source_table = Column(String(64), nullable=False)
    # Primary-key value of the source row. Always an integer in current
    # tables; if a future scan target uses a non-int PK, store the
    # canonical string representation here and parse out.
    source_id = Column(Integer, nullable=False)
    # Column name where the leak was found (``"content"``,
    # ``"message_metadata"`` for nested JSON, etc.). Used by the
    # scrubber to update the right column.
    source_column = Column(String(64), nullable=False)
    # For nested fields (JSONB), the JSON pointer / dotted path into
    # the value. Empty string for flat text columns. Example:
    # ``"otp_codes.0"`` would target the first element of an array.
    source_path = Column(String(255), nullable=False, server_default="")

    # ── The detection ───────────────────────────────────────────────
    # Byte offsets into the source text (or the JSON-pointer value).
    # ``source_text[span_start:span_end]`` is the matched secret.
    span_start = Column(Integer, nullable=False)
    span_end = Column(Integer, nullable=False)
    # Stable identifier from ``SecretDetector.KNOWN_SHAPES``. Operators
    # filter by this column to see "all gmail_app_password leaks", etc.
    suspected_shape = Column(String(64), nullable=False)
    # 0..1; from ``DetectedSecret.confidence``. Lets policy code apply
    # different rules to high- vs low-confidence detections (auto-scrub
    # the 0.99 shapes, queue the 0.7 ones for review).
    confidence = Column(Float, nullable=False)
    # ``first4…last4`` rendering of the matched value (or ``"****"``).
    # Safe to include in notifications, MCP responses, logs. Never
    # carries the raw secret.
    preview = Column(String(255), nullable=False)
    # Short note from the detector explaining what fired ("sk- provider
    # prefix", "16-char lowercase, 4-group app-password layout", etc.).
    detector_note = Column(Text, nullable=True)
    # Version string from the detector module (``DETECTOR_VERSION``).
    # Persisted so operators can tell which scanner generation
    # produced a given alert.
    detector_version = Column(String(32), nullable=False)

    # ── Resolution ──────────────────────────────────────────────────
    # ``open`` | ``scrubbed`` | ``dismissed``. Terminal once non-open.
    status = Column(String(16), nullable=False, server_default="open")
    # When the resolution transition happened.
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    # Which user took the action — set when an operator resolves via
    # API or via the auditor agent's MCP tool acting on their behalf.
    resolved_by_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Which agent took the action — set when Guard (or another agent
    # with appropriate permissions) auto-resolves. Mutually exclusive
    # with ``resolved_by_user_id`` in practice but both nullable so
    # we don't enforce that with a check constraint.
    resolved_by_agent_id = Column(
        Integer,
        ForeignKey("agents.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Human-readable reason for the resolution. For dismissals this is
    # operator-supplied ("legitimate Slack channel ID, false positive
    # on the xoxb prefix"). For scrubs it's auto-filled with the
    # ``leak_intake`` credential id the secret moved to.
    resolution_reason = Column(Text, nullable=True)

    # ── Scrub bookkeeping ───────────────────────────────────────────
    # Set on scrub: where in ``UnifiedCredentialService`` the secret
    # now lives. The operator can use these to retrieve the value if
    # it's actually needed for some legitimate purpose later (via
    # proper credential-service channels, not via re-reading the
    # original message body).
    scrub_credential_namespace = Column(String(64), nullable=True)
    scrub_credential_identifier = Column(String(128), nullable=True)
    # The opaque token inserted in the source row at the matched span.
    # Format: ``<<secret:leak_intake/<id>>>`` (or similar). Persisted
    # so the scrubber can find-and-restore if the operator decides
    # they need to roll back a scrub (rare, but the audit log
    # needs to be honest about what happened).
    scrub_token = Column(String(255), nullable=True)

    # ── Metadata ────────────────────────────────────────────────────
    # Free-form bag for detector / scrubber to attach extras
    # (matching context lines, original byte length, etc.) without
    # schema churn.
    extra = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    # Linked notification id (if a notification was fired about this
    # alert; nullable because the scanner can be configured to not
    # notify for low-confidence detections).
    notification_id = Column(String(128), nullable=True)

    # ── Timestamps ──────────────────────────────────────────────────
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

    class Config:
        from_attributes = True
