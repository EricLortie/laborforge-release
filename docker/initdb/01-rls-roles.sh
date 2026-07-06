#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# LaborForge Postgres bootstrap — RLS role separation.
#
# This script runs automatically on FIRST boot of the Postgres container (when
# /var/lib/postgresql/data is empty). It creates two login roles:
#
#   laborforge_app    — connects without BYPASSRLS, so row-level security
#                       policies defined in migrations actually apply.
#                       Used by the FastAPI request path, MCP servers,
#                       and tenant-scoped Celery tasks.
#
#   laborforge_admin  — connects with BYPASSRLS, used for operations that
#                       legitimately need to see across tenants: Alembic
#                       migrations, seeders, backup jobs, cross-tenant
#                       reconciliation, GDPR purges.
#
# The bootstrap postgres superuser is kept for emergency access but should NOT
# be used at runtime. Set strong POSTGRES_PASSWORD in production.
#
# Passwords come from env vars with sensible dev defaults. For production, set
# LABORFORGE_APP_PASSWORD / LABORFORGE_ADMIN_PASSWORD via docker secrets or env.
# -----------------------------------------------------------------------------
set -euo pipefail

APP_USER="${LABORFORGE_APP_USER:-laborforge_app}"
APP_PASS="${LABORFORGE_APP_PASSWORD:-laborforge_app_dev}"
ADMIN_USER="${LABORFORGE_ADMIN_USER:-laborforge_admin}"
ADMIN_PASS="${LABORFORGE_ADMIN_PASSWORD:-laborforge_admin_dev}"
APP_DB="${POSTGRES_DB:-app_db}"

echo "[initdb] Creating LaborForge RLS roles in database '${APP_DB}'..."

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$APP_DB" <<-EOSQL
    -- ---------------------------------------------------------------------
    -- 1. Roles.  Idempotent via DO blocks — works on first boot and also when
    --    this file is re-run manually against an existing cluster.
    -- ---------------------------------------------------------------------

    DO \$\$
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '${APP_USER}') THEN
            CREATE ROLE ${APP_USER} LOGIN PASSWORD '${APP_PASS}';
            RAISE NOTICE 'Created role ${APP_USER}';
        ELSE
            ALTER ROLE ${APP_USER} WITH LOGIN PASSWORD '${APP_PASS}';
            RAISE NOTICE 'Role ${APP_USER} already exists; password refreshed';
        END IF;

        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '${ADMIN_USER}') THEN
            CREATE ROLE ${ADMIN_USER} LOGIN BYPASSRLS PASSWORD '${ADMIN_PASS}';
            RAISE NOTICE 'Created role ${ADMIN_USER} (BYPASSRLS)';
        ELSE
            ALTER ROLE ${ADMIN_USER} WITH LOGIN BYPASSRLS PASSWORD '${ADMIN_PASS}';
            RAISE NOTICE 'Role ${ADMIN_USER} already exists; BYPASSRLS + password refreshed';
        END IF;
    END
    \$\$;

    -- ---------------------------------------------------------------------
    -- 1a.  pg_signal_backend membership for the admin role.
    --
    -- ``lf db_migrate safe_upgrade`` (cli/internal/tools/database/migrate.go)
    -- terminates lingering ``${APP_USER}`` sessions before running DDL so
    -- ACCESS EXCLUSIVE locks land cleanly.  It connects as ``${ADMIN_USER}``
    -- and calls ``pg_terminate_backend(pid)``, which Postgres refuses unless
    -- the caller is the SAME role being terminated, or a member of
    -- ``pg_signal_backend`` (introduced in PG 13 specifically for this
    -- "admin-but-not-superuser-can-kill-sessions" use case).
    --
    -- Without this grant, safe_upgrade fails with::
    --
    --   ERROR: must be a member of the role whose process is being
    --   terminated or member of pg_signal_backend
    --
    -- Idempotent — GRANT on a role membership that already exists is a
    -- no-op.
    -- ---------------------------------------------------------------------
    GRANT pg_signal_backend TO ${ADMIN_USER};

    -- ---------------------------------------------------------------------
    -- 2. Database-level grants.
    -- ---------------------------------------------------------------------
    GRANT CONNECT ON DATABASE ${APP_DB} TO ${APP_USER}, ${ADMIN_USER};
    -- CREATE on database lets the admin role create new schemas (required for
    -- pytest's schema-isolated test runs, and for any future schema surgery
    -- that doesn't need the superuser). The app role deliberately lacks this.
    GRANT CREATE ON DATABASE ${APP_DB} TO ${ADMIN_USER};
    GRANT USAGE, CREATE ON SCHEMA public TO ${ADMIN_USER};
    GRANT USAGE ON SCHEMA public TO ${APP_USER};

    -- ---------------------------------------------------------------------
    -- 3. Table / sequence privileges.  The app role gets read+write on tables
    --    (RLS filters rows); the admin role gets everything.  These grants
    --    cover any tables that ALREADY exist at bootstrap time (the init
    --    script may run after migrations on re-seed).  DEFAULT PRIVILEGES
    --    below make the same grants apply automatically to any NEW tables.
    -- ---------------------------------------------------------------------
    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO ${APP_USER};
    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO ${APP_USER};
    GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO ${ADMIN_USER};
    GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO ${ADMIN_USER};

    -- ---------------------------------------------------------------------
    -- Transfer ownership of existing tables/sequences to the admin role so
    -- future migrations can ALTER TABLE without superuser escalation. This
    -- covers the case where tables were created by the bootstrap postgres
    -- role (e.g. legacy deployments, first-boot + migration before this
    -- script ran). Idempotent — no-op when ownership already matches.
    -- ---------------------------------------------------------------------
    DO \$\$
    DECLARE
        obj record;
    BEGIN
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
                '${ADMIN_USER}'
            );
        END LOOP;
    END
    \$\$;

    -- ---------------------------------------------------------------------
    -- 4. DEFAULT PRIVILEGES: any future tables/sequences created by the
    --    bootstrap superuser or the admin role will inherit the grants.
    -- ---------------------------------------------------------------------
    ALTER DEFAULT PRIVILEGES IN SCHEMA public
        GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ${APP_USER};
    ALTER DEFAULT PRIVILEGES IN SCHEMA public
        GRANT USAGE, SELECT ON SEQUENCES TO ${APP_USER};
    ALTER DEFAULT PRIVILEGES IN SCHEMA public
        GRANT ALL PRIVILEGES ON TABLES TO ${ADMIN_USER};
    ALTER DEFAULT PRIVILEGES IN SCHEMA public
        GRANT ALL PRIVILEGES ON SEQUENCES TO ${ADMIN_USER};

    -- And the same for tables that alembic creates as the superuser during
    -- first-boot migrations, or the admin role during subsequent migrations.
    ALTER DEFAULT PRIVILEGES FOR ROLE ${ADMIN_USER} IN SCHEMA public
        GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ${APP_USER};
    ALTER DEFAULT PRIVILEGES FOR ROLE ${ADMIN_USER} IN SCHEMA public
        GRANT USAGE, SELECT ON SEQUENCES TO ${APP_USER};

    -- ---------------------------------------------------------------------
    -- 5. Audit-log append-only contract (Phase 6.5).  log_entries must
    --    accept INSERT from the request-path role but NEVER UPDATE — a
    --    compromised handler must not be able to rewrite audit history.
    --    The broad GRANT above (and ALTER DEFAULT PRIVILEGES) over-grants
    --    UPDATE to ${APP_USER} on every table in public; we narrow it back
    --    on log_entries specifically.
    --
    --    log_entries usually does NOT exist at first-boot (alembic
    --    migrations create it later), so this REVOKE is guarded.  On a
    --    fresh volume it's a no-op and the migration
    --    'aud1tappnd_revoke_update_on_log_entries_from_app' enforces the
    --    revoke once the table exists.  On a re-run of this script
    --    against an existing cluster, the REVOKE takes effect immediately.
    --
    --    The only legitimate writer that mutates log_entries today is the
    --    GDPR cascade in modules/services/memory_purge_service.py, which
    --    runs under ${ADMIN_USER} (BYPASSRLS) and is unaffected by this
    --    revoke.
    --
    --    DELETE on log_entries against ${APP_USER} remains a documented
    --    gap (see test_app_role_lacks_delete_on_log_entries) and is
    --    intentionally out of scope here.
    -- ---------------------------------------------------------------------
    DO \$\$
    BEGIN
        IF EXISTS (
            SELECT 1 FROM pg_tables
             WHERE schemaname = 'public' AND tablename = 'log_entries'
        ) THEN
            EXECUTE 'REVOKE UPDATE ON log_entries FROM ${APP_USER}';
            RAISE NOTICE 'Revoked UPDATE on log_entries from ${APP_USER}';
        ELSE
            RAISE NOTICE 'log_entries not present yet; alembic migration will enforce REVOKE UPDATE';
        END IF;
    END
    \$\$;
EOSQL

echo "[initdb] RLS roles ready."
