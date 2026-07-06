# Public SEO (discover + apex surfaces)

LaborForge serves metadata to two audiences:

1. **No-JS readers** (link-preview bots, curl) — nginx proxies selected public routes to the API, which returns the Vite HTML shell with OpenGraph/Twitter tags injected server-side (`modules/api/public_seo_html.py`).
2. **Browser clients** — React pages call `usePublicPageSeo()` with builder output from `frontend/src/utils/seo.ts` after data loads.

Both paths share the same copy and field precedence via `modules/seo/resolver.py` fallbacks and frontend builders.

## Architecture

```
Crawler request (/discover/*, /share/*, /status, …)
  → nginx → public_seo_html API
  → resolve_subject_for_* (path → subject)
  → resolve_effective_seo_metadata (override → generated → fallback)
  → inject tags into frontend shell HTML

Browser navigation
  → page loads entity
  → generateXMeta(entity)
  → usePublicPageSeo(meta)
  → setPageMeta()
```

## Field precedence

| Field | Priority |
|-------|----------|
| `title` | Summary title → display name → typed fallback |
| `description` | Summary one-liner → `public_description` / `description` / bio → template fallback |
| `url` | Stable discover or apex path (always set when known) |
| `image` | Summary hero → avatar/logo/cover when public-safe |
| `type` | `profile` (agent/ecosystem/user), `article` (content/post/conversation), `website` (hubs) |

Admin overrides and summarizer-generated rows live in `SeoMetadata` and are merged in `resolve_effective_seo_metadata`.

## Adding a new public route

1. **Nginx** — proxy the path to the API (see `docker/nginx-https.conf` discover/share/status blocks).
2. **Resolver** — add a path matcher in `modules/seo/resolver.py` with the same visibility gates as the public JSON API; extend `_fallback_for_subject`.
3. **HTML router** — add or extend a handler in `modules/api/public_seo_html.py` (reuse `_render_public_seo_html`).
4. **Frontend builder** — add `generateXMeta()` in `frontend/src/utils/seo.ts`.
5. **Page** — load data → builder → `usePublicPageSeo(meta)`; hub/catalog pages can pass `seo.canonicalPath` into discover templates.

## Covered routes (MVP)

- Discover hubs (`/discover`, `/discover/feed`, jobs, skills, workflows, projects, media, MCP, following, …)
- Discover detail (ecosystem, agent, content, post by **slug**, job, skill, workflow, project, user, MCP server, collection)
- Apex (`/status`, `/dashboard`, `/status/diagnostics`)
- Share (`/share/conversation/{token}`) — generic meta when password/expired/private

## Tests

- Integration: `tests/integration/test_discover_seo_html.py`
- Frontend unit: `frontend/src/utils/__tests__/seo.test.ts`, `frontend/src/hooks/usePublicPageSeo.test.ts`

## Best practices (client)

### Canonical URLs

- **Entity pages** — builders must set `url` via `buildPublicUrl('/discover/...')` with the stable slug/id path.
- **Hub/catalog pages** — pass `seo.canonicalPath` on the discover template **or** rely on `useLocation().pathname`; never default hubs to `/discover`.
- **Filtered URLs** — `normalizePublicPath()` strips query strings and hashes so `?page=2` and `#section` share one canonical.
- **Error states** — `generateDiscoverErrorMeta()` may omit `url`; `usePublicPageSeo` backfills from the current route so 404/not-found pages still get a correct canonical.

### Hook contract (`usePublicPageSeo`)

- Pass `null` while loading — avoids flashing wrong titles.
- Pass builder output when data is ready; the hook serializes fields to avoid effect churn from inline object identity.
- Cleanup on unmount restores the static baseline from `index.html`.

### Server/client parity

- Hub copy lives in both `DISCOVER_HUB_META` (frontend) and `_fallback_for_subject` title/desc maps (resolver). Keep them aligned when changing hub text.
- Resolver `canonical_path` for `discover_page` subjects is derived from `DISCOVER_PAGE_IDS` — append-only id map.

### Scalability

- Prefer discover templates (`CatalogueDiscoverTemplate`, `SocialDiscoverTemplate`) for new catalogue/hub pages instead of duplicating `setPageMeta` calls.
- New detail routes: one builder + one resolver matcher + nginx block; reuse `_render_public_seo_html`.
- Admin overrides in `SeoMetadata` apply to both layers without page changes.
