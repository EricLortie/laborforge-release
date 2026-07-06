# Voice Session Rate Limits & Minute Budgets

Voice is the platform's most directly monetizable abuse surface: every
wall-clock minute of a session burns paid STT + TTS. This document is the
operator reference for the limits spine added for the limited-public-voice
launch (`modules/voice/voice_limits.py`).

## Where limits live

Under `voice_config.limits` in ecosystem settings, resolved through the
cascading config (ecosystem → admin ecosystem → defaults). The hardcoded
voice defaults carry **no** `limits` block, so its presence is always an
operator decision.

```yaml
voice_config:
  enabled: true
  limits:
    # Top-level values apply to both tiers unless a tier overrides them.
    session_max_seconds: <int>        # hard close per session
    per_ip_concurrent: <int>          # concurrent sessions per client IP
    ecosystem_daily_minutes: <int>    # wall-clock minutes per UTC day, all voice in this ecosystem
    platform_daily_minutes: <int>     # ONLY honored on the admin ecosystem (platform-wide backstop)
    anonymous:
      enabled: true                   # THE public-voice switch
      session_max_seconds: <int>
      per_ip_concurrent: <int>
      sessions_per_hour_per_ip: <int>
    authenticated:
      session_max_seconds: <int>
      sessions_per_hour: <int>
```

There are **no numeric defaults in code** (repo rule). Values are operator
decisions; the launch proposal with cost math lives in the PR that introduced
this spine.

## Semantics

| Situation | Behavior |
|---|---|
| Anonymous session, `limits` absent | **Refused** (WS close 4403) — fail-closed |
| Anonymous session, any required cap missing | **Refused** (4403); the missing knob names are logged (`[VOICE_LIMITS]`) |
| Anonymous session, fully configured | Admitted; all caps enforced |
| Authenticated, `limits` absent | Legacy behavior: per-agent `chat_rate_limits` hourly window only |
| Authenticated, `limits` present | Caps enforced (absent knobs inactive) |
| Redis down, production | New guarded sessions **refused** (4503) — same posture as `modules/auth/rate_limiter.py` |
| Redis down, local dev | In-process counters (single worker), loud warning |

Required caps for anonymous admission: `anonymous.enabled: true`,
`session_max_seconds`, `per_ip_concurrent`, `sessions_per_hour_per_ip`,
`ecosystem_daily_minutes`, and `platform_daily_minutes` configured on the
admin ecosystem. All six, or the surface stays closed.

`platform_daily_minutes` is read **only** from the admin ecosystem's
`voice_config.limits` — a tenant setting it has no effect.

## Enforcement points

- **Connect-time admission** — `VoiceSessionGuard.admit()` in both voice
  WebSockets (`/api/voice/ws/{conversation_id}` sidecar pipeline,
  `/api/voice/realtime/{conversation_id}` realtime providers): hourly window
  (existing `PublicInteractionLimit` mechanism), per-IP concurrency
  (Redis `INCR`, TTL self-healing), daily budgets already exhausted → refuse.
- **In-session metering** — a per-session loop (15s tick) accumulates
  wall-clock minutes into the day counters and closes the socket (4429) when
  the session cap or a budget trips mid-session. Worst-case overshoot is one
  tick.
- **Edge** — nginx `limit_conn voice_conn` on `/api/voice/ws/` caps raw
  concurrent sockets per IP before they reach the api (a loose flood
  backstop, not the policy knob).
- **WS close codes** — 4403 policy/fail-closed, 4429 cap or budget reached,
  4503 limiter backend unavailable.

Client IP comes from the first `X-Forwarded-For` hop set by the web nginx
(socket peer is always the proxy). Per-IP caps are friction, not identity —
the authoritative money backstops are the ecosystem and platform daily minute
budgets, which no IP rotation can stretch.

## Observability

- Every session (both transports) writes a `VoiceSession` row
  (`session_metadata.transport` = `websocket` | `realtime`), so browser voice
  appears in `VoiceMetricsCollector` and the status surfaces.
- `GET /api/admin/analytics/ecosystem/{id}/voice-protection` (superuser)
  returns resolved tiers, today's ecosystem/platform minute usage vs budget,
  active session count, counter backend, and voice circuit-breaker states.
- Redis keys (UTC day buckets, ~50h TTL):
  `voice:limits:conc:{ecosystem_id}:{ip}`,
  `voice:limits:min:eco:{ecosystem_id}:{YYYYMMDD}`,
  `voice:limits:min:platform:{YYYYMMDD}`.

## Cost model (why minutes, not dollars)

Voice spend is linear in wall-clock minutes; minutes are also what operators
can sanity-check against session counts. June 2026 list prices (sources in
the introducing PR): Deepgram Nova-3 streaming STT $0.0048/min; Deepgram
Aura-2 TTS $0.030/1k chars; ElevenLabs API TTS $0.05–0.10/1k chars. At ~800
spoken chars/min, a fully-utilized wall-clock minute costs **$0.014–0.085**
depending on the TTS stack — so a platform budget of N minutes/day bounds
worst-case daily voice spend at roughly `N × $0.09` (pessimistic) without any
per-tenant cooperation.

## Launch checklist

1. Decide the TTS stack (ElevenLabs vs Deepgram Aura — affects $/min ~3x).
2. Set `voice_config.limits` on the admin ecosystem (platform backstop +
   default tiers every ecosystem inherits) in the prod_launch seed.
3. Tenant ecosystems that want public voice add their own `limits` block with
   `anonymous.enabled: true`; everyone else stays closed by default.
4. Verify with the no-LLM voice smoke suite + the admin voice-protection
   endpoint before adding provider credit.
