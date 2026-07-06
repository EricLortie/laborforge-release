## Staging Deployment Checklist (Tier 1 onboarding)

### Goals

- Deploy a staging environment that can run the seeded ecosystems from `imports/`
- Support Tier 1 superadmin onboarding to create a runnable ecosystem with tenant-owned LLM credentials
- Support invite-only user onboarding (no open registration)

### Required secrets and environment variables

- **AUTH**
  - **AUTH_SECRET**: required; must not be `CHANGE_ME`
  - **REFRESH_SECRET**: required; must not be `CHANGE_ME_REFRESH`
- **Base URL**
  - **LABORFORGE_BASE_URL**: required; used to build invite links (e.g. `https://staging.yourdomain.com`)
- **Registration policy**
  - **ALLOW_OPEN_REGISTRATION**: should be unset or `false` for staging (invite-only)

### Networking and TLS

- **Expose only** the reverse proxy (e.g., Nginx / load balancer) to the internet
- Keep **Postgres** and **Redis** private (no public ports)
- Ensure proxy passes `X-Forwarded-Proto` and `X-Forwarded-Host` correctly so the API builds correct absolute links
- Use real TLS certificates (ACME/Let’s Encrypt or platform-managed)

### Persistence and backups

- Postgres:
  - Persistent volume
  - Nightly backups (plus retention policy)
  - Restore test procedure
- Uploads / file storage:
  - Persistent volume or object storage bucket
  - Backup policy appropriate to your needs
- Vector DB (Tier 2+):
  - Not required for Tier 1 onboarding

### Database migrations and seeding

- Run migrations on deploy:
  - `alembic upgrade head`
- Seed required ecosystems from `imports/` using the YAML seeding system:
  - Ensure `admin`, `laborforge`, `the-lofts`, `sonder-uncertainly`, `hipster-energy-club` are present
- Avoid any dev-only DB reset endpoints in staging

### Tier 1 onboarding operational checks

- **Superadmin onboarding**
  - Route: `/superadmin/onboarding/new-ecosystem`
  - Creates: ecosystem + membership(admin) + primary agent + tenant LLM credentials
- **Provider credential isolation**
  - Tenant ecosystems must not fall back to admin credentials for tenant operations
  - System agents may use admin credentials
- **Invite-only user onboarding**
  - `POST /api/auth/register` should return 403 unless `ALLOW_OPEN_REGISTRATION=true`
  - Invite links should work end-to-end: `/ecosystem/{slug}/accept-invite?token=...&email=...`

### Email (Tier 1: optional)

- Tier 1 does not require email configuration.
- Invites should still work via **manual invite link copy** if SMTP is not configured.
- If configuring email:
  - Set SMTP host/port/user/pass and `EMAIL_FROM`
  - Ensure deliverability (SPF/DKIM/DMARC) if internet-facing

### Worker processes

- If you want background processing (recommended), run:
  - Celery worker(s)
  - Celery beat
- For a minimal Tier 1 staging, background workers can be deferred, but some features will be limited.

### Smoke tests (manual)

- Login as seeded superuser
- Create a new ecosystem in onboarding
- Confirm you can open chat in the new ecosystem (primary agent responds)
- Create an invite and accept it with a new email
- Confirm the invited user can log in and access the ecosystem



