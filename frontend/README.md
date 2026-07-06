# Frontend: `frontend/`

This is the React + TypeScript UI built with Vite and Material UI.

## Start here

- App entry: `frontend/src/main.tsx`
- Routing/layout: `frontend/src/App.tsx`, `frontend/src/components/Layout.tsx`, `frontend/src/components/Sidebar.tsx`
- API client: `frontend/src/api/index.ts` and `frontend/src/api/*`

## Local dev (Docker-first)

The dev stack runs the frontend via Docker Compose:

```bash
docker compose -f docker/docker-compose.dev.yml up -d
```

**Canonical URLs** (see `docker/docker-compose.dev.yml` and [Dev environment and Vite audit](../docs/development/DEV_ENVIRONMENT_AND_VITE_AUDIT.md)):

- **Frontend from host (published port):** `http://127.0.0.1:17003` (container listens on `3000`, mapped to `17003` on the host)
- **Full stack via Nginx (TLS):** `https://laborforge.localhost:8081`
- **Vite on the host** (`cd frontend && npm run dev`): typically `http://127.0.0.1:3000` — different from the Docker-published `17003`

### npm scripts

| Script | Use |
|--------|-----|
| `npm run dev` | Default Vite dev (efficient watching; use `CHOKIDAR_USEPOLLING=true` if WSL/bind mounts miss changes). |
| `npm run dev:optimized` | **Docker-optimized profile:** polling watcher, HMR off by default (set `LABORFORGE_VITE_HMR=1` to re-enable). Implemented via `scripts/run-docker-optimized-vite.mjs`. |
| `npm run vite:config-health` | CI/local guard for proxy list + `fs.allow` baseline (see audit doc). |

### Environment / Vite audit

Docker vs host paths, `fs.allow`, profiles, and related setup are tracked in:

- [`docs/development/DEV_ENVIRONMENT_AND_VITE_AUDIT.md`](../docs/development/DEV_ENVIRONMENT_AND_VITE_AUDIT.md)

## Structure (high-level)

- `src/pages/`: Page-level routes
- `src/components/`: Reusable UI components
- `src/contexts/`: Shared state providers (e.g., notifications)
- `src/features/`: Feature-oriented bundles (dashboards, analytics panels)
- `src/utils/`: Shared utilities (including resource URL helpers)

## Notes

- Navigation uses the BlockMenu pattern (see `.cursor/rules/frontend-architecture.mdc` and `docs/ui-components/MENU_PATTERN_GUIDE.md`).

