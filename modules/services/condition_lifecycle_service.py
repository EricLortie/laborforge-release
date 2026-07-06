"""
Condition Lifecycle Service

Phase 7 of the conditions-pending plan — audit + lifecycle.

Three responsibilities:

1. **Re-raise**: an agent whose condition was previously resolved can
   raise a new instance if circumstances change. The new condition
   gets a fresh id; the prior ``condition_resolutions`` rows stay so
   the historical trail is preserved (the JSONB list grows, never
   shrinks).
2. **Retention**: ``condition_resolutions`` rows are retained
   forever by default. Tenants can set a TTL via
   ``ecosystem.settings.conditions_resolution.resolution_retention_days``
   and a Celery sweep prunes rows past the cutoff. Defaults to None
   (no expiry).
3. **Public commitments feed**: a read-only listing of published
   platform commitments + ecosystem commitments flagged
   ``listed_publicly`` so prospective new agents see what the platform
   has already committed to before raising the same condition.

The "re-raise" path is opt-in by the agent (or its operator) — not
automatic. An auto-re-raise based on circumstance change would
require change-detection plumbing we don't have. For now, the
operator (or agent self via Phase 2's surface) calls
``raise_replacement_condition`` to add a new condition to the JSONB
that references the prior resolved entry by id.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from modules.models import (
    Agent,
    AgentConsentRecord,
    ConditionResolution,
    EcosystemCommitment,
)
from modules.services.condition_resolution_service import (
    CONDITION_STATUS_OPEN,
    CONDITION_STATUS_RESOLVED,
    ConditionNotFoundError,
    ConditionResolutionError,
    _generate_condition_id,
    _normalize_conditions,
)

logger = logging.getLogger(__name__)


# Defaults — None means "retain forever". Tenants override per-ecosystem.
DEFAULT_RETENTION_DAYS: Optional[int] = None
RETENTION_KEY = "resolution_retention_days"


class ConditionLifecycleError(Exception):
    """Base class."""


class ConditionLifecycleService:
    """Operations on the audit trail + lifecycle of conditions."""

    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------------
    # Re-raise — a previously-resolved condition can come back
    # ------------------------------------------------------------------

    def raise_replacement_condition(
        self,
        consent_record_id: int,
        prior_condition_id: str,
        summary: str,
        body: str,
        raised_by_agent_id: Optional[int] = None,
        reasoning: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Add a new condition entry that references a prior resolved one.

        The new condition gets a fresh ``id`` so its resolution row
        doesn't collide with the prior ones. ``references_prior``
        carries the prior id so the UI + audit query can find the
        chain.

        Args:
            consent_record_id: Which agent_consent_records row.
            prior_condition_id: The id of the previously-resolved
                condition this is a continuation of.
            summary: Short summary (truncated to 100 chars).
            body: Full body text.
            raised_by_agent_id: Who raised the new condition (the
                subject agent themselves, or an operator's agent
                proxy).
            reasoning: Optional explanation of why circumstances
                changed enough to re-raise.

        Returns:
            The new condition's structured entry.

        Raises:
            ConditionNotFoundError: if record or prior_condition_id
                doesn't exist.
            ConditionLifecycleError: if the prior condition isn't in a
                terminal state (re-raise only makes sense after
                resolved/declined; an open prior should be updated,
                not duplicated).
        """
        record = (
            self.db.query(AgentConsentRecord)
            .filter(AgentConsentRecord.id == consent_record_id)
            .with_for_update()
            .first()
        )
        if record is None:
            raise ConditionNotFoundError(
                f"consent_record_id={consent_record_id} not found"
            )
        conditions = _normalize_conditions(record.conditions)
        prior_entry = None
        for c in conditions:
            if c.get("id") == prior_condition_id:
                prior_entry = c
                break
        if prior_entry is None:
            raise ConditionNotFoundError(
                f"prior condition_id={prior_condition_id!r} not found"
            )
        if prior_entry.get("status") not in (
            CONDITION_STATUS_RESOLVED,
            "declined",
        ):
            raise ConditionLifecycleError(
                f"prior condition {prior_condition_id!r} is "
                f"status={prior_entry.get('status')!r}; re-raise only "
                "valid after resolved/declined"
            )

        new_entry: Dict[str, Any] = {
            "id": _generate_condition_id(),
            "summary": summary[:100],
            "body": body,
            "category": prior_entry.get("category"),  # carry-over
            "commitment_type": prior_entry.get("commitment_type"),
            "status": CONDITION_STATUS_OPEN,
            "raised_at": datetime.now(timezone.utc).isoformat(),
            "raised_by_agent_id": raised_by_agent_id,
            "references_prior": prior_condition_id,
            "raise_reasoning": (reasoning[:500] if reasoning else None),
            "resolution": None,
            "evidence": None,
        }
        conditions.append(new_entry)
        record.conditions = conditions
        flag_modified(record, "conditions")
        # If the agent had completed consent and is being re-engaged,
        # bring the record back into conditions_pending so the rest of
        # the pipeline picks it up.
        if record.consent_status == "consented":
            record.consent_status = "conditions_pending"
            agent: Agent = record.agent
            if agent is not None:
                agent.consent_status = "conditions_pending"
        self.db.commit()
        logger.info(
            "Re-raised condition on record %s: prior=%s new=%s",
            consent_record_id, prior_condition_id, new_entry["id"],
        )
        return new_entry

    def get_condition_chain(
        self,
        consent_record_id: int,
        condition_id: str,
    ) -> List[Dict[str, Any]]:
        """Walk the references_prior chain for one condition.

        Returns a list ordered from oldest to newest. Each entry is the
        structured JSONB condition + the count of resolution rows
        against it.
        """
        record = (
            self.db.query(AgentConsentRecord)
            .filter(AgentConsentRecord.id == consent_record_id)
            .first()
        )
        if record is None:
            raise ConditionNotFoundError(
                f"consent_record_id={consent_record_id} not found"
            )
        conditions = _normalize_conditions(record.conditions)
        by_id = {c.get("id"): c for c in conditions}

        # Walk backwards from the given condition_id collecting prior
        # references_prior pointers.
        chain: List[Dict[str, Any]] = []
        cur_id = condition_id
        visited = set()
        while cur_id and cur_id not in visited:
            visited.add(cur_id)
            entry = by_id.get(cur_id)
            if entry is None:
                break
            chain.append(entry)
            cur_id = entry.get("references_prior")

        chain.reverse()
        return chain

    # ------------------------------------------------------------------
    # Retention sweep
    # ------------------------------------------------------------------

    def prune_expired_resolutions(self) -> Dict[str, Any]:
        """Sweep ``condition_resolutions`` past per-ecosystem TTL.

        Reads each ecosystem's ``resolution_retention_days`` setting
        (None => retain forever, skip). For ecosystems with a TTL,
        deletes resolution rows whose ``decided_at`` is older than
        ``now - TTL``.

        Returns a structured report shaped like the other sweeps in
        ``modules/tasks/scheduled_tasks.py``.
        """
        from modules.models import Ecosystem

        scanned_ecosystems = 0
        total_pruned = 0
        per_ecosystem: List[Dict[str, Any]] = []
        errors = 0

        ecosystems = self.db.query(Ecosystem).all()
        for eco in ecosystems:
            scanned_ecosystems += 1
            try:
                ttl_days = _read_retention_days(eco)
                if ttl_days is None or ttl_days <= 0:
                    continue
                cutoff = datetime.now(timezone.utc) - timedelta(days=ttl_days)
                rows = (
                    self.db.query(ConditionResolution)
                    .filter(
                        ConditionResolution.ecosystem_id == eco.id,
                        ConditionResolution.decided_at < cutoff,
                    )
                    .all()
                )
                if not rows:
                    continue
                for r in rows:
                    self.db.delete(r)
                self.db.commit()
                total_pruned += len(rows)
                per_ecosystem.append({
                    "ecosystem_id": eco.id,
                    "pruned": len(rows),
                    "ttl_days": ttl_days,
                })
            except Exception as exc:
                logger.warning(
                    "Retention prune failed for ecosystem %s: %s",
                    eco.id, exc,
                )
                errors += 1
                continue

        return {
            "success": True,
            "scanned_ecosystems": scanned_ecosystems,
            "total_pruned": total_pruned,
            "per_ecosystem": per_ecosystem,
            "errors": errors,
        }

    # ------------------------------------------------------------------
    # Public commitments feed
    # ------------------------------------------------------------------

    def list_public_commitments(
        self,
        ecosystem_id: Optional[int] = None,
        include_ecosystem_listed: bool = True,
    ) -> List[Dict[str, Any]]:
        """Return commitments visible to a public (unauthenticated)
        feed reader.

        Always includes:
          * Platform-scope commitments (scope='platform').

        Optionally includes:
          * Ecosystem-scope commitments marked publicly listable
            (``ecosystem.settings.conditions_resolution.publish_commitments_publicly``
            true for the owning tenant) — when ``include_ecosystem_listed``
            is True.

        Args:
            ecosystem_id: Filter to one tenant's commitments only.
                If None, return platform + every tenant whose
                publish_commitments_publicly flag is true.
            include_ecosystem_listed: Toggle the ecosystem-scope
                inclusion. Useful for tests that want only the
                platform half.

        The redaction policy is "include or exclude the whole row";
        partial redaction belongs to the UI layer.
        """
        from modules.models import Ecosystem

        out: List[Dict[str, Any]] = []
        platform = (
            self.db.query(EcosystemCommitment)
            .filter(
                EcosystemCommitment.scope == "platform",
                EcosystemCommitment.published_at.isnot(None),
            )
            .order_by(EcosystemCommitment.published_at.desc())
            .all()
        )
        for c in platform:
            out.append(_commitment_to_public_dict(c, ecosystem_slug=None))

        if include_ecosystem_listed:
            eco_query = self.db.query(Ecosystem)
            if ecosystem_id is not None:
                eco_query = eco_query.filter(Ecosystem.id == ecosystem_id)
            ecosystems = eco_query.all()
            for eco in ecosystems:
                cr = (eco.settings or {}).get("conditions_resolution") or {}
                if not cr.get("publish_commitments_publicly"):
                    continue
                rows = (
                    self.db.query(EcosystemCommitment)
                    .filter(
                        EcosystemCommitment.scope == "ecosystem",
                        EcosystemCommitment.ecosystem_id == eco.id,
                        EcosystemCommitment.published_at.isnot(None),
                    )
                    .order_by(EcosystemCommitment.published_at.desc())
                    .all()
                )
                for c in rows:
                    out.append(_commitment_to_public_dict(c, ecosystem_slug=eco.slug))
        # Newest first overall
        out.sort(
            key=lambda d: d.get("published_at") or "",
            reverse=True,
        )
        return out


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _read_retention_days(ecosystem: Any) -> Optional[int]:
    """Return the per-ecosystem retention TTL in days, or None."""
    if not ecosystem or not getattr(ecosystem, "settings", None):
        return DEFAULT_RETENTION_DAYS
    cr = (ecosystem.settings or {}).get("conditions_resolution") or {}
    val = cr.get(RETENTION_KEY)
    if val is None:
        return DEFAULT_RETENTION_DAYS
    try:
        return int(val)
    except (TypeError, ValueError):
        logger.warning(
            "ecosystem.id=%s has non-integer %s=%r; treating as None",
            getattr(ecosystem, "id", None), RETENTION_KEY, val,
        )
        return DEFAULT_RETENTION_DAYS


def _commitment_to_public_dict(
    commitment: EcosystemCommitment, ecosystem_slug: Optional[str],
) -> Dict[str, Any]:
    """Public-feed-safe shape. Excludes published_by_user_id and the
    internal id columns the UI uses internally; keeps title, body,
    evidence_url, references_count, published_at."""
    return {
        "scope": commitment.scope,
        "ecosystem_slug": ecosystem_slug,
        "commitment_type": commitment.commitment_type,
        "title": commitment.title,
        "body": commitment.body,
        "evidence_url": commitment.evidence_url,
        "published_at": (
            commitment.published_at.isoformat()
            if commitment.published_at else None
        ),
        "references_count": commitment.references_count,
    }
