# Multiprovider Agent Voice — per-agent voices across cloud + local

**Status:** In progress (builds on [LOCAL_VOICE_PROVIDER.md](LOCAL_VOICE_PROVIDER.md), PR #1423)
**Related:** `modules/agents/voice_resolution.py`, `modules/livekit/agent_worker.py`,
`modules/services/voice_service.py`, `modules/local_models_overlay.py`,
`scripts/setup_local_voice.py`

## Purpose

Agents are seeded with **ElevenLabs** voices (`settings.voice.voice_id`). Users
pick those voices in the agent editor. The moment the platform runs on the
**local** voice path (LocalAI Piper, see [LOCAL_VOICE_PROVIDER.md](LOCAL_VOICE_PROVIDER.md))
that selection is lost: the overlay sets **one** Piper model ecosystem-wide, so
every agent sounds identical and the per-agent `voice_id` is meaningless to Piper.

This makes agent voice a **proper multiprovider capability**: each agent carries a
voice identity **per provider**, and whichever TTS provider is live (ElevenLabs in
prod/cloud, Piper in local) resolves to that agent's voice for *that* provider —
the same way text runs on a chosen LLM provider and images on a chosen image
provider. The editor picks voices the same way for every provider.

## The one thing that was wrong

A Piper voice **is a LocalAI model** (`vits-piper-en_GB-alan-medium`,
`vits-piper-en_US-amy-medium`, …) — the model *is* the voice. So a per-agent local
voice is a per-agent **model**, not a `voice` parameter. ElevenLabs is the opposite:
one model (`eleven_flash_v2_5`) with a 21-char `voice_id` selecting the voice. The
schema has to carry both shapes without privileging either.

## Schema — provider-keyed `settings.voice`

```yaml
settings:
  voice:
    enabled: true
    providers:
      elevenlabs:
        voice_id: "cgSgspJ2msm6clMCkdW9"     # the EL voice identity
        voice_name: "Jessica"                 # display label (UI only)
        model: "eleven_flash_v2_5"            # optional; EL model
      openai_compatible:                       # the local LocalAI/Piper path
        model: "vits-piper-en_GB-alan-medium" # the Piper model == the voice
        voice_name: "Alan (GB, male)"
```

- **Provider keys are the TTS plugin names** (`elevenlabs`, `openai_compatible`, and
  future `cartesia`/`openai`/…) — identical to `voice_config.tts_plugin`, so the
  active provider indexes straight into `providers`.
- **Backward compatible.** A legacy flat block (`{voice_id, model}`) is read as
  `providers.elevenlabs`. Existing seeded agents keep working with zero migration;
  the normalizer lifts a flat block into `providers.elevenlabs` on the next write.
- The **active** provider is *not* stored per agent — it comes from the ecosystem
  cascade (`voice_config.tts_plugin`: `elevenlabs` cloud, `openai_compatible` local).

## The spine — one resolver, two call sites

`modules/agents/voice_resolution.py::resolve_tts_identity(voice_config)` is a pure
function. Given a merged `voice_config` (ecosystem `voice_config` shallow-merged with
the agent's `settings.voice`), it returns the TTS identity for the **active**
`tts_plugin`:

```
{ "model": <provider model>, "voice_id": <EL-style identity|None>, "voice": <named voice|None> }
```

Resolution order per field: **agent provider block → flat/legacy field →
ecosystem default**. Both voice paths call it, so the voice decision lives in exactly
one place:

| Path | Used by | Call site |
|---|---|---|
| **LiveKit realtime** (rooms, incl. multi-agent / "podcast") | live voice sessions, agent↔agent rooms | `agent_worker.get_tts_config()` |
| **Sidecar / traditional** | `voice_chat_with_agent`, read-aloud, avatars | `voice_service.generate_tts()` |

`get_tts_plugin()` / the sidecar already consume `{model, voice_id, voice, base_url}`
— the resolver just fills those three with provider-correct values. "Pipe it through
properly," nothing more.

## Catalogs — pick a voice the same way for every provider

- **ElevenLabs** already enumerates via `GET /api/settings/providers/elevenlabs/voices`
  → `client.get_voices()`; the editor's `ModelsTab` voice picker consumes it.
- **Local/Piper** gets a sibling: `GET /api/settings/providers/openai_compatible/voices`
  enumerates **installed** Piper voices (LocalAI `/v1/models` filtered to
  `vits-piper-*`, joined to a curated manifest of display name / gender / accent),
  returning the **same shape** so the picker "just works." Audio preview: EL via
  `preview_url`; Piper via a short on-demand sample synth.

## Voices that ship

`scripts/setup_local_voice.py` installs a **curated roster** of distinct Piper
voices (male/female, US/GB) — not just the single default — plus the manifest the
catalog reads. A bulk tool (`assign_agent_voices`) round-robins distinct local
voices across an ecosystem's agents (honoring an optional gender hint from
`voice_profile`) so a fresh local stack has differentiated voices without
hand-editing every agent. Seeded agents also carry `providers` blocks in YAML.

## Re-seed reconciliation — clobber (for now)

A reset almost always reseeds, so **YAML is authoritative**: `settings.voice` is
overwritten from the agent package on re-seed. (The local-voice [provider doc](LOCAL_VOICE_PROVIDER.md)'s
"preserve runtime edits" nuance is deferred — a future field-level merge can protect
in-UI customization. Tracked, not built.)

## Build order (one logical change per commit)

1. Design doc (this file).
2. `voice_resolution.py` resolver + unit tests (pure, no consumers).
3. Normalizer: provider-keyed block + legacy lift in `agent_service`.
4. LiveKit worker `get_tts_config` → resolver.
5. Sidecar `voice_service.generate_tts` → resolver.
6. Local Piper voice catalog endpoint.
7. Frontend provider-aware picker + preview.
8. Curated roster + installer.
9. Bulk `assign_agent_voices`.
10. Seed `providers` voices in agent YAML.

## Caveats

- Cloud (ElevenLabs) remains the prod/launch voice and is **unchanged** — the
  legacy flat path resolves to `providers.elevenlabs`. This work must not regress it.
- Piper is serviceable, not ElevenLabs-premium; distinct voices matter more for a
  multi-speaker "podcast" than raw fidelity.
- STT has no per-agent identity (one Whisper/Deepgram for all) — this is TTS-only.
