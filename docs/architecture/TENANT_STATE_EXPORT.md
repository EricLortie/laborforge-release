# Tenant-State Export / Import

*How the platform preserves one ecosystem's full operational state
across reset cycles, cross-instance migration, and disaster recovery.*

## The problem this solves

LaborForge's package system exports and imports **definitions**
(agents, skills, workflows, jobs). It does not export **operational
state** — the things agents have learned or produced:

- Memories (`agent_memories`) with their embeddings
- Eval run history and pinned baselines
- Degradation state and event history
- Timeline / causal-chain events

Before this system existed, any destructive reset — and even a
simple `seed_eval_datasets` call that happened to touch a YAML —
would wipe this state permanently. Multi-week eval baselines and
years-long timeline records were a single `alembic downgrade` from
being gone.

## How it works

### The package type

A new `tenant-state` package type (see
`modules/import_package/models.py:TenantStatePackageManifest`)
captures one ecosystem's operational snapshot. It is a sibling to
the existing `agent`, `skill`, `workflow`, etc. package types, but
with distinct semantics:

- **Not shippable**: pins to one tenant, one instance, one point in
  time. You don't install a tenant-state package into multiple
  ecosystems — you restore or migrate it into exactly one.
- **Not swept**: tenant-state packages live in `imports/snapshots/`
  rather than `imports/packages/` so the seed sweep never picks
  them up by accident. Import is always explicit.
- **Schema-version-sensitive**: the manifest carries the Alembic
  migration head at snapshot time; import refuses by default if the
  receiver DB is on a different revision.

### Directory layout

```
imports/snapshots/<timestamp>/
    <ecosystem-slug>-<snapshot-timestamp>/
        manifest.json             (signed Ed25519)
        ecosystem.yaml            (core ecosystem row)
        agents/<slug>.yaml        (one file per agent)
        memories.json             (all memories + embeddings)
        eval-state/
            datasets.json         (datasets + test cases + baseline pins)
            runs.json
            results.json
        degradation/
            states.json
            events.json
        timeline/events.json
    <another-slug>-<snapshot-timestamp>/
        ...
    SNAPSHOT_RUN.json             (top-level run summary)
```

Section exporters either write to a directory (per-entity files —
agents, conversations, checkpoints) or to a consolidated JSON
(memories, eval rows, degradation, timeline). The split is
encoded in `reader.py`'s `SECTION_DIRS` vs `SECTION_FILES` maps.

## The two modes

### restore mode

Default. Match the receiver ecosystem by `source_ecosystem_id`. If
the id is free, create the ecosystem with the preserved id. If the
id is occupied by a **slug-matching** ecosystem, reconcile in
place. If it's occupied by an **unrelated** ecosystem, abort with
an error.

Used for:
- `lf reset --snapshot-first` (the common path — same id space
  before/after)
- Disaster recovery from a known-good snapshot

FK references stay stable. Restoration is idempotent: re-running
the same import against a DB that already has the target rows
leaves them alone unless `overwrite_existing=True`.

### migrate mode

Always create a new ecosystem with a fresh id and (if needed) a
free-slug variant. Every FK reference in the imported data is
remapped via a slug-keyed translation table.

Used for:
- Cross-instance transport (dev → staging promotion, enterprise
  customer migration)
- Forking an ecosystem on the same instance

Trade-off: FK integrity maintained, but integer IDs drift from the
source. Callers should use slugs, not ids, for stable references.

## Safety invariants

Enforced in code, not advisory:

| Invariant | Enforced by |
|---|---|
| Signature verification before any row is touched | `tenant_state_import._verify_signature_or_fail` |
| Schema version must match receiver (unless explicitly forced) | `tenant_state_import.import_tenant_state` preflight |
| All cross-tenant writes go through `AdminSessionLocal` (BYPASSRLS) | `tenant_state_export._export_memories` + every importer |
| No partial snapshots on failure | `tenant_state_export.export_tenant_state` abort-removes output dir |
| No partial imports on failure | `tenant_state_import` uses one admin session, commits at the end |
| Idempotent re-imports | Every importer checks existence before insert |
| Row counts in manifest match disk reality | Counts written after each exporter returns |

## The UPSERT fix

Early in this feature's history, `seed_eval_datasets` did
`DELETE FROM eval_test_cases WHERE dataset_id = X` before inserting
the current YAML's cases. Because `eval_results.test_case_id` has
`ondelete=CASCADE`, that wiped every `eval_result` for the
dataset — which wiped the data `eval_datasets.baseline_run_id`
pointed at, which wiped the baseline.

The fix (`modules/evals/seed.py`) is UPSERT-by-(dataset_id, name):
existing test cases are updated in place, keeping their IDs; only
test cases that were **removed from the YAML** get deleted. This
eliminates the cascade-wipe on every YAML edit.

Tenant-state export/import is the second layer of defense: even if
a future change inadvertently wipes runs/results, `--snapshot-first`
can be used to preserve them.

## File map

| Component | File |
|---|---|
| Package manifest schema | `modules/import_package/models.py` (`TenantStatePackageManifest`) |
| Package reader + validator | `modules/import_package/reader.py` (`TenantStatePackageReader`) |
| Analyzer dispatch | `modules/import_package/analyzer.py` (`tenant-state` case in Layer 1) |
| Exporter | `modules/export/tenant_state_export.py` |
| Importer | `modules/export/tenant_state_import.py` |
| CLI-ready snapshot script | `scripts/snapshot/snapshot_all_tenants.py` |
| CLI-ready restore script | `scripts/snapshot/restore_all_tenants.py` |
| Go CLI wiring | `cli/internal/tools/lifecycle/reset.go` (Step 0 + Step 7b) |
| Options flag | `cli/internal/tools/lifecycle/reset_options.go` (`SnapshotFirst`) |

## How to use it

### Preserve across reset

```bash
lf reset --profile=dev --snapshot-first=true
```

Writes `imports/snapshots/<timestamp>/` before the destructive
steps, restores after seed. Non-fatal on failure — a snapshot
error logs a warning but doesn't block the reset.

### Point-in-time snapshot

```bash
docker exec laborforge-dev-api-1 python scripts/snapshot/snapshot_all_tenants.py
```

Writes to `imports/snapshots/<default-timestamp>/`. Override with
`SNAPSHOT_OUTPUT_DIR`, filter with `SNAPSHOT_ECOSYSTEMS`, exclude
sections with `SNAPSHOT_EXCLUDE_SECTIONS`.

### Restore from a specific snapshot

```bash
docker exec laborforge-dev-api-1 \
  -e SNAPSHOT_INPUT_DIR=imports/snapshots/20260418T100924Z \
  python scripts/snapshot/restore_all_tenants.py
```

### Single-ecosystem export/import (Python)

```python
from modules.export.tenant_state_export import export_tenant_state
from modules.export.tenant_state_import import import_tenant_state

result = export_tenant_state("brand", Path("/tmp/snap"))
import_tenant_state(result.package_path, mode="restore")
```

## What's NOT in v1

These are deferred, not blocked:

- **Conversations + messages.** Existing `ecosystem_export.py`
  already handles the shape; wire through in a follow-up commit.
- **Memberships** (user ↔ ecosystem links).
- **Content** (posts, reactions, rooms).
- **LangGraph checkpoints.** Serialization has edge cases around
  persistent tool state; needs more design.
- **Versioning history** and **cost records**. Lower priority.
- **Per-conversation redaction policies** for cross-instance
  transport. The `redacted` / `redaction_policy` fields exist on
  the manifest but no redactor is wired yet.
- **Incremental exports** (since-timestamp). The current v1 is
  full-snapshot-only; incremental is a Tier-4 future feature.

## The escape hatches

None of the safety invariants should ever need to be bypassed in
production, but several have explicit override flags for
development or emergency use:

- `verify_signature=False` — import an unsigned package. Only for
  local dev where the key pair isn't present.
- `force_schema_mismatch=True` — import a snapshot from a different
  Alembic revision. Required for cross-version migration; read the
  migration diff first to know which rows will have schema drift.
- `overwrite_existing=True` — force in-place UPDATE of rows that
  already exist. The subset of importers that support it: agents,
  memories, eval datasets, degradation states.
- `SNAPSHOT_SIGN=false` (env var on the snapshot script) — produce
  an unsigned snapshot. Matching `SNAPSHOT_VERIFY_SIGNATURE=false`
  on the restore side. Only for local dev.

All of these print warnings to the log when used.
