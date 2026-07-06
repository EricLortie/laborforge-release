# Scripts: `scripts/`

This folder contains a large set of operational and debugging scripts.

## Important note (Docker-first)

Prefer running actions inside the dev containers. Many scripts assume a running Docker stack and/or container-local paths.

For reset/seed workflows, start by reading:

- `scripts/reset/` (database reset/seed flows)
- `modules/seed_complete_database.py` / `scripts/seed_from_container.py` (seeding helpers used in some workflows)

## Folder highlights

- `scripts/reset/`: reset and seeding entrypoints (most commonly used)
- `scripts/introspection/`: schema/code introspection helpers
- `scripts/manual_*`: manual smoke checks and provider checks (often opt-in)
- `scripts/windows/`: Windows-specific helper scripts

If you are adding a new script, keep it narrowly scoped, add a short header comment describing expected environment, and prefer reading configuration from existing config files rather than hardcoding values.

