# Binding a Gmail account to an agent

This is the operator runbook for the common case: an agent (often a
hobby agent) already has a Gmail address (`mycoolagent@gmail.com`),
and you want the LaborForge platform to drive its inbox — read login
codes, send replies, surface auth flows as structured fields.

The platform supports this **without owning the mailbox**. Gmail
(Google) keeps holding the mail; LaborForge polls via IMAP and stores
parsed copies as `Message` rows under the agent's conversation. From
the agent's perspective it's identical to any other inbox.

## The flow at a glance

```
┌─────────────────────────────────────────────────────────────────┐
│                                                                  │
│  1. Operator generates a Gmail app password (one-time setup)    │
│  2. Operator declares the binding in config/agent_bindings.yaml │
│  3. Seeder runs (during lf reset or explicit invocation)        │
│     ↳ stores credential via P1                                   │
│     ↳ creates/matches the EmailProvider                          │
│     ↳ calls provision_agent_inbox(external_address=...)          │
│  4. Platform polls Gmail IMAP, persists Message rows            │
│  5. Agent uses wait_for_email / structured auth fields          │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

## Recommended path: config/agent_bindings.yaml

The preferred way to wire Gmail is via the gitignored
``config/agent_bindings.yaml`` file. See
[``config/agent_bindings.yaml.example``](../../config/agent_bindings.yaml.example)
for the full schema with comments. Copy it, fill in your values,
and run the seeder once:

```yaml
# config/agent_bindings.yaml (gitignored)
version: 1

ecosystems:
  sonder-uncertainly:
    agents:
      uncertain-eric:
        email_bindings:
          - external_address: "uncertaineric@gmail.com"
            credential:
              shape: username_password
              namespace: gmail
              identifier: uncertain-eric
              values:
                username: "uncertaineric@gmail.com"
                password: "REPLACE_WITH_APP_PASSWORD"
            provider:
              preset: gmail-imap
              display_name: "Gmail — Uncertain Eric"
              is_default: false
              supports_inbound: true
              polling_interval: 60
```

Run the seeder:

```bash
docker exec laborforge-dev-api-1 python -c "
from modules.seed_agent_bindings import seed_agent_bindings_from_config
result = seed_agent_bindings_from_config()
print(f'applied={result.applied} skipped={result.skipped} errors={result.errors}')
for b in result.per_binding:
    print(f'  {b.ecosystem_slug}/{b.agent_slug}: {b.status} {b.detail or \"\"}')"
```

The seeder is **idempotent** — re-run as many times as you want.
Password / config edits in the YAML overwrite the stored values on
next run. **Additive** — removing an entry does NOT deprovision the
agent; use ``deprovision_agent_inbox`` explicitly for that.

The full manual path is documented below for debugging and for the
operator UI flow.

## What happens after the seeder runs: the verification flow

When the seeder applies a binding for a non-OAuth provider (IMAP /
app-password / API-key — i.e. the dominant Gmail path), it leaves the
``EmailProvider`` row with:

- ``oauth_status = "not_required"`` (no OAuth flow to complete)
- ``verification_status = "unverified"`` (we haven't tested the
  connection yet)

The seeder then fires *two* notification syncs against the existing
``AgentOAuthNotificationService``:

1. ``sync_provider_oauth_notifications`` — for OAuth-backed providers,
   this fires the "Authorization Required" notification. For
   ``oauth_status="not_required"`` providers it cleanly no-ops.
2. ``sync_provider_verification_notifications`` — for providers in
   ``verification_status="unverified"``, this fires the "Verify
   Connection: {display_name}" notification. Recipients:
   - Ecosystem admins (``UserEcosystemMembership.effective_access_tier
     in {"owner", "admin"}``)
   - All platform superusers
   - The user who created the connected account (if any)

The notification carries an action button labeled **"Verify
Connection"** whose URL is:

```
POST /api/email-providers/{provider_id}/verify
```

Clicking it (or hitting the endpoint via curl) triggers
``ProviderVerificationService.verify_email_provider``, which:

1. Attempts an actual IMAP LOGIN against the stored credentials
   (10-second timeout).
2. If successful, also runs ``SELECT INBOX`` to confirm the LOGIN
   unlocked the mailbox (Gmail allows LOGIN without mailbox access
   for some restricted sessions).
3. Updates ``verification_status`` to ``"verified"`` (success) or
   ``"failed"`` (with the error string captured in
   ``verification_error``).
4. Stamps ``verification_last_checked_at`` with the current UTC
   timestamp.
5. Re-runs ``sync_provider_verification_notifications``:
   - On success → archives the "Verify Connection" notification
     (and any dependent-agent-blocked notifications).
   - On failure → upgrades to a high-priority "Connection Failed"
     notification with the error in the message body.

The mutual-exclusion contract between the two notification surfaces:

| ``oauth_status`` | ``verification_status`` | What fires |
|---|---|---|
| ``needs_auth`` / ``expired`` / ``error`` | (any) | OAuth notification |
| ``not_required`` / ``authenticated`` / ``connected`` | ``unverified`` | Verification notification (normal priority) |
| ``not_required`` / ``authenticated`` / ``connected`` | ``failed`` | Verification notification (high priority) with error |
| ``not_required`` / ``authenticated`` / ``connected`` | ``verified`` | Nothing (existing notifications archived) |

This means: for a Gmail-app-password binding, the operator's path is:

1. Run the seeder → `EmailProvider` created, `verification_status="unverified"`
2. Open the LaborForge admin UI → see "Verify Connection: Gmail —
   Uncertain Eric" notification
3. Click **Verify Connection** → backend runs IMAP test
4. Success → notification archived, agent fully online
5. Failure → notification upgrades to high-priority with error text
   → operator fixes the credentials in `config/agent_bindings.yaml`,
   re-runs the seeder, re-clicks Verify

The same surface works for any non-OAuth provider you add later
(Outlook IMAP, custom mail servers, SendGrid via API key, anything
with a "does the connection actually work" question).

## Prerequisites

- A Gmail account with **2-Step Verification enabled** (Google requires
  this for app passwords — `My Account → Security → 2-Step Verification`).
- Superuser access on the LaborForge ecosystem you're configuring.

## Step 1: Generate the Gmail app password

Google removed "less secure apps" in 2022. App passwords are the
supported way to give a third-party tool IMAP/SMTP access without
sharing your real Google password.

1. Visit https://myaccount.google.com/apppasswords
2. Sign in, complete 2SV challenges as needed.
3. **Name the app**: something like `laborforge-mycoolagent`. This
   name appears in Google's audit log so you can revoke later.
4. **Generate**. Google shows a 16-character password (formatted as
   four space-separated groups; the spaces are decorative).
5. Copy it — Google only shows it once. Strip the spaces if you want
   (Gmail accepts both forms).

**Heads up:** app passwords give *full IMAP + SMTP* access on the
account. They bypass 2SV for those protocols (that's the whole point).
Treat them like API keys. Revocable from the same Google page if you
ever want to cut access.

## Step 2: Store the credential via the P1 shape

The cleanest path is to put the username/password under the platform's
credential service so it's encrypted-at-rest and audit-tracked. From
a Python shell or admin tool in the right ecosystem:

```python
from modules.services.credential_service import UnifiedCredentialService

svc = UnifiedCredentialService(db, ecosystem_id=<your_ecosystem_id>)
svc.store_credential(
    namespace="gmail",
    identifier="mycoolagent",  # anything unique per account on this provider
    shape_type="username_password",
    values={
        "username": "mycoolagent@gmail.com",
        "password": "<the 16-char app password>",
    },
)
```

The credential lands at `cred:gmail:mycoolagent` in `ecosystem_secrets`,
Fernet-encrypted. See [CREDENTIAL_ARCHITECTURE.md](CREDENTIAL_ARCHITECTURE.md#credential-shapes)
for the full shape registry.

**Alternative (existing path):** the IMAP EmailProvider also accepts
`imap_password` inline in `inbound_config`. That's the original v1
path and still works — it stores into the same encrypted column. The
P1 shape is preferred for new bindings because it consolidates
credential storage at one well-known namespace prefix (`cred:`) and
keeps the EmailProvider row free of secrets.

## Step 3: Configure the IMAP EmailProvider

Each ecosystem can have multiple EmailProviders. Add one pointing at
Gmail's IMAP server:

```python
from modules.models import EmailProvider
from datetime import datetime, timezone

provider = EmailProvider(
    ecosystem_id=<your_ecosystem_id>,
    provider_name="smtp",  # the IMAP/SMTP provider class
    display_name="Gmail — MyCoolAgent",
    provider_config={
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 587,
        "smtp_username": "mycoolagent@gmail.com",
        "smtp_password": "<app password — or reference cred:gmail:mycoolagent>",
        "use_tls": True,
        "from_address": "mycoolagent@gmail.com",
    },
    is_active=True,
    is_default=False,                  # don't make this the ecosystem-wide default
    supports_inbound=True,
    inbound_config={
        "method": "imap",
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
        "imap_username": "mycoolagent@gmail.com",
        "imap_password": "<app password>",
        "use_ssl": True,
        "polling_interval": 60,        # seconds; Gmail tolerates this
    },
)
db.add(provider)
db.commit()
```

The polling task (`WatchSubscriptionService.ensure_email_provider_watch`)
picks this up automatically once `supports_inbound=True` is set. Within
a poll interval (default 60s) of a new email arriving in
`mycoolagent@gmail.com`, the platform will:

1. Connect to `imap.gmail.com:993` with TLS.
2. List `UNSEEN` messages in INBOX.
3. Parse each into the platform's `InboundEmail` shape.
4. Hand them to `InboundEmailService.process_inbound_email` for
   agent routing.
5. Mark them as `SEEN` (or `\Deleted`, depending on operator
   preference — Google holds the source of truth).

## Step 4: Bind the agent to the Gmail address

Now the part this PR specifically polishes — `external_address`:

```python
from modules.services.agent_inbox_provisioning_service import (
    AgentInboxProvisioningService,
)

svc = AgentInboxProvisioningService(db, ecosystem_id=<your_ecosystem_id>)
info = svc.provision_agent_inbox(
    agent_id=<your_agent_id>,
    external_address="mycoolagent@gmail.com",
    email_provider_id=provider.id,
)
print(info.email_address)  # → "mycoolagent@gmail.com"
print(info.binding_id)     # → row ID for the new binding
```

The service:

- Validates the address format.
- Skips local-part composition (the address is given, not derived).
- Sets `mailbox_id="INBOX"` (the IMAP folder name — operators can
  edit the binding directly if they want to point at a subfolder).
- Records `binding_config.external_binding=True` so downstream code
  can tell external bindings apart from platform-domain ones.
- Syncs `Agent.email` if it was previously NULL (never overwrites an
  existing identity).

**Idempotent:** re-calling with the same `(agent_id, email_provider_id)`
returns the existing binding without raising.

## Step 5: Verify the wiring

Three quick checks from a Python shell:

```python
# 1. The binding exists and points where you expect.
info = svc.get_agent_inbox(agent_id=<your_agent_id>)
assert info.email_address == "mycoolagent@gmail.com"
assert info.email_provider_id == provider.id

# 2. The inbound router resolves the address back to the binding.
from modules.services.agent_email_routing_service import find_inbound_email_route
route = find_inbound_email_route(
    db,
    ecosystem_id=<your_ecosystem_id>,
    to_email="mycoolagent@gmail.com",
)
assert route is not None
assert route.agent.id == <your_agent_id>

# 3. The IMAP provider connects.
from modules.email_providers.smtp import SmtpEmailProvider  # IMAP shares the SMTP provider class
test_provider = SmtpEmailProvider()
test_provider.configure(provider.provider_config)
health = test_provider.test_inbound_connection(provider.inbound_config)
assert health["connected"] is True
```

## Step 6: Use the structured auth fields

Once inbound mail starts flowing, P6's extractor pre-parses OTP codes
and magic links. The agent reads them via the standard `wait_for_email`
tool surface:

```python
result = await communication_mcp.wait_for_email(
    agent_id=<your_agent_id>,
    ecosystem_id=<your_ecosystem_id>,
    from_address="noreply@substack.com",
    subject_pattern=r"sign in",
    timeout_seconds=120,
)
if result["matched"]:
    code = result["otp_code"]       # P6 already extracted
    magic = result["magic_link"]    # P6 already extracted
    # → agent types the code via browser MCP / clicks the link
```

The whole flow from "Substack sent a login code" to "Eric typed it
into the login form" runs through the same primitives we'd use for
any other tenant + any other web platform.

## Operational caveats

- **Polling frequency.** The default `polling_interval=60` is fine for
  hobby use. Gmail throttles IMAP at the account level; sub-60s
  polling on a personal account *will* eventually trip rate limits.
  For higher-frequency needs, move to the Gmail API (OAuth2) instead
  of IMAP.
- **Outbound rate limits.** Free Gmail caps outbound at ~500 messages
  per rolling 24h window. Workspace accounts get 2000/day. A hobby
  agent doing a few replies a day is fine; a publishing agent that
  sends a digest to subscribers should use a dedicated transactional
  provider (SendGrid, Postmark, AWS SES).
- **Spam-detection triggers.** Google flags accounts that exhibit
  bot-like patterns: same body sent to many recipients, sudden volume
  spikes, weird login geography. If your agent is publishing-shaped
  (one-to-many), use a transactional provider. If it's
  inbox-handling-shaped (one-to-one replies), you're almost certainly
  fine.
- **OAuth alternative.** For Workspace accounts and higher-volume use,
  the Gmail API path (OAuth2 client + `gmail.readonly` /
  `gmail.send` / `gmail.modify` scopes) is more robust. The platform's
  `modules/email_providers/google_mail.py` handles it. The
  provisioning flow is identical; only the `EmailProvider`
  configuration differs.
- **App-password rotation.** Treat them like API keys. Rotate every
  90 days; revoke immediately if the binding is being decommissioned.
  The encrypted credential in `ecosystem_secrets` (under
  `cred:agent_external:{agent-slug}` or whatever
  `credential.namespace` / `credential.identifier` you set in the
  YAML) is the only place that holds it. See the rotation runbook
  below.
- **One Gmail account = one agent (usually).** Gmail's `+` suffix
  routing (`mycoolagent+work@gmail.com` → same inbox) does work, but
  multiple agents sharing the same inbox is rarely what you want —
  `find_inbound_email_route` returns the primary binding only, so
  routing collapses to one agent regardless.

## Rotation runbook

App-passwords get rotated. The seeder handles the heavy lifting once
the new password is in the YAML — these steps describe what an
operator does, end to end.

1. **Generate a new Gmail app password.**
   - Sign in to the agent's Google account.
   - Visit https://myaccount.google.com/apppasswords.
   - Generate a new one (label it with the rotation date for audit:
     "LaborForge — 2026-05-24").
   - Copy the 16-character string. Spaces in the displayed form are
     cosmetic — strip them.

2. **Update `config/agent_bindings.yaml`.** Edit the entry's
   `credential.values.password` to the new value. Leave everything
   else (username, ecosystem, agent, provider preset) unchanged.

3. **Re-run the seeder.**

   ```bash
   docker exec laborforge-dev-api-1 python -c "
   from modules.database import SessionLocal
   from modules.seed_agent_bindings import seed_agent_bindings_from_config
   db = SessionLocal()
   try:
       result = seed_agent_bindings_from_config(db=db)
       print(f'applied={result.applied} skipped={result.skipped} errors={result.errors}')
       for b in result.per_binding:
           print(f'  {b.ecosystem_slug}.{b.agent_slug} → {b.status}')
   finally:
       db.close()
   "
   ```

   What the seeder does on this re-run:

   - Compares the new YAML value to what's in
     `UnifiedCredentialService` at the binding's namespace+identifier.
   - Detects the change → flags the binding as rotated.
   - Overwrites the encrypted credential blob with the new password.
   - Resets the EmailProvider row's `verification_status` from
     `"verified"` back to `"unverified"`, clears
     `verification_error` and `verification_last_checked_at`.
   - Re-fires the "Verify Connection" notification so the operator
     knows the connection-test needs to run again.

   The JSONB columns (`provider_config`, `inbound_config`) carry only
   the `secrets_ref` pointer — they're not rewritten with the new
   password.

4. **Run verification against the new credential.**

   Via REST:
   ```bash
   curl -X POST http://localhost/api/email-providers/<id>/verify \
        -H "X-Ecosystem-ID: <ecosystem-id>" \
        --cookie "..."
   ```

   Or, if the frontend "Verify Connection" button is wired up,
   click it on the notification.

   Direct Python (handy in dev):
   ```bash
   docker exec laborforge-dev-api-1 python -c "
   from modules.database import SessionLocal
   from modules.services.provider_verification_service import ProviderVerificationService
   db = SessionLocal()
   try:
       result = ProviderVerificationService(db, ecosystem_id=<id>).verify_email_provider(provider_id=<provider-id>)
       print(f'status={result.status} error={result.error}')
   finally:
       db.close()
   "
   ```

5. **Confirm the row flipped to verified.**

   ```sql
   SELECT id, display_name, verification_status, verification_error,
          verification_last_checked_at
   FROM email_providers
   WHERE id = <provider-id>;
   ```

   `verification_status` should be `"verified"`,
   `verification_error` `NULL`, and `verification_last_checked_at`
   a recent timestamp. The "Verify Connection" notification should
   be archived automatically by the verification flow's cleanup
   hook.

6. **Revoke the old app password.** Back in
   https://myaccount.google.com/apppasswords, delete the previous
   one. After this point, only the rotated password works against
   the account; if the seeder didn't run cleanly (verify-step 5 still
   shows "failed"), polling will start surfacing auth errors on the
   next 5-minute beat.

### Rotation troubleshooting

- **Re-run printed `applied=1` but `verification_status` is still
  `"verified"`.** The seeder only flips the row to `"unverified"`
  when the credential value actually changed. If you see this, the
  YAML password matched what was already stored — likely you copied
  the previously-rotated value. Generate a fresh app password and
  re-run.

- **Verification returns `failed` with "auth failure".** Either the
  new app password is wrong, or 2-Step Verification was disabled on
  the Google account (app passwords require 2SV). Generate a new
  password and re-run; don't paste from a screenshot — the form
  inserts a space every 4 chars that's cosmetic but might confuse
  copy-paste.

- **Verification returns `failed` with "credential not found".** The
  `secrets_ref` pointer in the EmailProvider row points at a
  credential that's no longer in the store. Re-run the seeder; if
  that doesn't fix it, the namespace/identifier in the YAML doesn't
  match the row's pointer (which happens if you renamed a binding
  between seeds). Either restore the original namespace/identifier
  in the YAML, or recreate the EmailProvider row (delete + re-seed).

## Quick reference: the data flow

```
Inbound email arrives at mycoolagent@gmail.com
    │
    ▼  (Google's MX / IMAP holds the source of truth)
LaborForge polls imap.gmail.com:993 every 60s
    │
    ▼  WatchSubscriptionService → InboundEmailService.process_inbound_email
Message row created, agent_id resolved via find_inbound_email_route
    │
    ▼  P6 extractor runs over body
Message.message_metadata gets email_otp_code_best / email_magic_link_best
    │
    ▼  P7 wait_for_email returns to the calling agent
Agent types OTP / clicks link via browser MCP
```

The flow is the same shape regardless of which email backend the
tenant uses. Gmail, Outlook, SendGrid, AgentMail — all converge on
`Message` rows + structured fields. The agent doesn't know or care
which backend is running.
