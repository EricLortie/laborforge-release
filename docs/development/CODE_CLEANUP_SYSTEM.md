# Code Cleanup Script

`scripts/utilities/production_code_cleanup.py` is a standalone, optional
utility for batch-formatting and linting the Python codebase. Nothing in the
development workflow depends on it: it is not wired into CI, git hooks, or
any launcher, and the tools it drives are not installed by default.

> **Status (June 2026).** This page replaces a longer document that described
> a "code cleanup system" with pre-commit integration and companion scripts
> (`enhanced_pre_commit_hook.py`, `code_quality_manager.py`,
> `launcher_integration.py`, `fix_code_formatting.py`). Those files were
> never merged to `main` — only this script and the docs landed, bundled into
> commit `4e3763eb0`. CI is the quality gate; see
> [git-hooks-management.md](git-hooks-management.md) for what it actually
> checks.

## Prerequisites

The script shells out to `python -m black|isort|flake8|pycodestyle`. None of
these are installed in the containers — they are commented out in
`docker/requirements.txt`, and the Poetry dev group in `pyproject.toml`
carries only flake8/pycodestyle/bandit/vulture (no black, no isort). Install
what you need first, e.g.:

```bash
docker exec laborforge-dev-api-1 pip install black isort flake8 pycodestyle
```

Tool configuration is hardcoded in the script (line length 120,
`--skip-string-normalization`, isort `--profile black`). There are no
`[tool.black]`/`[tool.isort]`/`[tool.flake8]` sections in `pyproject.toml`.

## Commands

Run from the repo root. All commands target `modules/`, `scripts/`,
`tests/`, and `installer/`.

```bash
python scripts/utilities/production_code_cleanup.py <command>
```

| Command | Effect |
|---------|--------|
| `analyze` | Report black/isort/flake8/pycodestyle status; makes no changes |
| `format` | Back up, then apply isort + black |
| `lint` | Print flake8 + pycodestyle issue counts |
| `fix` | Same as `format` (formatting only, no automatic code fixes) |
| `full` | Back up → format → analyze → write JSON report |
| `report` | Write a JSON report to `reports/code_quality/` |
| `rollback` | List backups; with `--backup-name <name>`, restore one |
| `list-backups` | List backups |

Mutating commands (`format`, `fix`, `full`) first copy every targeted `.py`
file to `.code_cleanup_backups/<description>_<timestamp>/` (override the
description with `--description`).

## Caution

A `format`/`full` run reformats four top-level trees in one shot — thousands
of files. That collides head-on with the one-logical-change-per-commit rule
in the root `CLAUDE.md`: never mix its output into a feature branch, and
treat any repo-wide reformat as its own deliberate, reviewed change.
