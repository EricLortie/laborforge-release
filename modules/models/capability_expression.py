"""Capability maturity persistence — the live/per-tenant half of the Capability Expression System.

One row records the computed maturity **verdict** for a single capability (a
``capability_taxonomy.yaml`` id such as ``content.summarize``), either platform-wide or scoped to
one ecosystem. The verdict itself — the ``wired / proven_once / proven_reliable`` ladder, the
evidence-binding contract, and the fail-closed computation — lives in the pure
``modules.capability_expression`` package; this table only *persists* what that computes, so the
spine stays testable without a database and the record stays a thin, queryable cache.

Why a table (vs recomputing on read or only writing the committed census artifact):

- **Per-tenant scope.** ``ecosystem_id`` is nullable: ``NULL`` is the platform-wide verdict, a
  concrete id is that ecosystem's verdict (a capability may be reliable in one tenant and merely
  wired in another). Queries scope by ``ecosystem_id`` when a tenant context is present and fall
  back to the platform-wide row otherwise — the standard multi-tenant read pattern.
- **Evidence + audit trail.** ``evidence`` keeps the static + dynamic snapshot the verdict was
  computed from, ``rationale`` the human-readable "why", and ``last_confirmed_at`` when the
  evidence last supported the tier — so a claim is never a bare assertion.
- **Maintained, not manual.** A static seed establishes a coarse, honest baseline; the telemetry
  aggregator (later) refreshes it from real runs. ``source`` records which produced this row.

This is the *proven* axis only — deliberately orthogonal to the completeness axis
(Shipped / Partial / Mature / Dormant) carried by the capability census.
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


class CapabilityMaturityRecord(Base):
    """One computed maturity verdict for a capability, platform-wide or ecosystem-scoped."""

    __tablename__ = "capability_maturity_records"
    __table_args__ = (
        # Scoped uniqueness. Note Postgres treats NULLs as distinct, so this does NOT constrain the
        # platform-wide (NULL ecosystem_id) rows — the partial index below does that.
        Index(
            "ix_capability_maturity_capability_ecosystem",
            "capability_id",
            "ecosystem_id",
            unique=True,
        ),
        # Exactly one platform-wide verdict per capability.
        Index(
            "ix_capability_maturity_capability_platform",
            "capability_id",
            unique=True,
            postgresql_where=text("ecosystem_id IS NULL"),
        ),
        # Dashboard / rollup queries: "all verdicts for this ecosystem", "everything at tier X".
        Index("ix_capability_maturity_ecosystem_tier", "ecosystem_id", "tier"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # The capability this verdict is about — a dot-delimited taxonomy id (``category.action``).
    capability_id = Column(String(128), nullable=False, index=True)

    # Tenant scope. NULL = platform-wide verdict; a concrete id = that ecosystem's verdict.
    ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    # The computed tier — one of CapabilityTier's values ("wired" / "proven_once" /
    # "proven_reliable"). Stored as a string (consistent with the codebase's other status columns)
    # rather than a DB enum, so adding/retiring a tier never needs a type migration.
    tier = Column(String(32), nullable=False)

    # How this verdict was computed: "static" (taxonomy + code-structure evidence only) or
    # "telemetry" (refreshed from runtime evidence over a window). Lets a reader tell a coarse
    # baseline from an evidence-backed claim, and audit "what's still only static".
    source = Column(String(32), nullable=False, server_default="static")

    # The evidence snapshot the verdict was computed from (static + dynamic fields + the thresholds
    # applied). JSONB so dashboards can render the "why" without re-deriving it.
    evidence = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))

    # Human-readable rationale string from compute_tier() (e.g. "49/50 over 14d, healthy").
    rationale = Column(Text, nullable=True)

    # When the evidence last supported this tier. Distinct from computed_at: a re-run that finds the
    # same tier still moves this forward (the claim is freshly confirmed), so staleness is visible.
    last_confirmed_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    computed_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    class Config:
        from_attributes = True
