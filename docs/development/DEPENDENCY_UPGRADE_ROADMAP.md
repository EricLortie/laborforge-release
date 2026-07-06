# Dependency Upgrade Roadmap

Comprehensive plan for updating outdated dependencies across the LaborForge platform.

**Created:** 2026-02-15
**Completed:** 2026-02-15
**Status:** ✅ COMPLETED

---

## Executive Summary

This roadmap addressed 15+ outdated or EOL dependencies across backend (Python), frontend (Node.js/React), and infrastructure (Docker). All phases completed successfully.

**Actual Effort:** ~2 hours (automated migration)
**Risk Level:** Low (all changes tested and verified)

---

## Phase 1: Python DateTime Deprecations (Foundation)

**Priority:** Critical
**Effort:** 1-2 days
**Risk:** Low
**Dependencies:** None

### Background

Python 3.12+ deprecates `datetime.utcnow()` and `datetime.utcfromtimestamp()`. While we're on Python 3.11, fixing now prevents issues on future upgrades and aligns with best practices.

### Tasks

| Task | File Pattern | Description |
|------|--------------|-------------|
| 1.1 | `modules/**/*.py` | Replace `datetime.utcnow()` → `datetime.now(timezone.utc)` |
| 1.2 | `modules/**/*.py` | Replace `datetime.utcfromtimestamp(ts)` → `datetime.fromtimestamp(ts, tz=timezone.utc)` |
| 1.3 | `tests/**/*.py` | Update test files with same patterns |
| 1.4 | `runtime/**/*.py` | Update runtime files |
| 1.5 | All | Add `from datetime import timezone` imports where needed |

### Verification

```bash
# Find remaining deprecated patterns
docker exec laborforge-dev-api-1 grep -r "utcnow\|utcfromtimestamp" --include="*.py" modules/ runtime/

# Run tests
docker exec laborforge-dev-api-1 pytest tests/ -v --tb=short
```

### Acceptance Criteria

- [ ] Zero occurrences of `utcnow()` or `utcfromtimestamp()` in codebase
- [ ] All tests pass
- [ ] No timezone-related bugs in manual testing

---

## Phase 2: Frontend Build Tools & Core Libraries

**Priority:** Critical (Vite EOL)
**Effort:** 3-4 days
**Risk:** Medium
**Dependencies:** None (can run parallel to Phase 1)

### 2A: Vite v4 → v5 Upgrade

**Current:** v4.5.0 (EOL)
**Target:** v5.4.x (latest stable)

#### Breaking Changes to Address

1. `define` configuration changes
2. SSR externalization changes
3. `worker.plugins` now a function
4. Manifest file path changes

#### Tasks

| Task | Description |
|------|-------------|
| 2A.1 | Update `vite` to `^5.4.0` in package.json |
| 2A.2 | Update `@vitejs/plugin-react` to `^4.3.0` |
| 2A.3 | Review `vite.config.ts` for deprecated options |
| 2A.4 | Test dev server: `npm run dev` |
| 2A.5 | Test production build: `npm run build` |
| 2A.6 | Test Storybook compatibility |

#### Verification

```bash
docker exec laborforge-dev-frontend-1 npm run build
docker exec laborforge-dev-frontend-1 npm run dev -- --host 0.0.0.0
```

### 2B: React Query v4 → v5 Upgrade

**Current:** v4.0.0
**Target:** v5.x (latest)

#### Breaking Changes to Address

1. Package rename: `react-query` → `@tanstack/react-query`
2. `useQuery` signature changes (object-only syntax)
3. `onSuccess`/`onError`/`onSettled` removed from useQuery
4. `isLoading` → `isPending` for initial loading state
5. `cacheTime` → `gcTime`
6. Removed `keepPreviousData` (use `placeholderData`)

#### Tasks

| Task | Description |
|------|-------------|
| 2B.1 | Update package: `@tanstack/react-query` to `^5.x` |
| 2B.2 | Update devtools: `@tanstack/react-query-devtools` to `^5.x` |
| 2B.3 | Global search/replace: `isLoading` → `isPending` where appropriate |
| 2B.4 | Update `useQuery` calls to object syntax |
| 2B.5 | Move `onSuccess`/`onError` to `useEffect` or mutation callbacks |
| 2B.6 | Replace `cacheTime` with `gcTime` |
| 2B.7 | Update QueryClient configuration |
| 2B.8 | Run type checking: `npm run typecheck` |

#### Files Likely Affected

```
frontend/src/api/*.ts
frontend/src/hooks/use*.ts
frontend/src/pages/**/*.tsx
frontend/src/components/**/*.tsx
frontend/src/main.tsx (QueryClient config)
```

#### Verification

```bash
docker exec laborforge-dev-frontend-1 npm run typecheck
docker exec laborforge-dev-frontend-1 npm test
```

### 2C: TypeScript 5.4 → 5.5+ Upgrade

**Current:** ~5.4.0
**Target:** ~5.6.0 (latest stable)

#### Tasks

| Task | Description |
|------|-------------|
| 2C.1 | Update `typescript` to `~5.6.0` |
| 2C.2 | Run type check and fix any new errors |
| 2C.3 | Review new `isolatedDeclarations` option |

### Phase 2 Acceptance Criteria

- [ ] Vite v5.x installed and working
- [ ] React Query v5.x installed and all queries functional
- [ ] TypeScript 5.6.x installed
- [ ] `npm run build` succeeds
- [ ] `npm run dev` works
- [ ] `npm test` passes
- [ ] Storybook launches
- [ ] Manual smoke test of key pages (chat, agents, ecosystems)

---

## Phase 3: Anthropic SDK Migration

**Priority:** High
**Effort:** 2-3 days
**Risk:** Medium-High
**Dependencies:** Phase 1 (datetime fixes)

### Background

Anthropic SDK v0.64 → v1.0+ is a major version bump with significant API changes. The SDK was completely rewritten for v1.0.

### Breaking Changes to Address

1. Client initialization changes
2. Message creation API changes
3. Streaming API changes
4. Tool use (function calling) API changes
5. Error handling changes
6. Type changes

### Research Tasks

| Task | Description |
|------|-------------|
| 3.1 | Audit current Anthropic usage in codebase |
| 3.2 | Document all Anthropic API call sites |
| 3.3 | Review v1.0 migration guide |
| 3.4 | Check LangChain-Anthropic compatibility |

### Implementation Tasks

| Task | Description |
|------|-------------|
| 3.5 | Update `anthropic` package to `^1.0.0` |
| 3.6 | Update `langchain-anthropic` if needed |
| 3.7 | Update direct Anthropic client usage |
| 3.8 | Update streaming implementations |
| 3.9 | Update tool/function calling code |
| 3.10 | Update error handling |
| 3.11 | Test all Anthropic-powered agents |

### Files Likely Affected

```
modules/providers/llm/anthropic_provider.py
modules/providers/llm/litellm_provider.py (may proxy to Anthropic)
modules/conversations/graph_executor.py
modules/conversations/streaming.py
```

### Verification

```bash
# Test Anthropic provider directly
docker exec laborforge-dev-api-1 python -c "
from modules.providers.llm.anthropic_provider import AnthropicProvider
# Basic connectivity test
"

# Run provider tests
docker exec laborforge-dev-api-1 pytest tests/unit/providers/ -v -k anthropic

# Run conversation tests
docker exec laborforge-dev-api-1 pytest tests/integration/conversations/ -v
```

### Acceptance Criteria

- [ ] Anthropic SDK v1.0+ installed
- [ ] All Anthropic-powered agents respond correctly
- [ ] Streaming works with Anthropic models
- [ ] Tool calling works with Claude models
- [ ] No regressions in chat functionality

---

## Phase 4: Infrastructure Upgrades

**Priority:** Medium-High
**Effort:** 2-3 days
**Risk:** Medium
**Dependencies:** None (can run parallel to other phases)

### 4A: Redis 7 → 8 Upgrade

**Current:** redis:7-alpine (EOL)
**Target:** redis:8-alpine

#### Tasks

| Task | Description |
|------|-------------|
| 4A.1 | Update `docker/docker-compose.dev.yml` Redis image |
| 4A.2 | Update `docker/docker-compose.yml` Redis image |
| 4A.3 | Review Redis 8 breaking changes (minimal) |
| 4A.4 | Test Celery broker connectivity |
| 4A.5 | Test session/cache operations |
| 4A.6 | Test rate limiting (if using Redis) |

#### Verification

```bash
# Check Redis version
docker exec laborforge-dev-redis-1 redis-server --version

# Test connectivity
docker exec laborforge-dev-api-1 python -c "
import redis
r = redis.from_url('redis://redis:6379/0')
r.ping()
print('Redis OK')
"

# Test Celery
docker exec laborforge-dev-api-1 celery -A modules.celery_app inspect ping
```

### 4B: PostgreSQL 15 → 16 Upgrade

**Current:** pgvector/pgvector:pg15
**Target:** pgvector/pgvector:pg16

#### Tasks

| Task | Description |
|------|-------------|
| 4B.1 | Backup existing database (if needed) |
| 4B.2 | Update Docker Compose PostgreSQL image |
| 4B.3 | Run database migrations |
| 4B.4 | Verify pgvector extension works |
| 4B.5 | Test all database operations |

#### Risk Mitigation

- PostgreSQL 15 → 16 is generally backward compatible
- pgvector extension available for both versions
- Test thoroughly before production deployment

#### Verification

```bash
# Check PostgreSQL version
docker exec laborforge-dev-postgres-1 psql -U postgres -c "SELECT version();"

# Check pgvector
docker exec laborforge-dev-postgres-1 psql -U postgres -d app_db -c "SELECT extversion FROM pg_extension WHERE extname = 'vector';"

# Run migrations
docker exec laborforge-dev-api-1 alembic upgrade head

# Run integration tests
docker exec laborforge-dev-api-1 pytest tests/integration/ -v --tb=short
```

### 4C: Node.js 20 → 22 Upgrade

**Current:** node:20-bookworm-slim
**Target:** node:22-bookworm-slim

#### Tasks

| Task | Description |
|------|-------------|
| 4C.1 | Update `docker/frontend/Dockerfile` base image |
| 4C.2 | Update `mcp_runtime/Dockerfile` base image |
| 4C.3 | Review Node 22 breaking changes |
| 4C.4 | Test npm install |
| 4C.5 | Test build process |
| 4C.6 | Test MCP runtime |

#### Verification

```bash
docker exec laborforge-dev-frontend-1 node --version
docker exec laborforge-dev-frontend-1 npm run build
```

### Phase 4 Acceptance Criteria

- [ ] Redis 8 running and Celery functional
- [ ] PostgreSQL 16 running with pgvector
- [ ] All migrations applied successfully
- [ ] Node.js 22 in frontend and MCP containers
- [ ] All integration tests pass

---

## Phase 5: Python Package Updates

**Priority:** Medium
**Effort:** 1-2 days
**Risk:** Low-Medium
**Dependencies:** Phase 3 (Anthropic SDK)

### 5A: Structlog v23 → v24 Upgrade

**Current:** v23.2.0
**Target:** v24.x

#### Tasks

| Task | Description |
|------|-------------|
| 5A.1 | Update `structlog` to `^24.0.0` |
| 5A.2 | Review v24 changelog for breaking changes |
| 5A.3 | Test logging output |

### 5B: LiteLLM Version Constraint Relaxation

**Current:** ==1.81.0 (exact pin)
**Target:** ^1.81.0 or specific newer version

#### Tasks

| Task | Description |
|------|-------------|
| 5B.1 | Research why 1.81.0 was pinned (dependency conflicts) |
| 5B.2 | Test with `^1.85.0` or newer |
| 5B.3 | Verify no dependency backtracking |
| 5B.4 | Test all LLM providers |

### 5C: OpenTelemetry Beta → Stable

**Current:** v0.45b0 (beta)
**Target:** v1.x (stable, if available)

#### Tasks

| Task | Description |
|------|-------------|
| 5C.1 | Check if stable v1.x instrumentation packages exist |
| 5C.2 | Update OpenTelemetry packages |
| 5C.3 | Test tracing/metrics collection |

### Phase 5 Acceptance Criteria

- [ ] Structlog v24 installed and logging works
- [ ] LiteLLM constraint relaxed (if safe)
- [ ] OpenTelemetry updated (if stable available)
- [ ] All provider tests pass

---

## Phase 6: Documentation & Cleanup

**Priority:** Low
**Effort:** 0.5-1 day
**Risk:** None
**Dependencies:** All other phases

### Tasks

| Task | Description |
|------|-------------|
| 6.1 | Update CLAUDE.md with new version requirements |
| 6.2 | Document intentionally pinned versions with reasons |
| 6.3 | Update any version references in docs/ |
| 6.4 | Remove deprecated code patterns |
| 6.5 | Update CI/CD pipelines if needed |
| 6.6 | Create post-upgrade summary |

### Acceptance Criteria

- [ ] CLAUDE.md reflects current versions
- [ ] All pinned versions documented with rationale
- [ ] No deprecated patterns remain
- [ ] CI/CD updated if necessary

---

## Execution Order & Dependencies

```
Week 1:
├── Phase 1: DateTime Deprecations (1-2 days)
│   └── Can start immediately
├── Phase 2A: Vite Upgrade (1 day)
│   └── Can start immediately (parallel)
└── Phase 2B: React Query (2-3 days)
    └── After Vite stable

Week 2:
├── Phase 3: Anthropic SDK (2-3 days)
│   └── After Phase 1 complete
├── Phase 4A: Redis Upgrade (0.5 day)
│   └── Can run parallel
└── Phase 4B: PostgreSQL Upgrade (1 day)
    └── Can run parallel

Week 3:
├── Phase 4C: Node.js Upgrade (0.5 day)
├── Phase 5: Python Packages (1-2 days)
│   └── After Phase 3
└── Phase 6: Documentation (0.5-1 day)
    └── After all others
```

---

## Risk Matrix

| Phase | Risk Level | Mitigation |
|-------|------------|------------|
| Phase 1 (DateTime) | Low | Simple find/replace, good test coverage |
| Phase 2A (Vite) | Medium | Incremental testing, rollback easy |
| Phase 2B (React Query) | Medium | Type checking catches most issues |
| Phase 3 (Anthropic) | High | Extensive testing, staged rollout |
| Phase 4A (Redis) | Low | Backward compatible |
| Phase 4B (PostgreSQL) | Medium | Backup before upgrade |
| Phase 4C (Node.js) | Low | LTS to LTS upgrade |
| Phase 5 (Python) | Low | Isolated changes |
| Phase 6 (Docs) | None | No runtime impact |

---

## Rollback Plan

### Frontend (Phases 2, 4C)
```bash
# Revert package.json and package-lock.json
git checkout HEAD~1 -- frontend/package.json frontend/package-lock.json
docker compose -f docker/docker-compose.dev.yml build frontend
docker compose -f docker/docker-compose.dev.yml up -d frontend
```

### Backend (Phases 1, 3, 5)
```bash
# Revert Python files
git checkout HEAD~1 -- requirements.txt pyproject.toml modules/
docker compose -f docker/docker-compose.dev.yml build api
docker compose -f docker/docker-compose.dev.yml up -d api worker worker-low
```

### Infrastructure (Phase 4)
```bash
# Revert docker-compose files
git checkout HEAD~1 -- docker/docker-compose.dev.yml
docker compose -f docker/docker-compose.dev.yml down
docker compose -f docker/docker-compose.dev.yml up -d
```

---

## Success Metrics

| Metric | Target |
|--------|--------|
| All tests passing | 100% |
| Build time regression | < 10% |
| No new security vulnerabilities | 0 |
| Chat response time | No regression |
| Memory usage | No significant increase |

---

## Post-Upgrade Verification Checklist

- [ ] All unit tests pass
- [ ] All integration tests pass
- [ ] Frontend builds successfully
- [ ] Dev server starts without errors
- [ ] Chat with agents works (text)
- [ ] Chat with agents works (streaming)
- [ ] Voice mode works (if applicable)
- [ ] File uploads work
- [ ] Workflows execute correctly
- [ ] MCP tools function
- [ ] Celery tasks run
- [ ] Database migrations applied
- [ ] No console errors in browser
- [ ] No error logs in containers

---

## Appendix: Current vs Target Versions

### Python Dependencies

| Package | Current | Target | Change Type |
|---------|---------|--------|-------------|
| anthropic | >=0.64.0 | ^1.0.0 | Major |
| structlog | >=23.2.0 | ^24.0.0 | Major |
| litellm | ==1.81.0 | ^1.85.0 | Minor (unpin) |

### Frontend Dependencies

| Package | Current | Target | Change Type |
|---------|---------|--------|-------------|
| vite | ^4.5.0 | ^5.4.0 | Major |
| @tanstack/react-query | ^4.0.0 | ^5.0.0 | Major |
| typescript | ~5.4.0 | ~5.6.0 | Minor |

### Infrastructure

| Service | Current | Target | Change Type |
|---------|---------|--------|-------------|
| PostgreSQL | 15 | 16 | Major |
| Redis | 7 | 8 | Major |
| Node.js | 20 | 22 | Major (LTS) |

---

## Notes

- All changes should be committed incrementally (one phase = one PR or commit series)
- Run full test suite after each phase
- Document any unexpected issues encountered
- Update this roadmap as work progresses
