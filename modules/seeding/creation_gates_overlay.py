"""
Seed-time overlay for platform creation gates (launch lockdown).

Admin ecosystem YAML seeds ``feature_flags.agent_management.creation_enabled``
and ``feature_flags.ecosystem_management.creation_enabled`` as ``false`` (launch
lockdown). Import/seed paths bypass the gate via ``system_bootstrap=True``, but
REST/UI creation honors the cascaded flags.

Reset profiles export ``ENABLE_AGENT_CREATION`` / ``ENABLE_ECOSYSTEM_CREATION``
(from the CLI custom-seed toggles). When set, this module patches the admin
ecosystem (id=1) after seed so the chosen posture survives every other seed step.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

logger = logging.getLogger(__name__)

_ENV_AGENT = "ENABLE_AGENT_CREATION"
_ENV_ECOSYSTEM = "ENABLE_ECOSYSTEM_CREATION"


def _parse_env_bool(name: str) -> Optional[bool]:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return None
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    logger.warning(
        "Ignoring invalid %s=%r (want 1/0/true/false)",
        name,
        os.getenv(name),
    )
    return None


def apply_to_settings(
    settings: Optional[Dict[str, Any]],
    *,
    agent_creation: Optional[bool] = None,
    ecosystem_creation: Optional[bool] = None,
) -> Dict[str, Any]:
    """Return a copy of *settings* with creation gate flags patched."""
    if agent_creation is None and ecosystem_creation is None:
        return dict(settings or {})

    out = dict(settings or {})
    feature_flags = dict(out.get("feature_flags") or {})

    if agent_creation is not None:
        agent_mgmt = dict(feature_flags.get("agent_management") or {})
        agent_mgmt["creation_enabled"] = agent_creation
        feature_flags["agent_management"] = agent_mgmt

    if ecosystem_creation is not None:
        eco_mgmt = dict(feature_flags.get("ecosystem_management") or {})
        eco_mgmt["creation_enabled"] = ecosystem_creation
        feature_flags["ecosystem_management"] = eco_mgmt

    out["feature_flags"] = feature_flags
    return out


def apply_post_seed(db: Session) -> int:
    """
    Patch admin ecosystem creation gates when reset env vars are set.

    Returns the number of ecosystems updated (0 or 1).
    """
    agent = _parse_env_bool(_ENV_AGENT)
    ecosystem = _parse_env_bool(_ENV_ECOSYSTEM)
    if agent is None and ecosystem is None:
        return 0

    from modules.models import Ecosystem

    admin = db.query(Ecosystem).filter(Ecosystem.id == 1).first()
    if admin is None:
        logger.warning("Creation gates overlay: admin ecosystem (id=1) not found")
        return 0

    new_settings = apply_to_settings(
        admin.settings,
        agent_creation=agent,
        ecosystem_creation=ecosystem,
    )
    if new_settings == (admin.settings or {}):
        return 0

    admin.settings = new_settings
    flag_modified(admin, "settings")
    db.flush()
    logger.info(
        "Creation gates overlay on admin ecosystem: agent_creation=%s ecosystem_creation=%s",
        agent,
        ecosystem,
    )
    return 1
