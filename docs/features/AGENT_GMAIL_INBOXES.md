# Giving agents their own Gmail inboxes

This is the operator runbook for activating real email (send + receive) for
agents whose identity is a **consumer `@gmail.com`** account — e.g. the Hipster
Energy team. The whole inbound→agent→reply loop already exists; this is about
authenticating each agent to its mailbox.

## Auth model: app passwords, not OAuth/DWD

Three Gmail auth paths exist; for **consumer** Gmail the right one is the
**app password** (IMAP/SMTP):

| Path | Use for | Why / why not |
|------|---------|---------------|
| **Domain-wide delegation** | `@laborforge.io` Workspace mailboxes | Keyless, no per-agent consent — but only works for *your* Workspace domain. |
| **Per-user OAuth** (`oauth_user`) | any Gmail | Nice consent UX, but for production it needs Google to *verify* the app for restricted `gmail.*` scopes (weeks; otherwise tokens expire every 7 days). Not worth blocking on. |
| **App password** (`gmail-imap`) ✅ | consumer `@gmail.com` you control | No expiry, no Google verification. The supported IMAP path for consumer Gmail with 2-Step Verification. Durable. |

## How it's wired (declarative)

Each agent declares its inbox in its package `agent.yaml`:

```yaml
email: activist.ally.gpt@gmail.com
email_inbox:
  mode: external
  address: activist.ally.gpt@gmail.com
  connection: gmail-imap
```

On seed, `reconcile_agent_inboxes` sees this and **self-provisions** a dedicated
per-agent `EmailProvider` (IMAP/SMTP, Gmail hosts) in an **awaiting-credential**
state — `verification_status="unverified"`, no password — binds the agent to it,
and fires a **"Verify Connection"** notification to ecosystem admins. Until a
credential is supplied the provider stays *out* of the poll loop (watch status
`configured`, not `watching`), so there's no failed-login churn.

The 15 Hipster Energy Gmail agents are already declared (see
`imports/packages/agents/*/agent.yaml`).

## Activation steps (per account)

For each agent's Gmail account (you control all of them):

1. **Generate an app password** at the account's Google settings:
   `myaccount.google.com → Security → 2-Step Verification` (turn on if needed)
   `→ App passwords → create one` (name it e.g. "LaborForge"). Copy the 16-char
   value.
2. **Seed** (or it's already seeded): the agent's awaiting-credential provider
   exists and an admin **"Verify Connection: <Agent> (<gmail>)"** notification
   is waiting.
3. **Supply the password**: from the notification → **Open Settings** →
   ecosystem Email settings → the agent's provider → enter the app password →
   **Verify Connection**.
4. On a successful IMAP login the provider flips to `verified`, the watch flips
   to `watching`, and inbound polling (every ~60s) + send go live. Inbound mail
   to that address is routed to the agent, which replies in-thread.

### Bulk alternative

To activate many at once without 15 UI actions, populate
`config/agent_bindings.yaml` (gitignored) from
`config/agent_bindings.yaml.example` with each agent's address + app password
under the `gmail-imap` preset, then run the seed — the bindings seeder stores
the credentials (encrypted) and provisions everything. Delete the file after;
the secrets live encrypted in `ecosystem_secrets`.

## Prod sequence

1. Merge the agent-email PRs (slices 1–4 + this connection-mode PR).
2. Deploy current `main` to prod.
3. Seed (or reconcile) so the awaiting-credential providers + notifications appear.
4. Generate app passwords and supply each via the notification flow above.

## Adding email to a new agent later

Add the same `email_inbox:` block to the agent's `agent.yaml` (or call
`POST /api/agent-integrations/agents/{id}/inbox`), seed/reconcile, then supply
the credential via the notification. No code changes.

## Notes

- `the-middle-ground` uses `@themiddleground.info` (not Gmail) — give it a
  different `connection` preset (or its own provider) when that mailbox's IMAP
  details are known.
- Outbound platform mail (donation receipts) stays on the separate
  Workspace SMTP relay provider — these per-agent providers don't affect it.
