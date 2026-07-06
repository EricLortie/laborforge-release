"""Lifecycle discipline: canonical vocabulary + save-time validation.

The platform has accreted at least four ``ValidationResult`` classes,
three circuit/breaker state enums, and a dozen ad-hoc status strings
across services. This module is the canonical home for:

- **Status vocabulary** (`LifecycleState`, `RecoverabilityStatus`)
- **Validation results** (`ValidationResult`)
- **Save-time validator registry** (`@validates_save` decorator,
  SQLAlchemy ``before_flush`` event dispatcher)
- **Structured save-time exceptions** (`SaveTimeValidationError`)

Why this exists
---------------
Before Phase 6, ``validate_model_for_agent`` lived in
``modules/providers/capability_validator.py`` but was called from
exactly one place — a dedicated "preview validation" API endpoint —
while every actual write path (the create_agent API, package install,
federation import, agent clone) wrote straight to the DB without
validation. The bad model id ``inclusionai/ling-2.6-flash`` ended up in
20+ shipped agent packages and 3 stuck circuit breakers as a result.

Hooking validators via SQLAlchemy ``before_flush`` covers every write
path uniformly. New entity types only need to register
``@validates_save`` decorators; the dispatcher handles the rest.

Modes
-----
The dispatcher reads ``session.info["lifecycle_mode"]``:

- ``"strict"`` (default) — validation failure raises
  ``SaveTimeValidationError`` and the transaction aborts.
- ``"permissive"`` — validation failure logs a warning and a structured
  record but does not block the save. Used by seed paths so YAML
  packages with known-bad references (e.g. a model that's been
  deprecated) don't hard-break ``lf reset``. Strict mode is used for
  API writes; permissive mode for seed.

See: ``docs/architecture/RESOURCE_GOVERNANCE_PLAN.md`` Phase 6.
"""

from __future__ import annotations

from modules.lifecycle.exceptions import SaveTimeValidationError
from modules.lifecycle.registry import (
    clear_registry,
    registered_validators,
    validates_save,
)
from modules.lifecycle.results import ValidationResult
from modules.lifecycle.states import LifecycleState, RecoverabilityStatus

# Importing the dispatcher installs the SQLAlchemy ``before_flush``
# listener as a side-effect. Keep this import here so any code that
# does ``import modules.lifecycle`` gets the gate wired automatically.
from modules.lifecycle.dispatcher import (  # noqa: E402
    MODE_PERMISSIVE,
    MODE_STRICT,
    LIFECYCLE_MODE_KEY,
    permissive_lifecycle,
)

__all__ = [
    "LifecycleState",
    "RecoverabilityStatus",
    "ValidationResult",
    "SaveTimeValidationError",
    "validates_save",
    "registered_validators",
    "clear_registry",
    "permissive_lifecycle",
    "MODE_PERMISSIVE",
    "MODE_STRICT",
    "LIFECYCLE_MODE_KEY",
]
