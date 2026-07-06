# External Comms — Channel Convergence

Decision record for unifying the platform's external human-messaging channels.
Status: **decided; partially executed.**

## The problem

There are three parallel stacks for "an agent sends/receives messages with a
human on an external channel", each with its own provider model, binding table,
inbound dispatcher, and settings tab:

| | Stack | Provider model | Binding | Inbound dispatcher | Settings tab |
|---|---|---|---|---|---|
| Slack/Discord | `communication_providers/` | `CommunicationProvider` | `AgentCommunicationBinding` | `InboundCommunicationService` | Slack & Discord |
| Telegram/WhatsApp/RCS | `messaging_providers/` + `CommsProviderInstance` | `CommsProviderInstance` | `AgentMessagingBinding` | `InboundMessagingService` | Messaging |
| SMS + voice | `phone_providers/` | `PhoneProvider` | `PhoneNumberBinding` | (phone webhooks) | Phone & Voice |

`InboundCommunicationService` and `InboundMessagingService` are ~80% identical
(binding lookup → conversation upsert keyed on remote address → `execute_turn`
→ reply via the provider). The model comment on `AgentMessagingBinding`
(`_models_core.py`) explicitly says the messaging stack was *"an end-to-end
rebuild on the new infra"* — i.e. it was meant to supersede the communication
stack, but both still run in parallel. SMS lives in the phone stack, not with
the other async channels. New features (opt-out, circuit-breaker, modality)
must be implemented up to three times.

## Decision

**The `messaging_providers` + `CommsProviderInstance` + `AgentMessagingBinding`
+ `InboundMessagingService` stack is the one canonical home for *async*
messaging channels** — Telegram, WhatsApp, RCS, SMS, and (eventually) Slack and
Discord — behind one binding, one inbound dispatcher, one `send_message` MCP
tool, and one "Messaging" settings surface.

**Voice/phone-calls stay a separate stack** (`phone_providers`): they are
synchronous, session-based (call legs, hold, transfer, TTS/STT), and don't map
onto the async send/receive contract.

`CommsProviderInstance.channel` is already polymorphic (telegram/whatsapp/rcs/
sms/signal/imessage), so adding an async channel is a provider class + a catalog
entry — the stack already scales for new channels. The convergence work is
folding the *old* stacks in.

## Done

- **Modality alignment** — async inbound (Telegram/WhatsApp/Slack/Discord) now
  sets a `MESSAGING` modality so agents reply chat-style (brief, conversational)
  instead of web-app-style. SMS keeps its hard 160-char modality. See
  `modules/conversations/modality_prompts.py`, `InboundMessagingService`,
  `InboundCommunicationService`.
- **Settings IA** — the three tabs relabelled to what each actually is, with
  Messaging leading as the canonical home.

## Convergence backlog (incremental, test each with live creds + LLM)

1. **SMS → messaging.** Add `messaging_providers/twilio_sms.py` (mirror
   `twilio_whatsapp.py` without the `whatsapp:` prefix) + an `sms` catalog
   entry. Configure/send SMS through the Messaging tab; deprecate phone-SMS
   (keep phone for voice). Needs Twilio creds to verify a real send.
2. **Slack/Discord → messaging.** Reimplement them as `BaseMessagingProvider`s
   and retire `CommunicationProvider` + `InboundCommunicationService`. The hard
   part is credentials: communication uses ecosystem OAuth, messaging uses
   token secrets — the provider abstraction needs an OAuth-credential shape.
3. **Dedup the dispatcher.** Once Slack/Discord are messaging providers, fold
   `InboundCommunicationService` into `InboundMessagingService` (or a shared
   base). One conversation-upsert + reply path.
4. **One outbound send tool.** Today agents have `send_message` (messaging),
   `send_sms` (phone), and no MCP send for Slack/Discord (inbound-only, an
   asymmetry). Converge on a single `send_message(channel, to, body, ...)`.

Each step changes a currently-working path, so land them with the stack up and
an LLM available to verify agent behavior end-to-end — not blind.
