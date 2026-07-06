# Git Hooks Management

> **Status (June 2026): the repo tracks no git hooks.** This page replaces an
> older document that described a multi-mode pre-commit harness
> (fast/optimized/full modes switched by
> `scripts/development/git-hooks-manager.py`). That tooling was never merged
> to `main` — see [History](#history). CI is the enforcement layer.

## Current reality

- **No tracked hook sources.** `scripts/development/` does not exist, and
  neither does `scripts/utilities/enhanced_pre_commit_hook.py`. There is no
  `.pre-commit-config.yaml` and no pre-commit-framework integration.
- **Nothing installs hooks.** No setup step, launcher phase, or CI job writes
  to `.git/hooks/`.
- **Quality gates run in CI**, not at commit time (see below).

### If you find `pre-commit*` files in your `.git/hooks/`

Long-lived dev machines may still carry untracked files such as
`.git/hooks/pre-commit`, `pre-commit-fast`, `pre-commit-optimized`,
`pre-commit-python`, etc. These are machine-local leftovers of the abandoned
harness (a Python hook that auto-formatted staged files and ran quality
checks in switchable modes). They are unsupported: their manager script and
documented sources were never on `main`, and the tools they invoke (black,
isort, flake8, vulture) are not part of the project's installed
dependencies. They affect only your machine; deleting them is safe:

```bash
rm .git/hooks/pre-commit .git/hooks/pre-commit-*
```

## The actual enforcement layer: CI

`.github/workflows/ci.yml` runs on every pull request and push to `main`:

| Job | What it checks |
|-----|----------------|
| `frontend-unit` | Vitest (`npm test`) plus the TypeScript ratcheting error budget (`npm run typecheck:budget` against `frontend/typecheck-budget.json`) |
| `cli-tests` | Go CLI tests (`go test ./...` in `cli/`) |
| `convergence-analyzer` | Direct-ORM write guardrail (`python scripts/maintenance/check_direct_orm_writes.py`) |
| `backend-unit` | `pytest tests/unit/` against Postgres + pgvector with RLS roles and Alembic migrations applied, `TEST_MODE=true` (LLM stub, no external network) |

There is no Python formatter/linter gate (black, isort, flake8) in CI or
anywhere else in the workflow. The optional batch-formatting script that
survives from the old initiative is documented in
[CODE_CLEANUP_SYSTEM.md](CODE_CLEANUP_SYSTEM.md).

## Why pre-commit is not coming back (for now)

A sound frontend typecheck is whole-project and costs minutes; a
staged-files-only `tsc` run ignores `tsconfig.json` and produces garbage.
The full rationale — written when this document's previous version cost real
investigation time by pointing at sources that were never in the tree —
lives in [FRONTEND_TYPECHECK_BURNDOWN.md](FRONTEND_TYPECHECK_BURNDOWN.md)
under "Why pre-commit is not wired". Revisit if a fast incremental check
becomes practical.

## History

The previous version of this page documented fast/optimized/full hook modes
managed by `scripts/development/git-hooks-manager.py`. That script (and the
companion `enhanced_pre_commit_hook.py`) was added in commit `19384832f`,
which was never merged to `main`. Only the documentation arrived — bundled
into the unrelated commit `4e3763eb0` ("Fix Ollama and vectorization
issues") — so `main` has always documented a hook system it never contained.
This is exactly the commit-bundling failure mode the
one-logical-change-per-commit rule in the root `CLAUDE.md` exists to
prevent.
