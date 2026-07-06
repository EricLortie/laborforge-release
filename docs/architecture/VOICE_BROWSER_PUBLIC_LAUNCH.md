# Browser Voice Chat — Production Enablement

Scope: the **voice sidecar pipeline** (browser ⇄ API WebSocket ⇄ `voice`
sidecar ⇄ Deepgram STT / TTS provider). This is the launch surface for
limited public voice. LiveKit/SIP multiparty + phone answering is explicitly
out of scope here — see the follow-up assessment at the bottom.

## Pipeline (what runs where)

```
Browser (16kHz PCM over WS)
  → web nginx  /api/voice/ws/{conversation_id}   (3600s WS timeouts)
  → api        modules/api/voice_websocket.py    (auth, VAD, agent turn)
  → voice:8088 modules/voice_sidecar/app.py      (/stt, /tts/stream; JWT-authed)
  → providers  Deepgram (STT), ElevenLabs / Deepgram Aura (TTS)
```

Credentials never live in the sidecar: it presents its short-lived JWT
(`VOICE_SIDECAR_JWT_SECRET` trust domain) to
`/api/internal/voice/provider-key`, which returns the per-ecosystem key from
`ecosystem_secrets` (seeded from `config/api_keys.yaml`, runtime mutations via
`UnifiedCredentialService`).

## Enabling in production

The `voice` service in `docker/docker-compose.yml` is gated behind the
`voice` compose profile. Activate it **persistently** on the VM:

1. In `/opt/laborforge/docker/.env`, set:

   ```bash
   COMPOSE_PROFILES=voice
   ```

   Compose reads the env file from the project directory (`docker/`), so the
   profile applies to every `docker compose -f docker/docker-compose.yml up -d`
   — manual runs, `ops-runner` `git_deploy`, and
   `scripts/deploy/gcp/deploy.sh` alike. No `--profile` flags to remember.
   If other profiles are active, comma-separate (`voice,ops_ui`).

2. `VOICE_SIDECAR_JWT_SECRET` defaults to `INTERNAL_SERVICE_JWT_SECRET`
   (same trust domain) — nothing extra to set unless you want a distinct
   secret.

3. The api/worker containers already carry
   `VOICE_SIDECAR_URL=http://voice:8088`; they tolerate the sidecar being
   absent (circuit breaker), so the profile can be flipped on/off without
   touching the rest of the stack.

4. Bring it up: `docker compose -f docker/docker-compose.yml up -d`.
   The service healthcheck polls `GET /health`; `docker compose ps` should
   show `voice` healthy within ~10s of start.

Why it stays a profile rather than always-on: the sidecar is only useful with
voice-provider keys seeded, costs RAM on small VMs, and deployments without
voice should not run (or build) it. `COMPOSE_PROFILES` in `docker/.env` gives
the same "on every deploy" persistence an unconditional service would have.

### Per-ecosystem switch

Compose gets the container running; **tenants opt in via config**. Voice is
resolved through cascading config (`voice_config` in ecosystem settings,
falling back to the admin ecosystem): an ecosystem with
`voice_config.enabled: false` rejects voice sessions regardless of the
sidecar being up. Public/anonymous access is additionally gated by the agent
access policy and the voice rate-limit config (see
`docs/architecture/VOICE_RATE_LIMITS.md` once the limits PR lands).

## Verification

- No-LLM smoke: the voice suite checks sidecar `/health` reachability and the
  auth contract without spending provider credit (see
  `tests/smoke_test_voice_sidecar.py` once merged; catalogued in
  `.claude/skills/laborforge-smoke-test/SKILL.md`).
- Compose syntax: `docker compose -f docker/docker-compose.yml config` with a
  dummy env file validates interpolation incl. the profile block.

## Follow-up assessment: LiveKit + SIP (multiparty + phone answering)

Out of scope for this launch; what the follow-up actually needs, in
dependency order:

1. **Prod compose services.** Dev runs `livekit` + `livekit-agents`; prod
   compose has neither. Porting them is the easy part (service blocks exist
   in `docker-compose.dev.yml`); the hard part is media transport (next).
2. **WebRTC media path through GCP.** The prod VM is reachable only via the
   HTTP(S) load balancer, and the firewall is SSH+LB-only. WebRTC media is
   UDP and does not traverse the L7 LB. Options, in rough order of
   preference: LiveKit Cloud (no self-hosted media plane at all),
   TURN-over-TLS:443 on a dedicated static IP, or opening a UDP port range
   on the VM (conflicts with the current locked-down firewall posture).
   This is an infra decision before it is a code decision.
3. **SIP ingress for phone answering.** Either LiveKit SIP participants
   (needs the SIP service + a trunk provider) or Twilio Media Streams — the
   web nginx already carries a long-lived `/api/phone/stream/` WS location
   for the Twilio path, which makes Twilio the shortest path to "Buddy
   answers a phone number" (eric ecosystem) without touching the firewall.
4. **Number procurement + routing.** DID for Buddy, mapped to ecosystem/agent
   (the `EXTERNAL_COMMS_PHASE1_MESSAGING_AND_INBOUND_VOICE.md` plan covers
   the agent-facing tooling: answer, transfer, escalate, post-call summary).
5. **Session/budget reuse.** `VoiceSession` rows and the voice rate-limit /
   minute-budget spine added for browser voice apply as-is to LiveKit/SIP
   sessions — budget enforcement should be wired into room creation
   (`modules/livekit/room_manager.py` already writes `VoiceSession`).

Rough sizing: Twilio-first phone answering is days (config + tooling);
self-hosted LiveKit WebRTC in prod is a real infra project (firewall, TURN,
static IP) and should follow, not precede, the browser-voice launch.
