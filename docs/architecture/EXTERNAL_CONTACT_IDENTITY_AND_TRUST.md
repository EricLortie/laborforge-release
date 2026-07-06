# External Contact Identity & Trust Layer

Status: **approved — build-ready** · Decisions locked 2026-06-20 · Owner: TBD ·
Supersedes nothing (new layer)

## Thesis

LaborForge has a rich **internal** identity system — `User`, roles, ecosystem
membership, TOTP MFA (`modules/security/mfa_service.py`), cookie/JWT auth. It has
**no external** identity system. When an agent talks to someone over Telegram /
SMS / email / voice, there is no first-class notion of *who that is*, *whether
they're verified*, *what they consented to*, or *what they're allowed to do*.

Today the inbound path (`modules/services/inbound_messaging_service.py`) resolves
the **agent** (`_find_binding`) and never the **sender** — it accepts a message
from any address, opens a conversation keyed on the raw remote address
(`conversation_metadata.msg_remote_address`), and routes to the agent. Anyone who
discovers a bot/number/inbox is talking to a tool-using agent.

The launch need — *"an agent can message me on Telegram, and the bot isn't an open
door"* — is the **smallest slice** of a general capability:

> A channel-agnostic, subject-agnostic **identity & trust layer for everyone the
> platform's agents communicate with externally.**

Design the general spine; ship the launch slice first. This doc is explicitly
**"yes-and"**: the launch use (an operator linking their own Telegram) must not
bake in assumptions that block the larger uses (agents transacting with thousands
of non-user contacts across every channel).

## Where this scales (design for these, build toward them)

The same spine must serve, without re-architecture:

- **Any channel** — Telegram, SMS, WhatsApp, Signal, RCS, email, voice, Slack,
  Discord, future. Reuse the polymorphic `channel` vocabulary already on
  `CommsProviderInstance`.
- **Any subject** — a platform `User` linking their own contacts (launch); an
  external person with **no login** (customer / lead / collaborator an agent does
  outreach, support, scheduling, sales with); an **org/group**; **another agent**
  (A2A / federation identity).
- **Any direction** — inbound (someone reaches us) and outbound (an agent reaches
  out), each with appropriate consent + verification.
- **Any purpose / authorization** — not just "can talk to the bot" but "what is
  this verified identity allowed to *do*": read, trigger workflows, approve,
  transact — scoped per ecosystem/agent. This is the **external-actor authZ**
  layer, parallel to internal roles.
- **Trust as a reusable signal** — a computed trust tier other subsystems consume
  (governor/cost, consent gate, approval routing, prompt context).

## Decisions (locked 2026-06-20)

1. **Telegram verification = deep-link nonce.** `t.me/<bot>?start=<nonce>`; the
   inbound poll already receives `/start <nonce>` → bind on match. `otp_code` is
   the fallback for channels without deep links (SMS/email). *Why:* one tap, no
   copy/paste, no race with a human typing a code.
2. **Unknown inbound = greeting + verify-challenge + rate-limit.** First contact
   from an unknown address gets a templated greeting explaining how to verify; the
   **agent is not invoked** (no LLM spend, no tool surface exposed); the address is
   rate-limited. Never silent-drop. *Why:* closes the open door without looking
   broken, and costs nothing for strangers/abuse.
3. **`Contact` is its own entity, separate from `User`.** A `User` may own Contacts
   (`user_id` set); external parties have `user_id = NULL`. *Why:* Users
   authenticate, Contacts are communication subjects — keeping them separate is
   what lets non-user contacts exist and keeps the authZ boundary clean.
4. **Naming = `Contact` / `ContactChannel` / `ContactVerification`.**

## Non-goals (for the first slices)

- Replacing internal `User`/auth. `Contact` is a *communication subject*, not an
  authenticator. A `User` **has** contacts.
- Full CRM (pipelines, segments). Identity resolution/dedup is modelled but not
  built until Phase 3.
- KYC / payment-instrument verification. Modelled as future `VerificationMethod`s.

## Core model (the spine)

Channel-, subject-, and method-agnostic from day one. All tables ecosystem-scoped
with Postgres RLS (fail-closed, same posture as `agent_memories`).

### `Contact` — a party the platform communicates with
| field | type | notes |
|---|---|---|
| `id` | PK | |
| `ecosystem_id` | FK, indexed | RLS scope |
| `user_id` | FK nullable | set = a platform user's own contact; null = external |
| `kind` | enum | `person \| org \| agent \| system` |
| `display_name` | str | |
| `locale`, `timezone` | str nullable | |
| `trust_tier` | smallint | *derived*, cached for fast gating |
| `metadata` | JSONB | |
| `created_at`, `updated_at` | ts | |

One `Contact` → many `ContactChannel` (the identity-resolution seam exists from day
one; merge tooling lands in Phase 3).

### `ContactChannel` — a (pending/verified) address on one channel
The heart of the layer. Three **independent axes**: verification, consent, authZ.
| field | type | notes |
|---|---|---|
| `id` | PK | |
| `contact_id` | FK | |
| `ecosystem_id` | FK, indexed | RLS scope (denormalized for policy + lookup) |
| `channel` | str | `telegram \| sms \| whatsapp \| signal \| rcs \| email \| voice \| slack \| discord \| …` (reuse `CommsProviderInstance` vocab) |
| `address` | str | chat_id, E.164 phone, email, handle |
| `status` | enum | `pending \| verified \| revoked \| blocked` |
| `verification_method` | enum | `otp_code \| deep_link_nonce \| magic_link \| oauth \| domain_dkim \| manual \| inferred` |
| `verified_at`, `verified_via` | ts / ref | which flow / provider instance |
| `consent_state` | enum | `none \| granted \| revoked` — proactive grant (the missing double-opt-in) |
| `consent_at`, `consent_source`, `consent_scope` | | |
| `allowed_agent_ids`, `allowed_ecosystem_ids`, `capability_scopes` | JSONB | default-deny beyond "converse with the bound agent" |
| `rate_limit_hint`, `last_seen_at` | | |

Unique `(ecosystem_id, channel, address)` — one verified owner per address per
tenant. `CommsOptOut` remains the authoritative *suppression* list; `consent_*` is
the *grant* side that's missing today.

### `ContactVerification` — an in-flight challenge (ephemeral)
`contact_channel_id`, hashed `code`/`nonce`, `purpose`, `expires_at`, `attempts`,
`max_attempts`. Generation/validation **reuses the MFA OTP primitives**
(`mfa_service`) — no parallel crypto.

## Verification methods (pluggable strategy)

A `VerificationMethod` interface so new methods drop in without touching callers:

| Method | Channels | Notes |
|---|---|---|
| `deep_link_nonce` | Telegram/WhatsApp | **Phase 1 default for Telegram** (locked). |
| `otp_code` | SMS/email/Telegram | fallback where no deep link. |
| `magic_link` | email | click-to-confirm. |
| `oauth` | email/identity | "sign in with Google/GitHub" binds a verified identity. |
| `domain_dkim` | email | verify sender domain. |
| `manual` | any | operator vouches; always available. |

**Two initiation directions, both supported:**
- **Web-initiated (claim outward):** authenticated user starts "link channel X" →
  gets deep-link / code → completes on the channel.
- **Channel-initiated (claim inward):** a stranger messages the bot → challenged
  ("reply with the code from your dashboard") or operator-approved.

## Trust tiers (computed, consumable)

`trust_tier` is *derived* from verification + consent + channel strength + history,
and **exposed for any subsystem to consume** (don't bury it in messaging):

- `0 unknown` — never seen.
- `1 seen` — address has messaged us, unverified.
- `2 verified` — proven control of the address (completed a verification method).
- `3 strong` — step-up-capable (linked to a User with MFA, or KYC) — required for
  sensitive/irreversible actions.

Channel strength modifies confidence: email needs DKIM/SPF, SMS sender is
spoofable (SIM-swap), Telegram chat_id is stable but the person is unverified.

## Integration points (the "yes-and" reach)

1. **Inbound gate** — in `inbound_messaging_service` (and the Slack/Discord/email
   inbound twins): resolve sender → `ContactChannel`. `verified` → proceed at its
   authorization scope; `unknown` → greeting + verify-challenge + rate-limit, agent
   not invoked; `blocked` → drop. **The open-door fix**, generalizes to every
   inbound channel.
2. **Outbound notification bridge** — wire `NotificationPreference` flags
   (`sms_enabled`/`push_enabled` exist but store **no endpoint** today) to the
   Contact's verified channel addresses, and add the missing
   `_deliver_sms`/`_deliver_telegram`/… so "agent pings me" actually routes.
   Suppression still honors `CommsOptOut`.
3. **Consent** — proactive, logged grant on `ContactChannel.consent_*`; STOP/START
   keyword layer (`modules/comms/compliance/opt_out.py`) stays authoritative for
   suppression.
4. **Step-up auth** — reusable `require_step_up(contact, action)`: sensitive/
   irreversible agent actions over a channel demand OTP/TOTP confirmation (reuse
   `mfa_service`). Yes to 2FA for web login; this extends it to channels.
5. **Governor / cost** — unknown-contact inbound rate/cost-capped; verified
   contacts get higher budgets. `trust_tier` feeds the existing governor.
6. **Prompt context** — agent is told "you are talking to a [verified|unknown]
   contact named X" so it behaves appropriately (no disclosure to unknowns).
7. **A2A / federation** — another platform's agent is a `Contact(kind=agent)` with
   a verified channel; the model already covers it.

## Build plan

### Phase 0 — model + service, no behavior change
- `Contact`, `ContactChannel`, `ContactVerification` models in `_models_core.py`.
- **`ContactService`** entity-management service per
  [`ENTITY_SERVICE_PATTERN.md`](ENTITY_SERVICE_PATTERN.md) (ROW_FIELDS /
  IGNORE_FIELDS / `EntityResult`, four-door convergence). Add `Contact` to
  `WATCHED_ENTITIES` (CI guardrail).
- **Migration** `--autogenerate` **from a non-worktree checkout** (a worktree
  `down_revision` goes stale at merge → multiple-heads). Includes **RLS policies**
  on all three tables: `USING (ecosystem_id = current_setting('app.ecosystem_id')
  ::int)` style, fail-closed; `laborforge_app` for API, `laborforge_admin`
  (BYPASSRLS) for workers — mirror the memory/RLS pattern.
- `derive_trust_tier(channel)` — pure function (verification + consent + user-MFA +
  channel strength → 0..3).
- **Backfill** (idempotent task): scan `conversation_metadata.msg_remote_address`
  → create `seen` `ContactChannel` rows so existing chats map onto the new model.
- **No behavior change** — the gate is added in Phase 1.

### Phase 1 — launch slice (solves the immediate problem)
**Deep-link nonce flow (web-initiated):**
1. User clicks **Link Telegram** in Settings → Messaging.
2. Backend mints a `ContactVerification` (nonce, `purpose=link_telegram`,
   expires 15m) and a `pending` `ContactChannel` for the user's `Contact`.
3. UI shows `t.me/<bot>?start=<nonce>` (+ QR).
4. User taps → Telegram opens the bot → sends `/start <nonce>`.
5. The inbound poll (`messaging_inbound_tasks`) detects `/start <nonce>` → looks up
   the verification → binds the chat_id, `status=verified`, `trust_tier=2` (`3` if
   the User has MFA), records `consent_state=granted`. Replies "✓ linked."
6. UI reflects **Telegram linked ✓**.

**Inbound gate** (in `process_inbound`, before `_trigger_agent_response`):
- Resolve sender `address` → `ContactChannel` for `(ecosystem, channel)`.
- `/start <nonce>` present → run the bind above, reply linked.
- `verified` → proceed to the agent at its authorization scope.
- `unknown`/`seen` → upsert as `seen`, send the greeting+challenge template,
  rate-limit, **do not invoke the agent**.
- `blocked` → drop.

**Outbound bridge:** add `_deliver_telegram` to `NotificationService`; resolve the
target User's verified Telegram `ContactChannel`; send via the provider; honor
`CommsOptOut`. Unblocks "agent pings me on my phone" end to end.

**Authorization (Phase 1 minimal):** verified contact linked to a User inherits
that User's access (it's the operator's own contact). External contacts default to
"converse with the bound agent only"; full scoping is Phase 3.

**Config, not env knobs:** the greeting template and rate-limit live in
**cascading config** (ecosystem → admin → default), never a bespoke
`MY_FEATURE_ENABLED` env var.

### Phase 2 — consent + step-up + more channels
Proactive consent log; `require_step_up` (TOTP) for sensitive actions; SMS / email
/ WhatsApp verification methods; OAuth identity link.

### Phase 3 — external (non-user) contacts + CRM-grade
Contacts without logins (agent outreach/support/sales), identity
resolution/dedup across channels, per-contact authorization scopes, org/group
contacts.

### Phase 4 — as needed
A2A/federation identities, third-party KYC, payment-instrument verification — new
`VerificationMethod`s, no model change.

## Build notes / caveats

- New entity → **entity-management service** (four-door convergence); add to
  `WATCHED_ENTITIES`.
- **Migration from a non-worktree checkout** — hard requirement, not optional.
- RLS policies + any generated columns require **migration-level SQL** (never
  `Base.metadata.create_all()`).
- **Reuse, don't rebuild:** `mfa_service` (OTP/step-up), `comms/compliance`
  (opt-out/in + `CommsOptOut`), `CommsProviderInstance` (channel vocab + send),
  `instrumented_send` (suppression/DLQ), `AgentMessagingBinding` (agent side of the
  binding — the contact side is new and complementary).

## One-paragraph summary

You already have the *primitives* — MFA/OTP, opt-out/consent keywords, encrypted
secrets, channel providers, agent bindings. What's absent is the **identity & trust
layer that ties an external address to a verified party and decides what they're
allowed to do.** This builds that as a channel-/subject-/method-agnostic spine
(`Contact` + `ContactChannel` + verification + trust + consent + authorization),
ships the operator-Telegram launch slice on top of it first, and scales — without
re-architecture — to non-user contacts, every channel, step-up auth, and
external-actor authorization.
