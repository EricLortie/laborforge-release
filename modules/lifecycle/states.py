"""Canonical lifecycle + recoverability enums.

These replace the scattered status strings across the codebase:
- 4 ``ValidationResult`` classes (response_validator, validatable mixin,
  tool_validation, schema_definitions)
- 3 circuit/breaker state enums (comms reliability, voice resilience,
  ProviderCircuitBreaker.state column)
- ``RegistryHealthStatus``, ``HealthStatus``, ``ProviderHealthState``,
  ``PlatformState``, ``BreakerState``, ``CircuitState``, etc.

New code should reach for these first. Pre-existing enums are not
deleted in this PR (too much surface area); follow-up work will
migrate callers over.
"""

from __future__ import annotations

import enum


class LifecycleState(str, enum.Enum):
    """Coarse lifecycle state for any platform entity.

    Maps to the four-axis Agent model (is_active / lifecycle_status /
    consent_status / awaiting_onboarding) by collapsing to the most
    operationally-useful summary.

    Not a replacement for those columns — they carry information this
    enum can't encode. Use this for cross-entity status views (a
    platform-level dashboard that summarises agent/ecosystem/integration
    state under one vocabulary).
    """

    ACTIVE = "active"
    """Operational, runnable, no known issues."""

    DEGRADED = "degraded"
    """Operating with reduced capacity or known transient issues; auto-
    recovery expected."""

    BLOCKED = "blocked"
    """Cannot operate due to a structural issue (invalid config, missing
    credential, unresolvable external reference). Operator action
    required — won't self-heal."""

    DISABLED = "disabled"
    """Intentionally turned off (by operator, by integrity check, by
    consent flow). Not a fault — a choice."""

    UNKNOWN = "unknown"
    """State could not be determined (e.g. probe hasn't run yet,
    catalog not synced). Distinct from ACTIVE because absence of signal
    is not signal of health."""


class RecoverabilityStatus(str, enum.Enum):
    """How a problem will be resolved.

    Used on integrity check results, validation failures, and breaker
    rows so dashboards can separate "transient noise" from "requires
    operator action."

    The platform integrity system today collapses these into one
    ``fail`` bucket — a 4am Celery flap reads the same as a circuit
    breaker referencing a model that doesn't exist on OpenRouter. The
    latter needs a human; the former heals itself.
    """

    AUTO = "auto"
    """System will recover without human intervention (retry, probe,
    next scheduled run, etc.)."""

    MANUAL = "manual"
    """Won't recover without operator action. Surface in the
    ``RequiresOperatorAction`` queue, not the general degradation
    noise."""
