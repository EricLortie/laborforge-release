"""admin pg_signal_backend grant and ownership backstop

Closes the drift between docker/initdb/01-rls-roles.sh and the RLS-roles
backstop migration (a1c7r8e5f9d2):

1. ``GRANT pg_signal_backend TO laborforge_admin`` — the initdb script has
   carried this since the safe_upgrade feature landed (``lf db_migrate
   safe_upgrade`` terminates lingering app-role sessions via
   ``pg_terminate_backend`` and fails without the membership), but the
   migration path never granted it. Clusters bootstrapped via the migration
   backstop (rather than a fresh initdb volume) therefore fail safe_upgrade.

2. Ownership transfer of public tables/sequences/views to the admin role —
   mirrors the initdb script's loop so future migrations can ALTER TABLE
   without superuser escalation on migration-bootstrapped clusters.

Both steps are idempotent and privilege-guarded: they no-op (with a NOTICE)
when the migration runs under a role without the needed privilege, exactly
like a1c7r8e5f9d2's role-creation block.

Revision ID: b3f2a8d91c04
Revises: c5247909820e
Create Date: 2026-07-02 14:30:00.000000
"""
from __future__ import annotations

import os
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'b3f2a8d91c04'
down_revision: Union[str, Sequence[str], None] = 'c5247909820e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


ADMIN_USER = os.getenv("LABORFORGE_ADMIN_USER", "laborforge_admin")


def upgrade() -> None:
    # 1. pg_signal_backend membership (superuser/CREATEROLE-with-admin only).
    op.execute(f"""
        DO $$
        DECLARE
            _has_priv boolean;
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ADMIN_USER}') THEN
                RAISE NOTICE 'Role {ADMIN_USER} absent; skipping pg_signal_backend grant';
                RETURN;
            END IF;

            SELECT rolsuper OR rolcreaterole INTO _has_priv
              FROM pg_roles WHERE rolname = current_user;

            IF NOT _has_priv THEN
                RAISE NOTICE
                    'Skipping pg_signal_backend grant: current_user % lacks privilege',
                    current_user;
                RETURN;
            END IF;

            BEGIN
                EXECUTE 'GRANT pg_signal_backend TO {ADMIN_USER}';
                RAISE NOTICE 'Granted pg_signal_backend to {ADMIN_USER}';
            EXCEPTION WHEN insufficient_privilege THEN
                RAISE NOTICE
                    'Could not grant pg_signal_backend as %; initdb script remains the primary path',
                    current_user;
            END;
        END
        $$;
    """)

    # 2. Ownership transfer backstop (superuser only — mirrors initdb loop).
    op.execute(f"""
        DO $$
        DECLARE
            _is_super boolean;
            obj record;
        BEGIN
            SELECT rolsuper INTO _is_super FROM pg_roles WHERE rolname = current_user;
            IF NOT _is_super THEN
                RAISE NOTICE 'Skipping ownership transfer: current_user % is not superuser', current_user;
                RETURN;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ADMIN_USER}') THEN
                RETURN;
            END IF;

            FOR obj IN
                SELECT c.relname, c.relkind
                  FROM pg_class c
                  JOIN pg_namespace n ON n.oid = c.relnamespace
                 WHERE n.nspname = 'public'
                   AND c.relkind IN ('r', 'S', 'v', 'm')
            LOOP
                EXECUTE format(
                    'ALTER %s public.%I OWNER TO %I',
                    CASE obj.relkind
                        WHEN 'r' THEN 'TABLE'
                        WHEN 'S' THEN 'SEQUENCE'
                        WHEN 'v' THEN 'VIEW'
                        WHEN 'm' THEN 'MATERIALIZED VIEW'
                    END,
                    obj.relname,
                    '{ADMIN_USER}'
                );
            END LOOP;
        END
        $$;
    """)


def downgrade() -> None:
    op.execute(f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ADMIN_USER}') THEN
                BEGIN
                    EXECUTE 'REVOKE pg_signal_backend FROM {ADMIN_USER}';
                EXCEPTION WHEN insufficient_privilege THEN
                    RAISE NOTICE 'Could not revoke pg_signal_backend as %', current_user;
                END;
            END IF;
        END
        $$;
    """)
    # Ownership transfer is intentionally not reversed.
