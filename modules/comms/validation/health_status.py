"""Health status dataclasses produced by the validation framework."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Optional, Set


class ProviderHealthState(str, Enum):
    HEALTHY = "healthy"          # all checks passed
    DEGRADED = "degraded"        # auth ok, some capabilities missing
    UNREACHABLE = "unreachable"  # network failure
    MISCONFIGURED = "misconfigured"  # secrets bad / format wrong
    PENDING = "pending"          # not yet validated


@dataclass(frozen=True)
class ProviderHealthStatus:
    """Result of one validation pass."""
    state: ProviderHealthState
    available_capabilities: Set[str]
    declared_capabilities: Set[str]
    last_check: datetime
    last_error: Optional[str] = None
    latency_ms: Optional[float] = None

    @classmethod
    def misconfigured(
        cls, *, declared: Set[str], reason: str
    ) -> "ProviderHealthStatus":
        return cls(
            state=ProviderHealthState.MISCONFIGURED,
            available_capabilities=set(),
            declared_capabilities=declared,
            last_check=datetime.now(timezone.utc),
            last_error=reason,
        )

    @classmethod
    def unreachable(
        cls, *, declared: Set[str], reason: str
    ) -> "ProviderHealthStatus":
        return cls(
            state=ProviderHealthState.UNREACHABLE,
            available_capabilities=set(),
            declared_capabilities=declared,
            last_check=datetime.now(timezone.utc),
            last_error=reason,
        )

    @classmethod
    def healthy(
        cls,
        *,
        declared: Set[str],
        available: Optional[Set[str]] = None,
        latency_ms: Optional[float] = None,
    ) -> "ProviderHealthStatus":
        avail = available if available is not None else set(declared)
        # Drop to degraded if any declared capability isn't actually available.
        is_degraded = avail != declared and avail.issubset(declared)
        return cls(
            state=(
                ProviderHealthState.DEGRADED
                if is_degraded
                else ProviderHealthState.HEALTHY
            ),
            available_capabilities=avail,
            declared_capabilities=declared,
            last_check=datetime.now(timezone.utc),
            latency_ms=latency_ms,
        )
