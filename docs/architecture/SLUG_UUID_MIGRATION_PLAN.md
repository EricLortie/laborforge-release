# Slug & UUID Migration Plan

## Executive Summary

Migrate from sequential integer IDs to URL-safe slugs in public-facing URLs to prevent enumeration attacks and improve SEO. Clean implementation - no backwards compatibility needed (reset & seed approach).

**Key Principle**: Use existing infrastructure. Don't drift from established patterns.

---

## Current State Analysis

### Already Using Slugs (Reference Implementations)

| Entity | Model Field | Generator | API Pattern |
|--------|-------------|-----------|-------------|
| Agent | `Agent.slug` | Manual/seeded | `GET /api/agents/slug/{slug}` |
| Ecosystem | `Ecosystem.slug` | Manual/seeded | Throughout |
| Content | `Content.slug` | Auto on upload | `GET /api/public/content/slug/{slug}` |

### Have Slug Fields But Use Integer IDs

| Entity | Model Field | Line | Generator |
|--------|-------------|------|-----------|
| Conversation | `Conversation.slug` | 696 | `generate_conversation_slug()` |
| Workflow | `LangGraphWorkflow.slug` | 8233 | `generate_workflow_slug()` |
| SocialPost | `SocialPost.post_slug` | 10918 | `generate_short_code()` |
| Task | `Task.task_slug` | - | `generate_task_slug()` |

### Existing Slug Generators

**File**: `modules/utils/slug_generator.py`

```python
SAFE_ALPHABET = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"

def generate_short_code(size: int = 12) -> str:
    """Cryptographically secure 12-char code (~60 bits entropy)"""

def generate_conversation_slug() -> str:
def generate_task_slug() -> str:
def generate_workflow_slug(name: str, ecosystem_slug: str) -> str:
def generate_post_slug() -> str:
```

---

## Migration Phases

### Phase 1: Conversations

#### Backend Changes

1. **Replace integer routes with slug routes** in `modules/api/conversations.py`:

```python
# Before
@router.get("/{conversation_id}", response_model=ConversationResponseDTO)
async def get_conversation(conversation_id: int, ...):
    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()

# After
@router.get("/{conversation_slug}", response_model=ConversationResponseDTO)
async def get_conversation(conversation_slug: str, ...):
    conv = db.query(Conversation).filter(
        Conversation.slug == conversation_slug,
        Conversation.ecosystem_id == ecosystem_id
    ).first()
```

2. **Update all conversation routes**:

| Before | After |
|--------|-------|
| `GET /{conversation_id}` | `GET /{slug}` |
| `GET /{conversation_id}/messages` | `GET /{slug}/messages` |
| `POST /{conversation_id}/messages` | `POST /{slug}/messages` |
| `POST /{conversation_id}/share` | `POST /{slug}/share` |
| `GET /{conversation_id}/stats` | `GET /{slug}/stats` |
| `GET /{conversation_id}/export` | `GET /{slug}/export` |
| etc. | etc. |

#### Frontend Changes

1. **Update route definitions** in `App.tsx`:

```tsx
// Before
<Route path="/ecosystem/:ecosystemSlug/conversations/:conversationId" element={<ConversationChatPage />} />

// After
<Route path="/ecosystem/:ecosystemSlug/conversations/:conversationSlug" element={<ConversationChatPage />} />
```

2. **Update ConversationChatPage.tsx**:

```tsx
// Before
const { conversationId } = useParams<{ conversationId: string }>();
queryFn: () => getConversationDetails(parseInt(conversationId!)),

// After
const { conversationSlug } = useParams<{ conversationSlug: string }>();
queryFn: () => getConversationDetails(conversationSlug!),
```

3. **Update API functions** in `frontend/src/api/conversations.ts`:

```typescript
// Before
export async function getConversationDetails(conversationId: number) {
    const response = await api.get(`/api/conversations/${conversationId}`);

// After
export async function getConversationDetails(slug: string) {
    const response = await api.get(`/api/conversations/${slug}`);
```

4. **Update all navigation/links** to use slug instead of id.

---

### Phase 2: Workflows

#### Backend Changes

1. **Replace integer routes with slug routes** in `modules/api/workflows.py`:

```python
# Before
@router.get("/{workflow_id:int}", response_model=WorkflowDetailResponse)
async def get_workflow(workflow_id: int, ...):

# After
@router.get("/{workflow_slug}", response_model=WorkflowDetailResponse)
async def get_workflow(workflow_slug: str, ...):
    wf = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.slug == workflow_slug,
        LangGraphWorkflow.ecosystem_id == ecosystem_id
    ).first()
```

2. **Update all workflow routes** (remove `:int` type hints, use slug).

#### Frontend Changes

1. **Update WorkflowBuilderPage.tsx**:

```tsx
// Before
const { workflowId } = useParams();
useWorkflow(workflowId ? parseInt(workflowId) : null);

// After
const { workflowSlug } = useParams();
useWorkflow(workflowSlug ?? null);
```

2. **Update `useWorkflow` hook** and related API calls.

---

### Phase 3: Social Posts

#### Backend Changes

Already has `_resolve_post_by_slug_or_id()` - simplify to slug-only:

```python
# Before (hybrid)
def _resolve_post_by_slug_or_id(db: Session, identifier: str) -> Optional[SocialPost]:
    post = db.query(SocialPost).filter(SocialPost.post_slug == identifier).first()
    if post:
        return post
    if identifier.isdigit():
        post = db.query(SocialPost).filter(SocialPost.id == int(identifier)).first()
    return post

# After (slug only)
def _get_post_by_slug(db: Session, slug: str, ecosystem_id: int) -> Optional[SocialPost]:
    return db.query(SocialPost).filter(
        SocialPost.post_slug == slug,
        SocialPost.ecosystem_id == ecosystem_id
    ).first()
```

#### Frontend Changes

1. **Update PostDetailPage.tsx**:

```tsx
// Before
const data = await getPost(parseInt(postId, 10));

// After
const data = await getPost(postSlug);
```

2. **Update PublicSocialPostPage.tsx** similarly.

---

### Phase 4: Tasks

#### Backend Changes

Add slug-based routes to task endpoints.

#### Frontend Changes

Update task-related pages to use `task_slug`.

---

## URL Pattern Standards

### Public URLs

```
/ecosystem/{ecosystem_slug}/agent/{agent_slug}
/ecosystem/{ecosystem_slug}/conversations/{conversation_slug}
/ecosystem/{ecosystem_slug}/workflow/{workflow_slug}
/ecosystem/{ecosystem_slug}/post/{post_slug}
/discover/ecosystem/{ecosystem_slug}/content/{category}/{content_slug}
```

### API Endpoints

```
GET /api/conversations/{slug}
GET /api/workflows/{slug}
GET /api/social/posts/{slug}
GET /api/tasks/{slug}
```

---

## Implementation Checklist

### Phase 1: Conversations ✅ COMPLETE

**Backend** (`modules/api/conversations.py`):
- [x] Change all `{conversation_id}` params to `{slug: str}`
- [x] Add `_get_conversation_by_slug()` helper function
- [x] Update all queries to filter by `Conversation.slug` + `ecosystem_id`
- [x] Remove all `int()` conversions
- [x] Update clone response to return slugs instead of IDs

**Frontend**:
- [x] `src/App.tsx` - Update route params to `conversationSlug`
- [x] `src/pages/ConversationChatPage.tsx` - Use slug from params
- [x] `src/pages/ConversationViewerPage.tsx` - Use slug from params
- [x] `src/api/index.ts` - Change 15+ function signatures from `number` to `string`
- [x] `src/utils/resourceUrls.ts` - Update conversation URL builder comment
- [x] `src/components/ChatWindow.tsx` - Update to use `conversationSlug` prop
- [x] `src/components/ConversationHandler.tsx` - Update to track `currentConversationSlug`
- [x] `src/types/chat.ts` - Update `ChatWindowProps` to use `conversationSlug`

**Remaining for Phase 1** (voice/video components still use numeric IDs):
- [ ] `src/components/voice/VoiceModal.tsx`
- [ ] `src/components/voice/VoiceInline.tsx`
- [ ] `src/components/video/VideoConversationModal.tsx`
- [ ] Other dependent components (26 files identified)

### Phase 2: Workflows ✅ COMPLETE

**Backend** (`modules/api/workflows.py`):
- [x] Add `_get_workflow_by_slug()` helper function
- [x] Update GET `/{slug}` route
- [x] Update PUT `/{slug}` route
- [x] Update DELETE `/{slug}` route
- [x] Update route patterns for `/{slug}/` sub-routes
- [x] Update all version-related routes to use slugs
- [x] Update internal queries to use slug lookup

**Frontend**:
- [x] `src/App.tsx` - Update route params to `workflowSlug`
- [x] `src/pages/WorkflowBuilderPage.tsx` - Use slug from params
- [x] `src/hooks/useWorkflowsAPI.ts` - Change function signatures, update query keys
- [x] `src/hooks/useWorkflowExecution.ts` - Updated to use `workflowSlug`

### Phase 3: Social Posts ✅ COMPLETE

**Backend** (`modules/api/social.py`):
- [x] Replace `_resolve_post_by_slug_or_id()` with `_get_post_by_slug()` (slug-only with ecosystem isolation)
- [x] Update all post routes to use slug parameter
- [x] Update canonical path generation to use `post.post_slug`

**Frontend**:
- [x] `src/pages/PostDetailPage.tsx` - Use `postSlug` from params
- [x] `src/pages/PublicSocialPostPage.tsx` - Use `postSlug` from params
- [x] `src/api/social.ts` - Change all function signatures to use slugs
- [x] `src/pages/SocialFeedPage.tsx` - Update navigation to use `post.post_slug`
- [x] `src/pages/AgentViewPage.tsx` - Update navigation to use `post.post_slug`

### Phase 4: Tasks ✅ COMPLETE (No Changes Needed)

Tasks already use UUID-based `task_id` strings in routes, which prevents enumeration.
The existing implementation achieves the security goal without modification.

### Cross-Cutting ✅ COMPLETE

- [x] Update `buildResourceUrl()` in `frontend/src/utils/resourceUrls.ts` - comments updated
- [x] Update `modules/mcp_servers/social/server.py` - URL generation now uses slugs
- [x] Update `modules/utils/resource_reference.py` - documentation updated
- [x] Update `frontend/src/pages/ConversationsPage.tsx` - navigation uses slugs
- [x] Update `frontend/src/components/chat-bubble/ConversationLink.tsx` - accepts string slugs

---

## Security Requirements

### Ecosystem Isolation

All slug lookups MUST include ecosystem_id filter:

```python
# CORRECT
db.query(Conversation).filter(
    Conversation.slug == slug,
    Conversation.ecosystem_id == ecosystem_id  # REQUIRED
).first()

# WRONG - allows cross-ecosystem access
db.query(Conversation).filter(Conversation.slug == slug).first()
```

### Enumeration Prevention

12-character slugs with 62-char alphabet = ~60 bits entropy. Not guessable.

---

## Testing

After implementation:

```bash
# Reset and seed
docker compose -f docker/docker-compose.dev.yml down -v
docker compose -f docker/docker-compose.dev.yml up -d
docker exec laborforge-dev-api-1 python -m modules.seed

# Run tests
docker exec laborforge-dev-api-1 pytest tests/ -v --tb=short

# Manual verification
# - Navigate to conversations using slug URLs
# - Verify API calls use slugs
# - Verify no parseInt() calls remain for entity IDs
```

---

## Files to Modify

### Backend

| File | Changes |
|------|---------|
| `modules/api/conversations.py` | Replace int routes with slug routes |
| `modules/api/workflows.py` | Replace int routes with slug routes |
| `modules/api/social.py` | Simplify to slug-only |
| `modules/api/tasks.py` | Add slug routes |
| `modules/resource_references.py` | Update URL generation |

### Frontend

| File | Changes |
|------|---------|
| `src/App.tsx` | Update route params |
| `src/pages/ConversationChatPage.tsx` | Use slug param |
| `src/pages/ConversationViewerPage.tsx` | Use slug param |
| `src/pages/WorkflowBuilderPage.tsx` | Use slug param |
| `src/pages/PostDetailPage.tsx` | Use slug param |
| `src/pages/PublicSocialPostPage.tsx` | Use slug param |
| `src/api/conversations.ts` | String params instead of number |
| `src/api/workflows.ts` | String params instead of number |
| `src/api/social.ts` | String params instead of number |
| `src/utils/resourceUrls.ts` | Update URL builders |

### MCP Servers

| File | Changes |
|------|---------|
| `mcp_servers/webmcp_gateway/server.py` | Update URL generation |
