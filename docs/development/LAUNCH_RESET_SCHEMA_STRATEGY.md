# Launch + Reset + Schema Strategy (Scalable, Installer-First)

## Why this doc exists

LaborForge is not currently operated as a simple “git pull + build” dev app. The primary operator workflow is **installer/launcher-driven** with a modular reset system, frequent wipes, and reseeding.

That has two consequences:

1. The “reset” path must be deterministic, fast, and repeatable across machines.
2. The database schema must have a clear **source of truth** so the system can scale beyond “wipe everything”.

This document explains the current behavior (as implemented) and the best path to refine it into a scalable, easy-to-follow process.

## Current system: what actually runs today

### Entry points

- **Interactive launcher**: `installer/launcher.py`
  - Main menu includes:
    - “Optimized Reset (Recommended)”
    - “Run Database Migrations”
- **Modular reset orchestrator**: `scripts/reset/reset_orchestrator.py`
  - Coordinates phases (shutdown, cleanup, startup, database, seeding, verification).
- **Database operations**: `scripts/reset/database_manager.py`
  - Contains both:
    - “optimized reset bootstrap schema” behavior
    - “run migrations” behavior

### How migrations are configured

Alembic’s metadata is `Base.metadata` (SQLAlchemy) and it explicitly excludes library-managed tables from autogenerate:

- LangGraph checkpointer tables: `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`
- APScheduler SQLAlchemy jobstore: `apscheduler_jobs`

See: `alembic/env.py`

### How the “optimized reset” schema bootstrap works

The optimized reset database bootstrap intentionally does **not** “play back” Alembic migrations to create tables.

Instead it does:

1. `Base.metadata.create_all()` inside a one-off container
2. `alembic stamp head` (mark migrations as applied)
3. bootstrap LangGraph checkpointer schema (checkpoint tables) separately

See: `scripts/reset/database_manager.py` → `bootstrap_schema_for_optimized_reset()`

This is intentionally designed for “wipe frequently” development.

### How “Run Database Migrations” works in the launcher

The launcher’s migrations action runs:

- `docker exec laborforge-dev-api-1 alembic upgrade head`

See: `installer/launcher.py` → `handle_migrations()`

That path is conceptually separate from optimized reset.

## The core scalability question: what owns the schema?

LaborForge currently has **three schema “owners”**:

1. **App-owned schema** (should be Alembic-owned over time)
   - Defined by SQLAlchemy models in `modules/models.py`
   - Migration history in `alembic/versions/`
2. **Library-owned schema** (must NOT be Alembic-owned)
   - LangGraph checkpointer tables (created by its Postgres saver)
   - APScheduler jobstore table
   - These are excluded from autogenerate in `alembic/env.py`
3. **Seed-owned data** (not schema)
   - YAML imports in `imports/`
   - Seed execution via reset orchestrator

The confusing part today is that **optimized reset uses (1) models.py → create_all()** for schema creation and then stamps Alembic.

That is OK for a “wipe frequently” phase, but it is not the best long-term “single source of truth” for schema evolution.

## Recommended refinement path (installer-first, scalable)

You can take one of two approaches. Both can be made scalable, but they have different “truth sources”.

### Option A (recommended long-term): Alembic is the schema build recipe

**Goal**: A blank database can be created by running:

- `alembic upgrade head`
- plus a separate “library schema bootstrap” step (LangGraph checkpointer)

**Why this scales**:
- Schema changes become auditable and replayable.
- You can stop wiping whenever you need to preserve data (staging, early prod, migrations).
- The launcher’s “Run Database Migrations” path becomes the same “build schema” mechanism.

**Key change**: stop using `create_all()` for the main schema in reset flows (except tests).

### Option B (acceptable for pre-launch): Models are the schema build recipe

**Goal**: A blank database is created by:

- `Base.metadata.create_all()`
- `alembic stamp head`

**Why this can still be “scalable enough”**:
- Your primary workflow is wipes anyway.
- Your installer/reset orchestration is already built around this.

**But**: you must accept that “migration history” is not a reliable “replay to build schema” recipe.

If you take Option B, the most important refinement is to keep the migration history **short and readable** (see squashing below), because it’s primarily documentation and “schema drift detection”, not the builder.

## Squashing strategy: keep it readable and operationally sane

Your repo already contains:

- A no-op baseline migration (`alembic/versions/688daef425f2_baseline.py`)
- Merge revisions (`*_merge_*.py`) which exist only to reconcile multiple heads

Those are normal in Alembic, but they are hard to follow as the project grows.

### Squash objective

Keep the “active” migration graph short:

- 1 baseline “schema snapshot”
- a small number of recent incremental changes

Archive everything older.

### Two squash modes

#### Mode 1: “Hard squash” (best pre-launch)

Use when you are comfortable dropping the ability to migrate an existing DB created from the old migration chain (common in a wipe-heavy MVP).

High-level steps:

1. Ensure all current models reflect the intended schema.
2. Create a new baseline migration that reflects the current schema snapshot.
3. Remove or archive old migrations so Alembic has a single clean chain.
4. Going forward: each `modules/models.py` schema change produces a new autogen migration.

Operational note:
- This pairs well with Option A (Alembic is the build recipe).

#### Mode 2: “Soft squash” (best when you must preserve upgrade paths)

Use when you want to keep the old history available for existing databases, but you want a shorter default chain for new installs.

High-level approach:

- Maintain a “legacy” migrations directory and a “current” directory.
- New installs start from the new baseline; upgrades from existing DBs still have access to legacy revisions.

Operational note:
- This is more complex; only worth it if you actually have databases “in the wild”.

### Guardrails that keep squashing safe

- Always verify you have **a single head** before and after any squash work.
- Keep “library-owned tables” out of Alembic by continuing to use `include_object()` in `alembic/env.py`.
- Keep LangGraph checkpoint schema bootstrapping as a separate step (it is not an Alembic concern).

## Launcher + installer implications (the “complex install” reality)

Because LaborForge is typically run via the launcher, schema/reset decisions must map to launcher actions cleanly.

Recommended operator-facing mental model:

- **Reset (wipe)**: rebuild services + rebuild schema + seed
- **Migrate (no wipe)**: apply Alembic upgrades to preserve data
- **Seed-only**: re-seed YAML content and system bootstrap tasks without schema changes

The launcher already exposes “Optimized Reset” and “Run Database Migrations”. The refinement work is to ensure those operations are:

- deterministic
- aligned with the chosen schema “truth source”
- consistent across dev and prod compose files

## Related docs (deep-dives)

These docs already exist; this doc is intended to be the “hub” and strategy.

- Launcher analysis: `docs/technical-overview/LAUNCHER_ANALYSIS.md`
- Reset improvements summary: `docs/development/RESET_SCRIPT_IMPROVEMENTS.md`
- Reset refactoring roadmap: `docs/development/RESET_SCRIPT_REFACTORING_ROADMAP.md`
- Multi-agent launcher integration (feature-level view): `docs/features/multi-agent-conversations/LAUNCHER_INTEGRATION.md`


