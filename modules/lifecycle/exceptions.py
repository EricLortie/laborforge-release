"""Save-time validation exceptions.

Raised by the lifecycle dispatcher when a registered ``SaveTimeValidator``
returns ``ValidationResult(valid=False)`` in strict mode. The exception
carries the structured result so API layers can surface field-level
errors to clients without re-parsing log messages.
"""

from __future__ import annotations

from typing import List

from modules.lifecycle.results import ValidationResult


class SaveTimeValidationError(Exception):
    """One or more save-time validators rejected the pending flush.

    ``results`` carries every failure that fired in this flush — not just
    the first one. The dispatcher collects them all before raising so the
    user/operator sees the complete set of issues, not whack-a-mole.

    ``entity_label`` is a human-friendly identifier for the entity that
    triggered the error (e.g. ``"Agent(slug='ada-lovelace')"``) so log
    lines and API responses are self-explanatory without cross-referencing.
    """

    def __init__(
        self,
        results: List[ValidationResult],
        *,
        entity_label: str = "<unknown entity>",
    ) -> None:
        self.results = results
        self.entity_label = entity_label
        # Build a single readable summary for the default str(exc) view.
        reasons = "; ".join(
            f"{r.field or 'entity'}: {r.reason}" for r in results if not r.valid
        )
        super().__init__(
            f"Save-time validation rejected {entity_label}: {reasons}"
        )

    @property
    def failures(self) -> List[ValidationResult]:
        """Just the failing results (filtered from ``self.results``)."""
        return [r for r in self.results if not r.valid]

    def to_dict(self) -> dict:
        """API-friendly serialization. Suitable for a 422 response body."""
        return {
            "entity": self.entity_label,
            "failures": [
                {
                    "field": r.field,
                    "reason": r.reason,
                    "recoverability": r.recoverability.value,
                    "metadata": r.metadata,
                }
                for r in self.failures
            ],
        }
