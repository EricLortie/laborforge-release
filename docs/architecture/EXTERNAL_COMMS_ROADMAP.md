# External Communications Rollout Roadmap

**Status**: DRAFT — planning complete, no code yet
**Created**: 2026-04-25
**Owner**: TBD
**Related docs**: see [Index](#related-docs) below

## TL;DR

LaborForge has a solid foundation (email, SMS, outbound voice, Google Calendar, Slack) but is missing two whole categories of comms that are table-stakes for an agent platform in 2026:

1. **Universal messaging platforms** — WhatsApp, Telegram, Signal, RCS, iMessage for Business. WhatsApp alone is 2B+ users; in most non-US markets it IS the comms layer.
2. **Inbound voice / AI call-center** — agents that *answer* calls, hold real conversations, transfer/escalate, post-call summarize. The infra is half-built (LiveKit + ElevenLabs ConvAI + OpenAI Realtime + Deepgram) but no agent-facing tooling.

This roadmap rolls out everything from those two categories plus the supporting reliability infrastructure, public social platforms, and niche channels (push, fax, file-share). It follows the existing `Base*Provider` factory pattern, treats functionality as generalized and providers as tenant-configurable pathways, and enforces "seeding → validation → live" discipline so nothing ships half-implemented.

## Architectural commitments

These principles apply to every phase. Don't violate them. See [`EXTERNAL_COMMS_ARCHITECTURE.md`](EXTERNAL_COMMS_ARCHITECTURE.md) for the long form.

1. **Functionality is generalized; providers are tenant-configurable pathways.** The agent calls `send_message(channel, body)`; the platform routes to whichever provider the tenant has configured. The same MCP tool surface works whether the tenant uses Twilio Conversations or Meta WA Cloud API for WhatsApp.
2. **Multi-provider per tenant is the default.** Tenants will commonly want multiple providers per channel — Sendgrid for transactional + Mailgun for bulk; Mastodon + Bluesky + X for social fan-out; APNs + FCM + Web Push for cross-device push. Routing supports primary+fallback, purpose-routed, and fan-out patterns.
3. **Follow the existing `Base*Provider` paradigm.** `modules/email_providers/`, `modules/phone_providers/`, `modules/calendar_providers/`, `modules/communication_providers/` are the templates. New channels plug into the same shape — base class, factory, per-tenant config, health-check method.
4. **No new "messaging fabric" abstraction layer.** Don't put Kafka or RabbitMQ in front of the providers. The factory + base class is enough.
5. **Definition of Done is non-negotiable.** A provider is either solid all the way from YAML seed through credential validation through end-to-end smoke test, OR its YAML carries `status: incomplete` with a `missing:` list. The seeder reads that and emits a clear log line. Agents calling the generic tool see the provider absent from routing — never silent failure.
6. **Reuse existing systems.** `modules/providers/llm_guardrails.py`, `modules/monitoring/event_bus.py`, `modules/services/degradation_states.py` are the templates for cost guards, telemetry, circuit breakers respectively. Don't reinvent.
7. **Provider plurality and federation support.** ActivityPub, Signal, CalDAV, self-hosted SMTP — wherever there's a viable alternative provider or federated protocol for the same capability, we ship it as a first-class provider alongside the SaaS options. The platform is neutral about which provider a tenant prefers; this commitment ensures tenants have the choice (avoiding lock-in, supporting jurisdictions where particular SaaS providers aren't available, and letting tenants whose own brand calls for federated/sovereign options express that through their package config).

## Phased rollout

Each phase has its own document with detailed scope, library choices, integration points, definition-of-done per provider, and effort estimate.

| Phase | Focus | Effort | Doc |
|---|---|---|---|
| **0** | Plumbing — DLQ, circuit breakers, multi-provider routing, validation framework | ~7 days | [`EXTERNAL_COMMS_PHASE0_PLUMBING.md`](EXTERNAL_COMMS_PHASE0_PLUMBING.md) |
| **1** | Universal messaging (WhatsApp/Telegram/Signal/RCS/iMessage) + inbound-voice AI call-center | ~14-18 days | [`EXTERNAL_COMMS_PHASE1_MESSAGING_AND_INBOUND_VOICE.md`](EXTERNAL_COMMS_PHASE1_MESSAGING_AND_INBOUND_VOICE.md) |
| **2** | High-leverage quick wins: HTTP egress, ActivityPub agent tooling, Outlook calendar, email attachments | ~5-7 days | [`EXTERNAL_COMMS_PHASE2_HIGH_LEVERAGE.md`](EXTERNAL_COMMS_PHASE2_HIGH_LEVERAGE.md) |
| **3** | Chat parity: Discord, Teams, CalDAV | ~5-7 days | [`EXTERNAL_COMMS_PHASE3_CHAT_PARITY.md`](EXTERNAL_COMMS_PHASE3_CHAT_PARITY.md) |
| **4** | Public social fan-out: Bluesky, Mastodon-direct, X, LinkedIn, Threads | ~14-18 days | [`EXTERNAL_COMMS_PHASE4_PUBLIC_SOCIAL.md`](EXTERNAL_COMMS_PHASE4_PUBLIC_SOCIAL.md) |
| **5** | Push (APNs/FCM/Web Push) + fax + signed-URL file share | ~7-10 days | [`EXTERNAL_COMMS_PHASE5_PUSH_NICHE.md`](EXTERNAL_COMMS_PHASE5_PUSH_NICHE.md) |
| | **Total focused effort** | **~52-67 days** | |

Phases 2, 3, 5 can run in parallel after Phase 1 if multiple contributors are available. Phase 4 should be sequential because each social platform's API has its own quirks (rate limits, partner approvals, content moderation hooks) worth getting right one at a time.

## Critical lead-time items — start NOW, before code

These have multi-week external lead times that block engineering. Begin the paperwork before Phase 0 even starts.

| Item | Lead time | Phase blocked |
|---|---|---|
| **WhatsApp Business API approval** (Meta or Twilio) | 1-2 weeks | Phase 1 |
| **iMessage for Business** (Apple BCSP partner approval) | 4-8 weeks | Phase 1 |
| **X / Twitter API tier** (commercial tier required for posting) | 1-2 weeks | Phase 4 |
| **LinkedIn Marketing Developer Platform** (partner approval for posting) | 2-4 weeks | Phase 4 |
| **Inbound phone number procurement** (DID, toll-free, country-specific) | 1 day to 2 weeks depending on country | Phase 1 inbound voice |
| **TCPA / GDPR / sector compliance review** for outbound calling | Variable | Phase 1 if outbound campaigns are in scope |

## Anchor tenant

Recommendation: **pick one anchor tenant for Phase 1 piloting before Phase 0 ships**. The lead-time items above mean WhatsApp / iMessage / phone numbers should be in motion by week 1 even though the engineering doesn't start until week 2-3.

## Definition of "done" for the rollout

The rollout is complete when:

1. **All channels in the table above** ship at `status: complete` — no `incomplete` markers.
2. **Per-tenant routing config** is documented for every channel, with sensible defaults that work out of the box.
3. **Reliability infra** (DLQ, circuit breakers, anomaly detection) is wired across every channel.
4. **End-to-end smoke tests** for every provider in `tests/smoke_test_comms_*.py`.
5. **Seeder** registers every provider, refuses to enable any that fail health-check, and emits clear `[COMMS] provider <name> incomplete: missing X, Y` log lines for any partial provider.
6. **Agent-facing MCP tools** are documented in `docs/architecture/AGENT_TOOL_REFERENCE.md` (or wherever the canonical tool catalog lives).
7. **A real agent in a real ecosystem can use every channel** end-to-end: send + receive + handle inbound, with cost guards, rate limits, and DLQ working.

## Status of audit baseline

What's there today, channel by channel, is captured in [`EXTERNAL_COMMS_AUDIT.md`](EXTERNAL_COMMS_AUDIT.md). Read that doc first if you're picking up this work cold — it's the snapshot from before any of this rollout begins.

## Out of scope (for this rollout)

These were considered and deliberately excluded:

- **Federated identity-per-agent** — each LaborForge agent getting its own ActivityPub actor. Bigger project than the comms surface; expose the platform's actor for now.
- **End-to-end encrypted messaging beyond Signal** — Matrix, XMPP. Defer until requested.
- **SaaS contact-center integration** (Genesys, NICE, Five9) — better to BE the contact center than integrate one. Phase 1 inbound voice replaces this.
- **Voice cloning per agent** — already partially built in `modules/voice/`, but the comms-rollout scope treats it as an internal capability of the voice channel, not a separate channel.
- **Old-school chat protocols** (IRC, ICQ, AIM). Skip.

## Related docs

| Doc | Purpose |
|---|---|
| [`EXTERNAL_COMMS_ARCHITECTURE.md`](EXTERNAL_COMMS_ARCHITECTURE.md) | The architecture / principles in detail. Provider abstraction, routing model, multi-provider config schema. |
| [`EXTERNAL_COMMS_AUDIT.md`](EXTERNAL_COMMS_AUDIT.md) | Baseline audit — what's there today, channel by channel. |
| [`EXTERNAL_COMMS_PRODUCTION_HARDENING.md`](EXTERNAL_COMMS_PRODUCTION_HARDENING.md) | Open backlog of hardening items. **Review the P0 list before any external customer launch.** |
| [`EXTERNAL_COMMS_DEFERRED_OPS.md`](EXTERNAL_COMMS_DEFERRED_OPS.md) | Operator checklist — re-seed / rebuild / verify steps that need to run when convenient. |
| [`EXTERNAL_COMMS_HANDOFF_2026-04-26.md`](EXTERNAL_COMMS_HANDOFF_2026-04-26.md) | Session-handoff snapshot from 2026-04-26 — in-flight PRs, what's next, gotchas, ActivityPub exploration notes. |
| [`EXTERNAL_COMMS_PHASE0_PLUMBING.md`](EXTERNAL_COMMS_PHASE0_PLUMBING.md) | Phase 0 — reliability infra (DLQ, circuit breakers, validation framework). |
| [`EXTERNAL_COMMS_PHASE1_MESSAGING_AND_INBOUND_VOICE.md`](EXTERNAL_COMMS_PHASE1_MESSAGING_AND_INBOUND_VOICE.md) | Phase 1 — universal messaging + AI call-center. |
| [`EXTERNAL_COMMS_PHASE2_HIGH_LEVERAGE.md`](EXTERNAL_COMMS_PHASE2_HIGH_LEVERAGE.md) | Phase 2 — HTTP egress, ActivityPub agent tools, Outlook calendar, email attachments. |
| [`EXTERNAL_COMMS_PHASE3_CHAT_PARITY.md`](EXTERNAL_COMMS_PHASE3_CHAT_PARITY.md) | Phase 3 — Discord, Teams, CalDAV. |
| [`EXTERNAL_COMMS_PHASE4_PUBLIC_SOCIAL.md`](EXTERNAL_COMMS_PHASE4_PUBLIC_SOCIAL.md) | Phase 4 — Bluesky, Mastodon-direct, X, LinkedIn, Threads. |
| [`EXTERNAL_COMMS_PHASE5_PUSH_NICHE.md`](EXTERNAL_COMMS_PHASE5_PUSH_NICHE.md) | Phase 5 — push notifications, fax, signed-URL file share. |
