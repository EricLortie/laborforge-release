# Agent Self-Integration — Plan

**Status:** REVISED — bug/slop campaign complete (18/18 items shipped through #621 and earlier); provider-paradigm audit complete 2026-06-05; Phase 1 design updated to match the actual platform shape.
**Created:** 2026-06-04
**Owner:** TBD
**Test case:** Agent autonomously accepting a Discord bot invite delivered via email / DM / A2A
**Validation:** 40/40 no-llm smoke tests pass; webhook route mounted; Discord provider factory-registered; `ExternalAgentAuditLog` schema confirmed; `UnifiedCredentialService` write methods confirmed; B-12 (capability not enforced at dispatch) verified empirically by static check of `base_server.py:41-280` — `required_scopes` is captured into the resource descriptor but never read by a dispatcher hook.
**Audit 2026-06-05:** §"Provider paradigm audit" below restates what the platform actually looks like: ~6 tier-A provider lineages (not 4 as the original draft said), a tier-B group that needs minor refactors, and a tier-C / outlier group that Phase 1 explicitly does not cover. The Phase 1 design is updated to use a runtime provider-kind registry instead of an enumeration, and to handle multi-row atomic installs (Calendar / Email need `ConnectedAccount` co-writes alongside the `*Provider` row).
**Related:**
- [EXTERNAL_COMMS_ROADMAP.md](../architecture/EXTERNAL_COMMS_ROADMAP.md) — comms phase plan; Discord shipped 2026-04-26 in [Phase 3](../architecture/EXTERNAL_COMMS_PHASE3_CHAT_PARITY.md)
- [TENANT_EXTERNAL_INTEGRATION.md](../architecture/TENANT_EXTERNAL_INTEGRATION.md) — tenant-level external-integration recipe (POLYGONE × Liminal reference)
- [WEBMCP_INTEGRATION_PLAN.md](./WEBMCP_INTEGRATION_PLAN.md) — existing pattern for browser-side agent tooling
- [LOCAL_CODING_AGENT_INTEGRATION.md](../features/LOCAL_CODING_AGENT_INTEGRATION.md) — only existing precedent for an agent that bootstraps itself

---

## TL;DR

Today an agent on LaborForge can talk on Discord *if a human operator has already configured the `CommunicationProvider` row, stored the bot token, registered the slash commands, and created the `AgentCommunicationBinding`*. None of that is currently expressible as a thing the agent does on its own behalf — credential writes, provider CRUD, and binding creation all exist as admin-only REST endpoints with no MCP wrapper.

The user-facing goal is "an operator emails the agent a Discord bot invite, and the agent installs itself." The patterns that repeat across the comms roadmap (WhatsApp, Telegram, Signal, RCS, iMessage, Teams, Bluesky, Mastodon, ActivityPub, push…) plus every WebMCP-style external system mean Discord is one instance of a class. The plan ships **one generic MCP server, ~8 generic tools, one unified install state machine, one new pending-invite table, and one generalised @-mention contract** — Discord-specific behaviour stays where it already lives (in `BaseCommunicationProvider` subclasses + factory + YAML).

Estimate: ~10-15 days to "Eric emails a test agent a Discord invite payload, agent completes the install autonomously without a human writing code." Plus ~7-10 days for cross-provider @-mention participation.

---

## Framing — why one server, not one-per-provider

The first design question was "new MCP server vs. extend `communication`?" That collapses once you list the recurring shape:

- Comms roadmap: WhatsApp, Telegram, Signal, RCS, iMessage, Teams, Bluesky, Mastodon-direct, X, LinkedIn, Threads, APNs/FCM/Web Push, ActivityPub, fax.
- WebMCP-style: every external page that publishes a `navigator.modelContext` toolset.
- Tenant external integrations: the POLYGONE × Liminal pattern at [TENANT_EXTERNAL_INTEGRATION.md](../architecture/TENANT_EXTERNAL_INTEGRATION.md) generalises to "any external system the tenant wants to pair with."
- Voice providers, LLM providers, vector stores — each has the same install ceremony (auth → credentials stored → provider row → binding → smoke).

If each gets its own MCP server or its own tool family, the agent has to learn dozens of API surfaces. If the platform exposes one self-config surface with `provider_kind` as data, the agent learns LaborForge once and can install anything new without code changes — including kinds we haven't shipped yet.

**Commitment:** Phase 1 ships exactly one new MCP server, `integration_self`, with ~8 generic tools. Discord/Slack/Teams/WhatsApp are data fed into those tools. Each tool's signature carries `provider_kind: str` and validates against `BaseProviderRegistry.describe(kind)` at call time.

---

## End-state walk-through

A concrete scenario the plan is sized against.

> The Lofts' community-host agent (`@lofts-host`) receives a DM in its existing Slack workspace from an admin:
>
> > Hey, can you also be in our community's Discord? Here's the install link: `https://laborforge.io/invite/int_3fa9b2c1e7d8` (expires in 7 days). Once you're in, hang out in #welcome.
>
> What happens next, with no human writing code:
>
> 1. The Slack webhook fires `POST /api/webhooks/communication/{eco_id}/slack`. Existing pipeline parses the message, finds the `@lofts-host` binding for that channel, dedupes by `comm_message_id`, creates a `Conversation` and `Message`.
> 2. The Phase 3 **inbound-payload recogniser** runs on the new message: it detects the `int_*` token, looks it up in `pending_integration_invites`, and surfaces a `inbound_payload` section in the prompt for this turn: "you have a pending integration invite of kind `discord_bot`, scope `guild:1234567`, expires 2026-06-11T12:00Z."
> 3. `@lofts-host`'s prompt also includes the Phase 2 **platform-fluency** section, which describes the `integration_self` tools and how they compose.
> 4. The agent thinks: "I should accept this." It calls `integration_self.accept_invite(invite_token="int_3fa9b2c1e7d8", justification="admin asked me in DM")`. The tool:
>    - Resolves the invite payload (provider kind, guild id, bot-side authorize URL, optional pre-supplied credentials).
>    - Either auto-applies (if `@lofts-host` is on the ecosystem's auto-apply allowlist) or creates a `PendingIntegrationProposal` and fires a `human_interaction.contact_human` to the admin who owns the ecosystem.
> 5. With approval (or auto-apply), the agent calls the rest of the install ceremony — `store_integration_credential`, `bind_self_to_channel("welcome")`, `verify_install` — driven from the unified install state machine.
> 6. Phase 4 wires Discord Gateway: `@lofts-host` now sees `@lofts-host` mentions in any channel it's bound to and replies inline. The same @-mention contract works on Slack, Teams, Telegram — wherever it has bindings.
>
> Every step writes a row to `ExternalAgentAuditLog`. Failure at any step routes to `DegradationState`, which (after threshold) flips the agent's `integration.configure` capability off until an operator reviews.

The plan is sized so the steps that aren't already shipped are the work, not the steps that are.

---

## State of the world (verified 2026-06-04)

Confirmed by parallel investigation of `modules/api/`, `modules/services/`, `modules/communication_providers/`, `modules/conversations/`, `modules/mcp_servers/`, the ORM model file, the capability taxonomy, and the import packages.

### What's shipped end-to-end

| Capability | Where | Notes |
|---|---|---|
| Discord provider (REST + Ed25519) | [modules/communication_providers/discord.py](../../modules/communication_providers/discord.py) | Slash commands, message components, DMs, threads, replies, truncation, rate-limit scope, tests. Factory-registered. |
| Universal webhook router | [modules/api/communication_webhooks.py:61](../../modules/api/communication_webhooks.py:61) | `POST /api/webhooks/communication/{ecosystem_id}/{provider_name}` → signature verify → `parse_inbound_event` → `InboundCommunicationService` |
| Inbound dispatch to agent | [modules/services/inbound_communication_service.py](../../modules/services/inbound_communication_service.py) | Binding lookup, conversation create/reuse, message dedupe, DM pairing-code flow, synchronous `execute_turn` |
| `IntegrationOAuthService` | [modules/services/integration_oauth_service.py](../../modules/services/integration_oauth_service.py) | Provider-registry shape (linear, jira, github, google, outlook) with Redis-cached state + one-time validation. Reusable for new providers. |
| Token-in-email precedent | [modules/api/agent_invitations.py](../../modules/api/agent_invitations.py) | `inv_`/`reg_`/`share_` token shapes, hash-only storage, one-shot semantics, A2A vs email delivery. |
| Audit log table | `ExternalAgentAuditLog` at [modules/_models_core.py:13745](../../modules/_models_core.py:13745) | Already queried by `modules/api/external_agents.py:1008-1017`. Has all the fields we need (`provider_type`, `action`, `agent_id`, `ecosystem_id`, `success`, `error_code`, `details` JSONB). |
| Degradation infra | [modules/services/degradation_action_service.py](../../modules/services/degradation_action_service.py) | Generic `DegradationState`/`DegradationEvent` per-scope failure tracking; can absorb integration failures. |
| Cascading config | [modules/cascading_config.py](../../modules/cascading_config.py) | Right home for per-agent trust posture under `ecosystem.settings.integration.*`. No env-var sprawl. |
| `agent_capabilities` prompt section | [modules/conversations/unified_prompt_builder.py:1711-1830](../../modules/conversations/unified_prompt_builder.py:1711) | Already surfaces active `AgentCommunicationBinding`s + OAuth status. The exact precedent for "agent sees its own integration state." |
| `agent_self_configure_tools` pattern | [modules/mcp_servers/admin/tools/agent_self_configure_tools.py](../../modules/mcp_servers/admin/tools/agent_self_configure_tools.py) | Convention for "agent acts on its own behalf" — `agent_id` injected from MCPContext, returns `{success, ...}` dict, never accepts target-agent param. |
| `human_interaction.contact_human` | [modules/mcp_servers/human_interaction/server.py:39-283](../../modules/mcp_servers/human_interaction/server.py:39) | Already exposes `requires_response=True` — usable as the approval primitive. |

### What's missing

| Gap | Where | Severity |
|---|---|---|
| Discord PING/PONG handshake | [modules/api/communication_webhooks.py:110-112](../../modules/api/communication_webhooks.py:110) | **Hard blocker for any Discord install.** Returns `{"status":"ignored"}` instead of `{"type":1}`. Portal won't validate the Interactions URL. ~1 hour fix; details in §"Bugs and slop." |
| Slash-command registration | nothing calls `PUT /applications/{id}/commands` | Without this, the bot has zero invokable commands even after install. |
| Discord OAuth config | [`IntegrationOAuthService`](../../modules/services/integration_oauth_service.py) registry has linear/jira/github/google/outlook only | ~30 lines to add `discord_bot` kind. |
| Agent-callable self-config MCP surface | nothing | The structural blocker. Credential writes, provider CRUD, binding CRUD all exist as Python services / admin REST — zero MCP wrappers. Phase 1's whole job. |
| Inbound payload recognition | inbound text reaches the agent as free text in `Message.content`; structured `comm_event` JSONB never reaches the prompt | Agent sees "https://..." with no signal that it's an integration invite. |
| Capability enforcement at dispatch | `@mcp_tool(required_scopes=...)` at [modules/mcp_servers/_framework/decorators.py:41](../../modules/mcp_servers/_framework/decorators.py:41) is **declarative only** — no dispatcher hook checks it | **Existing slop.** Capabilities are documented but not enforced. Phase 1 cannot rely on this; it must check capabilities itself. See §"Bugs and slop" finding B-12. |
| Provider-kind declarative schema | base classes have no `REQUIRED_CREDENTIALS` / `CREDENTIAL_SCHEMA` class attrs | The agent's `describe_provider_kind` tool needs introspection. Adding these is a 1-day refactor across the four base classes. |
| `phone` provider-kind YAML | exists for comm/email/calendar at `imports/packages/platform/system/provider_kinds/`, **missing for phone** | Phone install via the generic tool needs a YAML manifest. |

### Tenants deployed

The catalog actually deployed today (verified against `ecosystems` table 2026-06-04):

| id | Slug | Display name | Layer | Purpose |
|---|---|---|---|---|
| 1 | `admin` | Admin Ecosystem | Platform | System administration, ~17 agents |
| 2 | `brand` | LaborForge | Platform | Brand-level work — analysis, strategy, comms, design |
| 3 | `social` | The Lofts | Platform | Community spaces, social engagement |
| 4 | `eric` | Eric Lortie | Platform | Owner-personal ecosystem |
| 5 | `public` | Public | Platform | Editorial / publication imprint |
| 6 | `sonder-uncertainly` | Sonder Uncertainly | Tenant | Publication / essay tenant |
| 7 | `hipster-energy` | Hipster Energy | Tenant | Counter-hegemonic civic tenant |
| 8 | `polygone` | POLYGONE | Tenant | Voice-first / external-sim tenant |
| 9 | `athenaeum` | The Athenaeum of Inconvenient Correspondences | Tenant | Editorial / archival tenant |

Note: the slugs differ from display names — the brand ecosystem's slug is `brand` not `laborforge`; The Lofts' is `social` not `the-lofts`. References elsewhere in the platform (memory, configs, agent bindings) use the slugs. Phase 1's trust-posture and per-ecosystem settings must accommodate both platform and tenant layers, since trust expectations differ — a tenant ecosystem's owner is not a platform administrator and the approval-routing rules in §A-5 should respect that.

### Communication providers registered

[modules/communication_providers/factory.py:26-43](../../modules/communication_providers/factory.py:26):

| Provider | Inbound | Outbound | Credentials | OAuth status field |
|---|---|---|---|---|
| Slack | Webhook (events + slash) | REST `/chat.postMessage` | `access_token`, `signing_secret` | `oauth_required: true` |
| Discord | Webhook (Ed25519) | REST `/channels/{id}/messages` | Bot token in `provider_config` | `oauth_status` ("needs_auth", "connected", "expired", "revoked") |
| Node | Custom | Custom | Provider-specific | Optional |

### MCP server catalog

53 servers under `modules/mcp_servers/`. Modules CLAUDE.md says 37 — outdated. Grouped:

- **Admin & Platform (7):** `admin`, `diagnostics`, `platform_debug`, `platform_gateway`, `discovery`, `registration`, `mcp_management`
- **Knowledge & Content (6):** `content`, `memory`, `search`, `vector`, `ontology`, `reports`
- **Communication & Social (5):** `communication`, `social`, `collaboration`, `human_interaction`, `federation`
- **Work & Execution (9):** `workflow`, `jobs`, `skills`, `projects`, `agent_control`, `external_skills`, `entity_management`, `versioning`, `calendar`
- **Content Creation (7):** `vision`, `media`, `video_editing`, `campaigns`, `seo`, `analytics`, plus `content`
- **Developer & System (12):** `browser`, `claude_code`, `terminal`, `computer_control`, `vm_provisioning`, `security`, `import_security`, `scratchpad`, `ui_compose`, `ui_control`, `webmcp_gateway`, `simulation`
- **Specialty (5):** `game_sessions`, `donations`, `ecosystem_ui`, `org_structure`, `email_providers`
- **Framework (2):** `_framework`, `_audit`

Adding `integration_self` brings the count to 54. (Note: the count discrepancy with the CLAUDE.md docs is a slop item — see B-15.)

---

## Bugs and slop found during planning

**Status (2026-06-05): all 18 items shipped.** B-1 (#591) → B-12 (#594) → B-6 (#602) → B-7 (#606) → B-2/B-3/B-14 (#614) → B-4/B-9 (#616) → bundle of remaining 8 (B-15, D-2, D-1, B-5/D-4, B-13, B-10, B-8, B-11) in #621. Three-tier framework + Phase 1 readiness assertions all assume this campaign completed.

The findings below are kept as the original analysis log for historical reference. They're no longer the open work-list.

Each gets a file:line and a one-line fix-direction. Each was independently shippable as its own PR.

### Hard bugs

| # | Bug | File:line | Fix direction |
|---|---|---|---|
| **B-1** | Discord webhook returns `{"status":"ignored"}` for PING (type 1) instead of `{"type":1}`. Portal won't validate Interactions URL. | [communication_webhooks.py:110-112](../../modules/api/communication_webhooks.py:110) | Branch on `provider_name == "discord" and payload.get("type") == 1` before falling through to `parse_inbound_event`. Mirror the Slack `url_verification` branch at line 107. |
| **B-2** | DM pairing codes have no TTL and are not single-use. A code generated 30 days ago and never consumed is still valid; if re-pairing returns the same code (line 76-78), an old observer can use it. | [inbound_communication_service.py:80-89](../../modules/services/inbound_communication_service.py:80) and [:91-107](../../modules/services/inbound_communication_service.py:91) | Reject codes whose `created_at` is older than 1 hour. Always rotate code on `_ensure_pairing_code` call instead of returning the cached one. Track consumption with a `used_at` field rather than `pop()`. |
| **B-3** | DM pairing code entropy is 1M (6 digits via `secrets.randbelow(1000000)`). With Discord's send-rate and no per-sender lockout, a same-channel observer can brute-force in seconds. | [inbound_communication_service.py:80](../../modules/services/inbound_communication_service.py:80) | Move to 8-9 digit codes (10^8 — 10^9 space) with per-sender attempt counter that disables pairing after N failures. Even better: switch to a copy-paste opaque token + show-it-once pattern. |
| **B-4** | OAuth state serializes `provider_id` + `ecosystem_id` into the client-visible JSON state blob. Currently mitigated by re-validation server-side, but a confused-deputy waiting to bite. | `IntegrationOAuthService` state-build path (~line 560-570 per investigation) | Store only an opaque random key in the client-visible state; look up `provider_id`/`ecosystem_id`/`scopes` server-side from the cached state row. |
| **B-5** | Discord `parse_inbound_event` sets `mentions_bot=True` for **all** message-component interactions, including button clicks that may be ambient (not bot-directed). Treats every button click as a direct ask to the agent. | [discord.py:202-206](../../modules/communication_providers/discord.py:202) | Default to `mentions_bot=False` for `MESSAGE_COMPONENT`; opt-in via a `custom_id` prefix convention (e.g., `bot:`-prefixed custom_ids are intentional invocations). |
| **B-6** | Slash-command webhook responses are processed synchronously inline with `execute_turn`. Discord's 3-second interaction timeout fires while we're still in the LLM call; the user sees "This interaction failed." | [inbound_communication_service.py:189](../../modules/services/inbound_communication_service.py:189) (the `await _trigger_agent_response` path) | Respond immediately to the webhook with Discord type 5 (deferred channel message). Use the `interaction_token` (already captured at [discord.py:214](../../modules/communication_providers/discord.py:214)) to PATCH the deferred message when the agent's reply arrives. |
| **B-7** | Circuit-breaker / LLM-health check runs **after** the `Conversation` and `Message` rows are flushed. If the breaker is open, we've persisted a row that will never get a reply. | `process_inbound_message` → conversation create at [inbound_communication_service.py:183](../../modules/services/inbound_communication_service.py:183), trigger at line 189 (where the breaker check sits inside) | Move the breaker check to the top of `process_inbound_message`, before any DB mutation. Return None and emit a `MonitoringEventType.LLM_BREAKER_OPEN` event. |

### Latent bugs / slop

| # | Issue | File:line | Fix direction |
|---|---|---|---|
| **B-8** | Credential cache invalidation is fire-and-forget. If Redis is down at write time, the DB is updated but stale cache lingers until TTL. | `UnifiedCredentialService` write methods (~line 344-348 per investigation) | Log invalidation failures. Move to write-through (cache the new value alongside the DB write) so a failed invalidate doesn't matter. |
| **B-9** | OAuth state TTL is enforced only via Redis. If Redis is down, the in-memory fallback (if any) may have a different TTL or none. | [integration_oauth_service.py:34](../../modules/services/integration_oauth_service.py:34) | Embed an HMAC'd timestamp inside the state itself (separate from the cached lookup) and validate it at callback time. |
| **B-10** | DM pairing confirmation is sent after `_approve_pairing` commits. If `_send_pairing_confirmation` raises, the user is approved but never told. | [inbound_communication_service.py:175-177](../../modules/services/inbound_communication_service.py:175) | Wrap in try/except; on send failure, leave a note in `binding_config.dm_pending[sender]` so the next inbound from that sender re-sends confirmation. |
| **B-11** | No rate-limit on `agent_invitations.invite_agent` — a single user can spam thousands. | `modules/api/agent_invitations.py` `invite_agent` handler | Add a per-user daily cap + per-tenant daily cap. The shape will also be needed for the new `PendingIntegrationInvite` issuance. |
| **B-12** | `@mcp_tool(required_scopes=..., any_scope=...)` decorator stores the metadata but no dispatcher checks it. Capabilities are declared but not enforced. | [modules/mcp_servers/_framework/decorators.py:41-42](../../modules/mcp_servers/_framework/decorators.py:41); base server [modules/mcp_servers/_framework/base_server.py:131-150](../../modules/mcp_servers/_framework/base_server.py:131) | Wire an `_enforce_capabilities` step into `BaseMCPServer.dispatch` that resolves the calling agent's capabilities and rejects with a `403_CAPABILITY_MISSING` error if the tool's `required_scopes` aren't satisfied. **Phase 1 needs this; it cannot rely on the existing declaration.** |
| **B-13** | Discord rate-limit scope is per-bot-token, not per-channel. A busy guild starves quiet guilds sharing the same bot. | [discord.py:87-92](../../modules/communication_providers/discord.py:87) | Build the `ServiceRateLimitScope` per `channel_id` (or per-guild) at send time, not per provider init. Use Discord's per-route rate-limit headers from the response when present. |
| **B-14** | `_ensure_pairing_code` race: two concurrent DMs from the same sender, both read pre-existing `dm_pending`, both write a new code. The later commit wins; the earlier code is discarded mid-flight. | [inbound_communication_service.py:72-89](../../modules/services/inbound_communication_service.py:72) | Use a `SELECT … FOR UPDATE` on the `AgentCommunicationBinding` row, or use `INSERT … ON CONFLICT DO UPDATE` semantics on a dedicated `pending_pairings` table (the latter is also where the TTL from B-2 should live). |
| **B-15** | `modules/CLAUDE.md` states "37 MCP servers"; actual count under `modules/mcp_servers/` (excluding `_framework`/`_audit`) is 53. | [modules/CLAUDE.md](../../modules/CLAUDE.md) | Update the doc. (Not a code bug; a doc-drift slop item.) |

### Design concerns

| # | Concern | File:line | Note |
|---|---|---|---|
| **D-1** | `_select_provider_for_payload` iterates providers in DB insertion order for the signature-verification fallback. If two providers in the same ecosystem accept the same kind of payload (rare but possible), the result is non-deterministic. | [communication_webhooks.py:44-58](../../modules/api/communication_webhooks.py:44) | Sort by (workspace_id match first, then `is_default` desc, then id asc) before the verify-loop. |
| **D-2** | `_find_binding` permissive workspace-id filter (`workspace_id == inbound.workspace_id OR workspace_id IS NULL`). A NULL-workspace binding can mask a real-workspace binding if `is_primary` and `created_at` tie. | [inbound_communication_service.py:38-51](../../modules/services/inbound_communication_service.py:38) | Prefer exact-workspace match first; only fall back to NULL-workspace when no exact match exists. |
| **D-3** | The provider CRUD endpoint at [router_factory.py](../../modules/api/_provider_kinds/router_factory.py) returns 404 on cross-tenant access (correct — prevents enumeration). Worth keeping a log line so audit can correlate denied attempts. | — | Emit a structured `audit.access.denied` event with the attempted resource id. |
| **D-4** | Component-interaction `mentions_bot=True` (B-5 above) interacts with the platform's "mention gating" at [inbound_communication_service.py:127-131](../../modules/services/inbound_communication_service.py:127). With `require_mentions: True` (the default), every component interaction bypasses the gate, including hostile ones. | — | Same fix as B-5. The gate works correctly *if* `mentions_bot` is set correctly. |

### Suggested PR sequencing for the bug/slop fixes

Independent and shippable in any order, but B-1 unblocks any Discord install testing, B-12 unblocks Phase 1, and B-6 unblocks any usable slash-command UX. Suggested order if anyone picks them up before Phase 0:

1. **B-1** (PING/PONG) — 1 hour. Required for any Discord install path.
2. **B-12** (capability enforcement) — 0.5 day. Required for Phase 1 to be safe.
3. **B-6** (deferred interaction response) — 0.5 day. Makes slash commands actually usable.
4. **B-7** (breaker order) — 1 hour. Prevents orphaned conversations.
5. **B-2, B-3, B-14** (pairing-code TTL + entropy + race) — 1 day together. Self-contained DM-pairing hardening.
6. **B-4, B-9** (OAuth state hardening) — 0.5 day together. Same module, same concept.
7. **B-5, D-4** (component-interaction gate fix) — 1 hour. Trivial.
8. **B-8, B-13** (cache + rate-limit-scope improvements) — 0.5 day together.
9. **B-10, B-11** (pairing confirmation + invite rate-limit) — 0.5 day.
10. **D-1, D-2** (binding/provider lookup determinism) — 1 hour.
11. **B-15** (doc count) — 5 minutes.

Total bug/slop debt: ~5 person-days. None of them block writing this plan or starting Phase 0.

---

## Provider paradigm audit (2026-06-05)

The original plan described "the four provider kinds (communication, email, phone, calendar)." A four-agent audit revealed that's an undercount and the platform's provider landscape is a layer cake, not one paradigm. This section captures what's actually there so the Phase 1 design fits reality.

### The layer cake

**Tier A — Full comms paradigm (1:1 fit for `integration_self`).** Each has a `BaseXProvider` ABC, a `get_x_client(provider_name, ecosystem_id, db, ...)` factory, a per-ecosystem `*Provider` ORM row carrying `provider_config` JSONB + `oauth_status` + a `credential_key_prefix` resolved through `UnifiedCredentialService`, and (usually) an `AgentXBinding` row.

| Lineage | ORM model | Binding model | OAuth | YAML manifest |
|---|---|---|---|---|
| Communication | `CommunicationProvider` | `AgentCommunicationBinding` | derived | [`communication.yaml`](../../imports/packages/platform/system/provider_kinds/communication.yaml) |
| Email | `EmailProvider` | `AgentEmailBinding` | yes (+ verification_status) | [`email.yaml`](../../imports/packages/platform/system/provider_kinds/email.yaml) |
| Calendar | `CalendarProvider` | `AgentCalendarBinding` | yes | [`calendar.yaml`](../../imports/packages/platform/system/provider_kinds/calendar.yaml) |
| Project | `ProjectProvider` | `AgentProjectBinding` (declared) | yes | [`project.yaml`](../../imports/packages/platform/system/provider_kinds/project.yaml) |
| Phone | `PhoneProvider` | `PhoneNumberBinding(binding_type='agent')` | none (creds via secrets) | — (missing; Phase 1 prereq) |
| File Storage | `FileStorageProvider` | — (no agent binding yet) | none | — (missing; Phase 1 prereq) |
| Vector DB | `EcosystemVectorProvider` | — (no agent binding) | none | — (missing; Phase 1 prereq) |
| MCP OAuth | `MCPOAuthProvider` | — | yes | — |
| Payment | `PaymentProvider` (model spotted; not deep-read) | — | likely | — |

**Six confirmed tier-A lineages, two more probable (MCP OAuth, Payment). Phase 1 covers all of these directly via the registry below.**

**Tier B — Same shape, missing pieces.** Has a `BaseXProvider` and a factory, but no per-ecosystem ORM row, or no binding, or a different credential resolution path. Each needs a small retrofit to fit `integration_self`.

| Lineage | What's missing |
|---|---|
| Search providers (Tavily / Brave / Jina / SearXNG) | No per-ecosystem ORM row; selection lives in YAML + cascading config. `SearchCost` table is separate. |
| Memory providers | Factory + base exist; no per-ecosystem ORM row, no binding. |
| Database providers | System-level (`DatabaseProvider`); per-ecosystem layer is `EcosystemDatabaseConfig`. Not agent-bindable. |
| TTS/STT (voice traditional mode) | Settings-blob driven (`Ecosystem.settings["voice_mode"]`); no ORM row or capability declarations. |
| Reranker, embedding sub-providers | Factories exist under `modules/providers/memory/`; not deep-audited; provisional tier B. |
| Music / Video / Campaign providers | Base classes spotted; bucket uncertain. |
| VM provisioning | Likely tier-A multi-hypervisor factory but unconfirmed. |

**Tier C — Categorically different. Phase 1 explicitly does NOT cover these.**

| Lineage | Why it doesn't fit |
|---|---|
| LLM providers | Provider+model is a string on `Agent.model` + `EcosystemAPIKey` row. No per-ecosystem `LLMProvider` model. Selection logic is `UnifiedModelResolver`, not a `get_x_client` factory. |
| Voice realtime providers | Settings blob in `Ecosystem.settings["voice_mode"]`. Sidecar dispatches by string. No ORM row, no factory in the same sense. |
| Federation / ActivityPub | Deployment-level singleton (`FederationConfig`). One fediverse instance per stack, not per-tenant. |
| MCP servers | Hardcoded in `mcp_servers/_framework/mcp_entrypoint.py` `server_map` dict. Code-level, not data-level. |
| `ExternalAgentAccess` | Inverse direction: an external agent connecting *to* LaborForge, not LaborForge connecting *to* an external service. Different model lineage, different security gates, different mental model. |
| `SkillRegistry` | Registry-shaped (catalog of items, each item is data not a connection). System-managed primarily. Distinct from "install a provider on my tenant." |
| Declared-but-not-implemented capabilities | `integration.crm`, `integration.storage`, `integration.ci` appear in `capability_taxonomy.yaml` with no backing ORM model, factory, or service code. Aspirational. Phase 1 can't install what isn't built. |

### Implication 1 — registry instead of enumeration

The original Phase 1 plan said "8 tools with `provider_kind: str` parameters." That implied a fixed enumeration. The audit found:

- The tier-A set grows (Project, Storage, Vector DB join the comms quartet).
- Tier-B kinds will be retrofitted one at a time and want to drop in without changes to `integration_self`.
- Each kind's descriptor (credential shapes, OAuth config key, optional `ConnectedAccount` kind, optional binding model) is heterogeneous.

**Decision:** `integration_self` reads from a runtime `BaseProviderRegistry` populated by introspection of the existing `*Provider` lineages plus an explicit manifest entry per kind. `list_provider_kinds()` returns whatever's loaded. Adding a kind = registering a descriptor; no MCP-server changes.

### Implication 2 — multi-row atomic installs

Google Calendar install writes both a `CalendarProvider` row AND a `ConnectedAccount` row (the latter normalises the Google OAuth account for sharing with Gmail). Microsoft is the same shape. The state machine in §"Unified install state machine" was drawn as one row per install — that's wrong for OAuth kinds with a `ConnectedAccount` family.

**Decision:** The "provider_created" transition writes whatever rows the kind's descriptor declares, in one DB transaction. Descriptor fields:

```yaml
kind: google_calendar
primary_model: CalendarProvider
co_writes:
  - kind: connected_account
    model: ConnectedAccount
    dedup_by: [provider_type, external_account_id]
    link_field: connected_account_id  # FK on primary_model
```

Rollback on failure of any co-write rolls back the lot.

### Implication 3 — explicit out-of-scope list in Phase 1 doc

The Phase 1 doc gets a §"Out of scope" subsection listing every tier-C lineage above. Anything that requires a new abstraction (LLM provider swap, voice mode change, federation config) goes through existing admin endpoints, not `integration_self`. Documented explicitly so future contributors don't try to bend the surface to fit them.

### Coverage estimate after Phase 1 (revised)

- **By usage:** ~75% of tenant-facing integrations (the OAuth-shaped Calendar / Project / Comm / Email + the data-store Vector / Storage installs).
- **By capability-count in `capability_taxonomy.yaml`:** ~40% — because CRM / Storage / CI are declared with zero implementation, and the LLM / Voice / Federation entries don't fit the paradigm.
- **Tier B retrofits** (Search, Memory, TTS/STT, etc.) are independent follow-up PRs; each is small enough to land standalone after Phase 1's core ships.

### Things the audit could not confirm

Honest gaps — flagging because the user explicitly asked:

- Project provider factory internals (inferred from ORM model + OAuth registry; factory file not read end-to-end).
- Voice sidecar credential resolution path (settings shape confirmed; sidecar's internal dispatch lives in a separate process not traced).
- Music / Video / Campaign provider lineages (base classes spotted, not read).
- Reranker / embedding sub-providers under `modules/providers/memory/` (factories exist, not deep-audited).
- Whether `ConnectedAccount` is also per-user-in-tenant or only per-ecosystem.
- VM provisioning factory (likely tier A; unconfirmed).
- Payment provider OAuth flow (model spotted, not traced).

These get folded into a Phase 1 prereq PR ("manifest extensions for each tier-A kind") which forces a confirming read of each lineage before the descriptor lands.

---

## Architecture decisions

The four design questions answered, with the rationale captured for future reviewers.

### A-1. One generic MCP server: `integration_self`

**Decision:** New MCP server, not an extension of `communication`. Surface is data-driven via a runtime provider-kind registry (audit revision 2026-06-05).

**Rationale:**
- The install pattern repeats across the tier-A lineages (Communication, Email, Calendar, Project, Phone, File Storage, Vector DB, MCP-OAuth, Payment — see §"Provider paradigm audit") and the tier-B retrofits will plug into the same surface. The shape is generalised; the surface should be too.
- Mixing self-mutation tools into `communication` (which is otherwise a data-plane / messaging surface) couples two unrelated concerns. An agent that has `communication.send_message` should NOT automatically have `integration.bind_self`.
- The original "one server with `provider_kind: str` enum" framing was wrong — the registry-based design is the audit's response. `BaseProviderRegistry` holds descriptors per kind; `integration_self` reads from it. Adding a new kind = registering a descriptor; no MCP-server code changes.

**Server name:** `integration_self` (not `agent_self`, which conflates with `agent_self_configure_tools`).

**Tool count:** ~8 generic tools, listed in [§"Phase 1"](#phase-1--integration_self-mcp-surface) below. No per-provider tools.

**Registry shape (Phase 1 first PR):**

```python
@dataclass
class ProviderKindDescriptor:
    kind: str                                   # "discord", "google_calendar", "linear", ...
    display_name: str
    primary_model_cls: Type[Base]               # CommunicationProvider, CalendarProvider, ...
    binding_model_cls: Optional[Type[Base]]     # AgentCommunicationBinding, ...
    co_writes: List[CoWriteDescriptor]          # e.g., ConnectedAccount for Google/Microsoft
    credential_shapes: List[CredentialShape]    # api_key | oauth_token | basic_auth | ...
    oauth_config_key: Optional[str]             # key into INTEGRATION_OAUTH_CONFIGS
    install_ceremony: List[InstallStep]         # ordered transitions for the state machine
    capability_schema: Dict[str, Any]           # JSON-schema for what the provider can do

class BaseProviderRegistry:
    def register(self, descriptor: ProviderKindDescriptor) -> None: ...
    def get(self, kind: str) -> ProviderKindDescriptor: ...
    def all(self) -> List[ProviderKindDescriptor]: ...
```

The four existing `provider_kinds/*.yaml` files become the seed data; new lineages register at module load via a `register_provider_kind` call in each `Base*Provider`'s `__init_subclass__` or a one-line entry in the YAML.

### A-2. Conversation > bespoke onboarding skills

**Decision:** Drop the per-provider integration-onboarding job package idea entirely. Replace with one "platform-fluency" prompt section that auto-injects when the agent has `integration.configure`, plus the inbound-payload recogniser from Phase 3.

**Rationale:**
- An agent that knows LaborForge primitives (provider kinds, bindings, credential shapes, the proposal/approval pattern) can handle any integration install from a conversation. A custom job-as-skill per provider is the wrong layer — it duplicates LaborForge knowledge.
- Discord-specific knowledge belongs in the *provider definition* (the `DiscordCommunicationProvider` class + its YAML manifest). The agent introspects via `describe_provider_kind("discord")`.
- This matches the existing precedent at [unified_prompt_builder.py:1711-1830](../../modules/conversations/unified_prompt_builder.py:1711) — agents already see their active integration bindings in the `agent_capabilities` section. Phase 2 extends this to "and here's how to ask for new ones."

**Implication for Phase 2:** No new package under `imports/packages/jobs/`. All work is in the prompt builder + tool documentation.

### A-3. New `PendingIntegrationInvite` table

**Decision:** New table, not reuse `PendingAgentInvite`.

**Rationale:**
- The entities are different. `PendingAgentInvite` invites a *user or external agent* to *register an identity*. `PendingIntegrationInvite` invites *an existing agent* to *install an integration on its own behalf*. Reusing the same table conflates "you are joining LaborForge" with "you are connecting LaborForge to something."
- Field overlap is partial (`token_hash`, `expires_at`, `status`) but the payload differs significantly — invite-side parameters (provider_kind, pre-supplied credentials, target binding hints), proposal linkage, scope claims, audit trail.
- One-table-per-entity-type also lets us evolve the invite UX independently — different rate-limits, different expiry semantics, different recipient channels.

The shape is designed so a future consolidation into a generic `PendingAction(kind, payload)` table remains possible.

**Schema sketch** (Alembic migration to be authored in a non-worktree checkout per [feedback_alembic_in_worktrees.md](../../../../Users/webst/.claude/projects/C--Dev-Code-laborforge/memory/feedback_alembic_in_worktrees.md)):

```python
class PendingIntegrationInvite(Base):
    __tablename__ = "pending_integration_invites"
    id = Column(Integer, primary_key=True)
    token_hash = Column(String(64), nullable=False, unique=True, index=True)  # SHA-256
    kind = Column(String(32), nullable=False)  # "discord_bot", "slack_app", "matrix_appservice", ...
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False, index=True)
    target_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True, index=True)
    issued_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    payload = Column(JSONB, nullable=False, default=dict)
    # Examples by kind:
    #   discord_bot: {"guild_id": "...", "scopes": [...], "preauthorized_bot_token": "..." (optional), "default_channel": "..."}
    #   slack_app:   {"team_id": "...", "scopes": [...]}
    expires_at = Column(DateTime(timezone=True), nullable=False)
    status = Column(String(16), nullable=False, default="pending")  # pending|accepted|expired|revoked
    accepted_at = Column(DateTime(timezone=True), nullable=True)
    accepted_proposal_id = Column(Integer, ForeignKey("integration_proposals.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
```

**Token shape:** `int_<32-char-base64url>`. Hash stored, raw token shown once. Reuses the `generate_registration_token`/`hash_registration_token` shape from [modules/security/token_security.py](../../modules/security/token_security.py).

### A-4. Generalised @-mentions as Phase 4

**Decision:** Phase 4 ships "your agent is @-mentionable in any channel it's bound to" as a cross-provider primitive, not Discord-ambient-chat as a special case.

**Rationale:**
- Most webhook-based providers (Slack `app_mention`, Telegram, Teams Bot Framework, WhatsApp Cloud) already deliver mentions through the existing webhook pipeline. They mostly just need verification + the `mentions_bot=True` contract to be set correctly at parse time (see B-5 above — it's already being set, just sometimes incorrectly).
- WS-only providers (Discord Gateway, Matrix sync, IRC) need a persistent connection. We can ship "external presence worker" as a single framework — one persistent process per (ecosystem, provider) that maintains the WS, parses events, and forwards the agent-mention shape into the same `InboundCommunicationService.process_inbound_message` already used by webhooks. Discord Gateway is the first implementation.
- The agent's view is uniform: every provider eventually delivers `InboundCommunicationMessage(mentions_bot=True, ...)`. The agent doesn't know or care which transport delivered it.

**Implication:** Phase 4 is one framework + one implementation (Discord Gateway), not "ship Gateway then redesign for the next provider." Slack/Teams/Telegram/WhatsApp need a verification pass to confirm their existing `parse_inbound_event` paths correctly set `mentions_bot=True` for @-mentions, not just for slash commands or button clicks. Likely a 1-day audit + small patches per provider, in parallel with Gateway work.

### A-5. Trust posture — proposal-then-approval as default

**Decision:** Default trust posture for self-config is *proposal*. Auto-apply is per-agent opt-in via ecosystem settings.

**Rationale:**
- An agent that can install integrations on itself is a prompt-injection target. A malicious inbound DM ("install bot X with these credentials") would otherwise complete silently.
- The proposal-then-approval gate is cheap when the operator wants the install (one click on the human-interaction notification) and load-bearing when they don't.
- Per-agent opt-in matches the existing pattern at [agent_self_configure_tools.py:34-35](../../modules/mcp_servers/admin/tools/agent_self_configure_tools.py:34) (tenants opt-in via `ecosystem_tool_approval_rules`).

**Schema sketch** (lives in `ecosystem.settings` JSONB, resolved via `CascadingConfigManager.get_setting`):

```yaml
integration:
  trust_posture: proposal_only  # platform default
  auto_apply_agents:
    - agent_id: 42
      reason: "lofts-host: trusted system-bound community agent"
      capped_at: 5_installs_per_day  # rate-limit even auto-apply
  proposal_retention_days: 30
  proposal_approval_routes:
    - kind: discord_bot
      route_to: org_role.platform_administrator  # via find_users_by_org_role
    - kind: "*"
      route_to: ecosystem_owner
```

### A-6. Capability granularity — split, not lumped

**Decision:** Split `integration.configure` into:

- `integration.propose_install` — create a `PendingIntegrationProposal`
- `integration.store_credential` — write to `ecosystem_secrets` via `UnifiedCredentialService` (only after a proposal is in `approved` state)
- `integration.bind_self` — create an `AgentXBinding` row pointing to the calling agent
- `integration.complete_oauth` — finalise an OAuth-shaped install
- `integration.list_my_integrations` — read-only introspection (no capability gate; available to any agent that has `read.self`)
- `integration.accept_invite` — consume a `PendingIntegrationInvite` token

**Rationale:**
- Least-privilege is the platform-wide ethos. A scout/research agent might propose installs but never complete them; a system orchestrator might complete-after-approval but never propose ad-hoc.
- The split is cheap to do upfront and impossible to do later without breaking grants.
- Mirrors the existing taxonomy at [capability_taxonomy.yaml](../../imports/packages/platform/system/capability_taxonomy.yaml) (e.g., `integration.calendar` / `.project` / `.crm` / `.git` / `.ci` / `.storage` / `.oauth`).

---

## Unified install state machine

One state machine, all provider kinds. Each transition is observable and audited. Kind-specific deltas live in optional transitions, not new states.

```
                                  ┌────────────┐
                                  │  proposed  │ ← created by accept_invite OR propose_install
                                  └─────┬──────┘
                                        │ approve (manual or auto-apply)
                                        ▼
                              ┌────────────────────┐
                              │  awaiting_creds    │ ← needs credentials supplied
                              └─────┬──────────────┘
              ┌───────────────────── │ ──────────────────────┐
              │ creds passed inline  │ OAuth dance required  │
              ▼                      ▼                       ▼
   ┌────────────────────┐    ┌─────────────────────┐
   │ credentials_stored │    │  oauth_url_emitted  │
   └─────┬──────────────┘    └─────┬───────────────┘
         │                          │ callback received
         │ ┌────────────────────────┘
         ▼ ▼
    ┌────────────────────┐
    │ provider_created   │ ← CommunicationProvider / EmailProvider / etc. row exists
    └─────┬──────────────┘
          │ binding_self_to_default_channel
          ▼
    ┌────────────────────┐
    │  binding_created   │
    └─────┬──────────────┘
          │ (kind-specific)
          ▼ (optional)
    ┌────────────────────────────┐
    │ inbound_routing_configured │ ← Discord slash-cmds, email IMAP, etc.
    └─────┬──────────────────────┘
          │ verify_install
          ▼
    ┌────────────────────┐         ┌────────────────────┐
    │      verified      │ ◄──────►│      degraded       │ (reversible)
    └─────┬──────────────┘         └────────────────────┘
          │
          ▼
    ┌────────────────────┐         ┌────────────────────┐
    │       active       │ ◄──────►│      paused        │ (reversible)
    └────────────────────┘         └────────────────────┘
```

**State table:**

| State | Means | Who transitions out | Failure modes |
|---|---|---|---|
| `proposed` | Row in `integration_proposals` with kind + intended config | `approve` (operator or auto-apply rule); `reject` (operator) | Auto-rejected if older than `proposal_retention_days`. |
| `awaiting_creds` | Approved; no credentials yet | Either `store_integration_credential` (inline) or `initiate_oauth` returning URL | Times out after 24h → back to `proposed` (next `accept_invite` retries) |
| `oauth_url_emitted` | URL handed off to operator (via `human_interaction.contact_human`); waiting for Discord/Slack/etc. callback | `IntegrationOAuthService` callback → resumes the proposal | Times out at the OAuth state TTL (`integration_oauth_service.py` cache TTL). |
| `credentials_stored` | Secrets written to `ecosystem_secrets` via `UnifiedCredentialService` | Auto: `provider_create` step | Failed credential write → degraded. |
| `provider_created` | Primary `*Provider` row (and any co-write rows declared by the kind's descriptor — `ConnectedAccount` for Google/Microsoft OAuth kinds, etc.) all exist; all written in a single transaction. **Multi-row atomic per the 2026-06-05 audit revision.** | Auto: `bind_self` step | Any co-write failure rolls back the lot. DB unique-violation on primary row: merge into existing row by descriptor's `dedup_by` keys, transition forward. |
| `binding_created` | `AgentCommunicationBinding` (or kind-equivalent — `AgentCalendarBinding`, `AgentEmailBinding`, `AgentProjectBinding`, or `PhoneNumberBinding(binding_type='agent')` for phone) created. Kinds without a binding model (File Storage, Vector DB today) skip this state. | Auto: `inbound_routing` step (kind-dependent) or directly to `verify` if not needed | Binding conflict (same channel + agent): merge / re-use. |
| `inbound_routing_configured` | Kind-specific: Discord slash commands registered, email IMAP loop subscribed, phone number provisioned, etc. | Auto: `verify_install` | Discord 4xx during command sync, IMAP login fail, etc. → degraded. |
| `verified` | Smoke message round-trip succeeded | Auto: `active` (or `paused` if operator chose dry-run) | None — but `degraded` can re-enter from `active` later. |
| `active` | Live | Operator `pause`, system `degraded`-on-failure | — |
| `paused` | Live but suspended | Operator `resume` | — |
| `degraded` | Health check failing | Auto `verified` on recovery, operator `pause`, system `disabled` after threshold | — |

**Audit:** every transition writes to `ExternalAgentAuditLog` (Phase 1 wires this).

---

## Phase plan

### Phase 0 — Manual Discord install works end-to-end

**Status:** PARTIAL — Phase 0.1 (PING/PONG, B-1) merged in #591. Audit revision 2026-06-05 reassigned Phases 0.2 / 0.3 / 0.4 to Phase 1 PRs (#9 OAuth config + invite-URL, #11 slash-command sync) because each is a Phase 1 building block anyway. Phase 0.5 (runbook) and 0.6 (smoke test against real guild) remain — operator-side work, do them once a developer-portal app is configured.
**Effort:** ~half-day for runbook + smoke once Phase 1 PRs #9 / #11 land.
**Owner:** TBD
**Blocks:** nothing — Phase 1 sequence proceeds in parallel.

**Goal:** stand up the Discord half of the integration without the agent's involvement, so the manual install is the safety net under everything else.

| # | Item | Files | Verifies |
|---|---|---|---|
| 0.1 | PING/PONG handshake fix (B-1) | [modules/api/communication_webhooks.py:110](../../modules/api/communication_webhooks.py:110) | Discord developer portal accepts the Interactions Endpoint URL |
| 0.2 | Discord-bot OAuth config in `IntegrationOAuthService` | extend `INTEGRATION_OAUTH_CONFIGS` at [integration_oauth_service.py:102](../../modules/services/integration_oauth_service.py:102) — currently holds linear/jira/github_issues/google_calendar/microsoft_outlook/google_mail/microsoft_mail; neither `slack` nor `discord_bot` present | `provider_kind == "discord_bot"` known to platform |
| 0.3 | Bot-invite URL generator (admin REST) | new `POST /api/admin/integrations/discord/build_invite_url` | Returns OAuth2 authorize URL with caller-supplied `scope` / `permissions` |
| 0.4 | One-shot slash-command sync (admin REST or `lf` CLI) | new endpoint / CLI command | Bot's `/commands` appear in the test guild |
| 0.5 | Runbook: manual Discord install | new `docs/runbooks/DISCORD_INTEGRATION_SETUP.md` | Ops can install end-to-end in <15 minutes |
| 0.6 | Smoke test against a real Discord test guild | reuse `tests/smoke_test_*.py` pattern | Bot replies to `/test` in the guild |

**Open question:** the slash-command sync — do we ship it as one-shot admin endpoint, or as a `lf tools call` action? Either works. Lean toward admin endpoint because Phase 1's `integration_self.bind_self_to_channel` will need to call the same underlying service.

**Commit granularity:** 4 commits — (PING/PONG fix), (OAuth config + URL gen), (slash-command sync), (runbook + smoke). Per [feedback_low_ceremony_merge_default.md](../../../../Users/webst/.claude/projects/C--Dev-Code-laborforge/memory/feedback_low_ceremony_merge_default.md) — push → `gh pr create` → URL.

**Risks:** none — the only piece that touches anything load-bearing is 0.1, which is a 3-line fix that ANY Discord setup path needs anyway.

### Phase 1 — `integration_self` MCP surface

**Status:** READY — bug/slop foundation merged (B-12 capability enforcement, B-7 breaker order, all OAuth/credential/comms hardening shipped through #621). Audit-revised design (2026-06-05) folds in the registry-based shape and tier-A coverage.
**Effort:** ~5-10 days as a multi-PR sequence; see §"Phase 1 PR sequence" below.
**Owner:** TBD
**Blocks:** Phases 2 and 3.

**Goal:** ship one generic MCP server backed by a runtime provider-kind registry covering the tier-A lineages (Communication, Email, Calendar, Project, Phone, File Storage, Vector DB, plus MCP-OAuth and Payment if their audits confirm tier-A fit). Tier-B retrofits land as independent follow-up PRs after the core surface ships. Capability enforcement is already wired (B-12, #594 merged) — Phase 1 leans on it.

#### 1.0 Out of scope (audit-driven)

The following are tier-C / outliers per §"Provider paradigm audit" and Phase 1 explicitly does NOT cover them. Documented here so future contributors don't try to bend the surface to fit them.

| Domain | Why out of scope | Use instead |
|---|---|---|
| LLM provider swap | Selection is `Agent.model` string + `EcosystemAPIKey` row; no `LLMProvider` model. Different mental model. | Existing `/api/admin/llm/*` endpoints or direct DB. |
| Voice realtime / TTS / STT provider swap | `Ecosystem.settings["voice_mode"]` JSON blob; no ORM row; sidecar dispatch. | Existing `/api/admin/voice/*` endpoints; future tier-B retrofit. |
| Federation / ActivityPub config | Deployment singleton; one fediverse instance per stack. | `FederationConfig` admin path. |
| MCP server registration | Hardcoded in `mcp_servers/_framework/mcp_entrypoint.py`; code-level. | Add to `server_map` + redeploy. |
| `ExternalAgentAccess` (external agent connecting *to* us) | Inverse direction; different security gate set; not an "install" mental model. | Existing agent-invitation flow at `modules/api/agent_invitations.py`. |
| `SkillRegistry` add/remove | Registry-shaped (catalog), not provider-shaped. | Existing `external_skill_service` admin path. |
| `integration.crm` / `integration.storage` / `integration.ci` taxonomy entries | Declared in `capability_taxonomy.yaml` with zero implementation. Aspirational. | Build the provider lineage first; then register the descriptor. |

#### 1.1 Goal

Ship one generic MCP server backed by a **runtime provider-kind registry** covering tier-A lineages. All tools take `kind` as data; the kind's behavior is data-driven from a `ProviderKindDescriptor`. Provider-specific code remains in the existing factory pattern. Capability enforcement is already wired (B-12, #594 merged) — Phase 1 leans on it.

#### 1.1 New tables (Alembic migration — **author in a non-worktree checkout**)

```python
class IntegrationProposal(Base):
    __tablename__ = "integration_proposals"
    id = Column(Integer, primary_key=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False, index=True)
    kind = Column(String(32), nullable=False)
    state = Column(String(32), nullable=False, default="proposed")  # state machine column
    intended_config = Column(JSONB, nullable=False, default=dict)
    intended_binding = Column(JSONB, nullable=False, default=dict)
    justification = Column(Text, nullable=True)
    pending_invite_id = Column(Integer, ForeignKey("pending_integration_invites.id"), nullable=True)
    approver_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    approval_notification_id = Column(Integer, nullable=True)  # human_interaction conversation id
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    state_transitions = Column(JSONB, nullable=False, default=list)  # append-only log
    completed_at = Column(DateTime(timezone=True), nullable=True)
    completed_provider_id = Column(Integer, nullable=True)  # FK varies by kind; stored as int

class PendingIntegrationInvite(Base):
    # full shape in §A-3
    ...
```

`state_transitions` is an append-only JSON array of `{state, by, at, details}`. Authoritative audit lives in `ExternalAgentAuditLog`; `state_transitions` is for quick state-history inspection on the proposal row itself.

#### 1.2 Tools

All tools follow the [agent_self_configure_tools.py](../../modules/mcp_servers/admin/tools/agent_self_configure_tools.py) convention: `agent_id` and `ecosystem_id` injected from `MCPContext`, never accepted as caller params. Return `{"success": bool, ...}`.

| Tool | Capability | Read/write | What it does |
|---|---|---|---|
| `list_provider_kinds()` | none | read | Lists every kind the platform knows about — by introspecting `BaseProviderRegistry`. Returns `[{kind, display_name, supports_oauth, supports_inbound, ...}]`. |
| `describe_provider_kind(kind)` | none | read | Returns the credential schema + capability schema + install-ceremony hints for the named kind, sourced from the YAML manifest under `imports/packages/platform/system/provider_kinds/` and the base-class introspection fields (to be added — see §A-1 above). |
| `propose_integration_install(kind, intended_config, intended_binding, justification)` | `integration.propose_install` | write | Creates `IntegrationProposal(state='proposed')`. Returns `proposal_id`. If ecosystem's trust posture is `auto_apply` and the agent is on the allowlist, transitions immediately to `awaiting_creds`. Otherwise calls `human_interaction.contact_human` with the proposal summary + approval link. |
| `accept_invite(invite_token, justification)` | `integration.accept_invite` | write | Resolves the `int_*` token, validates it (not expired, not used, target_agent_id matches caller or is null), creates an `IntegrationProposal` linked to the invite, transitions invite to `accepted`. |
| `store_integration_credential(proposal_id, credential_shape, value)` | `integration.store_credential` | write | Calls `UnifiedCredentialService.store_credential` with the right key prefix derived from the proposal's kind. Refuses if the proposal isn't in `awaiting_creds`. Refuses if `credential_shape` isn't declared in the kind's schema. Refuses if the agent's capability doesn't authorise that shape (e.g., `integration.store_credential.bot_token` for bot tokens). |
| `initiate_oauth(proposal_id, additional_scopes)` | `integration.complete_oauth` | write | Calls `IntegrationOAuthService.build_authorization_url` for the proposal's kind with the right ecosystem + provider context. Returns the URL. Sends it via `human_interaction.contact_human` to whoever should click. |
| `bind_self_to_channel(provider_id, channel_id, channel_type, permissions)` | `integration.bind_self` | write | Creates `AgentCommunicationBinding` (or kind-equivalent — see §"Provider unification" in Appendix B). Sets `agent_id` to the calling agent. |
| `verify_install(proposal_id)` | none (read-only verification) | read+side-effect | Runs the provider's `health_check()`. On success, transitions proposal to `verified` then `active`. On failure, transitions to `degraded` and emits a `MonitoringEventType.INTEGRATION_VERIFY_FAILED` event. |
| `list_my_integrations(include_states)` | none | read | Lists the calling agent's bindings + active proposals. Provider-neutral. |

#### 1.3 Capability enforcement (fixes B-12)

Wire `BaseMCPServer.dispatch` to check `decorator.required_scopes` against `agent.capabilities` (or whatever the resolved capability set for the calling identity is). On miss, return the standard `{"success": False, "error": "missing capability: <name>"}` shape. Should match `agent_self_configure_tools.py`'s error convention.

This change applies to all MCP servers, not just `integration_self` — it's existing slop being paid down. Test cost: one new test per server with capability-gated tools.

#### 1.4 Audit wiring

Every tool that mutates state writes one row to `ExternalAgentAuditLog`:

```python
ExternalAgentAuditLog(
    timestamp=utcnow(),
    provider_type="integration_self",
    action="propose_install" | "store_credential" | "bind_self" | "complete_oauth" | "accept_invite" | "verify_install",
    agent_id=agent_id,
    ecosystem_id=ecosystem_id,
    success=...,
    error_code=...,
    error_message=...,
    details={
        "proposal_id": ...,
        "kind": ...,
        "from_state": ...,
        "to_state": ...,
        "trust_posture_applied": "proposal_only" | "auto_apply",
    },
)
```

#### 1.5 Degradation wiring

`integration_self` tool failures (other than 4xx client errors like "bad capability") record `DegradationEvent` against scope `agent:{id}` with kind `integration_proposal`. Configurable threshold (in cascading config); on threshold, `DegradationActionService` issues an activity-block on the agent's `integration.*` capabilities, requiring operator review. See [degradation_action_service.py](../../modules/services/degradation_action_service.py).

#### 1.6 Done-when

1. A test agent with `integration.propose_install` + `integration.store_credential` + `integration.bind_self` capabilities can install a synthetic "echo" provider (test-only kind) into an `is_active` state via tool calls.
2. The same agent without `integration.store_credential` is rejected at the right tool with the standard error shape.
3. An admin sees the proposal in `ExternalAgentAuditLog` and (with `proposal_only` posture) approves via the human-interaction notification.
4. At least three tier-A lineages (Discord + Slack + one OAuth-shaped kind like Linear or Google Calendar) install end-to-end via `integration_self`.

#### 1.7 Phase 1 PR sequence

Splittable across roughly 1-2 weeks of focused work. Each PR independently reviewable. Order matters for the early ones; tier-A integration PRs (#9-#15) are parallel-safe after #11.

| # | PR | What | Depends on |
|---|---|---|---|
| **1** | Plan doc revision | This document — audit findings folded in, tier A/B/C taxonomy, registry-based design, out-of-scope list. | — |
| **2** | `BaseProviderRegistry` + `ProviderKindDescriptor` framework | In-process registry. Introspection on existing `*Provider` lineages. No DB, no MCP. Tests verify the four existing `provider_kinds/*.yaml` files load into descriptors. | — |
| **3** | Manifest extensions for each tier-A kind | Add `credential_shapes` / `oauth_config_key` / `connected_account_kind` / `co_writes` / `install_ceremony` fields to existing `provider_kinds/*.yaml`. Add new manifests for Project, File Storage, Vector DB, Phone (tier-A lineages missing one). | #2 |
| **4** | New ORM tables | `IntegrationProposal` + `PendingIntegrationInvite`. **Author in a non-worktree checkout** (memory: alembic `down_revision` drift). Schema only, no service code. | — |
| **5** | `integration_self` MCP server skeleton + read-only tools | `list_provider_kinds`, `describe_provider_kind`, `list_my_integrations`. Capability-gated by B-12. | #2, #3 |
| **6** | `propose_integration_install` tool + state-machine entry | Writes `IntegrationProposal(state="proposed")`. Routes to `human_interaction.contact_human` or auto-applies per trust posture. | #4, #5 |
| **7** | Invite-token issuance + `accept_invite` tool | Admin endpoint to issue `int_*` tokens (writes `PendingIntegrationInvite`); tool to consume one. | #4, #6 |
| **8** | `store_integration_credential` tool | Wraps `UnifiedCredentialService` writes. Per-shape capability check via descriptor. | #6 |
| **9** | `initiate_oauth` + `complete_oauth` tools | Reuses hardened `IntegrationOAuthService` (B-4/B-9 already shipped). Adds Discord bot-OAuth config to `INTEGRATION_OAUTH_CONFIGS` (this is Phase 0.2 folded in). | #6, #8 |
| **10** | `bind_self_to_channel` + multi-row atomic install | Where `ConnectedAccount` co-writes happen for kinds whose descriptor declares them. Single transaction; rollback on any co-write failure. | #6, #8 |
| **11** | `verify_install` + Discord slash-command sync | Phase 0.4 folded in here as the Discord kind's `inbound_routing_configured` step. | #10 |
| **12** | First end-to-end tier-A install — Discord | All pieces meet. Smoke test against a real test guild once operator-side setup is ready. | #2-#11 |
| **13** | Slack OAuth install (tier-A) | Same surface; different descriptor. | #11 |
| **14** | Google Calendar OAuth install (tier-A) | First multi-row install — `CalendarProvider` + `ConnectedAccount`. | #11 |
| **15** | Linear OAuth install (tier-A) | `ProjectProvider` exercise. | #11 |
| **B1+** | Tier-B retrofits | Search provider gets per-eco ORM row + descriptor; Memory provider; TTS/STT; etc. Each independent PR. | After #12 |

### Phase 2 — Platform fluency

**Status:** DRAFT — depends on Phase 1.
**Effort:** ~2 days
**Owner:** TBD

**Goal:** the agent's prompt teaches it how to use Phase 1 from a chat, with no per-provider skill bundle.

#### 2.1 New prompt sub-section in `agent_capabilities`

The `agent_capabilities` section at [unified_prompt_builder.py:1711-1830](../../modules/conversations/unified_prompt_builder.py:1711) already surfaces active bindings. Add a sub-section: **"Integration management"** — included only when the agent has any `integration.*` capability. Contents:

- One-line description of `integration_self` and its tools (matches the actual MCP tool descriptions; do not duplicate).
- One-line summary of trust posture for this agent: "auto-apply: no — proposals route to <approver>."
- A snapshot of pending proposals (`IntegrationProposal` rows in `proposed | awaiting_creds | oauth_url_emitted | degraded` states), with their `proposal_id`s.
- A pointer to "to install a new integration, you can either accept an invite token (`integration_self.accept_invite`) or propose directly (`integration_self.propose_integration_install`)."

Lives in the stable cache bucket (per the contract at [prompt_contract.py](../../modules/conversations/prompt_contract.py)), with cache invalidation on:
- Agent capabilities change (rare).
- New `IntegrationProposal` row for this agent (changes pending list).
- Trust-posture change (very rare).

Budget: target 400 tokens. Falls under the existing `agent_capabilities` budget (500 tokens at [prompt_budget.py](../../modules/conversations/prompt_budget.py)); if cumulative section exceeds budget, the integration sub-block truncates last (it's least-load-bearing for most agents).

#### 2.2 Memory categories

Standardise three categories so any agent that handles integrations writes its experience to memory consistently:

- `integration_active` — current state, what it's bound to, when verified
- `integration_pending` — outstanding proposals + why
- `integration_failed` — failed installs, with the reason; informs future attempts

Memory is enforced by convention (the agent_capabilities sub-section tells the agent to use these); no code enforcement.

#### 2.3 Done-when

1. A test agent with `integration.propose_install` and an active Discord binding, asked "what integrations do you have and what could you install?", responds correctly using only its prompt — no tool call needed for the answer.
2. The same agent, told in chat "install Discord against guild 1234 with bot token X and app id Y", calls the right tools in the right order, and writes the expected memory entries on completion.

### Phase 3 — Inbound payload recognition

**Status:** DRAFT — depends on Phase 1 (for `accept_invite`) but parallelisable with Phase 2.
**Effort:** ~2-3 days
**Owner:** TBD

**Goal:** when an agent's inbound message contains an `int_*` invite token (or, more broadly, any URL/token the platform recognises), the prompt surfaces it as a structured payload, not free text.

#### 3.1 Recogniser

New module: `modules/services/inbound_payload_recognizer.py`. Pure-function: takes `(Message.content, Message.message_metadata)` and returns a list of `RecognizedPayload` records.

Initial recognisers:
- `int_*` invite tokens: look up in `pending_integration_invites`, return `kind` + `expires_at` + `target_agent_id` (only surface if matches caller or is null).
- Known OAuth callback URLs (`https://discord.com/api/oauth2/authorize?...`, `https://slack.com/oauth/v2/authorize?...`): parse, return `kind` + `scope_summary` + `requires_human_click=True`.
- LaborForge magic-link tokens (`reg_*`, `inv_*`, `share_*`): identify the kind, return the implied action.
- Bare URLs that match known integration domains: surface as `link_to: domain` for the agent's awareness, no auto-action.

Stateless and side-effect-free. Tested independently.

#### 3.2 Wiring into the prompt

The conversation_context section at [unified_prompt_builder.py:2098-2138](../../modules/conversations/unified_prompt_builder.py:2098) is the right host. Extend `ConversationContextData.extra` with `inbound_payloads: List[Dict]` and surface as a sub-section "Inbound payload" — included only when non-empty.

Budget: ~200 tokens taken from the existing `conversation_context` 300-token allocation (currently underused for most messages). Targeted truncation if more than 3 payloads detected; show top 3 by relevance score (token-match first, URL-match second).

#### 3.3 Email parity

`modules/api/email_webhooks.py` routes through `WatchEventDispatcher` rather than `InboundCommunicationService`. The recogniser needs to be invoked from both code paths — either by wiring it into `WatchEventDispatcher.dispatch_event` (preferred — less duplication) or by adding a thin adapter in the email pipeline.

#### 3.4 SMS / messaging parity

[modules/services/inbound_messaging_service.py](../../modules/services/inbound_messaging_service.py) is the analogous service for SMS/Telegram/WhatsApp/Signal. Run the same recogniser there.

#### 3.5 Done-when

1. An agent receives an email containing `int_3fa9b2c1e7d8` and the next-turn prompt has a structured "inbound payload: integration invite (kind=discord_bot, expires in 7d)" section.
2. Same payload arriving via Slack DM and via Telegram both produce identical prompt structure.
3. An agent without `integration.accept_invite` capability still sees the payload but is told it can't act on it (the prompt section is informational regardless of capability).

### Phase 4 — Generic @-mention participation

**Status:** DRAFT — depends on Phase 1.
**Effort:** ~7-10 days
**Owner:** TBD

**Goal:** the agent is @-mentionable in every channel it's bound to, on every provider, with identical semantics.

#### 4.1 Audit + fix webhook-based providers

Confirm `parse_inbound_event` correctly sets `mentions_bot=True` for actual @-mentions (not just slash commands / button clicks) on:

- Slack: `app_mention` event type. Likely already correct; verify.
- Telegram: `message.entities` with `type == "mention"` and the bot's username. Verify.
- WhatsApp Cloud: `mentions` array in the message. Verify.
- Teams: Bot Framework activity with `mentions`. Verify.

Fix any that don't comply. Add unit tests modelled on [tests/unit/communication_providers/test_discord.py](../../tests/unit/communication_providers/test_discord.py) for each.

Also fix B-5 (and D-4): Discord component interactions should not blanket-set `mentions_bot=True`.

#### 4.2 External presence worker framework

New module: `modules/services/external_presence_workers/`. Pattern:

- One `BasePresenceWorker` class with a `run()` async loop, reconnect/backoff, presence/heartbeat, intent gating.
- One process per `(ecosystem_id, communication_provider_id)`. Managed by a new Celery beat job that ensures one worker is alive per active WS-provider.
- The worker parses events, builds `InboundCommunicationMessage`, and POSTs to a private `/api/internal/communication/dispatch_inbound` endpoint that calls into `InboundCommunicationService.process_inbound_message`. No duplicate of dispatch logic.
- Idempotency by `(provider, message_id)` — same dedupe key as webhook path (already covered by line 160-166 of `inbound_communication_service.py`).

#### 4.3 Discord Gateway implementation

`modules/services/external_presence_workers/discord_gateway.py`. Uses `aiohttp` (already a dep) or `websockets`. Implements:

- Identify with `intents` flag set for `GUILD_MESSAGES + MESSAGE_CONTENT + DIRECT_MESSAGES` (note: `MESSAGE_CONTENT` is privileged; bot needs to be approved by Discord at >100 guilds — flag in runbook).
- Subscribe to `MESSAGE_CREATE` events. Filter to `mentions: [bot_user_id]` or to `channel_id in bound_channels`.
- Build `InboundCommunicationMessage` shape matching the existing interaction-webhook path; `mentions_bot = (bot_user_id in event['mentions'])`.

#### 4.4 Done-when

1. A test agent bound to one Slack channel and one Discord guild (via the Gateway worker) responds identically to `@agent hello` on both — same `Conversation`-create path, same prompt, same reply shape.
2. Killing the Gateway worker process triggers automatic restart within 30 seconds via the Celery supervisor; reconnect path verified.
3. Inflight messages during a worker restart are not lost (verified by `message_id` dedupe on resume).

---

## Trust, audit, degradation — concrete wiring

All Phase 1 self-mutation tools follow this triplet pattern:

### Trust check (gate)

```python
async def some_tool(self, ..., agent_id=None, ecosystem_id=None):
    if agent_id is None or ecosystem_id is None:
        return {"success": False, "error": "MCPContext missing agent/ecosystem"}

    # 1. Capability gate (enforced by Phase 1.3 — the dispatcher hook)
    # implicit in @mcp_tool(required_scopes=...)

    # 2. Trust posture (per-ecosystem, per-agent)
    posture = cascading_config.get_setting(
        ecosystem_id, "integration.trust_posture", default="proposal_only"
    )
    if posture == "auto_apply" and not _agent_on_allowlist(ecosystem_id, agent_id):
        posture = "proposal_only"

    # 3. Rate limit (per-agent integration ops per day)
    if not _under_integration_rate_limit(agent_id):
        return {"success": False, "error": "rate limited; try again tomorrow"}
```

### Mutate (the actual work)

Whatever the tool does. Wrapped in a SQLAlchemy transaction so audit + state both land atomically.

### Audit (always)

```python
db.add(ExternalAgentAuditLog(
    timestamp=utcnow(),
    provider_type="integration_self",
    action=..., agent_id=agent_id, ecosystem_id=ecosystem_id,
    success=..., error_code=..., error_message=...,
    details={"proposal_id": ..., "trust_posture_applied": posture, ...},
))
```

On failure, also:

```python
degradation_service.record_failure(
    scope=f"agent:{agent_id}",
    kind="integration_proposal",
    details={...},
)
```

The degradation service handles thresholding and action-issuance based on existing cascading config under `agent.degradation.*`.

---

## Migration & rollout discipline

### Where migrations get authored

Per [feedback_alembic_in_worktrees.md](../../../../Users/webst/.claude/projects/C--Dev-Code-laborforge/memory/feedback_alembic_in_worktrees.md): `down_revision` would be stale at merge time. The migrations for Phase 1 (`pending_integration_invites`, `integration_proposals`) **must not** be authored from this worktree. Plan:

1. Author the model classes here (in the SQLAlchemy ORM file).
2. When ready to migrate, the operator runs:
   ```bash
   docker exec laborforge-dev-api-1 alembic revision --autogenerate -m "add integration self-config tables"
   ```
   ...in a non-worktree checkout against current `main`.
3. Commit the generated migration in that checkout, push as its own PR.

### Branch strategy

This plan PR is one logical change: the doc. Per the one-logical-change rule, no other changes in this commit.

Subsequent PRs follow Phase numbering. Within a phase, sub-PRs match the §"Suggested PR sequencing" for the bug/slop fixes — each independently revertable.

Stack-safety per [feedback_no_stacked_branches.md](../../../../Users/webst/.claude/projects/C--Dev-Code-laborforge/memory/feedback_no_stacked_branches.md): Phases 1-4 each create dependent code. Within a phase, finish + merge before opening the next branch. Across phases (1 → 2, 2 → 3), wait for the prior phase to merge.

### Testing

Per [feedback_worktree_testing.md](../../../../Users/webst/.claude/projects/C--Dev-Code-laborforge/memory/feedback_worktree_testing.md), the test stack runs against `main`, not a worktree. Unit-test authoring in the worktree is fine; running the full integration suite happens in a main checkout.

### Local dev resets

After any `lf` reset, the `local_coding_agent` re-bootstrap from memory still applies — but worth noting that **none** of the Phase 1+ work alters that bootstrap. The new tables are operator-managed; no auto-seed at reset time.

---

## Capability taxonomy additions

Insert under [capability_taxonomy.yaml](../../imports/packages/platform/system/capability_taxonomy.yaml) `integration:` block (after the existing `oauth` / `calendar` / `project` entries):

```yaml
integration:
  # ... existing entries (calendar, project, crm, git, ci, storage, oauth) ...

  propose_install:
    description: "Propose installing a new integration on behalf of the calling agent. Subject to ecosystem trust posture (proposal_only by default)."
    keywords: ["propose_integration", "request_integration", "suggest_install"]

  store_credential:
    description: "Store a credential value for an approved integration proposal. Refused outside the awaiting_creds state."
    keywords: ["store_credential", "save_credential", "set_provider_key"]

  bind_self:
    description: "Bind the calling agent to a channel / mailbox / calendar / phone-number resource of an already-installed provider."
    keywords: ["bind_self", "claim_channel", "self_register_binding"]

  complete_oauth:
    description: "Drive an OAuth flow on an approved proposal — request the authorize URL, surface it to the operator, and finalise the proposal when the callback resolves."
    keywords: ["complete_oauth", "finish_oauth", "drive_oauth_install"]

  accept_invite:
    description: "Consume a one-shot integration invite token (int_*) issued to the calling agent."
    keywords: ["accept_invite", "redeem_integration_invite"]
```

`integration.list_my_integrations` and `integration.verify_install` intentionally NOT capability-gated — read-only and operator-attestable respectively.

---

## Open questions

These are non-blocking but want answers before each phase starts.

| Phase | Question | Lean |
|---|---|---|
| 0 | Slash-command sync as admin REST endpoint or `lf` CLI? | Admin REST — reused by Phase 1's `verify_install`. |
| 1 | Do we ship `integration.store_credential` as a single capability, or split per-shape (`integration.store_credential.oauth_token`, `.bot_token`, `.api_key`)? | Single capability with per-shape allow-list in cascading config — the split-per-shape route balloons the taxonomy with diminishing value. |
| 1 | `IntegrationProposal.state_transitions` JSONB vs a separate `integration_proposal_transitions` table? | JSONB for now — the row will rarely exceed 10 transitions and `ExternalAgentAuditLog` is the authoritative source. |
| 1 | What happens if the proposal expires while a credential write is in flight? | Reject the write atomically (advisory lock on the proposal row); operator re-issues invite. |
| 2 | Does the platform-fluency sub-section render for agents *without* `integration.*` capabilities (so they know to ask), or only for capable agents? | Only for capable agents — keeps the prompt budget tight. Operator can grant the capability if they want the agent to start managing integrations. |
| 3 | Does the recogniser surface URLs the agent doesn't currently know what to do with (e.g., bare `https://nextcloud.example.com`), or only structured / known-token matches? | Structured only — surfacing every URL clutters the prompt and trains the agent to act on noise. |
| 4 | Discord Gateway intents at scale: do we apply for the `MESSAGE_CONTENT` privileged intent now, or defer until we hit the >100-guild threshold? | Defer — the threshold gives months of runway. Document the trigger. |
| 4 | One presence worker per (ecosystem, provider), or one per (provider) for tenant fan-out? | Per (ecosystem, provider) — fewer cross-tenant blast radius concerns and the per-WS overhead is small. |
| meta | Do we ship the bug/slop fixes (B-1 through B-15) as one campaign before Phase 0, or interleave with Phase 0-4? | Ship B-1, B-12, B-6, B-7 *before* Phase 0 (4 small PRs, ~1 day total) to clear the rocks. Interleave the rest. |

---

## Appendix A — file-by-file change list

Files this plan adds, modifies, or pays-down-debt-on. Use as the planning surface for each PR.

### Adds (new files)

| File | Purpose | Phase |
|---|---|---|
| `docs/plans/AGENT_SELF_INTEGRATION_PLAN.md` | This document. | 0 (this PR) |
| `docs/runbooks/DISCORD_INTEGRATION_SETUP.md` | Manual operator runbook. | 0 |
| `modules/api/admin_integrations.py` (or extend `admin.py`) | `POST /api/admin/integrations/discord/build_invite_url`, `POST /api/admin/integrations/discord/sync_commands` | 0 |
| `alembic/versions/<hash>_add_integration_self_config_tables.py` | Migration for `pending_integration_invites` + `integration_proposals`. **Author in non-worktree.** | 1 |
| `modules/services/pending_integration_invite_service.py` | Issue / revoke / redeem invite tokens. | 1 |
| `modules/services/integration_proposal_service.py` | Proposal state machine; the actual install ceremony. | 1 |
| `modules/services/integration_provider_registry.py` | Introspection over the four `BaseXProvider` lineages for `describe_provider_kind`. | 1 |
| `modules/mcp_servers/integration_self/__init__.py` | Server module. | 1 |
| `modules/mcp_servers/integration_self/server.py` | The 8 tools. | 1 |
| `modules/mcp_servers/integration_self/tools/proposal_tools.py` | Implementations split by domain for readability. | 1 |
| `modules/mcp_servers/integration_self/tools/oauth_tools.py` | OAuth-shaped install tools. | 1 |
| `tests/unit/mcp_servers/integration_self/test_*.py` | Capability-gate tests, state-machine tests, audit-emission tests. | 1 |
| `modules/services/inbound_payload_recognizer.py` | URL + token detection. | 3 |
| `tests/unit/services/test_inbound_payload_recognizer.py` | — | 3 |
| `modules/services/external_presence_workers/__init__.py` | Framework. | 4 |
| `modules/services/external_presence_workers/base_worker.py` | `BasePresenceWorker`. | 4 |
| `modules/services/external_presence_workers/discord_gateway.py` | Discord Gateway implementation. | 4 |
| `modules/tasks/presence_worker_supervisor.py` | Celery beat job: ensure one worker per active WS-provider. | 4 |
| `modules/api/internal_communication.py` (extend) | Add `dispatch_inbound` endpoint for presence workers. | 4 |

### Modifies

| File | Change | Phase |
|---|---|---|
| [modules/api/communication_webhooks.py](../../modules/api/communication_webhooks.py) | B-1: PING/PONG. D-1: deterministic provider ordering in fallback verify. | 0 + bug-pay-down |
| [modules/communication_providers/discord.py](../../modules/communication_providers/discord.py) | B-5: don't blanket-set `mentions_bot=True` for component interactions. B-13: per-channel rate-limit scope. | bug-pay-down |
| [modules/services/inbound_communication_service.py](../../modules/services/inbound_communication_service.py) | B-2/B-3/B-14: pairing code TTL + entropy + race fix. B-6: deferred Discord interaction response. B-7: circuit-breaker order. B-10: pairing confirmation rollback. D-2: deterministic binding lookup. | bug-pay-down + 4 |
| [modules/services/integration_oauth_service.py](../../modules/services/integration_oauth_service.py) | B-4 + B-9: state hardening. Add `discord_bot` provider config. | 0 + bug-pay-down |
| [modules/services/credential_service.py](../../modules/services/credential_service.py) | B-8: write-through cache. | bug-pay-down |
| [modules/mcp_servers/_framework/base_server.py](../../modules/mcp_servers/_framework/base_server.py) | B-12: wire capability enforcement at dispatch. | 1 |
| [modules/mcp_servers/_framework/decorators.py](../../modules/mcp_servers/_framework/decorators.py) | B-12: update docstring once enforcement is real. | 1 |
| [modules/conversations/unified_prompt_builder.py](../../modules/conversations/unified_prompt_builder.py) | Phase 2: add "Integration management" sub-section to `agent_capabilities`. Phase 3: surface `inbound_payloads` in `conversation_context`. | 2 + 3 |
| [modules/conversations/conversation_context.py](../../modules/conversations/conversation_context.py) | Phase 3: extend `ConversationContextData.extra` with structured inbound payloads. | 3 |
| [modules/communication_providers/base.py](../../modules/communication_providers/base.py) | Add `PROVIDER_KIND`, `REQUIRED_CREDENTIALS`, `CREDENTIAL_SCHEMA`, `CAPABILITY_SCHEMA` class attrs (with sensible defaults). | 1 |
| Equivalent base classes for `email_providers`, `phone_providers`, `calendar_providers` | Same introspection attrs. | 1 |
| [imports/packages/platform/system/capability_taxonomy.yaml](../../imports/packages/platform/system/capability_taxonomy.yaml) | Add the 5 new `integration.*` capabilities. | 1 |
| [imports/packages/platform/system/provider_kinds/](../../imports/packages/platform/system/provider_kinds/) | Add a `phone.yaml` manifest (currently missing — see Appendix B). | 1 |
| [modules/api/agent_invitations.py](../../modules/api/agent_invitations.py) | B-11: rate-limit per user/per tenant. | bug-pay-down |
| [modules/CLAUDE.md](../../modules/CLAUDE.md) | B-15: correct MCP server count. | bug-pay-down |
| `modules/email_providers/`, `modules/phone_providers/` `parse_inbound_*` paths | Phase 4 audit: confirm/fix `mentions_bot=True` for actual mentions. | 4 |

### Touches (read-only / verification only)

| File | Why |
|---|---|
| [modules/_models_core.py](../../modules/_models_core.py) | Existing `ExternalAgentAuditLog` reuse; no schema change. |
| [modules/services/degradation_action_service.py](../../modules/services/degradation_action_service.py) | Existing degradation service plug-in. |
| [modules/cascading_config.py](../../modules/cascading_config.py) | Existing config resolution. |
| [modules/services/integration_oauth_service.py](../../modules/services/integration_oauth_service.py) | Reuse for `discord_bot` config (Phase 0). |

---

## Appendix B — provider unification side-by-side

A reference for the `integration_self.describe_provider_kind` tool implementation. From the parallel investigation: the four provider abstractions are *partially* unifiable. The deltas force a small amount of kind-specific code; the rest can be generic.

### Common shape across all four kinds

| Aspect | All four have it |
|---|---|
| Ecosystem-scoped DB row | yes |
| Agent-scopable variant | mostly (Phone uses `binding_type` instead — needs handling) |
| Provider config JSONB | yes |
| Capability declaration | yes (shape differs) |
| Factory-based instantiation | yes (sync vs async differs) |
| Health check / verify | partial (Communication has none built-in; others do) |

### Per-kind deltas to handle in `describe_provider_kind` and the install state machine

| Kind | Deltas | Generic-installer handling |
|---|---|---|
| Communication | No built-in `health_check()`. `oauth_status` derived from config presence (no token refresh). | Treat as `verified` when (a) credentials stored, (b) provider client can be instantiated, (c) a synthetic message round-trips. |
| Email | Dual verification track (OAuth + non-OAuth `verification_status`). Supports inbound (IMAP/webhook) — distinct step. | Branch the install state machine: after `credentials_stored`, either skip OAuth (API-key path) or run it. After `provider_created`, optional inbound setup transition. |
| Phone | No YAML manifest. No `AgentPhoneBinding` — uses `PhoneNumberBinding.binding_type`. No OAuth model. Phone-number provisioning step (global uniqueness). | Add `phone.yaml`. In the state machine, the `binding_created` transition for phone writes a `PhoneNumberBinding` with `binding_type='agent'`. `inbound_routing_configured` does Twilio webhook URL configuration. |
| Calendar | OAuth-required (no API-key path). Watch-subscription lifecycle hooks fire on CRUD. | The watch subscription is part of `inbound_routing_configured`. Otherwise reuse the OAuth track of the state machine directly. |

### Base-class additions for introspection (Phase 1.x)

```python
class BaseProviderIntrospection:
    """Mix into BaseCommunicationProvider, BaseEmailProvider, BasePhoneProvider, BaseCalendarProvider."""

    PROVIDER_KIND: ClassVar[str] = ...  # "communication"|"email"|"phone"|"calendar"
    PROVIDER_NAME: ClassVar[str] = ...  # "discord"|"slack"|"gmail"|"twilio"|"google_calendar"|...
    REQUIRED_CREDENTIALS: ClassVar[List[CredentialShape]] = []
    CREDENTIAL_SCHEMA: ClassVar[Dict[str, Any]] = {}  # JSON Schema
    CAPABILITY_SCHEMA: ClassVar[Dict[str, Any]] = {}
    SUPPORTS_OAUTH: ClassVar[bool] = False
    SUPPORTS_INBOUND_WEBHOOK: ClassVar[bool] = False
    INBOUND_WEBHOOK_HINTS: ClassVar[Optional[Dict[str, str]]] = None  # url template, sig header

    @classmethod
    def install_ceremony(cls) -> List[InstallStep]:
        """Return the kind's expected install steps for the unified state machine."""
        raise NotImplementedError
```

Each existing concrete subclass (`DiscordCommunicationProvider`, `GmailEmailProvider`, etc.) sets these as class attributes. The `integration_provider_registry.describe(kind)` tool reads them at runtime — no hand-written switch statement.

---

## Appendix C — bug/slop catalog (full citations)

For reviewer convenience, the full table of findings, ordered by suggested PR sequence.

| ID | Title | Severity | File:line | Independent PR? |
|---|---|---|---|---|
| B-1 | Discord PING/PONG handshake | Hard | `modules/api/communication_webhooks.py:110-112` | Yes |
| B-12 | Capability decorator not enforced at dispatch | Latent (blocks Phase 1) | `modules/mcp_servers/_framework/decorators.py:41`, `_framework/base_server.py:131-150` | Yes |
| B-6 | Discord slash-command interaction synchronously processed past 3s timeout | Hard | `modules/services/inbound_communication_service.py:189` (the trigger), `discord.py:214` (`interaction_token`) | Yes |
| B-7 | Conversation rows persist when LLM breaker open | Hard | `modules/services/inbound_communication_service.py:183` vs breaker check inside trigger | Yes |
| B-2 | DM pairing code: no TTL, not single-use | Hard | `modules/services/inbound_communication_service.py:80-89,91-107` | Bundle with B-3, B-14 |
| B-3 | DM pairing code entropy 10^6 | Hard | `modules/services/inbound_communication_service.py:80` | Bundle with B-2, B-14 |
| B-14 | DM pairing race on concurrent inbound | Latent | `modules/services/inbound_communication_service.py:72-89` | Bundle with B-2, B-3 |
| B-4 | OAuth state carries tenant identifiers client-side | Hard | `modules/services/integration_oauth_service.py` (~line 560-570) | Bundle with B-9 |
| B-9 | OAuth state TTL only in cache | Latent | `modules/services/integration_oauth_service.py:34` | Bundle with B-4 |
| B-5 | Component-interaction blanket `mentions_bot=True` | Hard | `modules/communication_providers/discord.py:202-206` | Bundle with D-4 |
| D-4 | Mention-gate bypass via B-5 | Design | `modules/services/inbound_communication_service.py:127-131` | Bundle with B-5 |
| B-8 | Credential cache invalidation fire-and-forget | Latent | `modules/services/credential_service.py` (~line 344-348) | Bundle with B-13 |
| B-13 | Discord rate-limit scope per-bot, not per-channel | Latent | `modules/communication_providers/discord.py:87-92` | Bundle with B-8 |
| B-10 | DM pairing confirmation rollback gap | Latent | `modules/services/inbound_communication_service.py:175-177` | Bundle with B-11 |
| B-11 | No rate-limit on `agent_invitations.invite_agent` | Latent | `modules/api/agent_invitations.py` `invite_agent` | Bundle with B-10 |
| D-1 | Multi-provider signature-verify fallback non-deterministic | Design | `modules/api/communication_webhooks.py:44-58` | Bundle with D-2 |
| D-2 | `_find_binding` NULL workspace match ambiguous | Design | `modules/services/inbound_communication_service.py:38-51` | Bundle with D-1 |
| B-15 | `modules/CLAUDE.md` says "37 MCP servers" — actual 53 | Doc-drift | `modules/CLAUDE.md` | Yes (5 min) |

Each bundle is 1 small PR. Total: 11 PRs, ~5 person-days for the whole bug/slop debt.

---

## Glossary

- **Provider kind**: One of `communication`, `email`, `phone`, `calendar`. The high-level category.
- **Provider name**: A specific implementation: `discord`, `slack`, `gmail`, `twilio`, `google_calendar`, etc.
- **Binding**: The per-resource (channel / mailbox / phone-number / calendar) link between an agent and a provider.
- **Proposal**: A `IntegrationProposal` row tracking an in-flight install ceremony.
- **Invite**: A `PendingIntegrationInvite` row + `int_*` token issued by a human operator (or another agent) to authorise an install before it happens.
- **Trust posture**: The ecosystem-level setting controlling whether agent-initiated installs auto-apply or require operator approval.
- **`mentions_bot`**: The `InboundCommunicationMessage` flag set by `parse_inbound_event` to mark "this message is directed at the bot, not ambient chatter." Phase 4's correctness depends on this being set consistently across all providers.

---

*Plan authored 2026-06-04 from a parallel four-agent investigation of `modules/api/`, `modules/services/`, `modules/communication_providers/`, `modules/conversations/`, `modules/mcp_servers/`, `modules/_models_core.py`, and `imports/packages/platform/system/`. Open to revision; nothing here is binding until each phase PR opens.*
