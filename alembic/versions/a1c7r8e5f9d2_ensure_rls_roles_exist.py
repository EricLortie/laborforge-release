"""ensure_rls_roles_exist

Idempotent backstop for the Postgres initdb script
(docker/initdb/01-rls-roles.sh). The initdb script only runs once — on the
first boot of a fresh postgres_data volume. Deployments that upgrade an
existing cluster wouldn't get the roles created.

This migration runs during every `alembic upgrade head`, under a role that
has CREATEROLE privilege (typically the postgres superuser via
ADMIN_DATABASE_URL). It ensures `laborforge_app` and `laborforge_admin` exist
and that their grants cover all current tables — so the transition from
single-role → dual-role deployments is automatic, not manual.

Passwords come from env vars injected at migration time:
  LABORFORGE_APP_PASSWORD   — required if creating app role for the first time
  LABORFORGE_ADMIN_PASSWORD — required if creating admin role for the first time

If the passwords are unset and the roles already exist, this migration leaves
the passwords untouched. If the roles don't exist and the passwords are unset,
it uses development defaults (laborforge_app_dev / laborforge_admin_dev) and
logs a WARNING — safe for dev, noisy enough to catch in prod logs.

Revision ID: a1c7r8e5f9d2
Revises: 7a1e9c0b2d4f
Create Date: 2026-04-16 16:00:00.000000
"""
from __future__ import annotations

import logging
import os
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'a1c7r8e5f9d2'
# Chain off the Phase 1 memory launch migration. The later tasks-primitive
# migration (54e0c4609724) inherits this; if a DB has already passed 54e0c4,
# alembic will just recognize this rev as "earlier" in the chain.
down_revision: Union[str, Sequence[str], None] = '6720317ccdc9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.runtime.migration")


APP_USER = os.getenv("LABORFORGE_APP_USER", "laborforge_app")
ADMIN_USER = os.getenv("LABORFORGE_ADMIN_USER", "laborforge_admin")
APP_PASSWORD_ENV = "LABORFORGE_APP_PASSWORD"
ADMIN_PASSWORD_ENV = "LABORFORGE_ADMIN_PASSWORD"


def _dev_fallback(role: str) -> str:
    """Dev-safe default password; WARNs loudly if used in what might be prod."""
    env = (os.getenv("ENVIRONMENT") or "development").lower()
    if env not in ("development", "dev", "local", "test"):
        logger.warning(
            "Using dev fallback password for role %s while ENVIRONMENT=%s. "
            "Set %s_PASSWORD env var before running migrations in production.",
            role, env, role.upper(),
        )
    return f"{role}_dev"


def upgrade() -> None:
    """Ensure RLS roles exist and have the right privileges."""
    bind = op.get_bind()

    # We need a role that CAN create roles. The migration is expected to run
    # under ADMIN_DATABASE_URL which is typically the postgres superuser or a
    # role with CREATEROLE. If we don't have CREATEROLE, the CREATE ROLE DDL
    # will fail — that's the correct error to surface.

    app_password = os.getenv(APP_PASSWORD_ENV) or _dev_fallback(APP_USER)
    admin_password = os.getenv(ADMIN_PASSWORD_ENV) or _dev_fallback(ADMIN_USER)

    # --- Roles (idempotent via DO block) ---
    # Requires CREATEROLE privilege. The migration normally runs under
    # laborforge_admin (which does NOT have CREATEROLE) — the initdb script
    # is the primary path and runs as postgres superuser. So we skip role
    # creation entirely if we lack privilege, and only re-assert roles when
    # we can. This keeps the migration idempotent across fresh + existing
    # deployments.
    op.execute(f"""
        DO $$
        DECLARE
            _has_createrole boolean;
            _has_superuser boolean;
        BEGIN
            SELECT rolcreaterole, rolsuper
              INTO _has_createrole, _has_superuser
              FROM pg_roles WHERE rolname = current_user;

            IF NOT (_has_createrole OR _has_superuser) THEN
                -- No role-mgmt privilege. Trust the initdb/superuser path.
                -- If roles don't exist this will surface later as a login
                -- failure — loud and obvious.
                RAISE NOTICE
                    'Skipping role creation: current_user % lacks CREATEROLE',
                    current_user;
                RETURN;
            END IF;

            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_USER}') THEN
                CREATE ROLE {APP_USER} LOGIN PASSWORD '{app_password}';
                RAISE NOTICE 'Created role {APP_USER}';
            END IF;

            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ADMIN_USER}') THEN
                CREATE ROLE {ADMIN_USER} LOGIN BYPASSRLS PASSWORD '{admin_password}';
                RAISE NOTICE 'Created role {ADMIN_USER} (BYPASSRLS)';
            ELSIF _has_superuser THEN
                -- Only the superuser can ALTER ROLE ... WITH BYPASSRLS.
                ALTER ROLE {ADMIN_USER} WITH BYPASSRLS;
            END IF;
        END
        $$;
    """)

    # --- Grants ---
    # Match the initdb script. These are idempotent — repeat grants are a no-op.
    db_name = bind.engine.url.database or "app_db"
    op.execute(f"GRANT CONNECT ON DATABASE {db_name} TO {APP_USER}, {ADMIN_USER};")
    # CREATE on database — required for schema-isolated pytest runs and any
    # future ops that need to build a schema without the superuser role.
    op.execute(f"GRANT CREATE ON DATABASE {db_name} TO {ADMIN_USER};")
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_USER};")
    op.execute(f"GRANT USAGE, CREATE ON SCHEMA public TO {ADMIN_USER};")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_USER};")
    op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_USER};")
    op.execute(f"GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO {ADMIN_USER};")
    op.execute(f"GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO {ADMIN_USER};")

    # --- Default privileges (for any future tables created by superuser or admin) ---
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP_USER};"
    )
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"GRANT USAGE, SELECT ON SEQUENCES TO {APP_USER};"
    )
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"GRANT ALL PRIVILEGES ON TABLES TO {ADMIN_USER};"
    )
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"GRANT ALL PRIVILEGES ON SEQUENCES TO {ADMIN_USER};"
    )
    op.execute(
        f"ALTER DEFAULT PRIVILEGES FOR ROLE {ADMIN_USER} IN SCHEMA public "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP_USER};"
    )
    op.execute(
        f"ALTER DEFAULT PRIVILEGES FOR ROLE {ADMIN_USER} IN SCHEMA public "
        f"GRANT USAGE, SELECT ON SEQUENCES TO {APP_USER};"
    )


def downgrade() -> None:
    """Revoke grants. We intentionally do NOT DROP ROLE on downgrade — dropping
    the app role would cascade into ownership issues on any table the role
    touched. Operators who truly want the roles gone should do it manually."""
    op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {APP_USER};")
    op.execute(f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {APP_USER};")
    op.execute(f"REVOKE ALL ON SCHEMA public FROM {APP_USER};")
