"""Typed parser for ``ecosystem.settings.comms_preferences``.

Validates the per-tenant routing config at the boundary between the JSONB
settings column and the router. Lifts strings into enums, resolves missing
fields, and raises a single typed error so misconfiguration shows up as
a clean message instead of a KeyError deep in the router.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Mapping, Optional


class RoutePattern(str, Enum):
    PRIMARY_FALLBACK = "primary_fallback"
    PURPOSE_ROUTED = "purpose_routed"
    FANOUT = "fanout"


class CommsPreferencesError(ValueError):
    """The ecosystem's comms_preferences blob is malformed."""


@dataclass(frozen=True)
class ChannelRouteSpec:
    """Resolved routing config for one channel.

    Exactly one of ``primary``, ``by_purpose``, or ``providers`` is set
    depending on ``pattern``. Validation lives in
    :meth:`TenantCommsPreferences.parse` — by the time you hold one of
    these, the shape is guaranteed.
    """
    channel: str
    pattern: RoutePattern

    # primary_fallback
    primary: Optional[str] = None
    fallback: Optional[str] = None

    # purpose_routed
    by_purpose: Mapping[str, str] = field(default_factory=dict)
    default: Optional[str] = None

    # fanout
    providers: List[str] = field(default_factory=list)
    fanout_options: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class BudgetSpec:
    """Per-tenant budget caps. ``by_channel`` overrides the global cap for
    a specific channel."""
    daily_usd: Optional[float] = None
    monthly_usd: Optional[float] = None
    by_channel: Mapping[str, Mapping[str, float]] = field(default_factory=dict)


@dataclass(frozen=True)
class TenantCommsPreferences:
    """The whole ``ecosystem.settings.comms_preferences`` blob, typed."""
    by_channel: Mapping[str, ChannelRouteSpec]
    budgets: BudgetSpec = field(default_factory=BudgetSpec)
    anomaly_action_mode: str = "warn"  # 'warn' | 'block'
    # Per-channel TCPA-style time-window config. See
    # modules.comms.compliance.tcpa for the schema. Empty = default
    # 8am-9pm recipient-local window. Channel keys override 'default'.
    tcpa_windows: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)

    # ----- parser ----------------------------------------------------------

    @classmethod
    def parse(cls, raw: Optional[Mapping[str, Any]]) -> "TenantCommsPreferences":
        """Parse the raw JSONB blob; tolerates None/empty.

        Raises :class:`CommsPreferencesError` on shape problems. We default
        permissively (empty preferences = no routing configured = router
        returns NoProviderAvailable) so a missing key doesn't crash the
        request path.
        """
        if not raw:
            return cls(
                by_channel={}, budgets=BudgetSpec(),
                anomaly_action_mode="warn", tcpa_windows={},
            )

        # Reserved top-level keys that aren't per-channel routing specs.
        _reserved = {"budgets", "anomaly_action_mode", "tcpa_windows"}

        by_channel: Dict[str, ChannelRouteSpec] = {}
        for key, value in raw.items():
            if key in _reserved:
                continue
            if not isinstance(value, Mapping):
                raise CommsPreferencesError(
                    f"comms_preferences.{key} must be a mapping, got {type(value).__name__}"
                )
            by_channel[key] = cls._parse_channel(key, value)

        budgets_raw = raw.get("budgets") or {}
        if not isinstance(budgets_raw, Mapping):
            raise CommsPreferencesError("comms_preferences.budgets must be a mapping")
        budgets = BudgetSpec(
            daily_usd=_opt_float(budgets_raw.get("daily_usd")),
            monthly_usd=_opt_float(budgets_raw.get("monthly_usd")),
            by_channel=dict(budgets_raw.get("by_channel") or {}),
        )

        action_mode = str(raw.get("anomaly_action_mode") or "warn").lower()
        if action_mode not in ("warn", "block"):
            raise CommsPreferencesError(
                f"anomaly_action_mode must be 'warn' or 'block', got {action_mode!r}"
            )

        tcpa_raw = raw.get("tcpa_windows") or {}
        if not isinstance(tcpa_raw, Mapping):
            raise CommsPreferencesError("comms_preferences.tcpa_windows must be a mapping")
        # Validate each entry has the right shape (don't fully resolve yet —
        # the TCPA module owns time parsing). Just check it's a mapping.
        for k, v in tcpa_raw.items():
            if not isinstance(v, Mapping):
                raise CommsPreferencesError(
                    f"comms_preferences.tcpa_windows.{k} must be a mapping with "
                    f"'start' and 'end' keys, got {type(v).__name__}"
                )

        return cls(
            by_channel=by_channel,
            budgets=budgets,
            anomaly_action_mode=action_mode,
            tcpa_windows=dict(tcpa_raw),
        )

    # ----- channel-level parsing -------------------------------------------

    @staticmethod
    def _parse_channel(channel: str, raw: Mapping[str, Any]) -> ChannelRouteSpec:
        pattern_raw = raw.get("pattern")
        if not pattern_raw:
            raise CommsPreferencesError(
                f"comms_preferences.{channel} is missing required 'pattern'"
            )
        try:
            pattern = RoutePattern(str(pattern_raw))
        except ValueError as exc:
            raise CommsPreferencesError(
                f"comms_preferences.{channel}.pattern must be one of "
                f"{[p.value for p in RoutePattern]}, got {pattern_raw!r}"
            ) from exc

        if pattern == RoutePattern.PRIMARY_FALLBACK:
            primary = raw.get("primary")
            if not primary:
                raise CommsPreferencesError(
                    f"comms_preferences.{channel} primary_fallback requires 'primary'"
                )
            return ChannelRouteSpec(
                channel=channel,
                pattern=pattern,
                primary=str(primary),
                fallback=str(raw["fallback"]) if raw.get("fallback") else None,
            )

        if pattern == RoutePattern.PURPOSE_ROUTED:
            by_purpose = raw.get("by_purpose") or {}
            if not isinstance(by_purpose, Mapping) or not by_purpose:
                raise CommsPreferencesError(
                    f"comms_preferences.{channel} purpose_routed requires non-empty by_purpose"
                )
            return ChannelRouteSpec(
                channel=channel,
                pattern=pattern,
                by_purpose={str(k): str(v) for k, v in by_purpose.items()},
                default=str(raw["default"]) if raw.get("default") else None,
            )

        if pattern == RoutePattern.FANOUT:
            providers = raw.get("providers") or []
            if not isinstance(providers, list) or not providers:
                raise CommsPreferencesError(
                    f"comms_preferences.{channel} fanout requires non-empty providers"
                )
            return ChannelRouteSpec(
                channel=channel,
                pattern=pattern,
                providers=[str(p) for p in providers],
                fanout_options=dict(raw.get("options") or {}),
            )

        # Should be unreachable — RoutePattern is exhaustive.
        raise CommsPreferencesError(f"unhandled pattern {pattern}")


def _opt_float(v: Any) -> Optional[float]:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None
