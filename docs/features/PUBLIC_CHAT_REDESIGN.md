# Public agent chat — redesign plan

The public agent chat (`/discover/agents/:slug` → `PublicChatPage` + the
`game-chat/*` components) is the surface an anonymous visitor uses to talk to an
agent. Today it reads as "a sloppy mess of toggles and buttons." This is the
plan to rebuild it as **a clean foyer that leads into focused, distinct rooms** —
and, just as importantly, to **surface the rich capabilities that are already
built but have never been seen** (curator-emitted components, a real audio
visual).

## Guiding principle — capability-gate everything

Every rich surface is built to **work properly when the backbone is healthy**,
and is **gated cleanly (parent- or component-level) when it can't function** —
no fake/placeholder data, no broken empty states. This is the same fail-closed
pattern used for the landing voice bubbles: show the real thing when it works,
hide it when it doesn't.

## Diagnosis — why it's a mess

- **Top is all chrome:** four stacked bars before any content (global art banner
  → `PLATFORM DEGRADED` → chat header → "AI backend unavailable").
- **Cryptic header cluster:** `refresh · 50/50 · 1% · Active · SIGN IN` — the
  `50/50` is the guest rate limit, `1%` is context-window usage, `Active` is
  session status; all unlabeled, all crammed at the right edge.
- **The launchpad fights the composer:** the "How do you want to work with X?"
  mode tiles render *at the same time* as a fully-loaded composer (`+`, `PTT ▾`,
  mic, gear, send, two counters). Two ways to start, both on screen.
- **Picking a mode doesn't take you anywhere** — selecting "Voice" overlays a raw
  cyan visualizer panel beside the still-present launchpad (see audio findings).
- **Duplication + over-engineering:** the mode selector renders in *both* the
  header and the composer; voice has three overlapping state machines and a
  six-toggle settings panel; banners stack with no priority.
- **Mainstream-chatwrapper controls:** tiny send arrow, small icon buttons — the
  opposite of the chunky, distinct feel we want.

## Built-but-never-seen — the capabilities to resurface

A deep dive (frontend + backend) found these are **fully built and wired**; they
never appear because the *data* never arrives, not because the UI is missing.

### Curator-emitted context components — BUILT + WIRED, gated on the backbone
- **21+ artifact types** with renderers: `frontend/src/types/artifacts.ts`,
  `components/artifacts/ArtifactRenderer.tsx`, `components/contextual-artifacts/*`,
  `game-chat/GameCuratorPanel.tsx`, `GameArtifactCard.tsx`. Types include
  `definition`, `content_link`, `reference`, `keyword_match`, `related_topic`,
  entity cards (`agent`, `ecosystem`, `task`, `workflow`, `memory`, `summary`),
  `quick_action`, `approval_request`, `custom_field_form`, `table`, `chart`,
  `code`, `image`.
- **Backend pipeline:** `modules/curator/{enqueue,task_runner}.py`,
  `services/contextual_artifacts_service.py` → persisted to `Message.artifacts`
  → serialized in `api/conversations.py` `_build_message_response_dtos` →
  hydrated in `game-chat/useGameChat.ts` → rendered in `GameCuratorPanel`. The
  panel is **already enabled for public** (`PublicChatPage.tsx` `showCuratorPanel={true}`),
  rendering only when `curatorArtifacts.length > 0`.
- **A curator agent ships in the seed** (`imports/packages/agents/curator/`); the
  service resolves it ecosystem-scoped, falling back to the admin system agent.
- **Why never seen:** the curator is LLM-based, and prod's LLM backbone has been
  chronically degraded → the curator never runs; the non-LLM `_fallback_search`
  uses vector search (embeddings), also degraded → empty. So the rail has always
  been empty. It will populate when the backbone is healthy.

### A varied audio visual — eight of them exist, never surfaced
- **8 audio-reactive visualizers** under `components/visualizer/*` — `bars`,
  `waveform`, `orb`, `radial`, `neural`, `spectrum`, `particles`, `blocks` — plus
  **6 style presets** (`neon`, `cyberpunk`, `minimal`, `fire`, `ice`, `matrix`)
  via `game-chat/GameAudioVisualizer.tsx`, plus `chat-bubble/AudioRing.tsx`.
- Driven by FFT/RMS/bass data (`useAudioAnalyzer`, `useLiveKitAudioAnalysis`)
  from the agent's TTS playback element and/or mic input.
- **Why never seen:** the type is hardcoded to `bars`/`orb` (no variety, no
  picker); visuals only animate when real audio flows (rare — voice usually
  isn't live); the default mode is text, so they're hidden; and the empty
  fallback is an idle orb wrapped in a cyan glow box-shadow — that's the
  "cyan rectangle" seen when clicking Voice on a degraded backend
  (`game-chat/GameAvatarLayout.tsx` orb fallback).

### Other built-but-hidden gems (surface where public-appropriate)
- **Live tool-execution cards** (`GameToolExecutionCard`) — pending → running →
  result with input/output; today hidden behind a click in the authed workspace.
- **Per-agent operating modes / personas** (`OperatingModeSelector`) — buried.
- **Reasoning "show-your-work" display** — model-dependent, click-to-view.
- **Slash-command palette + quick actions** — full per-agent catalog (auth-gated).
- **Message actions** — copy/link (public), regenerate/edit/feedback (auth).
- **Approval-request cards** (`GameApprovalCard`) — trust-critical, ecosystem-driven.
- Stubs/parked (not v1): video conversation modal, a live "watch the agent work"
  viewport (activity/trace streams exist but aren't tapped into chat).

## Architecture — foyer → focused rooms

1. **Foyer** (the entry): a clean, characterful chooser — big mode tiles
   (Chat / Voice / Image / Memory), each its own accent, one line each. No
   composer or controls underneath. A quiet "or just start typing" affordance.
   Agents with a single modality skip the foyer and land in that room. Switching
   rooms keeps the same conversation.
2. **Chat room:** a clean thread + one big Send; attachments fold into `+`. Tool
   executions, reasoning, and message actions surface inline where allowed.
3. **Voice room:** the **varied audio visualizer** as the centerpiece — alive
   even when idle, reactive to the agent's TTS + the visitor's mic when live; the
   8 types / 6 styles reachable, with a **per-agent default style** so each
   agent's voice room *feels* distinct. PTT-vs-hands-free config lives here. Gated
   on voice availability (no cyan rectangle).
4. **Context rail:** the curator surface as a first-class rail (not a hidden
   collapsible panel), rendering real curator-emitted artifacts. Gated off
   entirely when the curator can't run.
5. **Header in zones:** `← · agent identity` left; `legible session status +
   Sign in` right (the cryptic chips become one clear status). One canonical mode
   switch (header), not duplicated in the composer.
6. **One banner at a time**, priority-ranked + collapsible — not four stacked.
7. **Distinct vibes** via GameTheme `--game-*` accents per room.

## Slice plan (merge-as-we-go)

1. **Foyer + header + banners** — standalone foyer, header zones + legible
   status, one-banner priority. Highest-visibility, lowest-risk.
2. **Chat room** — clean thread, one big Send, folded controls; surface
   tool-execution + reasoning + message actions (public-appropriate).
3. **Voice room + audio centerpiece** — varied visualizer, per-agent style,
   always-alive idle, real-audio-driven; kill the cyan rectangle; gate on voice.
4. **Context rail** — first-class curator surface; gate cleanly when non-functional.

Capability-gating is woven through every slice.

## Preserve (do not regress)

All chat modes + voice backends (websocket / livekit), auth + rate-limit gating
(soft warning vs hard block), degraded vs disabled states, attachments + vision
gate, slash commands + @mentions, session-ended + inline error recovery, audit
banner/chip, tool/artifact display, token/context counters, shared transcript
viewer.

## Backend dependencies & verification

- The **curator rail** and **live voice/audio** both need the LLM backbone (and,
  for the curator fallback, embeddings). On today's degraded prod they stay
  gated-off — which is the intended behavior. They light up when the backbone is
  healthy. The audio visualizer's *idle* state is made to look good without live
  audio so the voice room is never empty-looking.
- Verify via the worktree dev server proxied to prod
  (`VITE_API_TARGET=https://laborforge.io`). Gating (functional → shown,
  degraded → hidden) is verifiable now; populated curator/voice states need the
  backbone up (or a local fixture).
- Keep the frontend typecheck budget green; reuse GameTheme primitives, no
  bespoke one-offs.
