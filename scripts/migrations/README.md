Migration Integrity Tools

This folder contains lightweight, static tools to diagnose Alembic migration issues without running a DB reset loop.

## migration_integrity_check.py

Purpose:
- Quickly identify common migration integrity issues that "stamp head" historically masked, such as:
  - Duplicate `op.create_table()` for tables created by baseline bootstrap
  - Duplicate `op.add_column()` for columns already present in current models (and therefore created by baseline `create_all()`)
  - Tables present in `modules/models.py` that are not created by any migration and not included in baseline bootstrap
  - Revision graph problems (multiple heads, missing down_revision targets)

Run (recommended inside API container):
- `python scripts/migrations/migration_integrity_check.py`

Useful flags:
- `--json`: machine-readable output
- `--fail-on-warn`: non-zero exit if findings exist
- `--limit 200`: show more findings per category

Notes:
- This script is conservative and heuristic-based. It provides a fast "triage list", not a formal proof.
- If it cannot import `modules.models` (e.g. running outside the container), it will still run, but with fewer checks.













