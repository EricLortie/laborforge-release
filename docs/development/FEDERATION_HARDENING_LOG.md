# Federation / multi-stack hardening log

Launch-prep hardening run against a **two-stack federated rig**: the primary
`dev` stack (cloud models) + a second `dev`-adjacent `fed` stack on local Ollama
(`lf instance up fed --federated`), registered as mutual trusted peers, plus
`dev → laborforge.io` outbound recognition.

This is one lane of the broader launch-prep effort (other lanes run in sibling
worktrees). Fixes land on branch **`claude/federation-hardening`** unless noted.

## Capability matrix

| Capability | Status | Notes |
|---|---|---|
| Multi-stack isolation (`lf instance`) | ✅ works | own project/network/volumes, offset ports; primary untouched |
| Peer recognition (mutual, signed card) | ✅ works | both `trusted`, Ed25519 card verified |
| `laborforge.io` outbound recognition | ✅ works, zero prod footprint | card fetch is anonymous/stateless on prod |
| Agent exposure → federation (producer) | ⚠️ works but runtime-only | `a2a_public_discovery` + `a2a_public_agent_ids` on the ecosystem; **not seeded**, lost on reseed |
| Agent discovery / cache (`refresh_peer_cache`) | ✅ works | `public_agent_count` + `PeerAgentCache` populate |
| Cross-stack A2A invocation / offload | ✅ works **after 3 fixes** | dev→fed summarizer runs on free Ollama, result returns |
| `federated_search` across peers | ✅ works **after 2 fixes** | cache auto-falls-back to live; bare-id → slug; PR #1127 |
| Federated content access (`ContentSearch`/`Read`) | ✅ works, access-controlled, read-audited | search unaudited; `ContentRead` body empty for chunk-stored docs |
| Resilience + security | ✅ **impersonation + open-invocation fixed** | header-spoof blocked; signed peers verified; replay-nonce; **invocation now gated by a configurable access policy** (anon/peer/trusted × public/peers/trusted/blocked) |

## Bugs found + fixed

1. **A2A inbound task creation crash** — `A2ATaskExecutor._create_task` built
   `Conversation(is_active=…, metadata=…)` against a drifted schema (`status`
   not `is_active`; `conversation_metadata` not `metadata`). *Every* inbound
   federated `SendMessage` that started a new task 500'd. → **fixed**
   (`fix(a2a): align inbound-task Conversation creation with current schema`,
   PR #1125 / on hardening branch).

2. **Federation invoker hits a dead endpoint** — `remote_client.invoke` POSTed a
   body-signed payload to `…/a2a/v1/skills/agent:{slug}/invoke`, a REST path
   that doesn't exist (the A2A server is JSON-RPC at `/a2a/v1/`), so every
   federated invocation 404'd; it also embedded caller identity in the body
   while the server reads `X-Federation-*` headers. → **fixed** (rewrote to
   JSON-RPC `SendMessage` + header attribution + task-history response parsing).

3. **local_ollama overlay leaks to cloud** — (a) `background_text_generation`
   was never in the override set, so ambient/utility turns hit the cloud
   background model (401 without credits); (b) `apply_to_agent` clears an
   agent's explicit model at creation, but later seed steps re-stamp a cloud
   model and nothing swept them. → **fixed** (route background at the local text
   model + post-seed `clear_agent_explicit_models()` sweep).

## Residual risks / follow-ups (launch-relevant)

- **Inbound A2A signature verification.** The JSON-RPC endpoint authenticates by
  unverified header (`X-Federation-Instance-ID`), not by signature — a spoofable
  attribution surface. The signing helpers (`sign/verify_federation_request`)
  exist but the body-signed flow they implement isn't wired into the JSON-RPC
  endpoint. **Recommend** wiring signature verification before exposing
  federation publicly.
- **A2A response artifact placeholder.** Completed tasks return an `artifacts`
  block of `"No response generated"` even when `history` holds the agent reply.
  The invoker now prefers `history`, but the server-side artifact should carry
  the real text.
- **Producer exposure is runtime-only.** Exposing an agent subset to federation
  is a live DB edit (`a2a_public_agent_ids`); not seeded, so it's lost on
  reseed. Make it a seed option / `lf` command if federated nodes are a
  supported topology.
- **Overlay fix verification.** The cloud-leak fix is committed but full
  verification needs a fresh local-Ollama seed (the live `fed` was data-patched
  to prove the path).
- **Lean-node cold-start blocks federation endpoints (~80s).** A minimal
  federated stack (`lf instance up --federated`) starts no phoenix container,
  but the api still exports OTLP traces to `phoenix:4317`; the gRPC exporter
  retries on every cold path, so the first `/a2a/v1/skills` (and similar) take
  ~80s — long enough that a *cold* peer exceeds the 5s live-search timeout.
  Fix: don't block on OTLP when phoenix is absent (disable / fully-async the
  exporter) for minimal nodes, or start phoenix with the instance.

## Round 2 — federated_search + security (branch `claude/federation-hardening-2`)

4. **`federated_search` went blind + un-slugged** — cache had no live fallback
   (silent-empty after the 1h TTL) and `extract_a2a_listings` left bare-id
   skills `slug=None`. → **fixed + merged** (PR #1127).

5. **🔴 Federation identity spoofing (launch-blocker)** — the A2A JSON-RPC
   endpoint trusted the `X-Federation-Instance-ID` header with no signature
   check. Instance ids are public (`/api/public/instance`), so any caller could
   set the header to a trusted peer's id and impersonate it. **Verified live:**
   spoofing laborforge.io's public id read 5 federated content rows off another
   stack. → **fixed**: inbound `_extract_caller_info` now honors a peer identity
   only with a valid Ed25519 `federation` signature; outbound `remote_client`
   signs. Re-verified: unsigned spoof → denied, signed peer → 5 rows.

6. **Signature verification never worked (latent)** — exposed by #5: keys/sigs
   are url-safe base64 but `verify_federation_request` used standard
   `base64.b64decode`, so every signed request failed to verify. → **fixed**
   (tolerant decode). Without it the inbound check rejects *all* legit peers.

7. **Replay window** — signed requests were timestamp-fresh (5 min) but had no
   nonce, so a captured signed request could be replayed within the window
   (re-invoke / re-read without the private key). → **fixed**: single-use nonce
   in the signed block + receiver-side seen-nonce cache (Redis, TTL = freshness
   window). **Verified live:** same signed body twice → first OK, replay denied.

8. **Anonymous / untrusted callers could invoke any exposed agent** — A2A
   `SendMessage` ran the resolved agent with no access gate (only rate limits),
   and the gate it *did* have keyed on a *verified* `instance_id`, so an
   anonymous/unsigned caller fell through as "not federated" and skipped even
   that. **Verified live:** an unsigned `SendMessage` to a system `summarizer`
   ran it to completion. → **fixed**: a configurable federation-invocation
   access policy now gates every external A2A invocation — the federation
   analog of public chat. A caller's trust tier (anonymous / verified peer /
   trusted peer) is checked against the agent's resolved policy mode
   (`public` / `peers` / `trusted` / `blocked`). The mode resolves through
   cascading config (agent.settings → ecosystem → admin) and falls back to a
   default *derived from the agent's already-seeded access_level / chat_policy*,
   so a public+open agent is anonymously invocable while a private /
   chat-disabled one is not — per-agent variety with zero config. Operators
   override at any level; an ecosystem package can declare a top-level
   `federation_invocation_access:` block (lifted into settings like
   `donated_keys`). **Re-verified live:** anonymous → `summarizer` now
   `rejected` ("policy 'trusted' does not permit a 'anonymous' caller"); signed
   trusted peer → admitted + ran; flipping the agent to `public` admitted the
   anonymous caller again. (`modules/federation/invocation_policy.py` +
   `a2a/task_executor.py` gate + `yaml_seeder.py` package lift.)

9. **Anonymous invocation wasn't IP-rate-limited** — a caller admitted under a
   `public` policy ran the agent, but the per-agent rate limiter keyed only on
   the federated peer's `instance_id` (null for anonymous), so anonymous callers
   bypassed it; only the coarse endpoint-layer limit (30 req/min/IP across all
   methods) applied. → **fixed** the *connected* way: the shared
   `check_per_agent_rate_limit` is now identity-aware — keyed on `instance_id`
   for federated peers, on the caller IP for anonymous callers (the per-agent
   analog of public chat's anonymous IP limit) — and both A2A entry points
   (`_create_task` + streaming) call it for *every* external caller, not just
   federated ones. Limits live in the same `FederationConfig.inbound_settings.a2a`
   block (new `anonymous` tier, default 20/hr · 200/day per IP, operator-
   disablable) and `federation_settings.yaml` declares both tiers. **Verified
   live:** anonymous → `public` `summarizer` with the IP limit set to 0 →
   `rejected` "rate limit exceeded" (keyed on caller IP, no LLM run); helper unit-
   checked against real Redis (config-read, threshold, federated tier, no-ip,
   disabled).

### Still open (security)
- **`ContentSearch` is unaudited** (only `ContentRead` is) — capability-matrix
  follow-up, not a gate.
