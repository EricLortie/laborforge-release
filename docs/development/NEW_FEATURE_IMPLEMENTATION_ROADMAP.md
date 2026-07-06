# New Feature Implementation Roadmap

Post-dependency upgrade optimization roadmap for leveraging new capabilities.

## Overview

Following the dependency upgrades completed in February 2026, this roadmap outlines implementation of new features now available.

| Upgrade | Version | Key New Features |
|---------|---------|------------------|
| Vite | 4 → 5 | CSS preprocessor threading, server warmup |
| React Query | 4 → 5 | useSuspenseQuery, useMutationState, optimistic updates |
| TypeScript | 5.4 → 5.6 | Improved type inference |
| Redis | 7 → 8 | Vector Set, JSON data type, Query Engine |
| Node.js | 20 → 22 | V8 12.4, performance improvements |

**Note**: PostgreSQL remains at v15 (pgvector compatibility). PostgreSQL 16 features not applicable.

---

## Phase 1: Quick Wins (Low Effort, Immediate Benefit)

### 1.1 Vite CSS Preprocessor Threading
**Status**: :white_check_mark: Complete (2026-02-15)
**File**: `frontend/vite.config.ts`

Enabled multi-threaded CSS preprocessing for faster builds:
```typescript
css: {
  preprocessorMaxWorkers: true,
}
```

### 1.2 Vite Server Warmup
**Status**: :white_check_mark: Complete (2026-02-15)
**File**: `frontend/vite.config.ts`

Pre-transform frequently used modules on dev server start:
```typescript
server: {
  warmup: {
    clientFiles: [
      './src/main.tsx',
      './src/App.tsx',
      './src/api/index.ts',
      './src/components/EcosystemProvider.tsx',
    ],
  },
}
```

### 1.3 Redis I/O Threading Configuration
**Status**: :white_check_mark: Complete (2026-02-15)
**File**: `docker/docker-compose.dev.yml`, `docker/docker-compose.yml`

Enabled Redis 8 I/O multi-threading for 2x throughput:
```yaml
command: redis-server --appendonly yes --maxmemory 128mb --maxmemory-policy allkeys-lru --io-threads 4 --io-threads-do-reads yes
```

---

## Phase 2: React Query v5 Migration (Medium Effort)

### 2.1 Migrate to keepPreviousData Pattern
**Status**: :white_check_mark: Complete (2026-02-15)

Replaced deprecated `keepPreviousData: true` with v5 pattern:
```typescript
import { keepPreviousData } from '@tanstack/react-query'

useQuery({
  queryKey: ['data'],
  queryFn: fetchData,
  placeholderData: keepPreviousData,
})
```

**Files updated**:
- `frontend/src/pages/ContentPage.tsx`
- `frontend/src/features/dashboard/hooks/useDashboardData.ts`

### 2.2 Implement useSuspenseQuery for Key Pages
**Status**: :white_check_mark: Complete (2026-02-15)

Converted multiple pages to use Suspense pattern for cleaner loading states. Created reusable skeleton components and established consistent patterns.

**Completed Pages**:
- `AgentViewPage.tsx` - Agent detail page with Suspense
- `DiscoverPage.tsx` - Ecosystem discovery with keepPreviousData for filters
- `DiscoverJobsPage.tsx` - Jobs catalog with filter transitions
- `DiscoverSkillsPage.tsx` - Skills catalog with filter transitions
- `DiscoverProjectsPage.tsx` - Projects catalog with filter transitions
- `PublicProjectDetailPage.tsx` - Project detail with dual queries (project + issues)

**Pattern Established**:
```typescript
// Page wrapper with Suspense boundary
export default function AgentViewPage() {
  const { agentSlug } = useParams<{ agentSlug: string }>()

  return (
    <Suspense fallback={<AgentViewPageSkeleton />}>
      <AgentViewContent agentSlug={agentSlug} />
    </Suspense>
  )
}

// Content component uses useSuspenseQuery
function AgentViewContent({ agentSlug }: { agentSlug: string }) {
  // No loading/error checks needed - Suspense handles loading
  const { data: agent } = useSuspenseQuery<AgentRead>({
    queryKey: ['agent', agentSlug],
    queryFn: () => getAgentBySlug(agentSlug).then(r => r.data),
  })

  return <AgentDetails agent={agent} />
}

// For filter-heavy pages, combine with keepPreviousData
const { data } = useSuspenseQuery({
  queryKey: ['items', searchQuery, filters],
  queryFn: fetchItems,
  placeholderData: keepPreviousData, // Smooth filter transitions
})
```

**Files created/updated**:
- `frontend/src/pages/AgentViewPage.tsx` - Refactored to Suspense pattern
- `frontend/src/pages/DiscoverPage.tsx` - useSuspenseQuery + keepPreviousData
- `frontend/src/pages/DiscoverJobsPage.tsx` - useSuspenseQuery + keepPreviousData
- `frontend/src/pages/DiscoverSkillsPage.tsx` - useSuspenseQuery + keepPreviousData
- `frontend/src/pages/discover/DiscoverProjectsPage.tsx` - useSuspenseQuery + keepPreviousData
- `frontend/src/pages/discover/PublicProjectDetailPage.tsx` - Dual useSuspenseQuery
- `frontend/src/components/skeletons/PageSkeletons.tsx` - Reusable skeletons
- `frontend/src/components/skeletons/index.ts` - Barrel export

**Available Skeletons**:
- `AgentViewPageSkeleton` - Agent detail page
- `ConversationPageSkeleton` - Chat interface
- `DashboardSkeleton` - Dashboard layouts
- `ListPageSkeleton` - List/table pages
- `CardGridSkeleton` - Card grid layouts
- `DiscoverPageSkeleton` - Game-themed discover pages

### 2.3 Implement useMutationState for Feedback UI
**Status**: :white_check_mark: Complete (2026-02-15)

Created `useRLHFFeedbackState` hook for cross-component mutation visibility:
```typescript
import { useRLHFFeedbackState, useMessageFeedbackState } from '../hooks/useRLHFFeedbackState';

// Global feedback tracking
const { pendingFeedback, hasPendingFeedback, pendingCount } = useRLHFFeedbackState();

// Per-message feedback tracking
const { isPending, pendingReactionType } = useMessageFeedbackState(messageId);
```

**Files created/updated**:
- `frontend/src/hooks/useRLHFFeedbackState.ts` (new)
- `frontend/src/components/chat/MessageFeedback.tsx` (added mutation keys)
- `frontend/src/components/game-chat/GameMessageFeedback.tsx` (added mutation keys)

### 2.4 Simplified Optimistic Updates
**Status**: 🔲 Pending
**Effort**: 1 hour

Migrate complex optimistic update patterns to v5's simplified approach:
```typescript
useMutation({
  mutationFn: updateAgent,
  onMutate: async (newData) => {
    await queryClient.cancelQueries({ queryKey: ['agent', id] })
    const previous = queryClient.getQueryData(['agent', id])
    queryClient.setQueryData(['agent', id], newData)
    return { previous }
  },
  onError: (err, newData, context) => {
    queryClient.setQueryData(['agent', id], context.previous)
  },
  onSettled: () => {
    queryClient.invalidateQueries({ queryKey: ['agent', id] })
  },
})
```

---

## Phase 3: Redis 8 Advanced Features (Higher Effort)

### 3.1 Redis JSON Data Type Evaluation
**Status**: 🔲 Pending
**Effort**: 2-3 hours

Evaluate replacing serialized JSON strings with native JSON:

**Current approach** (string serialization):
```python
await redis.set(f"session:{id}", json.dumps(session_data))
data = json.loads(await redis.get(f"session:{id}"))
```

**New approach** (native JSON):
```python
await redis.json().set(f"session:{id}", "$", session_data)
data = await redis.json().get(f"session:{id}")
# Partial updates without full rewrite
await redis.json().set(f"session:{id}", "$.last_active", datetime.now().isoformat())
```

**Candidate use cases**:
- MCP session state (`modules/mcp/session_manager.py`)
- Conversation context caching
- Real-time analytics buffers

### 3.2 Redis Vector Set for Semantic Caching (Beta)
**Status**: 🔲 Pending
**Effort**: 4-6 hours (evaluation)

Redis 8's Vector Set could enable semantic query caching:
```python
# Cache LLM responses by semantic similarity
await redis.vset().add("llm_cache", embedding, response, score=0.95)

# Find similar cached responses
results = await redis.vset().search("llm_cache", query_embedding, k=3)
```

**Evaluation criteria**:
- Compare with ChromaDB for this use case
- Measure latency vs. accuracy trade-offs
- Consider for high-frequency, similar queries

### 3.3 Redis Query Engine for Full-Text Search
**Status**: 🔲 Pending
**Effort**: 3-4 hours

Could replace simple text searches currently hitting PostgreSQL:
- Log search in admin panels
- Quick agent/ecosystem name lookup
- Real-time conversation search

---

## Phase 4: Build & Dev Experience

### 4.1 TypeScript 5.6 Strict Mode Audit
**Status**: 🔲 Pending
**Effort**: 2 hours

Review and enable stricter TypeScript options now available:
```json
{
  "compilerOptions": {
    "noUncheckedSideEffectImports": true,
    "verbatimModuleSyntax": true
  }
}
```

### 4.2 Node.js 22 Performance Baseline
**Status**: 🔲 Pending
**Effort**: 1 hour

Establish performance baselines for Node.js 22:
- Frontend build times
- MCP runtime startup
- Memory usage comparison

---

## Implementation Order

| Priority | Item | Effort | Impact | Status |
|----------|------|--------|--------|--------|
| 1 | Vite CSS threading | 5 min | Build speed | :white_check_mark: Done |
| 2 | Vite server warmup | 10 min | Dev experience | :white_check_mark: Done |
| 3 | Redis I/O threading | 5 min | 2x throughput | :white_check_mark: Done |
| 4 | keepPreviousData migration | 30 min | Code quality | :white_check_mark: Done |
| 5 | useSuspenseQuery (agent page) | 1 hr | UX improvement | :white_check_mark: Done |
| 6 | useMutationState for RLHF | 1 hr | Feature enhancement | :white_check_mark: Done |
| 7 | useSuspenseQuery (discover pages) | 1 hr | UX consistency | :white_check_mark: Done |
| 8 | Redis JSON evaluation | 2-3 hr | Performance | Pending |
| 9 | Redis Vector Set evaluation | 4-6 hr | Future capability | Pending |

---

## Progress Tracking

### Completed
- [x] Dependency upgrades (see DEPENDENCY_UPGRADE_ROADMAP.md)
- [x] Phase 1: Quick Wins (Vite CSS threading, server warmup, Redis I/O threading)
- [x] Phase 2.1: keepPreviousData migration
- [x] Phase 2.2: useSuspenseQuery + reusable skeletons
  - AgentViewPage, DiscoverPage, DiscoverJobsPage, DiscoverSkillsPage
  - DiscoverProjectsPage, PublicProjectDetailPage
  - Created DiscoverPageSkeleton for game-themed pages
- [x] Phase 2.3: useMutationState for RLHF feedback

### In Progress
- [ ] Phase 2.4: Simplified optimistic updates (can be applied as needed)

### Not Started
- [ ] Phase 3: Redis 8 Advanced Features (JSON, Vector Set, Query Engine)
- [ ] Phase 4: Build & Dev Experience (TypeScript strict mode, performance baselines)

---

*Last updated: 2026-02-15*
