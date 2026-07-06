# Frontend Typecheck Burn-Down

## Why this exists

Until June 2026 the frontend had **no working typecheck anywhere**:

- `npm run build` is plain `vite build` — Vite transpiles TypeScript without
  ever typechecking it.
- There was no `typecheck` script.
- `tsconfig.json` declares `"types": ["vite/client", "node"]` but
  `@types/node` was never installed, so `npx tsc --noEmit` aborted immediately
  with `TS2688: Cannot find type definition file for 'node'` — exit 2, zero
  files checked.

Real type errors shipped as a result. Example: `useBlockMenuState.toggle()`
passed a functional updater into a `(sectionId: string | null) => void`
parameter for months (fixed in PR #796).

With `@types/node` installed, the first-ever full run of `tsc --noEmit`
reported **814 errors across 261 of 1,181 `src/` files**. They cannot be
fixed in one PR (and per the commit-granularity rule in `CLAUDE.md`, must not
be mass-fixed mechanically). This document describes the guardrail that stops
the pile from growing and the plan for shrinking it.

## The guardrail

| Command (from `frontend/`)            | What it does                                                            |
|----------------------------------------|-------------------------------------------------------------------------|
| `npm run typecheck`                    | Raw `tsc --noEmit`. Full error list, exit non-zero on any error.        |
| `npm run typecheck:budget`             | Budgeted check — what CI runs. Fails only if the count **exceeds** `typecheck-budget.json`. |
| `npm run typecheck:budget -- --update` | Ratchets the budget down to the current count. Refuses to raise it (`--force` for a deliberate, reviewed exception). |

Docker-first invocation on the dev stack:

```bash
docker exec laborforge-dev-frontend-1 sh -lc 'cd /app && npm run typecheck:budget'
```

Mechanics (`frontend/scripts/check-typecheck-budget.mjs`):

- Runs `tsc --noEmit --pretty false` and counts lines matching
  `<file>(line,col): error TSxxxx:`.
- `count > maxErrors` → **fail**, with the full error list printed. Your PR
  introduced new type errors; fix them.
- `count < maxErrors` → pass, with a nag to ratchet: run `--update` and commit
  `typecheck-budget.json` in the same PR that fixed the errors.
- `count == 0` but tsc exited non-zero → **fail** (config rot — the TS2688
  class that silently disabled typechecking for years can never read as green
  again).

Enforced in CI as a step of the `frontend-unit` job
(`.github/workflows/ci.yml`). A full run takes ~4 minutes in the
CPU-capped dev container, less on CI runners.

### Why this is a count budget, not an error-signature baseline

A signature baseline (file+line+message) catches more (an offsetting
fix-one-add-one slips past a count), but flakes on every line shift, file
rename, and TypeScript upgrade. This repo runs dozens of parallel worktree
branches at any moment; baseline-churn merge conflicts would be constant.
The count budget is immune to drift and still blocks the realistic failure
mode — a PR that adds net-new errors.

### Why pre-commit is not wired

- A sound typecheck is whole-project: passing individual files to `tsc`
  on the CLI makes it ignore `tsconfig.json` entirely, so a staged-files-only
  check produces garbage. The real check costs ~4 minutes in the dev
  container — hostile to the one-logical-change-per-commit workflow.
- The legacy pre-commit harness in `.git/hooks/` is machine-local. Its
  sources (`scripts/utilities/enhanced_pre_commit_hook.py`,
  `scripts/development/git-hooks-manager.py`) **were never merged to
  `main`** — only their documentation landed, since rewritten to say so
  (see `docs/development/git-hooks-management.md`) — so there is nothing
  tracked for a PR to extend.

CI is the enforcement point. Revisit if a fast incremental check becomes
practical (e.g. `tsc --incremental` with a persisted `.tsbuildinfo`).

## Snapshot — 2026-06-12, TypeScript 5.6, 814 errors / 261 files

762 errors in production code, 52 in test files.

### By error code

| Code    | Count | Meaning                                  |
|---------|-------|------------------------------------------|
| TS2322  | 282   | Type not assignable                      |
| TS2339  | 260   | Property does not exist on type          |
| TS2345  | 67    | Argument type mismatch                   |
| TS7006  | 38    | Parameter implicitly `any`               |
| TS2304  | 25    | Cannot find name                         |
| TS7031  | 22    | Binding element implicitly `any`         |
| TS2353  | 18    | Unknown keys in object literal           |
| TS2769  | 12    | No overload matches call                 |
| TS2344  | 10    | Type does not satisfy constraint         |
| TS2367  | 9     | Comparison appears unintentional         |
| TS2741  | 8     | Missing required property                |
| TS2352  | 8     | Suspicious cast                          |
| TS18048 | 7     | Possibly `undefined`                     |
| TS2307  | 6     | Cannot find module                       |
| TS2554  | 6     | Wrong argument count                     |
| (rest)  | ~36   | Long tail                                |

### Worst files

| Errors | File                                                  |
|--------|-------------------------------------------------------|
| 104    | `src/pages/AgentViewPage.tsx`                         |
| 67     | `src/components/ChatWindow.tsx`                       |
| 20     | `src/theme.ts`                                        |
| 20     | `src/components/mcp/__tests__/CustomFieldFormModal.test.tsx` |
| 19     | `src/pages/AgentsPage.tsx`                            |
| 18     | `src/components/settings/EmailProvidersTab.tsx`       |
| 12     | `src/components/common/__tests__/discoveryConstants.test.ts` |
| 10     | `src/pages/DiscoverPage.tsx`                          |
| 10     | `src/components/file-processing/StorageProvidersTabPanel.tsx` |

Regenerate these tables any time:

```bash
docker exec laborforge-dev-frontend-1 sh -lc \
  'cd /app && npx tsc --noEmit --pretty false > /tmp/tsc.txt; \
   grep -oE "error TS[0-9]+" /tmp/tsc.txt | sort | uniq -c | sort -rn | head -20; \
   grep -oE "^[^(]+" /tmp/tsc.txt | sort | uniq -c | sort -rn | head -20'
```

## Burn-down priority

1. **Likely live breakage first** (small count, high value — each of these is
   plausibly a runtime bug today, the #796 class):
   - `TS2307` missing modules: `src/components/TenantLoggingDashboard.tsx`
     imports `recharts`, which is **not a dependency** — the component cannot
     render; `src/services/elevenLabsRealTimeService.ts` imports a
     non-existent `./voiceApi`; four `game/` test files import
     `@testing-library/user-event`, which is not installed (those tests
     cannot run).
   - `TS2304` missing names: `src/components/VectorStatusBadge.tsx` renders
     `Chip` without importing it → `ReferenceError` when that branch renders;
     `discoveryConstants.test.ts` calls ten-plus undefined names.
   - The `SetStateAction` mismatches inside TS2345 and the TS2554/TS2769
     wrong-call-shape errors — wrong-shaped callbacks silently accepted, the
     exact pattern behind PR #796.
2. **The two god files**: `AgentViewPage.tsx` (104) and `ChatWindow.tsx` (67)
   hold 21% of all errors. One behavior-preserving PR each.
3. **Mechanical classes**: TS7006/TS7031 (60 errors) — annotate parameters.
   Safe, reviewable in small batches (≤ ~20 errors per PR).
4. **Long tail**: opportunistic. Any PR touching a file with errors should
   leave it cleaner than it found it, then ratchet.

## Rules

- The budget **only decreases**. A PR that fixes errors ratchets in the same
  PR (`npm run typecheck:budget -- --update`, commit the JSON).
- One logical change per commit/PR — no mass mechanical fixes (see commit
  granularity in root `CLAUDE.md`).
- Never "fix" an error by widening to `any` or sprinkling `as` casts; if an
  escape hatch is genuinely required, comment why at the site.
- When the budget reaches 0: delete `typecheck-budget.json` and
  `scripts/check-typecheck-budget.mjs`, and switch the CI step to plain
  `npm run typecheck`.
