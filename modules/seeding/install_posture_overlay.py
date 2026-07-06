"""
Seed-time overlay for INSTALL POSTURE — the "who is this install for?" axis,
orthogonal to the blueprint (how much to seed) and local/cloud (where inference
runs). Chosen in the Console's Setup and carried to the seed subprocess as
``LF_INSTALL_POSTURE`` (solo | team | community).

This overlay does two things after the main seed, on the admin ecosystem (id=1):

1. Persists a durable ``install_posture`` marker in ``admin.settings`` — a
   DECLARED intent anything can consult (prompts, gates, the Console's stage
   copy, the integrations audit) instead of inferring posture from data.
2. Sets posture-appropriate feature-flag defaults (registration / creation),
   so the same install behaves like the operator declared it should. The seed
   YAML ships launch-lockdown defaults; posture refines them.

Posture is a defaults bundle, NOT new enforcement machinery — every gate it
writes already exists and is honored by the cascading-config feature-flag
readers. It deliberately does not claim SaaS-grade tenant hardening.

Note the DELIBERATE NAME: ``install_posture`` — never bare ``posture`` — to
avoid colliding with the unrelated federation "posture" document
(``PostureService`` / ``GET /api/public/posture``).

Human-user PII seeding is gated SEPARATELY, at the user-seeding step in
``yaml_seeder`` and the membership-verification gate in ``run_seed`` (both read
the same env), because that decision must be made before those rows are
written — see ``install_posture_seeds_humans``.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

logger = logging.getLogger(__name__)

_ENV_POSTURE = "LF_INSTALL_POSTURE"

VALID_POSTURES = ("solo", "team", "community", "autonomous")


def get_install_posture() -> Optional[str]:
    """The declared install posture for this seed run, or None when unset
    (callers should treat unset as 'solo' — the local single-operator default)."""
    raw = (os.getenv(_ENV_POSTURE) or "").strip().lower()
    if not raw:
        return None
    if raw not in VALID_POSTURES:
        logger.warning("Ignoring invalid %s=%r (want %s)", _ENV_POSTURE, raw, "/".join(VALID_POSTURES))
        return None
    return raw


def install_posture_seeds_humans(posture: Optional[str]) -> bool:
    """Whether non-admin human users (with PII) should be seeded for this
    posture. Only 'solo' seeds the maintainer's own people/content; team,
    community, and autonomous start clean (agents and/or invited/registered
    humans are the population). Unset defaults to solo (seed humans) to
    preserve prior behavior."""
    return posture in (None, "solo")


def posture_feature_flags(posture: Optional[str]) -> Dict[str, Optional[bool]]:
    """Registration/creation flag intent per posture. None = leave the seeded
    default untouched. The gradient runs private → open, plus an agent-first
    corner:
      solo       → private single-operator: nothing opened up
      team       → invite-based real users: user creation on, public signup off
      community  → open/curated: public signup + ecosystem creation on
      autonomous → agents are the population, humans observe: everything human
                   closed (no signup, no user/ecosystem creation)
    """
    if posture == "team":
        return {"public_signup": False, "admin_can_create_users": True, "ecosystem_creation": False}
    if posture == "community":
        return {"public_signup": True, "admin_can_create_users": True, "ecosystem_creation": True}
    if posture == "autonomous":
        return {"public_signup": False, "admin_can_create_users": False, "ecosystem_creation": False}
    return {}  # solo / unset: no changes


def apply_to_settings(settings: Optional[Dict[str, Any]], posture: Optional[str]) -> Dict[str, Any]:
    """Return a copy of *settings* with the install_posture marker + posture
    feature-flag defaults applied. Pure — unit-testable without a DB."""
    if not posture:
        return dict(settings or {})

    out = dict(settings or {})
    out["install_posture"] = posture

    flags = posture_feature_flags(posture)
    if flags:
        feature_flags = dict(out.get("feature_flags") or {})

        if flags.get("public_signup") is not None:
            reg = dict(feature_flags.get("registration") or {})
            reg["public_signup_enabled"] = flags["public_signup"]
            feature_flags["registration"] = reg

        if flags.get("admin_can_create_users") is not None:
            um = dict(feature_flags.get("user_management") or {})
            um["admin_can_create_users"] = flags["admin_can_create_users"]
            feature_flags["user_management"] = um

        if flags.get("ecosystem_creation") is not None:
            em = dict(feature_flags.get("ecosystem_management") or {})
            em["creation_enabled"] = flags["ecosystem_creation"]
            feature_flags["ecosystem_management"] = em

        out["feature_flags"] = feature_flags

    return out


def apply_post_seed(db: Session) -> int:
    """Persist the install posture marker + posture feature flags on admin
    ecosystem (id=1). Returns 1 when applied, 0 when unset/no-op."""
    posture = get_install_posture()
    if not posture:
        return 0

    from modules.models import Ecosystem

    admin = db.query(Ecosystem).filter(Ecosystem.id == 1).first()
    if admin is None:
        logger.warning("Install-posture overlay: admin ecosystem (id=1) not found")
        return 0

    new_settings = apply_to_settings(admin.settings, posture)
    if new_settings == (admin.settings or {}):
        return 0

    admin.settings = new_settings
    flag_modified(admin, "settings")
    db.flush()
    logger.info("Install-posture overlay: admin ecosystem posture=%s (humans_seeded=%s)",
                posture, install_posture_seeds_humans(posture))
    return 1
