# Ecosystem Package Export

Status: **shipped** -- see `modules/export/ecosystem_package_export.py` and
the round-trip test at
`tests/unit/export/test_ecosystem_package_export.py`.

This is the **package-format** exporter. It takes a live ecosystem row plus
its agents / documents / jobs / users and writes a directory the existing
`PackageReader` can load and the YAML seeder can install on a fresh stack.

If you want a JSON dump of runtime data (conversations, messages, memories,
analytics, RLHF feedback), use
[`modules/export/ecosystem_export.py`](../../modules/export/ecosystem_export.py).
For the legacy YAML archive shape (`seed/` + `runtime/` subdirectories,
manifest as YAML, separate `manifest.yaml`), see
[`modules/export/yaml_ecosystem_export.py`](../../modules/export/yaml_ecosystem_export.py).
The three exporters have different purposes and emit different shapes; do
not unify them without an explicit migration plan.

## What the package-format exporter produces

```
{output_dir}/{package_id}/
+-- manifest.json                              (PackageManifest shape)
+-- ecosystems/{slug}/
    +-- ecosystem.yaml                          (serialized Ecosystem row)
    +-- agents/{slug}.yaml                      (one per agent, via AgentSnapshot)
    +-- agents/index.json                       (AgentIndex)
    +-- documents/index.json                    (DocumentIndex)
    +-- jobs.yaml                               (JobIndex)
    +-- users.yaml                              (seed-shape user list)
    +-- required_secrets.json                   (KEY NAMES, no values)
```

Round-trip contract: `PackageReader(path).validate()` returns `[]` (no
errors), every emitted index validates against its Pydantic model, and the
YAML seeder can install the package into a fresh stack to recreate
equivalent state.

## Field-level decisions

### `ecosystem.yaml`

Whitelisted via `ECOSYSTEM_YAML_FIELDS` in the exporter. Excludes
stack-bound state (`id`, counters, timestamps, `forked_from_id`) so the
seeder repopulates those from a clean slate.

### Agents

Goes through `modules.snapshots.AgentSnapshot.build_minimal(...)` ->
`to_export_dict(...)`. This is byte-compatible with the legacy
`AgentExporter._serialize_agent_yaml` and is pinned by snapshot tests
under `tests/unit/snapshots/`.

### Documents

`documents/index.json` is populated from DB `Content` rows. The actual
`.md` / `.txt` body files are **not** extracted -- they live in file
storage (per-ecosystem provider) and the target stack usually already
carries the canonical bodies in its own `imports/packages/...` tree.

### Jobs

`jobs.yaml` is the index shape (`{"jobs": [...]}`). For the full
shippable job package format (with manifest + tool policy + scheduled
tasks), see `modules/export/package_export.py:export_jobs` -- different
shape, different consumer.

### Users

`users.yaml` is a top-level list keyed by email + username, matching
every existing tenant's seed file at
`imports/packages/platform/ecosystems/{slug}/users.yaml`.

`hashed_password` is intentionally **blank**. Accounts move with their
identity, not their password material. The target stack attaches SSO /
OIDC / local-auth to imported accounts by matching email.

## Credentials -- the explicit non-goal

`ecosystem_secrets.encrypted_value` is Fernet ciphertext derived from the
source stack's `APP_SECRET`. **Ciphertext cannot decrypt on a target stack
with a different `APP_SECRET`**, and the trust-domain rule in
[CREDENTIAL_ARCHITECTURE.md](CREDENTIAL_ARCHITECTURE.md) says `APP_SECRET`
**should** be independently generated per environment. So:

1. The exporter does **NOT** export `encrypted_value`. Not in any mode.
2. The exporter writes a sidecar `required_secrets.json` listing every
   `secret_key` (plus its `secret_metadata`, `version`, `expires_at`) so
   the target-stack operator knows what to re-enter.
3. The operator re-enters values on the target stack via the
   `UnifiedCredentialService` -- typically through
   `POST /api/ecosystems/{id}/secrets` or the settings UI. The new stack
   encrypts under its own `APP_SECRET` from there forward.

This is the conservative default. Two opinions about future work:

* **Re-encrypt-on-import** is a future option: the importer accepts a
  one-time payload signed with the source `APP_SECRET`, decrypts in
  memory, re-encrypts under the target `APP_SECRET`. Doable, but pushes
  ciphertext-shaped material across an env boundary; needs an explicit
  threat-model write-up before we ship it.
* **Plaintext export flag** (`--export-secrets-plaintext`) is a strictly
  worse path -- secret material lands on disk at the export site, which
  defeats the encryption-at-rest contract for any operator who archives
  the package. Don't add this without a hard reason.

When either of the above ships, the sidecar's `policy` string is the
right place to update operator guidance.

## Memories and conversations -- also non-goals here

For agent memories (`agent_memories` with pgvector embeddings) and
conversation history, the canonical path is the **tenant-state snapshot**
in [`modules/export/tenant_state_export.py`](../../modules/export/tenant_state_export.py)
+ matching importer. That format is purpose-built for full operational
state including pgvector columns and RLS-isolated rows, and is
schema-version-pinned -- this lightweight package exporter intentionally
does not duplicate it.

A complementary import-time re-embedding hook lives in the tenant-state
importer so memories transport as text and get re-vectorized against the
target stack's embedding model -- see the `_import_memories` path.

## Usage

```python
from modules.export.ecosystem_package_export import (
    EcosystemPackageExporter,
    EcosystemPackageExportOptions,
)

exporter = EcosystemPackageExporter(
    db=session,
    output_dir="logs/exports/packages",
    options=EcosystemPackageExportOptions(
        include_required_secrets=True,
        redact_pii=False,
    ),
)
result = exporter.export(ecosystem_id=1)
print(result.package_path)        # path to the exported directory
print(result.stats.agents)        # rows written per section
print(result.warnings)             # non-fatal notes (e.g. missing User row)
```

CLI:

```bash
docker exec laborforge-dev-api-1 python -m modules.export.ecosystem_package_export \
    --ecosystem-id 1 \
    --output-dir logs/exports/packages
```

## Restore-on-fresh-stack flow

1. Spin up the fresh stack. Run migrations to head.
2. Copy the exported package into `imports/packages/` on the new stack
   (or pass it to the package install endpoint).
3. Run the seeder / installer. Agents, jobs, documents (metadata), and
   users land.
4. Open `ecosystems/{slug}/required_secrets.json` and re-enter each
   `secret_key` via the credentials UI / API on the new stack.
5. If you need conversation history or agent memories, run the
   tenant-state importer against a tenant-state snapshot taken
   separately; the package exporter is intentionally scoped narrower
   than the tenant-state snapshot.
