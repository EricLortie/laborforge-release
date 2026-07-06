"""
Osprey verdict consumer.

Ingests verdict payloads, validates schema and lineage, deduplicates,
and persists to the OspreyVerdict table. Does NOT apply effects; that
is the enforcement service's responsibility (Slice 3).
"""

import logging
from typing import Dict, Any, Optional, Tuple

from sqlalchemy.orm import Session

from modules.integrations.osprey.contracts import OspreyVerdictV1
from modules.models import OspreyEventOutbox, OspreyVerdict

logger = logging.getLogger(__name__)


class VerdictValidationError(Exception):
    """Raised when a verdict fails validation."""


class Consumer:
    """Ingest and persist Osprey verdicts with strict validation."""

    def __init__(self, db: Session):
        self.db = db

    def ingest(self, raw: Dict[str, Any]) -> Tuple[Optional[OspreyVerdict], Optional[str]]:
        """Validate and persist a verdict payload.

        Returns (verdict_row, None) on success, or (None, error_message) on failure.
        """
        try:
            verdict = OspreyVerdictV1(**raw)
        except Exception as e:
            logger.warning("Verdict schema validation failed: %s", e)
            return None, f"Schema validation: {e}"

        ecosystem_id = verdict.tenant.ecosystem_id

        lineage_error = self._validate_lineage(verdict.event_id, ecosystem_id)
        if lineage_error:
            return None, lineage_error

        if self._is_duplicate(verdict.verdict_id, ecosystem_id):
            logger.debug("Duplicate verdict %s for ecosystem %s", verdict.verdict_id, ecosystem_id)
            existing = (
                self.db.query(OspreyVerdict)
                .filter(
                    OspreyVerdict.ecosystem_id == ecosystem_id,
                    OspreyVerdict.verdict_id == verdict.verdict_id,
                )
                .first()
            )
            return existing, None

        row = OspreyVerdict(
            verdict_id=verdict.verdict_id,
            event_id=verdict.event_id,
            ecosystem_id=ecosystem_id,
            outcome=verdict.decision.outcome,
            severity=verdict.decision.severity,
            confidence=verdict.decision.confidence,
            effects=[e.model_dump(mode="json") for e in verdict.effects],
            explanations=verdict.explanations.model_dump(mode="json"),
            raw_payload=raw,
            applied=False,
        )
        self.db.add(row)
        self.db.flush()
        logger.info("Persisted verdict %s for ecosystem %s (outcome=%s)", verdict.verdict_id, ecosystem_id, verdict.decision.outcome)
        return row, None

    def _validate_lineage(self, event_id: str, ecosystem_id: int) -> Optional[str]:
        """Verify that the referenced event exists and belongs to the claimed ecosystem."""
        outbox_row = (
            self.db.query(OspreyEventOutbox)
            .filter(
                OspreyEventOutbox.event_id == event_id,
            )
            .first()
        )
        if not outbox_row:
            return f"Lineage check failed: event_id '{event_id}' not found in outbox"
        if outbox_row.ecosystem_id != ecosystem_id:
            logger.error(
                "Lineage mismatch: verdict claims ecosystem %s but event belongs to %s",
                ecosystem_id,
                outbox_row.ecosystem_id,
            )
            return f"Lineage mismatch: event ecosystem {outbox_row.ecosystem_id} != verdict ecosystem {ecosystem_id}"
        return None

    def _is_duplicate(self, verdict_id: str, ecosystem_id: int) -> bool:
        return (
            self.db.query(OspreyVerdict)
            .filter(
                OspreyVerdict.ecosystem_id == ecosystem_id,
                OspreyVerdict.verdict_id == verdict_id,
            )
            .count()
            > 0
        )
