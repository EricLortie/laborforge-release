# Google Analytics 4 (GA4)

LaborForge tracks public browser activity through GA4. Configuration is **environment-driven at seed time** — the measurement ID is not hardcoded in ecosystem YAML.

## Architecture

| Layer | Responsibility |
|-------|----------------|
| `config/api_keys.yaml` → `google_analytics` | **Primary** operator config (same file as LLM keys) |
| `GA_MEASUREMENT_ID` env | Fallback when api_keys block unset |
| `modules/seed_gcp_analytics.py` | Seeds admin ecosystem + privacy/tracking settings from `gcp_analytics.yaml` |
| `ecosystems.ga_measurement_id` | Runtime store (admin = platform-wide; tenants optional) |
| `GET /api/public/analytics-config` | Public config for the React app (IDs + privacy) |
| `frontend/src/services/googleAnalytics.ts` | Loads gtag.js, dual-tags system + tenant IDs |
| CSP (`content_security_policy.py`, nginx) | Allows `googletagmanager.com` script/connect hosts |

**Dual-tagging:** Platform events go to the admin ecosystem's measurement ID. Tenants can set their own ID in Settings for a second property.

**Internal metrics:** `mcp-analytics` and Postgres dashboards are separate from GA4. GA4 is browser-first; there is no GA Data API read path in the stack today.

## Production reset checklist

Do this **before** `lf reset` / prod seed:

1. **Create or confirm the GA4 property** in [Google Analytics](https://analytics.google.com/).
2. **Add a Web data stream** for your production host (e.g. `laborforge.io`).
3. **Copy the Measurement ID** (`G-XXXXXXXXXX`).
4. **Add to `config/api_keys.yaml`** on the prod host (same file as LLM keys — mounted into containers):
   ```yaml
   google_analytics:
     measurement_id: "G-XXXXXXXXXX"
     # api_secret: "..."   # optional — Measurement Protocol
   ```
5. **Reset and seed** (your normal prod flow). No separate docker env var required when using api_keys.yaml.
6. **Rebuild edge + frontend** after deploy so CSP includes GA hosts:
   ```bash
   docker compose -f docker/docker-compose.yml build web nginx
   docker compose -f docker/docker-compose.yml up -d web nginx api
   ```
8. **Verify after seed** (on the API container):
   ```bash
   curl -s https://YOUR_HOST/api/public/analytics-config | jq
   # Expect system_ga_measurement_id: "G-..."
   ```
9. **Browser check:** Open the site → GA4 **Realtime** → confirm active users.
10. **Seed logs:** Look for `Analytics seed summary: configured=True` in reset output.

If `configured=False` on production, seed logs will warn:
`Production seed completed without GA_MEASUREMENT_ID...`

## Development

- **Leave `google_analytics.measurement_id` as `placeholder`** in dev `api_keys.yaml` — localhost skips gtag anyway.
- Alternative fallback: `GA_MEASUREMENT_ID` in docker env (compose still passes it through).
- Localhost **skips** gtag by default (`googleAnalytics.ts`).
- To test GA locally: set `VITE_GA_ENABLE_LOCAL=true` or `VITE_GA_MEASUREMENT_ID=G-...` in frontend env, ensure dev CSP allows GA hosts, and use a **separate** GA4 property/stream for dev.

## Per-ecosystem IDs (advanced)

```bash
# JSON map slug -> measurement ID (launcher wizard or manual)
LABORFORGE_GA_MEASUREMENT_IDS='{"brand":"G-AAA","social":"G-BBB"}'
```

Admin still receives `GA_MEASUREMENT_ID` when using the single-ID path.

## Privacy defaults

From `imports/packages/platform/system/gcp_analytics.yaml`:

- `anonymize_ip: true`
- `respect_dnt: true` — frontend skips init when Do Not Track is enabled
- `consent_mode: basic` — extend with a consent banner if you need GDPR strict mode

## Files

- `imports/packages/platform/system/gcp_analytics.yaml` — tracking/privacy defaults
- `modules/seed_gcp_analytics.py` — seed + `get_ga_config()` + `verify_ga_analytics_seed()`
- `modules/api/public/status.py` — `/api/public/analytics-config`
- `frontend/src/services/googleAnalytics.ts` — client loader
- `modules/security/content_security_policy.py` — GA4 CSP allowlists
- `docker/env.template` — operator reference

## Troubleshooting

| Symptom | Likely cause |
|---------|----------------|
| Realtime empty, no console errors | `GA_MEASUREMENT_ID` unset at seed time — re-seed after setting env |
| `Refused to load script ... googletagmanager.com` | CSP not deployed — rebuild `web`/`nginx` with current configs |
| Dev works, prod doesn't | Prod `.env` missing var; compose not restarted after `.env` edit |
| ID in DB but API returns null | Wrong ecosystem; check admin row `ga_measurement_id` |
