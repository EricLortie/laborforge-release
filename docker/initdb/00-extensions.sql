-- Create the Postgres extensions the schema depends on, in the superuser
-- context of the image's first-boot initdb phase (runs against POSTGRES_DB).
--
-- Why here and not in migrations: alembic runs as laborforge_admin
-- (BYPASSRLS but NOT superuser), and CREATE EXTENSION requires superuser.
-- On any database where the extensions already exist, the migrations'
-- "CREATE EXTENSION IF NOT EXISTS" short-circuits before the permission
-- check — which is why incremental upgrades always worked. On a FRESH
-- volume (new prod VM, raw `docker compose up` without the lf reset
-- orchestrator), migration 7a1e9c0b2d4f hard-fails with
-- InsufficientPrivilege, and the frozen baseline silently warns its way
-- past every vector column/index first. The lf reset path papers over
-- this by running the same statements as superuser (reset.go) — this
-- script gives the raw compose path the same guarantee.
--
-- Sorts before 01-rls-roles.sh, so roles can assume the types exist.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
