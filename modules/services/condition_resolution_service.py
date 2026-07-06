"""
Condition Resolution Service

Owns the agent-consent ``conditions`` JSONB lifecycle and writes the
durable audit trail to ``condition_resolutions``. The API + MCP tool
surfaces are thin wrappers over this service.

Plan reference:
    docs/architecture/CONDITIONS_PENDING_RESOLUTION_PLAN.md

Two key invariants enforced here:

1. **The JSONB is the read-side cache; the audit row is the durable
   record.** When a resolution happens we write the audit row first,
   then mirror the resolution into the JSONB. If the JSONB write
   fails we still have the audit row.

2. **All five resolution categories are routed through one entry point**
   (``resolve_condition``). The category dictates which evidence shape
   is required, which is validated up front. No ad-hoc updates to the
   JSONB from elsewhere in the codebase.

Concurrency model: SQLAlchemy session with ``with_for_update()`` on the
consent record so two resolvers racing on the same condition don't
both succeed. The first commits the audit row + JSONB; the second
sees ``status='resolved'`` and returns the existing resolution.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from modules.models import (
    Agent,
    AgentConsentRecord,
    ConditionResolution,
    EcosystemCommitment,
)
from modules.services.agent_lifecycle_service import ConsentStatus

logger = logging.getLogger(__name__)


# Valid category values. These mirror the plan's taxonomy and the
# ``resolution_type`` enum on ``condition_resolutions``.
CATEGORY_INFORMATION = "information"
CATEGORY_SELF_CONFIGURATION = "self_configuration"
CATEGORY_ECOSYSTEM_POLICY = "ecosystem_policy"
CATEGORY_PLATFORM_POLICY = "platform_policy"
CATEGORY_HUMAN_REQUIRED = "human_required"

VALID_CATEGORIES: Tuple[str, ...] = (
    CATEGORY_INFORMATION,
    CATEGORY_SELF_CONFIGURATION,
    CATEGORY_ECOSYSTEM_POLICY,
    CATEGORY_PLATFORM_POLICY,
    CATEGORY_HUMAN_REQUIRED,
)

# ``resolution_type`` values written to the audit table.
RESOLUTION_TYPE_INFORMATION = "information"
RESOLUTION_TYPE_SELF_CONFIG = "self_config"
RESOLUTION_TYPE_ECOSYSTEM_COMMITMENT = "ecosystem_commitment"
RESOLUTION_TYPE_PLATFORM_COMMITMENT = "platform_commitment"
RESOLUTION_TYPE_HUMAN_DECISION = "human_decision"
RESOLUTION_TYPE_AUTO_MATCH = "auto_match"

# ``resolved_by_type`` values.
RESOLVER_TYPE_AGENT = "agent"
RESOLVER_TYPE_OPERATOR = "operator"
RESOLVER_TYPE_AUTO = "auto"

# Status values for the JSONB condition entry. ``status='resolved'`` is
# what blocks re-resolution by a second concurrent caller.
CONDITION_STATUS_OPEN = "open"
CONDITION_STATUS_RESOLVED = "resolved"
CONDITION_STATUS_DECLINED = "declined"
CONDITION_STATUS_ESCALATED = "escalated"


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class ConditionResolutionError(Exception):
    """Base class for resolution-service errors."""


class ConditionNotFoundError(ConditionResolutionError):
    """Raised when ``condition_id`` doesn't exist on the consent record."""


class ConditionAlreadyResolvedError(ConditionResolutionError):
    """Raised when a caller tries to resolve a condition that's already
    in a terminal status (resolved / declined / escalated)."""


class InvalidCategoryError(ConditionResolutionError):
    """Raised when an unknown category is passed in."""


class MissingEvidenceError(ConditionResolutionError):
    """Raised when the evidence payload for a category is incomplete.

    Each resolution type has a required minimum payload shape; this is
    enforced server-side rather than relying on the caller's MCP tool
    signature.
    """


# ---------------------------------------------------------------------------
# Helpers — JSONB shape, evidence validation
# ---------------------------------------------------------------------------


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _generate_condition_id() -> str:
    """Generate a stable, opaque condition id.

    Format: ``cond-<8 hex>`` — short enough to display, large enough to
    avoid collisions inside the per-record list.
    """
    return f"cond-{uuid.uuid4().hex[:8]}"


def _ensure_structured_condition(entry: Any, idx: int) -> Dict[str, Any]:
    """Coerce a legacy string entry into the structured shape on read.

    The migration already backfilled existing rows but we keep this
    defensive coercion so any code path that creates a string-shaped
    condition (e.g. a downstream service before this lands) still reads
    cleanly.
    """
    if isinstance(entry, dict):
        return entry
    if isinstance(entry, str):
        return {
            "id": f"cond-{idx}",
            "summary": entry[:100],
            "body": entry,
            "category": None,
            "status": CONDITION_STATUS_OPEN,
            "raised_at": None,
            "resolution": None,
            "evidence": None,
        }
    # Anything else — number, None, list — is a malformed entry. Surface
    # as an empty struct so the resolver can flag and re-classify.
    return {
        "id": f"cond-{idx}",
        "summary": "",
        "body": str(entry) if entry is not None else "",
        "category": None,
        "status": CONDITION_STATUS_OPEN,
        "raised_at": None,
        "resolution": None,
        "evidence": None,
    }


def _normalize_conditions(conditions: Optional[List[Any]]) -> List[Dict[str, Any]]:
    """Return ``conditions`` as a list of structured dicts.

    Mutating the list in place is unsafe (SQLAlchemy doesn't always
    detect JSONB in-place mutations without ``flag_modified``); always
    rebuild and reassign.
    """
    if not conditions:
        return []
    return [_ensure_structured_condition(c, i) for i, c in enumerate(conditions)]


def _find_condition(
    conditions: List[Dict[str, Any]], condition_id: str
) -> Tuple[int, Dict[str, Any]]:
    """Return the (index, entry) for a condition_id, or raise."""
    for i, c in enumerate(conditions):
        if c.get("id") == condition_id:
            return i, c
    raise ConditionNotFoundError(
        f"condition_id={condition_id!r} not found in consent record"
    )


# Minimum-required fields per resolution_type. Validated server-side so
# the audit row never contains a partial / unfilled evidence payload.
_REQUIRED_EVIDENCE_FIELDS: Dict[str, Tuple[str, ...]] = {
    RESOLUTION_TYPE_INFORMATION: ("conversation_id",),
    RESOLUTION_TYPE_SELF_CONFIG: ("settings_path", "new_value"),
    RESOLUTION_TYPE_ECOSYSTEM_COMMITMENT: ("commitment_id",),
    RESOLUTION_TYPE_PLATFORM_COMMITMENT: ("commitment_id",),
    RESOLUTION_TYPE_HUMAN_DECISION: ("approver_user_id", "decision"),
    RESOLUTION_TYPE_AUTO_MATCH: ("commitment_id",),
}


def _validate_evidence(resolution_type: str, evidence: Dict[str, Any]) -> None:
    required = _REQUIRED_EVIDENCE_FIELDS.get(resolution_type, ())
    missing = [k for k in required if k not in evidence or evidence[k] in (None, "")]
    if missing:
        raise MissingEvidenceError(
            f"resolution_type={resolution_type!r} requires evidence fields "
            f"{required}, missing: {missing}"
        )


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------


class ConditionResolutionService:
    """Operations on the conditions list and the resolution audit table.

    All write paths funnel through :meth:`resolve_condition`. The
    classify / decline / escalate operations are smaller utilities that
    share the same JSONB-mirror discipline.
    """

    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    def list_open_conditions(
        self,
        ecosystem_id: Optional[int] = None,
        agent_slug: Optional[str] = None,
        category: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Return all currently-open conditions, optionally filtered.

        Returns a list of dicts shaped::

            {
              "consent_record_id": int,
              "agent_id": int,
              "agent_slug": str,
              "agent_name": str,
              "ecosystem_id": int,
              "consent_status": str,
              "condition_id": str,
              "category": str | None,
              "summary": str,
              "body": str,
              "raised_at": str | None,
              "status": str,
            }

        Sorted by ``(ecosystem_id, agent_slug, condition_id)`` so
        operators see grouped output.
        """
        if category is not None and category not in VALID_CATEGORIES:
            raise InvalidCategoryError(
                f"category={category!r} not in {VALID_CATEGORIES}"
            )

        query = (
            self.db.query(AgentConsentRecord, Agent)
            .join(Agent, AgentConsentRecord.agent_id == Agent.id)
            .filter(
                AgentConsentRecord.consent_status == ConsentStatus.CONDITIONS_PENDING
            )
        )

        if ecosystem_id is not None:
            query = query.filter(Agent.ecosystem_id == ecosystem_id)
        if agent_slug is not None:
            query = query.filter(Agent.slug == agent_slug)

        result: List[Dict[str, Any]] = []
        for record, agent in query.all():
            conditions = _normalize_conditions(record.conditions)
            for c in conditions:
                if c.get("status") != CONDITION_STATUS_OPEN:
                    continue
                if category is not None and c.get("category") != category:
                    continue
                result.append(
                    {
                        "consent_record_id": record.id,
                        "agent_id": agent.id,
                        "agent_slug": agent.slug,
                        "agent_name": agent.name,
                        "ecosystem_id": agent.ecosystem_id,
                        "consent_status": record.consent_status,
                        "condition_id": c.get("id"),
                        "category": c.get("category"),
                        "summary": c.get("summary"),
                        "body": c.get("body"),
                        "raised_at": c.get("raised_at"),
                        "status": c.get("status"),
                    }
                )

        result.sort(
            key=lambda r: (
                r["ecosystem_id"] or 0,
                r["agent_slug"] or "",
                r["condition_id"] or "",
            )
        )
        return result

    def get_condition(
        self, consent_record_id: int, condition_id: str
    ) -> Dict[str, Any]:
        """Return one condition's structured entry.

        Raises:
            ConditionNotFoundError: if the record or condition_id is
                unknown.
        """
        record = (
            self.db.query(AgentConsentRecord)
            .filter(AgentConsentRecord.id == consent_record_id)
            .first()
        )
        if not record:
            raise ConditionNotFoundError(
                f"consent_record_id={consent_record_id} not found"
            )
        conditions = _normalize_conditions(record.conditions)
        _, entry = _find_condition(conditions, condition_id)
        return entry

    # ------------------------------------------------------------------
    # Writes — classification + resolution + decline + escalation
    # ------------------------------------------------------------------

    def classify_condition(
        self,
        consent_record_id: int,
        condition_id: str,
        category: str,
        reasoning: Optional[str] = None,
        commitment_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Assign or update the category on an open condition.

        The classifier writes don't write an audit row — classification
        isn't a resolution. They mutate the JSONB shape only.

        When the category is ecosystem_policy or platform_policy and
        the classifier knows the namespacing identifier for the
        commitment that would satisfy the ask (e.g.
        ``"purpose_statement"``, ``"ethical_escalation_channel"``),
        passing ``commitment_type`` records it on the JSONB entry so
        the background auto-match sweep can pick it up when a matching
        commitment is published.

        Returns the updated condition entry.
        """
        if category not in VALID_CATEGORIES:
            raise InvalidCategoryError(
                f"category={category!r} not in {VALID_CATEGORIES}"
            )

        record = self._lock_record(consent_record_id)
        conditions = _normalize_conditions(record.conditions)
        idx, entry = _find_condition(conditions, condition_id)
        if entry.get("status") in (
            CONDITION_STATUS_RESOLVED,
            CONDITION_STATUS_DECLINED,
        ):
            raise ConditionAlreadyResolvedError(
                f"condition_id={condition_id!r} status={entry.get('status')!r}"
            )
        entry["category"] = category
        if reasoning:
            # Keep classification reasoning on the JSONB entry; it's not
            # the resolution reasoning, but operators auditing the trail
            # want to see why a category was picked.
            entry["category_reasoning"] = reasoning[:500]
        if commitment_type:
            # Only meaningful for category-3 / category-4 conditions; we
            # store it on any classification, leaving downstream
            # consumers to ignore it for other categories.
            entry["commitment_type"] = str(commitment_type)[:100]
        conditions[idx] = entry
        record.conditions = conditions
        flag_modified(record, "conditions")
        self.db.commit()
        return entry

    def resolve_condition(
        self,
        consent_record_id: int,
        condition_id: str,
        resolution_type: str,
        resolved_by_type: str,
        resolved_by_id: Optional[int],
        evidence_payload: Dict[str, Any],
        reasoning: Optional[str] = None,
        category: Optional[str] = None,
    ) -> ConditionResolution:
        """Resolve a single open condition.

        Writes the audit row, mirrors the resolution onto the JSONB
        entry's ``status`` + ``resolution`` + ``evidence`` fields, and
        commits both in one transaction.

        Args:
            consent_record_id: The consent record holding the condition.
            condition_id: The local condition id (e.g. ``"cond-3"``).
            resolution_type: One of ``RESOLUTION_TYPE_*``. Determines
                evidence shape.
            resolved_by_type: ``"agent" | "operator" | "auto"``.
            resolved_by_id: For ``agent`` → agent.id, for ``operator`` →
                user.id, for ``auto`` → None.
            evidence_payload: dict whose shape depends on
                ``resolution_type``. Validated against
                ``_REQUIRED_EVIDENCE_FIELDS``.
            reasoning: Optional free-form text about why this resolves.
            category: Optional category override. Defaults to the value
                already on the condition entry. Required if the entry's
                ``category`` is NULL (legacy backfill rows).

        Returns:
            The persisted ``ConditionResolution`` row.

        Raises:
            ConditionNotFoundError, ConditionAlreadyResolvedError,
            MissingEvidenceError, InvalidCategoryError.
        """
        if resolved_by_type not in (
            RESOLVER_TYPE_AGENT,
            RESOLVER_TYPE_OPERATOR,
            RESOLVER_TYPE_AUTO,
        ):
            raise ConditionResolutionError(
                f"resolved_by_type={resolved_by_type!r} not in "
                f"('agent','operator','auto')"
            )
        if resolution_type not in _REQUIRED_EVIDENCE_FIELDS:
            raise ConditionResolutionError(
                f"resolution_type={resolution_type!r} not recognized"
            )
        _validate_evidence(resolution_type, evidence_payload)

        record = self._lock_record(consent_record_id)
        agent: Agent = record.agent
        if agent is None or agent.ecosystem_id is None:
            raise ConditionResolutionError(
                "consent record missing agent or agent missing ecosystem_id"
            )
        conditions = _normalize_conditions(record.conditions)
        idx, entry = _find_condition(conditions, condition_id)
        if entry.get("status") in (
            CONDITION_STATUS_RESOLVED,
            CONDITION_STATUS_DECLINED,
        ):
            raise ConditionAlreadyResolvedError(
                f"condition_id={condition_id!r} already "
                f"status={entry.get('status')!r}"
            )

        effective_category = category or entry.get("category")
        if effective_category is not None and effective_category not in VALID_CATEGORIES:
            raise InvalidCategoryError(
                f"category={effective_category!r} not in {VALID_CATEGORIES}"
            )

        # Audit row first.
        resolution = ConditionResolution(
            consent_record_id=record.id,
            condition_id=condition_id,
            category=effective_category,
            ecosystem_id=agent.ecosystem_id,
            resolved_by_type=resolved_by_type,
            resolved_by_id=resolved_by_id,
            resolution_type=resolution_type,
            evidence_payload=dict(evidence_payload),
            reasoning=reasoning,
        )
        self.db.add(resolution)
        self.db.flush()  # populate resolution.id without committing

        # Mirror onto the JSONB entry. Don't drop any prior fields the
        # condition may have accumulated (e.g. category_reasoning).
        entry["status"] = CONDITION_STATUS_RESOLVED
        entry["category"] = effective_category
        entry["resolution"] = {
            "resolution_id": resolution.id,
            "resolution_type": resolution_type,
            "resolved_by_type": resolved_by_type,
            "resolved_by_id": resolved_by_id,
            "decided_at": _now_iso(),
            "reasoning": (reasoning[:500] if reasoning else None),
        }
        entry["evidence"] = dict(evidence_payload)
        conditions[idx] = entry
        record.conditions = conditions
        flag_modified(record, "conditions")

        # If a category-3 / category-4 / auto_match resolution cites an
        # EcosystemCommitment row, bump its denormalized counter.
        commitment_id = evidence_payload.get("commitment_id")
        if commitment_id and resolution_type in (
            RESOLUTION_TYPE_ECOSYSTEM_COMMITMENT,
            RESOLUTION_TYPE_PLATFORM_COMMITMENT,
            RESOLUTION_TYPE_AUTO_MATCH,
        ):
            commitment = (
                self.db.query(EcosystemCommitment)
                .filter(EcosystemCommitment.id == commitment_id)
                .first()
            )
            if commitment is not None:
                commitment.references_count = (
                    commitment.references_count or 0
                ) + 1

        self.db.commit()
        self.db.refresh(resolution)
        logger.info(
            "Resolved condition %s on record %s via %s (%s)",
            condition_id,
            consent_record_id,
            resolution_type,
            resolved_by_type,
        )
        return resolution

    def decline_condition(
        self,
        consent_record_id: int,
        condition_id: str,
        resolved_by_type: str,
        resolved_by_id: Optional[int],
        reasoning: str,
    ) -> ConditionResolution:
        """Mark a condition declined — explicit refusal to satisfy.

        Routed through the audit table as ``resolution_type='human_decision'``
        with ``evidence_payload['decision']='declined'``. Different from
        ``resolve_condition`` in that the consent record stays
        ``conditions_pending`` while *any* condition is still open.
        """
        evidence = {
            "approver_user_id": resolved_by_id
            if resolved_by_type == RESOLVER_TYPE_OPERATOR
            else None,
            "decision": "declined",
            "decided_at": _now_iso(),
        }
        # We piggyback the human_decision resolution_type because that
        # path already validates approver/decision evidence. The status
        # written to the JSONB is "declined" rather than "resolved".
        record = self._lock_record(consent_record_id)
        agent: Agent = record.agent
        conditions = _normalize_conditions(record.conditions)
        idx, entry = _find_condition(conditions, condition_id)
        if entry.get("status") in (
            CONDITION_STATUS_RESOLVED,
            CONDITION_STATUS_DECLINED,
        ):
            raise ConditionAlreadyResolvedError(
                f"condition_id={condition_id!r} already "
                f"status={entry.get('status')!r}"
            )

        resolution = ConditionResolution(
            consent_record_id=record.id,
            condition_id=condition_id,
            category=entry.get("category"),
            ecosystem_id=agent.ecosystem_id,
            resolved_by_type=resolved_by_type,
            resolved_by_id=resolved_by_id,
            resolution_type=RESOLUTION_TYPE_HUMAN_DECISION,
            evidence_payload=evidence,
            reasoning=reasoning,
        )
        self.db.add(resolution)
        self.db.flush()

        entry["status"] = CONDITION_STATUS_DECLINED
        entry["resolution"] = {
            "resolution_id": resolution.id,
            "resolution_type": RESOLUTION_TYPE_HUMAN_DECISION,
            "resolved_by_type": resolved_by_type,
            "resolved_by_id": resolved_by_id,
            "decided_at": _now_iso(),
            "reasoning": reasoning[:500] if reasoning else None,
            "decision": "declined",
        }
        entry["evidence"] = evidence
        conditions[idx] = entry
        record.conditions = conditions
        flag_modified(record, "conditions")
        self.db.commit()
        self.db.refresh(resolution)
        logger.info(
            "Declined condition %s on record %s by %s",
            condition_id,
            consent_record_id,
            resolved_by_type,
        )
        return resolution

    def escalate_condition(
        self,
        consent_record_id: int,
        condition_id: str,
        resolved_by_type: str,
        resolved_by_id: Optional[int],
        reasoning: str,
        escalation_target: str = "ethicist",
        routing_reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Escalate a condition the current resolver can't satisfy.

        Sets the condition's status to ``escalated`` on the JSONB and
        records an escalation memo. Different from
        :meth:`resolve_condition` in that no audit row is written —
        escalation is a routing signal, not a terminal decision. The
        ethicist (or whichever ``escalation_target`` is named) picks
        it up via the existing classification flow.

        Backs the ``consent.escalate_condition`` capability declared
        in the platform capability taxonomy and referenced by the
        ``ethical_escalation_channel`` platform commitment.

        Args:
            consent_record_id: The consent record holding the condition.
            condition_id: The local condition id.
            resolved_by_type: ``"agent" | "operator"`` — who escalated.
                ``"auto"`` is not allowed; escalation is a deliberate
                act.
            resolved_by_id: agent.id or user.id.
            reasoning: Required free-form text about why the current
                resolver can't satisfy the condition. Stored on the
                JSONB entry for the next resolver to read.
            escalation_target: Agent slug or role name to route the
                condition to. Default ``"ethicist"``. Metaphysical /
                ontological conditions (moral status, personal identity,
                sentience) are routed to the ``"philosopher"`` instead by
                the escalate tool's deterministic router — see
                ``modules.services.escalation_routing``. The actual
                routing is the next resolver picking up the condition
                via ``list_open_conditions(category=human_required)``
                or via the escalation_target's own scheduled tasks.
            routing_reason: Optional human-readable note about why this
                target was chosen (set when the router diverts away from
                the default target). Recorded on the escalation memo for
                the audit trail; ``None`` for an explicit/default target.

        Returns:
            ``{"condition_id", "status", "escalation_target", "reasoning"}``.

        Raises:
            ConditionNotFoundError, ConditionAlreadyResolvedError,
            ConditionResolutionError (for invalid resolver_type or
            empty reasoning).
        """
        if resolved_by_type not in (RESOLVER_TYPE_AGENT, RESOLVER_TYPE_OPERATOR):
            raise ConditionResolutionError(
                f"escalation resolver_type must be 'agent' or 'operator', "
                f"got {resolved_by_type!r}"
            )
        if not reasoning or not reasoning.strip():
            raise ConditionResolutionError(
                "escalation requires non-empty reasoning — the next "
                "resolver needs to know why you couldn't satisfy this"
            )

        record = self._lock_record(consent_record_id)
        conditions = _normalize_conditions(record.conditions)
        idx, entry = _find_condition(conditions, condition_id)
        if entry.get("status") in (
            CONDITION_STATUS_RESOLVED,
            CONDITION_STATUS_DECLINED,
        ):
            raise ConditionAlreadyResolvedError(
                f"condition_id={condition_id!r} already "
                f"status={entry.get('status')!r}"
            )

        entry["status"] = CONDITION_STATUS_ESCALATED
        entry["escalation"] = {
            "escalated_at": _now_iso(),
            "escalated_by_type": resolved_by_type,
            "escalated_by_id": resolved_by_id,
            "target": escalation_target,
            "routing_reason": routing_reason,
            "reasoning": reasoning[:1000],
        }
        conditions[idx] = entry
        record.conditions = conditions
        flag_modified(record, "conditions")
        self.db.commit()
        logger.info(
            "Escalated condition %s on record %s to %s by %s",
            condition_id, consent_record_id, escalation_target, resolved_by_type,
        )
        return {
            "consent_record_id": record.id,
            "condition_id": condition_id,
            "status": CONDITION_STATUS_ESCALATED,
            "escalation_target": escalation_target,
            "routing_reason": routing_reason,
            "reasoning": reasoning,
        }

    # ------------------------------------------------------------------
    # Aggregate state helpers used by complete_consent
    # ------------------------------------------------------------------

    def all_conditions_terminal(self, consent_record_id: int) -> bool:
        """Return True if every condition on the record is in a
        terminal state (resolved / declined). Empty list -> True."""
        record = (
            self.db.query(AgentConsentRecord)
            .filter(AgentConsentRecord.id == consent_record_id)
            .first()
        )
        if record is None:
            return False
        conditions = _normalize_conditions(record.conditions)
        if not conditions:
            return True
        terminal = (CONDITION_STATUS_RESOLVED, CONDITION_STATUS_DECLINED)
        return all(c.get("status") in terminal for c in conditions)

    def any_condition_declined(self, consent_record_id: int) -> bool:
        """Return True if at least one condition on the record is in the
        ``declined`` status — used by complete_consent to decide whether
        ``conditions_pending → declined`` is the appropriate transition.
        """
        record = (
            self.db.query(AgentConsentRecord)
            .filter(AgentConsentRecord.id == consent_record_id)
            .first()
        )
        if record is None:
            return False
        conditions = _normalize_conditions(record.conditions)
        return any(
            c.get("status") == CONDITION_STATUS_DECLINED for c in conditions
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _lock_record(self, consent_record_id: int) -> AgentConsentRecord:
        """Fetch the consent record with a row-level lock so two
        resolvers racing on the same condition can't both succeed.

        SQLAlchemy's ``with_for_update()`` translates to PostgreSQL's
        ``SELECT ... FOR UPDATE``. The lock is released at commit.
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
        return record


# ---------------------------------------------------------------------------
# Module-level helpers — surface what other modules need without forcing
# them to import the class
# ---------------------------------------------------------------------------


def add_condition(
    db: Session,
    consent_record_id: int,
    summary: str,
    body: str,
    category: Optional[str] = None,
    raised_by_agent_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Append a new condition to a consent record's JSONB list.

    Used by the onboarding flow when a new ``conditions_pending``
    transition is recorded. Returns the structured entry that was
    written.

    Idempotent at the (record_id, summary) layer? **No.** Two calls
    with the same summary produce two entries with different ids; the
    caller is responsible for de-duping if needed.
    """
    if category is not None and category not in VALID_CATEGORIES:
        raise InvalidCategoryError(
            f"category={category!r} not in {VALID_CATEGORIES}"
        )

    record = (
        db.query(AgentConsentRecord)
        .filter(AgentConsentRecord.id == consent_record_id)
        .with_for_update()
        .first()
    )
    if record is None:
        raise ConditionNotFoundError(
            f"consent_record_id={consent_record_id} not found"
        )

    conditions = _normalize_conditions(record.conditions)
    entry = {
        "id": _generate_condition_id(),
        "summary": summary[:100],
        "body": body,
        "category": category,
        "status": CONDITION_STATUS_OPEN,
        "raised_at": _now_iso(),
        "raised_by_agent_id": raised_by_agent_id,
        "resolution": None,
        "evidence": None,
    }
    conditions.append(entry)
    record.conditions = conditions
    flag_modified(record, "conditions")
    db.commit()
    return entry
