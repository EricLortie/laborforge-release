"""Canonical ``ValidationResult`` shape for save-time + integrity checks.

Replaces the 4 incompatible ``ValidationResult`` dataclasses scattered
across:
- ``modules/agents/response_validator.py:36``
- ``modules/workflows/nodes/mixins/validatable.py:29``
- ``modules/validation/tool_validation.py:35``
- ``modules/schema_definitions.py:17`` / ``modules/migration/validator.py:52``

Pre-existing classes are not deleted in this PR (too much surface area
for one commit); follow-up work migrates callers over.
"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import Any, Dict, Optional

from modules.lifecycle.states import RecoverabilityStatus


# Note: ``field`` from ``dataclasses`` is imported as ``dataclass_field``
# so the local ``field`` attribute name (which carries semantic meaning —
# "which entity field failed validation") does not shadow it inside the
# class body. Otherwise Python evaluates the default in the order the
# class body lines run and trips over a NoneType call.
@dataclass(frozen=True)
class ValidationResult:
    """Result of a save-time or integrity-time validation.

    Immutable on purpose — once a validator reports a result, callers
    pass it around (to logs, to the API response, to integrity
    rollups). Mutability there would be a footgun.

    Fields
    ------
    valid
        Pass/fail. The single primary signal.
    reason
        Human-readable explanation. Required when ``valid=False``.
    field
        The entity field the failure is attributed to (e.g. ``"model"``,
        ``"provider"``). Lets the API surface the failure inline next to
        the offending input instead of as a generic banner.
    recoverability
        ``AUTO`` (system will resolve, e.g. by next probe / sync) vs.
        ``MANUAL`` (operator must act, e.g. by reconfiguring the agent).
        Drives which dashboard surface this lands on.
    metadata
        Free-form structured context. Validators include whatever the
        operator queue / debug view needs (the bad model id, the
        catalog count at check time, the snapshot age, etc.).
    """

    valid: bool
    reason: Optional[str] = None
    field: Optional[str] = None
    recoverability: RecoverabilityStatus = RecoverabilityStatus.AUTO
    metadata: Dict[str, Any] = dataclass_field(default_factory=dict)

    @classmethod
    def ok(cls) -> "ValidationResult":
        """Shorthand for a passing result (no reason needed)."""
        return cls(valid=True)

    @classmethod
    def fail(
        cls,
        reason: str,
        *,
        field: Optional[str] = None,
        recoverability: RecoverabilityStatus = RecoverabilityStatus.AUTO,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> "ValidationResult":
        """Shorthand for a failing result. Reason is required.

        Default recoverability is ``AUTO`` — most save-time failures are
        recoverable just by the user fixing their input. Pass
        ``MANUAL`` when the system can't recover even after operator
        action on this single entity (e.g. the catalog hasn't been
        synced for any provider).
        """
        return cls(
            valid=False,
            reason=reason,
            field=field,
            recoverability=recoverability,
            metadata=metadata or {},
        )

    def __post_init__(self) -> None:
        # Frozen dataclass — enforce invariant via post_init.
        if not self.valid and not self.reason:
            raise ValueError(
                "ValidationResult(valid=False) requires a non-empty `reason` so "
                "the failure can be explained to the user / operator."
            )
