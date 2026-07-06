# Memory Launch Checklist

_Runbook for bringing the memory system online from a reset DB._

Assumes `docker compose -f docker/docker-compose.dev.yml` stack. Adjust
container names and DSNs for prod.

## Preflight

- [ ] `pgvector` extension is available in your Postgres image. The launch
      migration creates the extension; if this fails, rebuild the postgres
      container with the pgvector variant.
- [ ] Redis is reachable. The retrieval cache uses Redis DB 3. Broker +
      result backend already use 1 + 2.
- [ ] At least one LLM provider has a real (non-placeholder) API key in
      `config/api_keys.yaml`. The write classifier, extractor, and distill
      tasks need one.
- [ ] Embedding model is configured in the admin ecosystem's
      `settings.capability_models.embedding` (e.g. `ollama:bge-m3` or
      `openai:text-embedding-3-small`). 1536-dim only, for pgvector v1.

## Reset + migrate

```bash
# 1. Reset the dev stack (drops volumes). Adjust for your tooling.
./cli/lf reset --yes

# 2. Bring up the stack.
docker compose -f docker/docker-compose.dev.yml up -d

# 3. Apply all migrations (including 7a1e9c0b2d4f — memory launch).
docker exec laborforge-dev-api-1 alembic upgrade head

# 4. Verify extensions + indexes.
docker exec laborforge-dev-postgres-1 psql -U postgres -d app_db -c \
  "SELECT extname FROM pg_extension WHERE extname IN ('vector', 'pg_trgm');"
docker exec laborforge-dev-postgres-1 psql -U postgres -d app_db -c \
  "SELECT indexname FROM pg_indexes WHERE tablename='agent_memories';"
```

Expected extensions: `vector`, `pg_trgm`.
Expected indexes include `ix_agent_memories_embedding_hnsw`,
`ix_agent_memories_tsv`, `ix_agent_memories_current_facts`.

## Role separation for RLS (automatic)

The launch migration enables `FORCE ROW LEVEL SECURITY`. For the isolation
layer to work the app MUST connect as a non-superuser role — the superuser
bypasses RLS. This is now **fully automated**. You don't run any SQL.

**What happens automatically:**

1. `docker/initdb/01-rls-roles.sh` runs on the first boot of the Postgres
   container (empty `postgres_data` volume). It creates two login roles:
   - `laborforge_app` — no `BYPASSRLS`; this is what the API, MCP servers,
     Celery workers, and MCP memory server connect as. RLS applies.
   - `laborforge_admin` — has `BYPASSRLS`; used by migrations, seeders, the
     admin `/admin/memory/*` endpoints, and the memory purge service.
2. `docker-compose.dev.yml` and `docker-compose.yml` inject the appropriate
   `DATABASE_URL` (app) and `ADMIN_DATABASE_URL` (admin) into every service.
3. `alembic/env.py` prefers `ADMIN_DATABASE_URL`, so `alembic upgrade head`
   always runs with sufficient privilege.
4. `modules/database.py` exposes `get_db()` (RLS-enforced app) alongside
   `get_admin_db()` (BYPASSRLS). Cross-tenant admin endpoints use the latter.

**Production note — GCP deployments:** secret provisioning is fully automated
by `gcp_vm_deploy`. The deploy tool orchestrates `gcp_verify_secrets` and
`gcp_configure_secrets` over its existing SSH channel, so operators only
run one command:

```bash
lf tool gcp_vm_deploy \
    project_id=<gcp-project> \
    zone=<zone> \
    instance_name=<vm-name>
```

The `configure_secrets` mode controls behavior:
- `auto` (default) — verify first; only run `gcp_configure_secrets` if
  anything is missing or weak. Safe for both fresh VMs and repeat deploys.
- `always` — force-regenerate every secret. Use for deliberate rotation.
- `never` — skip secret configuration entirely (operator manages secrets
  out-of-band, e.g. Cloud Secret Manager + manual injection).

When `gcp_configure_secrets` does run (either path), it auto-generates
cryptographically secure values for `POSTGRES_PASSWORD`,
`LABORFORGE_APP_PASSWORD`, `LABORFORGE_ADMIN_PASSWORD`,
`INTERNAL_SERVICE_JWT_SECRET`, `REDIS_PASSWORD`, `FLOWER_BASIC_AUTH`, and
`APP_SECRET`; writes them to `docker/.env` on the VM; and — if the Postgres
volume already exists — runs `ALTER ROLE` for the three DB roles so rotation
works safely without wiping data. Pass explicit values via `postgres_password=`
/ `app_password=` / `admin_password=` to `gcp_configure_secrets` directly if
you need to match out-of-band credentials.

Verify after deploy with:

```bash
lf tool gcp_verify_secrets project_id=<...> zone=<...> instance_name=<...>
```

It checks `docker/.env` for each secret AND queries Postgres to confirm the DB
roles exist with the right flags (`laborforge_admin` has BYPASSRLS).

**Production note — other deployment modes:** if not using the GCP tool, set
`LABORFORGE_APP_PASSWORD` and `LABORFORGE_ADMIN_PASSWORD` (and
`POSTGRES_PASSWORD`) before standing up the stack. The prod compose refuses
to start without them (fail-fast via `?REQUIRED` sentinel).

**Doctor check:** `lf doctor` verifies both roles exist and that
`laborforge_admin` carries `BYPASSRLS`.

**Repair an existing volume:** if Postgres has an existing volume that predates
the initdb script (so the script never ran), the backstop migration
`a1c7r8e5f9d2_ensure_rls_roles_exist` creates the roles idempotently during
any `alembic upgrade head`. For immediate manual repair without a migration:

```bash
lf doctor --repair-rls-roles
```

This copies `docker/initdb/01-rls-roles.sh` into the running container and
executes it. Safe to run multiple times; it's idempotent.

## Seed

```bash
# Seed ecosystems + agents from imports/packages/**
docker exec laborforge-dev-api-1 python -m modules.seed_ecosystems --all

# Optional: seed institutional knowledge for an ecosystem.
# (Populate via the admin UI or direct DB inserts; nothing required for launch.)
```

## Smoke

```bash
# 1. LaborForge smoke test skill (no-LLM subset first for speed).
docker exec laborforge-dev-api-1 python -m tests.smoke.run --mode no-llm

# 2. Unit + integration.
docker exec laborforge-dev-api-1 pytest tests/unit/memory -v --tb=short
docker exec laborforge-dev-api-1 pytest tests/integration/memory -v --tb=short

# 3. Manual retrieval smoke: save, search, then purge.
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.database_rls import rls_ecosystem_context
from modules.conversations.memory_store import LaborForgeMemoryStore
import uuid

db = SessionLocal()
with rls_ecosystem_context(1):
    store = LaborForgeMemoryStore(db, ecosystem_id=1)
    store.put((1, 'user', 1, 'preferences'), str(uuid.uuid4()),
              {'text': 'Test user prefers dark mode', 'importance': 0.8})
    hits = store.search((1, 'user', 1, 'preferences'), 'theme preference')
    print(f'Found {len(hits)} hits. Top: {hits[0].get(\"text\") if hits else None}')
"
```

## LongMemEval smoke (optional, nightly)

```bash
# 1. Clone the benchmark.
git clone <longmemeval repo url> /benchmarks/longmemeval

# 2. Seed the eval ecosystem (id 99 by convention — adjust as needed).
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.models import Ecosystem
db = SessionLocal()
if not db.query(Ecosystem).filter_by(id=99).first():
    db.add(Ecosystem(id=99, slug='eval-longmemeval', is_active=True, name='Eval: LongMemEval'))
    db.commit()
print('eval ecosystem ready')
"

# 3. Run the smoke subset.
docker exec -e LONGMEMEVAL_PATH=/benchmarks/longmemeval \
            -e MEMORY_EVAL_ECOSYSTEM_ID=99 \
            laborforge-dev-api-1 pytest tests/eval/memory/test_longmemeval_smoke.py -v

# 4. Check the run row.
docker exec laborforge-dev-postgres-1 psql -U postgres -d app_db -c \
  "SELECT benchmark, subset, status, recall_at_5, answer_accuracy
   FROM memory_eval_runs ORDER BY run_started_at DESC LIMIT 5;"
```

## Post-launch

- [ ] Watch `/admin/memory/metrics/summary` for the first few days; hit rate
      should stabilize above 0.4 under normal usage. Below 0.3 sustained →
      investigate.
- [ ] Audit a sample of `contradicts_memory_ids` rows — if the classifier is
      over-flagging, lower the candidate similarity threshold in
      `modules/memory/write_classifier.py` (default 0.75).
- [ ] Run the monthly `reindex_vector_indexes` manually the first time to
      measure cost and confirm uptime impact is acceptable.
- [ ] Implement `lf memory purge` in `cli/internal/cli/cli.go` once the Go
      CLI team has a slot. The admin API is sufficient until then.

## Rollback

The migration has a working `downgrade()`. To roll back:

```bash
docker exec laborforge-dev-api-1 alembic downgrade -1
```

This drops the new tables, removes the added columns, restores `embedding` as
TEXT, and disables/drops the RLS policies. Extensions are intentionally not
dropped — they may be in use by other features.

Data loss on rollback: any memories written under the new schema will lose
their pgvector embedding (TEXT column is recreated empty). This is acceptable
because the embedding is recomputable from content.
