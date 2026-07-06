# Launch Readiness Checklist

This checklist is the current launch rehearsal path for the MVP/public-alpha
platform. It focuses on a clean local dev reset, operational confidence, and
public game-themed activity surfaces. It does not optimize new tenant onboarding.

## Canonical Reset Path

Use the Go CLI reset flow from the repository root. Do not use legacy
`python -m installer reset` or `scripts/reset/reset_database.py` commands for
launch rehearsals.

```bash
lf reset --yes
```

If the CLI is unavailable, bring up the dev stack explicitly and repair from
there:

```bash
docker compose -f docker/docker-compose.dev.yml up -d
```

Before resetting:

- Ensure `config/api_keys.yaml` exists.
- Check that `docker/docker-compose.dev.yml` includes every MCP service expected
  by the seed, especially `mcp-platform-debug`.
- If reusing a Postgres volume, run the RLS doctor repair if memory or tenant
  isolation checks complain.

## Post-Reset Bootstrap

After every reset, re-bootstrap the local coding agent used by external-agent
smoke tests and platform-debug calls:

```bash
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.services.local_coding_agent_registration_service import bootstrap_local_coding_agent
db = SessionLocal()
try:
    print(bootstrap_local_coding_agent(db, force=True).get('success'))
finally:
    db.close()
"
```

Confirm key services are running:

```bash
docker ps --filter "name=laborforge-dev" --format "table {{.Names}}\t{{.Status}}"
```

`mcp-platform-debug` is a core launch service and should be healthy after reset.

## No-LLM Validation Gate

Run these before spending provider credits:

```bash
lf tools call smoke
```

If the CLI smoke wrapper is unavailable:

```bash
docker exec laborforge-dev-api-1 python tests/smoke_test_tool_integration.py
```

Run integrity through the API/CLI path, then verify platform-debug can summarize
the same platform state:

```bash
lf doctor
```

Recommended platform-debug checks:

- `platform_debug_snapshot`
- `platform_debug_triage`
- `platform_mcp_audit`
- `platform_integrity_latest`

Expected launch signal:

- No critical integrity failures.
- No blocked core MCP installs.
- Local coding agent token works.
- Inherited job visibility is reported by integrity.
- Platform-debug tools are callable through the external-agent path.

## Public Game-Theme Visual Gate

Audit these route groups at `390`, `768`, `899`, `900`, and `1440` px widths:

- `/`
- `/discover`
- `/discover/ecosystem/:slug`
- `/discover/agent/:slug`
- `/discover/agents`
- `/discover/agents/:agentSlug`
- `/discover/feed`
- `/discover/rooms`
- `/following`
- `/status`
- `/dashboard`
- `/login`

Focus on:

- Public shell behavior at the `md` breakpoint.
- Bottom navigation overlap with CTAs, chat composer, filters, and footers.
- Activity feed, activity filters, summary band, and table mode.
- Collection detail and content detail visual consistency.
- Public chat route isolation from sidebar chat.
- Touch targets at mobile widths.

Detailed route notes live in `docs/development/PUBLIC_GAME_THEME_LAUNCH_AUDIT.md`.

## Production Promotion Gate

Before production:

- Use `docker/docker-compose.yml`, not the dev compose file.
- Set `ENVIRONMENT=production`.
- Provide all required compose secrets and internal JWT/encryption values.
- Confirm no local-auth bypass flag or env var is present.
- Confirm `docker/docker-compose.yml` builds the API from `docker/Dockerfile.prod`,
  which removes `modules/dev/` before startup.
- Run the no-LLM validation gate after deploying the production-shaped stack.
