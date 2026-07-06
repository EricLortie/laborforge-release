"""
Canonical helpers for organizational seed configuration.

This keeps org role seeding and validation on the same source path so we do not
quietly diverge between bootstrap phases.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

import yaml


ORG_ROLES_YAML_CANDIDATES = (
    Path("imports/packages/platform/system/org_roles.yaml"),
    Path("imports/system/org_roles.yaml"),
)


def get_org_roles_yaml_path() -> Optional[Path]:
    """Return the first canonical org roles config path that exists."""
    for candidate in ORG_ROLES_YAML_CANDIDATES:
        if candidate.exists():
            return candidate
    return None


def load_org_roles_config() -> Optional[Dict[str, Any]]:
    """Load the canonical org roles config, if present."""
    config_path = get_org_roles_yaml_path()
    if not config_path:
        return None
    with open(config_path, "r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}
