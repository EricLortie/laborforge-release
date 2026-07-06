# Provider Isolation Runbook

## Stage 1: Staging Apply

1. Set `DEFAULT_STORAGE_PROVIDER`, `VECTOR_DB_DEFAULT_PROVIDER`, and `SECRETS_PROVIDER` to the production values in staging.
2. Provide staging cloud credentials for object storage, `pgvector`, and the selected secrets backend.
3. Reset/reseed staging and run the provider isolation audit before exposing traffic.

## Stage 2: Isolation Verification

1. Upload files through one platform-plane ecosystem and one public-plane ecosystem.
2. Verify stored object keys include the expected `plane/<plane>/surface/<surface>/ecosystem/<slug>` prefix.
3. Create vector collections through one platform-plane ecosystem and one public-plane ecosystem.
4. Verify default vector provider configs contain the expected `namespace_prefix`.
5. Run the readiness/startup checks and confirm the provider isolation check passes.

## Stage 3: Production Cutover

1. Set production env vars for cloud object storage, `pgvector`, and the cloud secrets backend.
2. Deploy the updated production compose stack.
3. Reseed provider configuration and confirm active defaults resolve to `google_cloud`, `pgvector`, and the chosen secrets backend.
4. Smoke test one platform-plane flow and one public-plane flow immediately after cutover.

## Stage 4: Release Window Monitoring

Monitor for one release window with dashboards or log filters broken down by:

- `data_plane`
- `surface_scope`
- `ecosystem_slug`
- storage provider
- vector provider
- secrets backend
- voice/search/email provider usage

Watch for:

- storage upload/download failures by plane
- vector write/read failures by plane
- secrets lookup failures after cutover
- unexpected provider fallback to local/chroma/database-backed secrets
- cost spikes on public-plane voice/search workloads

## Rollback Guidance

1. Revert production env vars to the previous provider defaults only if isolation validation cannot be restored quickly.
2. Keep the new ecosystem slug alignment and seeded routing metadata in place.
3. Document the failing provider/backend and the impacted plane before retrying cutover.
