"""
Governance-role registry (config-driven).

The single source of truth for *which agents count* toward the governance
posture signal lives in ``imports/packages/platform/system/federation_posture.yaml``
— NOT in this code and NOT in agent names. Roles match live agents by
capability, tag, or (last resort) slug. Adding a governance role, or making a
new agent count, is a config edit with no code change and no manifest re-sign.

This keeps the feature tenant-agnostic and extensible: a tenant's own
compliance-auditor agent that declares ``consent_auditing`` is picked up by the
existing ``ethics_oversight`` role automatically.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional

import yaml

from modules.federation.posture._paths import FEDERATION_POSTURE_CONFIG

logger = logging.getLogger(__name__)


@dataclass
class GovernanceRole:
    role: str
    title: str
    description: str
    capabilities_any: List[str] = field(default_factory=list)
    tags_any: List[str] = field(default_factory=list)
    slugs_any: List[str] = field(default_factory=list)

    def matches(
        self,
        *,
        slug: str,
        capabilities: Optional[Iterable[str]],
        tags: Optional[Iterable[str]],
    ) -> bool:
        caps = {c for c in (capabilities or []) if isinstance(c, str)}
        tagset = {t for t in (tags or []) if isinstance(t, str)}
        if self.slugs_any and slug in set(self.slugs_any):
            return True
        if self.capabilities_any and caps & set(self.capabilities_any):
            return True
        if self.tags_any and tagset & set(self.tags_any):
            return True
        return False


_cache: Optional[List[GovernanceRole]] = None


def reset_cache() -> None:
    """Test hook — drop the parsed-config cache."""
    global _cache
    _cache = None


def _parse(raw: Dict) -> List[GovernanceRole]:
    roles: List[GovernanceRole] = []
    for item in (raw or {}).get("governance_roles", []) or []:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        if not role:
            continue
        match = item.get("match") or {}
        roles.append(
            GovernanceRole(
                role=role,
                title=item.get("title") or role,
                description=item.get("description") or "",
                capabilities_any=list(match.get("capabilities_any") or []),
                tags_any=list(match.get("tags_any") or []),
                slugs_any=list(match.get("slugs_any") or []),
            )
        )
    return roles


def load_governance_roles(
    config_path: Optional[Path] = None,
) -> List[GovernanceRole]:
    """Load (and cache) the governance role registry.

    Missing/unreadable config is non-fatal: it yields an empty registry, so the
    facet simply reports zero governance agents rather than crashing the
    public posture endpoint.
    """
    global _cache
    if config_path is None and _cache is not None:
        return _cache

    path = Path(config_path) if config_path else FEDERATION_POSTURE_CONFIG
    roles: List[GovernanceRole] = []
    try:
        if path.exists():
            with open(path, "r", encoding="utf-8") as f:
                raw = yaml.safe_load(f) or {}
            roles = _parse(raw)
        else:
            logger.warning("federation_posture.yaml not found at %s", path)
    except Exception as e:  # pragma: no cover - defensive
        logger.warning("Failed to load federation_posture.yaml: %s", e)
        roles = []

    if config_path is None:
        _cache = roles
    return roles
