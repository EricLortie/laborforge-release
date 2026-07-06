"""Plugin execution governance — per-ecosystem quotas + risk tiering.

Phase 4 of the tenant plugin system: bounds how much tenant code an ecosystem can
run (concurrent + monthly, counted from ``plugin_executions``) and assigns each
execution a risk tier (``auto`` / ``guard_sync`` / ``human``) that decides
oversight. Limits come from cascading config (``plugins.quota.*``) with the
authoritative defaults here. See docs/plans/TENANT_PLUGIN_SYSTEM.md §4.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, List, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# Authoritative default quotas (overridable per-ecosystem via cascading config
# under settings.plugins.quota).
_DEFAULTS = {
    "max_concurrent": 8,
    "max_monthly": 5000,
    "enforcement": "enforce",  # enforce | warn | disabled
}

# Capability prefixes that force the HUMAN oversight tier.
_HIGH_RISK_CAP_PREFIXES = ("admin", "packages", "vm", "terminal")


@dataclass
class QuotaResult:
    allowed: bool
    reason: Optional[str] = None


def classify_risk_tier(plugin_row: Any) -> str:
    """Return the oversight tier for a plugin execution: auto | guard_sync | human.

    Derived from the plugin's audited ``risk_score``, its declared egress, and
    its requested capabilities. Deterministic, no-egress, low-risk plugins (the
    formula class) are ``auto``; anything reaching out or higher-risk escalates;
    high-risk capabilities require a human.
    """
    risk = int(getattr(plugin_row, "risk_score", 0) or 0)
    egress = bool(getattr(plugin_row, "egress_allowlist", None))
    caps: List[str] = list(getattr(plugin_row, "requested_capabilities", None) or [])
    high_risk_cap = any(
        str(c).split(".")[0] in _HIGH_RISK_CAP_PREFIXES for c in caps
    )
    if risk >= 65 or high_risk_cap:
        return "human"
    if risk >= 20 or egress:
        return "guard_sync"
    return "auto"


class PluginQuotaService:
    """Per-ecosystem plugin execution quotas, counted from ``plugin_executions``."""

    def __init__(self, db: Session, ecosystem_id: Optional[int]):
        self.db = db
        self.ecosystem_id = ecosystem_id

    def _limits(self) -> dict:
        if self.ecosystem_id is None:
            return dict(_DEFAULTS)
        try:
            from modules.cascading_config import CascadingConfigManager

            settings = CascadingConfigManager(self.db).get_all_settings_for_ecosystem(
                self.ecosystem_id
            )
            q = (settings.get("plugins") or {}).get("quota") or {}
            return {
                "max_concurrent": int(q.get("max_concurrent", _DEFAULTS["max_concurrent"])),
                "max_monthly": int(q.get("max_monthly", _DEFAULTS["max_monthly"])),
                "enforcement": str(q.get("enforcement", _DEFAULTS["enforcement"])),
            }
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("[PLUGIN_QUOTA] limits load failed: %s", exc)
            return dict(_DEFAULTS)

    def check(self) -> QuotaResult:
        """Fail-open: any error checking the quota lets the execution proceed."""
        limits = self._limits()
        if limits["enforcement"] == "disabled":
            return QuotaResult(True)
        try:
            from modules.models import PluginExecution

            concurrent = (
                self.db.query(PluginExecution)
                .filter(
                    PluginExecution.ecosystem_id == self.ecosystem_id,
                    PluginExecution.status == "running",
                )
                .count()
            )
            if concurrent >= limits["max_concurrent"]:
                reason = f"max concurrent plugin executions ({limits['max_concurrent']}) reached"
                return QuotaResult(limits["enforcement"] == "warn", reason)

            month_start = datetime.now(timezone.utc).replace(
                day=1, hour=0, minute=0, second=0, microsecond=0
            )
            monthly = (
                self.db.query(PluginExecution)
                .filter(
                    PluginExecution.ecosystem_id == self.ecosystem_id,
                    PluginExecution.started_at >= month_start,
                )
                .count()
            )
            if monthly >= limits["max_monthly"]:
                reason = f"monthly plugin execution limit ({limits['max_monthly']}) reached"
                return QuotaResult(limits["enforcement"] == "warn", reason)
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("[PLUGIN_QUOTA] check failed (fail-open): %s", exc)
            return QuotaResult(True)
        return QuotaResult(True)
