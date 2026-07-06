# Production: Google SSO + Gmail SMTP/IMAP (LaborForge)

This guide describes how to finish **Google SSO login** and **email (SMTP outbound + IMAP inbound polling)** for a production deployment (for example `BASE_URL=https://laborforge.io`).

It references the code that implements the runtime behavior and the launcher-admin automation.

## Google SSO (Login with Google)

### Backend behavior (what happens on first Google login)

- **Provider config lookup**: `modules/services/sso_provider_service.py` (`SSOProviderService.get_provider_config`) looks up an ecosystem-scoped config first, then falls back to **system-wide** (`ecosystem_id IS NULL`).
- **Client secret resolution**: `modules/services/sso_provider_service.py` (`SSOProviderService.get_client_secret_decrypted`) loads the secret from the credential system under key `sso:{provider}:client_secret`, falling back to the `oauth_provider_configs.client_secret` column only for legacy.
- **Match-by-email auto-linking**: `modules/services/sso_provider_service.py` (`SSOProviderService.find_or_create_user_from_oauth`) will:
  - Find existing users by `users.oauth_provider + users.oauth_provider_id` first.
  - If not found, find an existing user by **email** and **auto-link** the OAuth identity (instead of the unimplemented linking endpoint).

### Public provider discovery (frontend can show the Google button)

The provider list endpoint is public-safe (no auth required):
- `GET /api/sso/providers` (`modules/api/sso.py`)

This allows the login page to render SSO options before a user is authenticated.

### Google Cloud Console settings

In Google Cloud Console:
- Configure an OAuth consent screen (as required by Google).
- Create an OAuth Client ID (Web application).
- Add an **Authorized redirect URI**:
  - `https://laborforge.io/api/sso/callback/google`

### Configure Google SSO on the production VM via Launcher

Use the launcher VM manage menu (Cloud Operations → GCP VM Manage):
- **Configure Google SSO (system-wide)**: runs `scripts/admin/configure_google_sso.py` inside the API container and stores the client secret in the credential service as `sso:google:client_secret`.
- **Attach user to Google login (match-by-email)**: runs `scripts/admin/attach_google_login_by_email.py` to align a seeded user’s email to the Google account email so the first Google login will auto-link.

Scripts referenced:
- `scripts/admin/configure_google_sso.py`
- `scripts/admin/attach_google_login_by_email.py`

## Email: Gmail SMTP outbound + IMAP inbound polling

### Backend behavior

- **Outbound send path**: `modules/services/email_service.py` uses the default provider (`email_providers.is_default = true`) for a given ecosystem and instantiates a provider via `modules/email_providers/factory.py`.
- **SMTP provider**: `modules/email_providers/smtp.py` supports SMTP sending and IMAP inbound polling.
- **Inbound polling job**: `modules/scheduler/inbound_email_polling.py` polls providers where:
  - `email_providers.supports_inbound = true`
  - `email_providers.inbound_config.method == "imap"`

### Gmail requirements (IMAP)

For Gmail:
- Enable 2-Step Verification on the Google account.
- Generate an **App Password** and use it for both SMTP and IMAP auth.

The SMTP provider’s IMAP setup instructions are in:
- `modules/email_providers/smtp.py` (`SMTPEmailProvider.setup_inbound`)

### Configure Gmail SMTP + IMAP on the production VM via Launcher

Use the launcher VM manage menu (Cloud Operations → GCP VM Manage):
- **Configure Gmail SMTP + IMAP (per ecosystem)**:
  - Updates/creates `email_providers` rows for one or more ecosystems
  - Sets SMTP config to `smtp.gmail.com:587` with TLS
  - Optionally enables inbound IMAP polling (`imap.gmail.com:993`)
  - Script: `scripts/admin/configure_gmail_smtp_imap.py`
- **Send test email**:
  - Script: `scripts/admin/send_test_email.py`

## Troubleshooting notes

- **SSO provider not showing on login page**:
  - Confirm `GET /api/sso/providers` returns `google` and `is_active=true`.
  - Confirm `BASE_URL` is set to your public origin (for correct redirects).
- **Google login redirects but fails to complete**:
  - Confirm the redirect URI in Google Cloud Console matches your production callback exactly.
- **Inbound email not processing**:
  - Confirm polling job runs (scheduler/celery-beat must be running in your stack).
  - Confirm `supports_inbound=true` and `inbound_config.method="imap"` for the ecosystem’s provider row.


