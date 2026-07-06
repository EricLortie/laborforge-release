#!/usr/bin/env python3
"""
Regenerate Frozen Baseline

This script regenerates the frozen baseline SQL from the current database schema.
Run this after squashing migrations to update the frozen schema file.

Usage:
    # From host (with Docker running)
    python scripts/regenerate_frozen_baseline.py

    # Or inside container
    docker exec laborforge-dev-api-1 python scripts/regenerate_frozen_baseline.py

The script:
1. Connects to the database
2. Dumps the schema using pg_dump
3. Cleans up the output (removes comments, SET commands, alembic_version, and
   the LangGraph checkpoint tables — those are managed by the app at runtime)
4. Saves to alembic/frozen_schemas/baseline_20251101.sql
"""

import os
import re
import subprocess
import sys
from pathlib import Path


# LangGraph owns these tables (checkpoints, checkpoint_blobs, checkpoint_writes,
# checkpoint_migrations). AsyncPostgresSaver.setup() creates and migrates them at
# runtime/reset time, so they must NOT be baked into the frozen baseline — doing so
# collides with the tables the API already created at startup. See the header
# injected below and modules/conversations/checkpointer.py.
_CHECKPOINT_TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations")
_CHECKPOINT_NAMES = "|".join(_CHECKPOINT_TABLES)

# Matches ONLY the first line of a statement that owns a checkpoint table, e.g.:
#   CREATE TABLE public.checkpoint_blobs (
#   ALTER TABLE ONLY public.checkpoints
#   CREATE INDEX checkpoints_thread_id_idx ON public.checkpoints USING btree (...)
# It deliberately does NOT match a mere column reference (e.g. a business table with
# a `langgraph_checkpoint_ns` or `checkpoint_data` column), so those tables survive.
_CHECKPOINT_STMT_START = re.compile(
    rf"^\s*(?:CREATE\s+TABLE|ALTER\s+TABLE(?:\s+ONLY)?)\s+(?:public\.)?(?:{_CHECKPOINT_NAMES})\b"
    rf"|^\s*CREATE(?:\s+UNIQUE)?\s+INDEX\b.*\bON\s+(?:public\.)?(?:{_CHECKPOINT_NAMES})\b",
    re.IGNORECASE,
)

# Prepended to the regenerated file so the omission is self-documenting and survives
# future regenerations. Kept byte-for-byte in sync with the committed baseline header.
LANGGRAPH_EXCLUSION_HEADER = (
    "-- ----------------------------------------------------------------------------\n"
    "-- LangGraph checkpoint tables are intentionally OMITTED from this baseline.\n"
    "-- (checkpoints, checkpoint_blobs, checkpoint_writes, checkpoint_migrations)\n"
    "--\n"
    "-- They are library-managed: AsyncPostgresSaver.setup() creates and migrates\n"
    "-- them at runtime/reset time -- see modules/conversations/checkpointer.py. The\n"
    "-- API bootstraps them BEFORE `alembic upgrade head` runs, so re-creating them\n"
    "-- here collides with the live tables and emits DuplicateTable / \"multiple\n"
    "-- primary keys\" warnings. Kept out by scripts/regenerate_frozen_baseline.py.\n"
    "-- ----------------------------------------------------------------------------"
)


def run_pg_dump() -> str:
    """Run pg_dump to get schema DDL."""
    host = os.getenv("POSTGRES_HOST", os.getenv("DATABASE_HOST", "postgres"))
    port = os.getenv("POSTGRES_PORT", os.getenv("DATABASE_PORT", "5432"))
    user = os.getenv("POSTGRES_USER", os.getenv("DATABASE_USER", "postgres"))
    password = os.getenv("POSTGRES_PASSWORD", os.getenv("DATABASE_PASSWORD", "postgres"))
    database = os.getenv("POSTGRES_DB", os.getenv("DATABASE_NAME", "app_db"))

    env = os.environ.copy()
    env["PGPASSWORD"] = password

    cmd = [
        "pg_dump",
        "-h", host,
        "-p", port,
        "-U", user,
        "-d", database,
        "--schema-only",
        "--no-owner",
        "--no-privileges",
        "--no-tablespaces",
        "--no-comments",
        "--format=plain",
    ]

    result = subprocess.run(cmd, capture_output=True, text=True, env=env)

    if result.returncode != 0:
        print(f"pg_dump failed: {result.stderr}", file=sys.stderr)
        sys.exit(1)

    return result.stdout


def clean_schema(sql: str) -> str:
    """Clean pg_dump output for use as frozen DDL.

    Drops Alembic's own ``alembic_version`` table and the LangGraph checkpoint
    tables (see ``_CHECKPOINT_STMT_START``). The checkpoint tables are created by
    ``AsyncPostgresSaver.setup()`` at runtime/reset, so baking them in here would
    collide with the live tables during ``alembic upgrade head``.
    """
    lines = []
    skip_block = False

    for line in sql.split('\n'):
        stripped = line.strip()

        # Skip comments
        if stripped.startswith('--'):
            continue

        # Skip SET/SELECT config commands
        if stripped.startswith('SET ') or stripped.startswith('SELECT pg_catalog'):
            continue

        # Skip backslash commands
        if stripped.startswith('\\'):
            continue

        # Begin skipping a statement owned by an excluded table: alembic_version
        # (Alembic bookkeeping) or a LangGraph checkpoint table. Match only the
        # statement-START line so a business column that merely mentions
        # "checkpoint" (e.g. langgraph_checkpoint_ns) never truncates its table.
        if 'alembic_version' in line.lower() or _CHECKPOINT_STMT_START.search(line):
            skip_block = True

        if skip_block:
            if stripped.endswith(';'):
                skip_block = False
            continue

        lines.append(line)

    result = '\n'.join(lines)
    result = re.sub(r'\n{3,}', '\n\n', result)

    return result.strip()


def main():
    output_path = Path(__file__).parent.parent / 'alembic' / 'frozen_schemas' / 'baseline_20251101.sql'
    output_path.parent.mkdir(parents=True, exist_ok=True)

    print("Dumping schema from database...")
    raw_sql = run_pg_dump()
    print(f"  Raw: {len(raw_sql)} bytes")

    print("Cleaning schema...")
    cleaned = clean_schema(raw_sql)
    # Document the LangGraph-checkpoint omission at the top so it survives
    # regeneration and is visible to anyone reading the dump.
    cleaned = f"{LANGGRAPH_EXCLUSION_HEADER}\n\n{cleaned}"
    print(f"  Cleaned: {len(cleaned)} bytes")

    print(f"Writing to {output_path}...")
    output_path.write_text(cleaned, encoding='utf-8')

    print("Done!")
    print(f"\nFrozen baseline updated: {output_path}")
    print("The baseline migration will use this file on fresh installs.")


if __name__ == '__main__':
    main()
