# Frontend - CLAUDE.md

React 18 + TypeScript application with Material-UI, React Query, and Zustand.

## Quick Reference

```bash
# Development
npm run dev             # Start dev server (0.0.0.0:3000)
npm test                # Run unit tests
npm run storybook       # Component showcase (:6006)

# Build
npm run build           # Production build → dist/ (does NOT typecheck)

# Typecheck (vite never typechecks — this is the only gate)
npm run typecheck         # raw tsc --noEmit, full error list
npm run typecheck:budget  # what CI enforces: fails only on NEW errors

# Docker (preferred)
docker compose -f docker/docker-compose.dev.yml build frontend
docker compose -f docker/docker-compose.dev.yml up -d frontend
docker compose -f docker/docker-compose.dev.yml logs -f frontend
```

## Verify a worktree change in the browser (without disturbing the shared stack)

The docker frontend (`:17003`) and `laborforge.localhost` bind-mount the **main**
checkout — **not** `.claude/worktrees/<name>`. So edits made in a worktree never
show up there, and you can chase a phantom "stale" bug. To see a worktree's
frontend in a real browser, run its own isolated Vite, proxied to the
already-running dev backend:

```bash
npm run dev:worktree                  # → http://localhost:17004 (proxies /api → :17000)
npm run dev:worktree -- --port 17005  # if 17004 is taken (strictPort errors otherwise)
```

- Serves **this worktree's** code; fully isolated — does not touch the docker
  frontend (`:17003`) or the main checkout.
- Backend defaults to `VITE_API_TARGET=http://localhost:17000` (the dev API's
  published port — confirm with `docker ps`); override the env to point elsewhere.
- **Agents:** run it in the background, drive `http://localhost:17004` with the
  browser tools, then stop the background task when done. The pre-React boot
  spinner and a slow first cold-start are normal (more so under local LLM load) —
  wait for the app to mount rather than assuming it's wedged.

> Different problem: if a change to the **main** checkout isn't showing on `:17003`
> after a `git pull`, Vite's watcher likely missed it on the Windows bind mount —
> `docker restart laborforge-dev-frontend-1` forces a re-read. Verify what's
> actually deployed (`git -C <main> log`, `grep` the served file, `docker inspect`
> mounts) before assuming the checkout is stale.

## Architecture

**State management:**
- **React Query** - Server state (API data, caching, refetch)
- **Zustand** - Client state (`src/stores/workflowStore.ts`)
- **Context** - Shared context (notifications, sidebar, settings)

**Key patterns:**
- **Multi-tenancy**: All requests need `X-Ecosystem-ID` header (injected via interceptor)
- **Ecosystem context**: `EcosystemProvider` loads ecosystem data, sets `window.getCurrentEcosystemId`
- **Theme system**: GameTheme is the canonical visual layer — always-on, preset-driven (`midnight` / `aurora` / `cozy` / etc.), per-ecosystem brand-overridable, all colors via CSS variables (`--game-*`). MUI is still used for component primitives but its palette mode is **not** the source of truth. See [components/game/GAME_THEME.md](src/components/game/GAME_THEME.md) for the full contract, primitive inventory, and migration recipe.
- **Cookie-based auth**: `withCredentials: true`, automatic 401 handling

## Key Files

| File | Purpose |
|------|---------|
| `src/main.tsx` | Entry point, React Query config |
| `src/App.tsx` | 100+ routes, theme providers |
| `src/api/index.ts` | Axios instance, interceptors |
| `src/components/EcosystemProvider.tsx` | Multi-tenant context |
| `src/components/SessionManager.tsx` | Auth/token handling |
| `src/stores/workflowStore.ts` | Zustand with devtools |
| `src/theme/generator.ts` | MUI + game theme |

## API Client Usage

```typescript
// Always use the imported api instance (has interceptors)
import { api } from '../api'

// Ecosystem ID injected automatically
const { data } = await api.get('/api/agents')

// WRONG - no ecosystem ID injection
import axios from 'axios'
axios.get('/api/agents')  // Missing X-Ecosystem-ID header
```

## React Query Patterns

```typescript
// Standard query with ecosystem scoping
const { data, isLoading } = useQuery({
  queryKey: ['agents', ecosystemId],
  queryFn: () => getAgents(),
  enabled: !!ecosystemId,
})

// Mutation with invalidation
const { mutate } = useMutation({
  mutationFn: (data) => createAgent(data),
  onSuccess: () => {
    queryClient.invalidateQueries({ queryKey: ['agents'] })
  },
})
```

## Directory Structure

```
src/
├── api/          # API client modules (agents.ts, workflows.ts, etc.)
├── components/   # Reusable components
│   ├── common/   # Shared widgets
│   ├── chat/     # Chat UI
│   ├── layout/   # Sidebar, navigation
│   └── ...
├── pages/        # Route components
├── hooks/        # Custom hooks
├── stores/       # Zustand stores
├── contexts/     # React contexts
├── services/     # Business logic (voice, analytics)
├── types/        # TypeScript definitions
├── theme/        # MUI theming
└── utils/        # Utility functions
```

## Conventions

- **Components**: PascalCase (`AgentCard.tsx`)
- **Hooks**: `use` prefix (`useEcosystemResources.ts`)
- **API functions**: verb + noun (`getAgents`, `createAgent`)
- **Types**: interfaces for API responses, `{Entity}Create`/`{Entity}Update` for payloads

## Gotchas

1. **Ecosystem ID required**: Every API request needs it. Use `api` instance, not raw axios
2. **GameTheme is always-on, not dark-mode-only.** Never branch styles on `theme.palette.mode === 'dark'` — that's the legacy pattern. Use `--game-*` CSS variables. Brand overrides flow through them automatically. Consume the new primitives (`GameDialog`, `GameTooltip`, `GameMenu`, `GameChip`, `GameAccordion`, `GameForm`, `GameField`) instead of raw MUI when one fits — see [GAME_THEME.md](src/components/game/GAME_THEME.md).
3. **Pixi.js version**: Pinned to v6 for Live2D compatibility (`--legacy-peer-deps` on install)
4. **Auth refresh loop**: `/api/auth/*` and `/api/public/*` endpoints skip token refresh
5. **Nested scroll**: Use `disableContentScroll` on CollapsibleSidebar when modal open
6. **`vite build` does not typecheck.** CI enforces a ratcheting error budget
   (`typecheck-budget.json`; 814 pre-existing errors when introduced June 2026).
   If the budget step fails your PR, you added new type errors. If your change
   *fixes* errors, ratchet down: `npm run typecheck:budget -- --update` and
   commit the JSON. Burn-down plan:
   [docs/development/FRONTEND_TYPECHECK_BURNDOWN.md](../docs/development/FRONTEND_TYPECHECK_BURNDOWN.md)
7. **Agent-driven UI**: The curator can emit `custom_field_form` artifacts that render through `<CustomFieldFormModal>` → `GameDialog` + `GameForm`. The 9 supported `field_type`s (`text`, `textarea`, `number`, `boolean`, `date`, `datetime`, `select`, `multi_select`, `key_capture`) all flow through `GameField`. To extend: add the new field type to `GameFieldType`, update `GameField`'s switch, and update `fieldFromArtifact()`. (`key_capture` backs the hotkey-bindings editor — see docs/architecture/HOTKEY_BINDINGS.md.)

## Resource URL Builder

```typescript
import { buildResourceUrl } from '../utils/resourceUrls'

// Never hardcode URLs
buildResourceUrl('agent', { ecosystemSlug: 'admin', agentSlug: 'researcher' })
// → /ecosystem/admin/agent/researcher
```

## Testing

- **Unit**: Vitest (`npm test`)
- **E2E**: Playwright (`npx playwright test`)
- **Stories**: Storybook (`npm run storybook`)

See `vitest.config.ts` and `playwright.config.ts` for configuration.
