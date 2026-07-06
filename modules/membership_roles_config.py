"""
Canonical helpers for ecosystem membership-role seed configuration.

Mirrors ``modules/org_seed_config.py``.  The authoritative list of system-wide
membership roles lives at ``imports/packages/platform/system/membership_roles.yaml``
and drives both the seeder (``modules/seed_membership_roles.py``) and the
import reference validator (``modules/seed_reference_validation.py``) so the
two cannot quietly diverge.

The hardcoded ``SYSTEM_ROLES`` constant in ``seed_membership_roles.py`` is
retained as a fallback; see that module for the rationale.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml


MEMBERSHIP_ROLES_YAML_CANDIDATES = (
    Path("imports/packages/platform/system/membership_roles.yaml"),
    Path("imports/system/membership_roles.yaml"),
)


def get_membership_roles_yaml_path() -> Optional[Path]:
    """Return the first canonical membership-roles config path that exists."""
    for candidate in MEMBERSHIP_ROLES_YAML_CANDIDATES:
        if candidate.exists():
            return candidate
    return None


def load_membership_roles_config() -> Optional[Dict[str, Any]]:
    """Load the canonical membership-roles config, if present.

    Returns the parsed dict (with a top-level ``roles`` key), or ``None`` when
    the file is missing or cannot be parsed. Callers are expected to fall back
    to the hardcoded ``SYSTEM_ROLES`` constant in that case.
    """
    config_path = get_membership_roles_yaml_path()
    if not config_path:
        return None
    try:
        with open(config_path, "r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
    except (yaml.YAMLError, OSError):
        return None
    if not isinstance(data, dict):
        return None
    return data


def load_system_membership_roles() -> Optional[List[Dict[str, Any]]]:
    """Return the ``roles`` list from the YAML, or ``None`` on any failure.

    Convenience for callers that only want the flat role list and prefer to
    branch on ``None`` to trigger the hardcoded fallback.
    """
    config = load_membership_roles_config()
    if not config:
        return None
    roles = config.get("roles")
    if not isinstance(roles, list):
        return None
    # Drop any malformed entries (missing required fields) so a partial YAML
    # does not silently produce junk rows.
    cleaned: List[Dict[str, Any]] = []
    for entry in roles:
        if not isinstance(entry, dict):
            continue
        if not entry.get("slug") or not entry.get("display_name"):
            continue
        cleaned.append(entry)
    return cleaned or None
