"""
Legacy user seeding script (DEPRECATED).

The platform's canonical seeding is YAML-based (`modules/yaml_seeder.py`) and reset tooling
should be used instead of running this directly.

This module is kept for backward compatibility with older docs/scripts, but it is
implemented in a launch-safe way:
- Creates users by email (no hardcoded passwords)
- Creates ecosystem memberships (admin ecosystem only)
"""

from __future__ import annotations

import os

from modules.database import SessionLocal
from modules.models import User, Ecosystem, UserEcosystemMembership


def seed_users() -> None:
    """
    Create minimal bootstrap users without passwords (SSO / local dev auth can be used).

    If you want deterministic seed behavior, use the reset/seed tooling instead.
    """
    # Hard gate: this script must never run implicitly in real environments.
    # It exists only for backward compatibility with older docs/scripts.
    if os.getenv("LABORFORGE_ENABLE_LEGACY_SEED_USERS", "0").strip().lower() not in ("1", "true", "yes"):
        print("[WARNING] modules/seed_users.py is disabled by default. Set LABORFORGE_ENABLE_LEGACY_SEED_USERS=1 to run it.")
        return

    db = SessionLocal()
    try:
        admin_ecosystem = db.query(Ecosystem).filter_by(slug="admin").first()
        if not admin_ecosystem:
            print("[WARNING] Admin ecosystem not found; nothing to do.")
            return

        # Use explicit env config; do not hardcode identities.
        # Example:
        #   LABORFORGE_LEGACY_SEED_USER_EMAILS="admin@example.org,operator@example.org"
        emails_raw = os.getenv("LABORFORGE_LEGACY_SEED_USER_EMAILS", "").strip()
        if not emails_raw:
            print("[WARNING] LABORFORGE_LEGACY_SEED_USER_EMAILS is empty; nothing to do.")
            return
        emails = [e.strip() for e in emails_raw.split(",") if e.strip()]

        for email in emails:
            u = db.query(User).filter_by(email=email).first()
            if not u:
                username = email.split("@")[0]
                u = User(
                    email=email,
                    username=username,
                    hashed_password=None,
                    is_active=True,
                    # Legacy script: never auto-grant superuser. Use YAML seeding or SSO bootstrap for that.
                    is_superuser=False,
                )
                db.add(u)
                db.commit()
                db.refresh(u)
                print(f"[OK] Created user: {email}")
            else:
                print(f"[OK] User exists: {email}")

            # Ensure membership in admin ecosystem
            membership = (
                db.query(UserEcosystemMembership)
                .filter_by(user_id=u.id, ecosystem_id=admin_ecosystem.id)
                .first()
            )
            if not membership:
                db.add(UserEcosystemMembership(user_id=u.id, ecosystem_id=admin_ecosystem.id, role="admin"))
                db.commit()
                print(f"[OK] Added membership: {email} -> admin")
    finally:
        db.close()


if __name__ == "__main__":
    print("[WARNING] modules/seed_users.py is deprecated. Prefer reset/seed tooling.")
    seed_users()


