## Jobs App Store (Job Stacks) - Remaining Work / Verification Checklist

### Why you don’t need “migration then optimized reset” for a smoke test

The optimized reset path **does not** apply migrations in the normal way. It bootstraps schema using:

- `Base.metadata.create_all()` (creates tables from current `modules/models.py`)
- `alembic stamp head` (marks migrations as applied without running them)

This logic lives in `scripts/reset/database_manager.py`.

That makes optimized reset great for “does the app boot + seed + UI show things?”, but it **can mask migration bugs** because it never actually runs `alembic upgrade head` against a real upgrade path.

### What’s “rock solid” means here

To be confident, we want both paths to work:

1) **Upgrade path**: a real `alembic upgrade head` works from an older revision to the new revision that adds Jobs tables.
2) **Seed path**: optimized reset produces a working environment with seeded jobs, installs, and agent job stacks.

### Verification checklist (recommended order)

- **[A] Migration integrity (upgrade path)**
  - Run `alembic upgrade head` in the API container against a database that did NOT get bootstrapped via `create_all()+stamp`.
  - Outcome: confirms `alembic/versions/1697ee1df27a_add_jobs_app_store.py` is correct and doesn’t drift.

- **[B] Optimized reset seed validation (fresh environment)**
  - Run optimized reset and confirm:
    - Jobs are imported from `imports/ecosystems/admin/jobs.yaml`
    - Jobs appear in Settings → Jobs (`frontend/src/pages/EcosystemJobsPage.tsx`)
    - Admin/LaborForge seeded agents have job stacks (via `AgentJobAssignment`)

- **[C] Runtime enforcement sanity**
  - Confirm job stack policies affect runtime tool availability:
    - Tool policy merge happens in `modules/conversations/graph_factory.py` (`_get_agent_tools`)
    - Missing required MCP surfaces log warnings (best-effort, non-blocking)

- **[D] API surface sanity**
  - Confirm endpoints respond for a normal ecosystem user vs superuser:
    - `GET /api/jobs/catalog`
    - `GET /api/ecosystems/{slug}/jobs`
    - `POST /api/ecosystems/{slug}/jobs/install`
    - `GET/PUT /api/agents/{id}/jobs`
    - `POST /api/jobs/{template_id}/publish` (superuser only)
  - Implementation: `modules/api/jobs.py`

### Known intentional limitations / follow-ups

- **Reset system masks migrations**
  - Optimized reset uses `create_all()+stamp head` which is fast and convenient, but it will not catch broken migrations.
  - Follow-up option: add a “strict migrations” reset mode that uses `alembic upgrade head` instead of `create_all()+stamp head` for environments where drift detection matters.

- **Resource reference system for Jobs**
  - Jobs do not yet participate in the standardized `ResourceReference` enrichment system (`modules/utils/resource_reference.py` / `frontend/src/utils/resourceUrls.ts`).
  - Follow-up option: add `job` and `job_install` resource types and include `resource_refs` in Jobs API responses.

- **Job release lifecycle**
  - Jobs currently seed and install releases; publish is superuser-only and minimal.
  - Follow-up option: add “create new release version” endpoint and make template edits produce new immutable releases instead of mutating the template directly.

- **Permissions model for required MCP surfaces**
  - Runtime currently warns about missing required surfaces; it does not auto-create `AgentMCPPermission` exceptions.
  - Follow-up option: add an explicit “job requires cross-ecosystem server grant” install-time check and a guided UI flow.


