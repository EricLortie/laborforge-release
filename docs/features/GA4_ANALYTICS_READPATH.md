# Analytics Read Path — audience data on the stat surfaces

**Status:** Implemented (Phases 1–4) on `feat/ga-analytics-readpath` (PR #1186).
Provider-abstraction shape; multi-tenant **model A** (one property + `ecosystem` custom
dimension). Only operator GA-console setup + a deploy remain — see "Irreducible human
work" below.

Companion to [GOOGLE_ANALYTICS.md](GOOGLE_ANALYTICS.md), which covers the existing
GA4 **tracking** side (which noted there was no Data-API read path — this builds it).

## Goal

Surface audience/traffic data (visitors, sessions, pageviews, top pages, …) on the
stat surfaces — **authenticated** for platform + tenants, **public** as a per-ecosystem
opt-in (curated aggregate subset). Free: GA's Data API is quota-limited, not billed.

## Paradigm — analytics is a *provider type*, not a GA/GCP feature

This is a platform: other instances (open-source, federated, differently-hosted) may
have **no Google Analytics and no GCP**. So analytics fits the platform's
provider/capability/config paradigm — the catalog already gives every provider a
`provider_type` (`cloud`/`voice`/`local`/`proxy`).

- **GA4 (`google_analytics`) is the first analytics adapter.** ADC/GCP auth is a
  GA4-adapter detail, not baked into the path.
- `modules/providers/analytics.py::get_analytics_provider(db, ecosystem_id)` resolves
  the configured provider for a scope, **or `None`**. The snapshot task, endpoint, and
  `/stats` surface ask the factory and render **only if a provider exists**. An instance
  with no analytics provider → no audience surface. **Absent, not broken** — the same
  way voice/federation degrade when unconfigured. (`platform_stats` capability already
  carries an `analytics` keyword.)
- A future Plausible / Matomo / Umami instance writes a new adapter; the snapshot → DB →
  `/stats` pipeline is unchanged.

## Architecture — snapshot pattern

Never call the Data API on a user request (quota, latency, public stampede). Precompute
and serve from the DB:

```
Celery beat (periodic) → analytics provider (GA4 adapter → Data API) → ga_analytics_snapshots (DB)
                                                                              │
              /api/.../analytics  ←  read-only from DB  →  /stats "Audience" group
```

Mirrors `DashboardSnapshotService` + the `codebase_stats` philosophy (read-only at
runtime). Quota-safe, cache-friendly, public-safe.

## Config & seeding (no migration)

- The GA4 **numeric property ID** (Data-API target; distinct from the `G-` measurement
  ID) is **seedable through `api_keys.yaml`** like the measurement ID:
  `google_analytics.property_id`. Fallbacks: `GA_PROPERTY_ID` env (settable via
  `lf prod-secret --key GA_PROPERTY_ID`) and `gcp_analytics.yaml`.
- `seed_gcp_analytics.py` resolves + stores it on the admin ecosystem at
  **`settings.analytics.ga4.property_id`** (JSONB — read only by the low-frequency
  snapshot task, so **no schema column / no migration**). `get_ga_property_id(db,
  ecosystem_id)` resolves it (cascading admin → ecosystem); `get_ga_config` returns it.

## Multi-tenant model (CHOSEN: A — custom dimension)

One platform property + an `ecosystem` event-scoped custom dimension. The GA4 adapter
filters the Data API by that dimension for per-tenant views (`fetch_audience(...,
ecosystem=<slug>)`); `None` = platform-wide. One SA grant; works for every tenant
without its own property. (Fallback per-tenant-property path remains possible via a
tenant's own `property_id`.)

## Visibility & privacy

- Per-ecosystem opt-in **`settings.show_public_analytics`** (sibling to the cost toggle
  `usePublicTransparency`/`showCostMetrics` drive). Default OFF. **Must be whitelisted in
  `SETTINGS_TO_SYNC`** or it's silently dropped.
- Public subset is **aggregate only** (sessions, users, pageviews, engagement, avg
  session duration, top-N pages, top countries). **Never** user-level/PII. GA's
  IP-anonymization + DNT are the floor. Authed platform/tenant may see more.

## Data model

New table `ga_analytics_snapshots` — one row per `(scope, window, captured_at)`:
`scope` (`platform`|`ecosystem`), `ecosystem_id` (nullable), `property_id`, `window`,
`metrics` JSONB, `breakdowns` JSONB (topPages/topCountries), `captured_at`,
`generation_ms`, `error` (fail-soft). Alembic migration via `--autogenerate`.

## Phases

- **Phase 1 — client + provider abstraction + seeding. ✅ DONE.**
  `services/ga_analytics_client.py` (GA4 Data-API wrapper: lazy dep, pure parsers,
  fail-soft, optional `ecosystem` dimension filter); `providers/analytics.py`
  (provider factory + GA4 adapter, graceful `None`); `seed_gcp_analytics.py`
  property-ID seeding + `get_ga_property_id`; `api_keys_template.yaml` /
  `gcp_analytics.yaml` / `lf prod-secret` config; `google-analytics-data` dep; 20 unit
  tests.
- **Phase 2 — snapshot table + beat task. ✅ DONE.** `GaAnalyticsSnapshot` model + migration
  `5da17cd5cfdb` (verified upgrade+downgrade on Postgres); `GaAnalyticsSnapshotService`
  (uses `get_analytics_provider`; fail-soft — only persists successful fetches);
  `refresh_analytics_snapshots` beat task (daily 06:47 UTC, dedup lock, no-op when no
  provider) + weekly cleanup. +3 tests.
- **Phase 3 — public endpoint + opt-in. ✅ DONE.** `GET /api/public/stats/analytics`
  (latest snapshot from DB, ETag, aggregate-only, no PII); opt-in
  `settings.public_transparency.show_public_analytics` (default OFF, via
  `get_public_transparency_config`); `public_transparency` added to `SETTINGS_TO_SYNC`.
  +5 tests.
- **Phase 4 — gtag dimension + /stats Audience card. ✅ DONE.** `googleAnalytics.ts` sends
  the `ecosystem` custom dimension on page_view + events + config (4a); `/stats` Audience
  `MetricGroupCard` + Top-pages breakdown, self-skipping when unavailable (4b). Typecheck
  at budget.
- **Follow-up (not blocking):** an *authenticated* platform/tenant analytics view (a
  dashboard widget reading the same snapshots, ungated). The snapshots + service already
  support it; needs an authed endpoint + a dashboard card. Today the only consumer surface
  is the public /stats, gated by the opt-in.

## Irreducible human work (only the GA4 path needs it; a non-GA instance needs none)

1. Set the platform GA4 **property ID** value — `api_keys.yaml` `google_analytics.property_id`
   or `lf prod-secret --key GA_PROPERTY_ID`. (Plumbing is done; just the value.)
2. Enable the Data API: `gcloud services enable analyticsdata.googleapis.com --project
   laborforge-499217` (one-liner; the safety classifier blocks the agent from mutating the
   prod GCP project, so this one's manual).
3. **GA console:** register the event-scoped `ecosystem` custom dimension — event parameter
   name `ecosystem`, matching what gtag sends and what the reader queries as
   `customEvent:ecosystem`.
4. **GA console:** grant the runtime service account **Viewer** on the GA4 property.
5. To surface analytics on the **public** /stats: set
   `settings.public_transparency.show_public_analytics: true` on the admin ecosystem
   (default OFF — opt-in). Required for the public Audience card to render.
6. The prod deploy (rebuilds the API for the `google-analytics-data` dep, runs migration
   `5da17cd5cfdb`, rebuilds the frontend).

## Non-goals

- Not replacing the internal Postgres analytics (`mcp-analytics`).
- No user-level / PII exposure, ever.
- No change to existing tracking, beyond adding the `ecosystem` custom dimension (Phase 4).
