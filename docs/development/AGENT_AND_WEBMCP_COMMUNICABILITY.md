# Agent & machine communicability audit (incl. WebMCP)

**Companion to:** [PUBLIC_DISCOVER_UX_AUDIT.md](./PUBLIC_DISCOVER_UX_AUDIT.md) (human UX dimensions **A1–A24**, **R1–R10**).  
This doc covers **how well non-visual agents** (LLMs, MCP clients, scrapers) can **obtain accurate, structured information** about each public surface—**independently of screenshots**.

---

## 1. How WebMCP is used in LaborForge

### 1.1 What it is

**WebMCP** (W3C draft) exposes **`navigator.modelContext`** in supporting browsers. LaborForge registers **MCP-style tools** (name, description, JSON Schema inputs, `execute` → API calls) so an **agent attached to that browser tab** can call tools instead of parsing pixels.

**Spec / background:** [webmcp spec](https://webmachinelearning.github.io/webmcp/) · Bridge code: `frontend/src/webmcp/WebMCPBridge.ts`

### 1.2 Runtime flow

1. **`WebMCPBridge` singleton** loads **public tools** from `getPublicDiscoveryTools()` (`frontend/src/webmcp/tools/publicTools.ts`) — primarily wrappers around **`/api/public/*`** plus a small set of discovery wrappers over **`/api/discover/*`** for workflows/jobs.
2. On mount, pages that call **`useWebMCP(pageType, options?)`** invoke **`bridge.registerForContext({ page, pathname, ecosystemSlug, isAuthenticated })`**. Detail pages can now pass derived ecosystem context once their data loads.
3. The bridge merges **public tools** + optional **ecosystem tools** (when `ecosystemSlug` is set) + **authenticated tools** if logged in, then **`filterToolsForPage`** into page-specific catalogs:
   - discover landing → broad browse/search tools
   - agent/chat → agent detail + chat tools
   - content → content/search/bookmark tools
   - workflow/project → workflow/project tools only
   - social/rooms/conversations → social feed, room, and shared-conversation tools
4. **`navigator.modelContext.provideContext({ tools, context })`** replaces the tab’s tool list for the connected agent and exposes page metadata (`page`, `url`, `ecosystemSlug`, auth state).

### 1.3 Critical limitations

| Limitation | Effect |
|------------|--------|
| **No `navigator.modelContext`** | **`useWebMCP` is a no-op** (early return). Chrome may require a flag / future version (**see `docs/TECHNOLOGY_AUDIT.md` §3.7**). Agents in normal browsers get **zero** in-tab tools. |
| **Page must call `useWebMCP`** | If the route **never** calls the hook, **no tools are registered** for that URL—even if the user is on a “discover” path. Registration happens only when a component that calls the hook mounts. |
| **Not a replacement for HTTP** | Tools still hit the same APIs. Agents with **direct API or `mcp-webmcp-gateway`** access do not need the in-browser bridge. |

### 1.4 Backend **`mcp-webmcp-gateway`** (Docker service)

Separate from the in-page bridge: **`modules/mcp_servers/webmcp_gateway/`** exposes MCP tools (e.g. **`discover_platform`**, public read-only discovery) for **MCP clients** (Cursor, Claude Code) that talk **to the server**, not to `navigator.modelContext`. Use that path for **agent audits without a WebMCP-capable browser**.

---

## 2. Pages that register WebMCP (`useWebMCP` today)

| Hook argument | Route(s) / component |
|---------------|----------------------|
| `'discover'` | `/discover` — `DiscoverPage.tsx` |
| `'discover-agents'` | `/discover/agents` |
| `'discover-jobs'` | `/discover/jobs`, `/discover/jobs/:jobSlug` |
| `'discover-skills'` | `/discover/skills`, `/discover/skills/:skillSlug` |
| `'discover-media'` | `/discover/images`, `/videos`, `/audio` |
| `'discover-projects'` | `/discover/projects`, `/discover/projects/:projectKey` |
| `'discover-workflows'` | `/discover/workflows` |
| `'workflow-detail'` | `/discover/workflows/:workflowSlug` |
| `'discover-content'` | `/discover/content`, ecosystem content listings |
| `'content-detail'` | ecosystem content detail/view routes |
| `'discover-social'` | `/discover/feed`, `/discover/rooms` |
| `'discover-conversations'` | `/discover/conversations` |
| `'conversation-detail'` | `/share/:token` |
| `'agent-detail'` | `/discover/agents/:agentSlug` public detail + chat |
| `'ecosystem-detail'` | `/discover/ecosystem/:slug` — `PublicEcosystemPage.tsx` |

**Still intentionally not registering WebMCP:** `/`, `/login`, `/status`, and other non-discovery utility/auth routes.

**Implication:** High-value public discovery/detail routes now expose in-tab tools when `navigator.modelContext` is available; agents still need gateway/API fallback on auth/utility routes.

---

## 3. Communicability audit dimensions (**G1–G12**)

Use the same rating scale as human UX: **consistent** · **minor_drift** · **major_issue** · **na**.

| ID | Dimension | What to verify |
|----|-----------|----------------|
| **G1** | **Semantic DOM** | Headings reflect outline (one H1, logical H2–H3). Not every number as `<h6>`. |
| **G2** | **Accessibility tree signal** | Non-visual tree exposes meaningful roles/names (buttons, links, lists). Empty document-only tree → **major_issue** for DOM-only agents. |
| **G3** | **WebMCP registration** | Route mounts `useWebMCP` so tools appear when `modelContext` exists. |
| **G4** | **WebMCP tool ↔ page alignment** | Tool descriptions mention current page intent; `_navigation` hints match routes. |
| **G5** | **Public API parity** | Same facts available via **`/api/public/...`** without scraping (agent can skip fragile DOM). |
| **G6** | **Structured page metadata** | `<title>`, meta description, canonical/OG where applicable (`setPageMeta`, SSR SEO). |
| **G7** | **Opaque UI regions** | Canvas/WebGL/Pixi blocks content from DOM (orbit, avatars). Flag **major_issue** if primary data only exists there. |
| **G8** | **Stable identifiers in DOM** | Slugs, IDs, `data-*` hooks for automation (`data-agent` tests in DiscoverPage). |
| **G9** | **Noise vs signal** | Giant `aria-label` / button name = full card paragraph → hurts summarization (**minor_drift**). |
| **G10** | **Contradictory channels** | DOM says one thing, API another; or tab title generic while H1 is specific. |
| **G11** | **Auth boundary clarity** | Anonymous agent knows what requires login without silent empty states. |
| **G12** | **Gateway / MCP fallback** | Document whether **`mcp-webmcp-gateway`** or platform MCP covers this surface if in-browser WebMCP is off. |

### Example matrix (fill per environment)

| Surface | G2 (DOM tree) | G3 WebMCP | G5 API parity |
|---------|---------------|-----------|---------------|
| _(route)_ | _(after snapshot)_ | _(useWebMCP y/n)_ | _(endpoint coverage)_ |

---

## 4. Does “JavaScript break” info for non-visual agents?

**It depends on the agent’s channel:**

1. **Accessibility / DOM snapshot agents** (Playwright a11y, some browser MCP snapshots):  
   - **Client-rendered React** is fine **after hydration** if the tree is populated.  
   - **Broken:** semantic misuse (hundreds of headings), **canvas-only** content, **lazy** content that never mounts in automation timeout.

2. **WebMCP agents:**  
   - Depend on **`navigator.modelContext`** + **mounted `useWebMCP`**. JS does not “break” them if the bridge runs; they use **tool JSON**, not the DOM.

3. **HTTP/API agents:**  
   - Unaffected by React rendering; limited only by **CORS**, **auth**, and **public API coverage**.

**Holistic recommendation:** For each inventory row, record **primary agent channel** (DOM / WebMCP / API / gateway) and score **G1–G12** where relevant—especially **G5** so agents are never forced to parse a broken DOM when an API exists.

---

## 5. How to run an agent-oriented pass

1. **API check:** Call the matching **`/api/public/*`**, **`/api/discover/*`**, or gateway tool and note fields vs what the page claims.  
2. **DOM check:** Automated a11y snapshot after `networkidle` or fixed delay; note G1/G2/G9.  
3. **WebMCP check (optional):** Chromium with WebMCP enabled → open page → `useWebMCPDebug()` or external agent listing tools.  
4. **Log in [PUBLIC_DISCOVER_UX_AUDIT_RESULTS.md](./PUBLIC_DISCOVER_UX_AUDIT_RESULTS.md)** or a new column **“G summary”** per PUB-id.

---

## 6. References

| Resource | Path |
|----------|------|
| WebMCP bridge | `frontend/src/webmcp/WebMCPBridge.ts` |
| Public tools | `frontend/src/webmcp/tools/publicTools.ts` |
| Page hook | `frontend/src/webmcp/useWebMCP.ts` |
| Gateway server | `modules/mcp_servers/webmcp_gateway/` |
| Technology note | `docs/TECHNOLOGY_AUDIT.md` §3.7 |
| UI control (agent nav) | `frontend/src/webmcp/useUIControl.ts` |
