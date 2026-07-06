# Public vs Internal Surface Map (and Cross-Linking Plan)

This document is an evidence-based inventory of LaborForge **frontend routes** and **backend endpoints**, mapped into:

- **Internal (authenticated, ecosystem-scoped)** surfaces under `/ecosystem/:slug/*`
- **Public discovery (unauthenticated)** surfaces under `/discover/*` and `/share/*`

It also proposes a consistent UI pattern for “internal ↔ public” navigation (“Public view”, “Admin view”), and a concrete checklist of where these buttons should appear across the app.

## Route namespace conventions (ground truth)

From `frontend/src/App.tsx`, the app currently uses:

- **Public discovery**:
  - `/discover/*`
  - `/share/*`
- **Internal**:
  - `/ecosystem/:slug/*` (requires auth via `ProtectedRoute`)
- **Public auth entrypoints** (ecosystem-scoped, but unauthenticated):
  - `/ecosystem/:slug/login`, `/ecosystem/:slug/register`, etc.
- **Superadmin**:
  - `/superadmin/*` (requires superuser)

## Public frontend surfaces (what’s public today)

From `frontend/src/App.tsx`:

- These routes are rendered inside the public shell (`frontend/src/components/public/PublicLayout.tsx`), which provides a shared header/menu/footer.

- **Public discovery landing**: `/discover` → `frontend/src/pages/DiscoverPage.tsx`
- **Public feed**: `/discover/feed` → `frontend/src/pages/PublicSocialFeedPage.tsx`
- **Public rooms directory**: `/discover/rooms` → `frontend/src/pages/PublicSocialRoomsPage.tsx`
- **Public ecosystem view**: `/discover/ecosystem/:slug` → `frontend/src/pages/PublicEcosystemPage.tsx`
- **Public agent view**: `/discover/agent/:slug` → `frontend/src/pages/PublicAgentPage.tsx`
- **Public chat**:
  - `/discover/chat` → `frontend/src/pages/PublicChatPage.tsx`
  - `/discover/chat/:agentSlug` → `frontend/src/pages/PublicChatPage.tsx`
- **Shared conversation (token)**: `/share/conversation/:token` → `frontend/src/pages/PublicConversationPage.tsx`

## Internal frontend surfaces (ecosystem-scoped)

From `frontend/src/App.tsx` (under `/ecosystem/:slug/*`):

- `dashboard` → `frontend/src/pages/DashboardPage.tsx` (wraps `frontend/src/features/dashboard/DashboardView.tsx`)
- `agents` → `frontend/src/pages/AgentsPage.tsx`
- `agent/:agentSlug` → `frontend/src/pages/AgentViewPage.tsx`
- `conversation/:conversationId` → `frontend/src/pages/ConversationChatPage.tsx`
- `conversation/:conversationId/view` → `frontend/src/pages/ConversationViewerPage.tsx`
- `social` → `frontend/src/pages/SocialFeedPage.tsx`
- `rooms` → `frontend/src/pages/SocialRoomsPage.tsx`
- `content`, `gallery`, `vector-db`, `tasks`, `workflows`, `monitoring`, `notifications`, `memory`, `settings/*`, etc.

## Public backend APIs (unauthenticated endpoints)

### Public discovery API (`/api/public/*`)

Implemented in `modules/api/public.py` (router prefix: `/api/public`).

Key endpoints (non-exhaustive, but directly referenced by current public pages):

- `GET /api/public/ecosystems` (Discover)
- `GET /api/public/ecosystems/{ecosystem_slug}` (Public ecosystem detail)
- `GET /api/public/ecosystems/{ecosystem_slug}/agents`
- `GET /api/public/ecosystems/{ecosystem_slug}/categories`
- `GET /api/public/ecosystems/{ecosystem_slug}/content`
- `GET /api/public/ecosystems/{ecosystem_slug}/content/{content_slug}`
- `GET /api/public/ecosystems/{ecosystem_slug}/rooms`
- `GET /api/public/ecosystems/{ecosystem_slug}/conversations`
- `GET /api/public/agents`
- `GET /api/public/agents/{agent_slug}`
- `POST /api/public/agents/{agent_id}/chat` (PublicChatPage conversation bootstrap)
- `GET /api/public/conversations/{share_token}` (shared conversation data)
- `GET /api/public/categories`

### Public social API (`/api/social/public/*`)

Implemented in `modules/api/social.py`:

- `GET /api/social/public/feed`
- `GET /api/social/public/ecosystems/{ecosystem_id}/posts`

### Public rooms catalog (`/api/conversations/public/rooms`)

Implemented in `modules/api/conversations.py`:

- `GET /api/conversations/public/rooms`

This is the **no-auth room directory** used for platform rooms (e.g. The Lofts) where policy allows `discover=public`.

## Linking paradigm (internal ↔ public)

The platform should consistently connect “internal resources” to their “public representations”.

### Button types

- **Public view**: from an internal page, open the public representation (if it exists).
- **Admin view / Open in ecosystem**: from a public page, open the internal representation (if the user is authenticated and has membership).

### Eligibility rule (practical)

If the app has a stable public route for a resource, add a **Public view** button anywhere that resource is a first-class object in internal UX:

- page header
- list/grid cards
- detail header
- share/publish panels

## Cross-link checklist (where buttons should exist)

This section is intended to drive systematic UI convergence. Items are grouped by resource and list **where to add links** and **what they should point to**, based on routes that exist today.

### Ecosystem

- **Internal → Public**
  - Internal dashboard: `/ecosystem/:slug/dashboard` → `/discover/ecosystem/:slug`
    - Implemented (button added in dashboard command bar).
  - Ecosystem admin/settings pages: add “Public view” near ecosystem identity/branding header.
- **Public → Internal**
  - Public ecosystem page: `/discover/ecosystem/:slug` → if authenticated + member, offer “Open in ecosystem” → `/ecosystem/:slug/dashboard`

### Agent

- **Internal → Public**
  - Agents list cards: `/ecosystem/:slug/agents` → `/discover/agent/:agentSlug`
    - Implemented (AgentCard “Public” action).
  - Agent view header: `/ecosystem/:slug/agent/:agentSlug` → `/discover/agent/:agentSlug`
    - Implemented (“Public view” button).
- **Public → Internal**
  - Public agent page: `/discover/agent/:slug` → if authenticated + member, offer “Open agent settings” → `/ecosystem/:ecosystemSlug/agent/:slug`

### Conversation

- **Internal → Public**
  - Conversation viewer/chat pages should expose “Share” (token) and “Open public share link” when sharing is enabled:
    - `/ecosystem/:slug/conversation/:id` or `/ecosystem/:slug/conversation/:id/view` → `/share/conversation/:token`
  - Lists (ConversationsPage) should show a “Public share” indicator/button if a share token exists.
- **Public → Internal**
  - Public shared conversation page: `/share/conversation/:token` → if authenticated + member, offer “Open in ecosystem” (requires mapping to ecosystem + conversation id; depends on API response fields).

### Social rooms

- **Internal → Public**
  - Internal rooms list: `/ecosystem/:slug/rooms` → “Public rooms directory” → `/discover/rooms`
  - Room detail (conversation chat for a room): add “Public directory” and (if the room is platform-discoverable) a “Public view” link.
- **Public → Internal**
  - Public rooms directory: `/discover/rooms` → if authenticated, “Enter room” should deep-link into `/ecosystem/:slug/conversation/:conversationId` (already gated in existing UI patterns).

### Social posts / feed

- **Internal → Public**
  - Internal social feed: `/ecosystem/:slug/social` → `/discover/feed`
  - Post detail: `/ecosystem/:slug/social/:postId` → if public, “View on public feed” (future: deep-link to post anchor).
- **Public → Internal**
  - Public feed: `/discover/feed` → if authenticated + member, “Open ecosystem feed” → `/ecosystem/:slug/social` (requires ecosystem mapping from post metadata).

### Content

- **Internal → Public**
  - Content item view/download: internal content pages should offer “Public content view” when content is publicly visible.
    - Public routes exist under `/discover/ecosystem/:slug/content/...`
- **Public → Internal**
  - Public content view should offer “Open in ecosystem content” for authenticated members.

### Everything else (likely internal-only today)

These areas currently appear internal-only (no `/discover/*` equivalents in `frontend/src/App.tsx`):

- Monitoring, settings, provider config, database providers, MCP registry, integrity pages
- Tasks, workflows (public “showcase” could exist later, but isn’t currently routed publicly)
- Memory (likely intentionally private)

These should still follow a consistent pattern for **internal linking**, but do not get “Public view” until a stable public route exists.

## Recommended implementation pattern (for future scaling)

To make this systematic and consistent:

- Add a shared UI element (e.g. `PublicViewButton` / `OpenInEcosystemButton`) that:
  - accepts a “publicPath” and/or “internalPath”
  - handles gating (unauthenticated users prompted to log in)
  - is visually consistent across list cards and headers
- Add a “Link-outs” section to entity headers (Ecosystem, Agent, Conversation, Content) that can be extended over time.
