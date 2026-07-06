# GameVoicePreview — Deferred Implementation Plan

The `GameVoicePreview` component (frontend/src/components/game-chat/GameVoicePreview.tsx)
is built and unit-testable but intentionally not wired into the chat flow. It
needs voice transport changes that are higher-risk than the rest of the
gamechat polish work, and end-to-end validation requires LLM credits the
project currently doesn't have.

This document captures the design so a future session can pick it up cold.

## What it does

`GameVoicePreview` is the UX for *click-to-send-with-preview* voice input:

1. User taps mic → recording starts.
2. User taps stop → recording ends, visualizer shows the captured waveform.
3. User can play back, re-record, or send.
4. Send transmits the buffered audio to the agent.

This is distinct from current click-to-send mode, which auto-sends as soon
as recording stops — no preview, no cancel.

## Why it isn't wired today

The voice transport (`frontend/src/services/voiceService.ts`) streams audio
chunks live over the WebSocket as they are captured. There is no concept of
"record into a buffer, then send the buffer." `stopRecording()` only signals
`{type: "end_utterance"}` to the backend; the chunks are already gone.

Specifically:
- `voiceService.ts:602` — `stopRecording()` doesn't return a Blob; the audio
  is consumed by `audioCapture` and forwarded chunk-by-chunk while recording
  is in progress.
- `useGameVoice.ts` — the public state shape (`UseGameVoiceReturn`) has no
  `recordedBlob`, no `sendBufferedAudio`, no `discardRecording`.
- `GameVoiceInput.tsx` — the click-to-send mode it exposes today is the
  legacy "tap to start, tap to stop = send" flow; no preview modal.

## Implementation steps (estimated 1-2 days, including validation)

### 1. Voice service: opt-in buffer mode

Add a buffer mode to `voiceService.startRecording()`:

```ts
async startRecording(opts?: { buffered?: boolean }): Promise<void>
```

When `buffered: true`:
- Don't open the WebSocket stream (or open it but don't `send()` chunks).
- Push captured chunks into a `bufferedChunks: Blob[]` array on the service.
- Don't kick off TTS-listening or processing-sound state.

Add two new methods:

```ts
async stopRecordingBuffered(): Promise<{ blob: Blob; durationMs: number }>
async sendBufferedAudio(): Promise<void>
async discardBuffered(): void
```

`sendBufferedAudio()` opens the WebSocket if not already open, sends each
buffered chunk via the existing chunk-frame path, then sends `end_utterance`.
This reuses the rest of the pipeline (transcription, TTS, tool usage, etc.).

`discardBuffered()` clears the buffer and resets recording state.

### 2. Audio capture: tee output

`audioCapture` currently calls a callback per chunk. Refactor to support
two consumers:
- The live WebSocket sender (existing path).
- A buffer collector when `buffered` mode is active.

Cleanest approach: add an `onChunk(chunk: Blob | ArrayBuffer)` listener
registry on `AudioCapture`. The voice service registers either a streaming
listener or a buffering listener depending on mode.

### 3. useGameVoice: expose preview state

Extend `UseGameVoiceReturn`:

```ts
interface UseGameVoiceReturn {
  // ... existing
  recordedBlob: Blob | null
  recordedDurationMs: number
  isPreviewing: boolean
  startBufferedRecording: () => Promise<void>
  stopBufferedRecording: () => Promise<void>
  sendBuffered: () => Promise<void>
  discardBuffered: () => void
}
```

`isPreviewing` is `true` between `stopBufferedRecording` and
`sendBuffered`/`discardBuffered`. Used to render the preview overlay.

### 4. GameVoiceInput: branch click-to-send

When `mode === 'click-to-send'` AND the user opts into preview (new prop:
`previewBeforeSend?: boolean`, default false for backward compatibility):

- Tap mic icon → `startBufferedRecording`
- Tap mic icon again → `stopBufferedRecording`
- Render `GameVoicePreview` overlay (positioned above the input bar) with
  `audioBlob={voice.recordedBlob}`, `duration={voice.recordedDurationMs}`,
  `onSend={voice.sendBuffered}`, `onCancel={voice.discardBuffered}`.

Plumb a new top-level setting through `GameVoiceSettings`:
`previewBeforeSend: boolean` — defaults to `false` for now; user can opt in.

### 5. Validation

Cannot ship without:
- LLM credits (or a stub provider) so a buffered submission produces a real
  agent response we can compare against the streaming path.
- Side-by-side comparison of streaming vs buffered transcripts (must match
  for the same recorded audio).
- Re-record path: stop → preview → re-record without sending → stop again
  → send. Backend should see exactly one `end_utterance`.
- Cancel path: stop → preview → discard. Backend should see no chunks for
  this attempt.

## Risk

The voice service is the load-bearing surface for both push-to-talk and
click-to-send modes today. Touching `audioCapture`/`startRecording`/
`stopRecording` to add the buffer path can regress the streaming path if
the chunk listener split is wrong. Suggested mitigations:

- Land the audio-capture refactor (tee listeners) as its own commit, fully
  passing existing voice tests, before adding the buffered-mode wiring.
- Behind a feature flag (`featureFlags.voicePreview`) so it can be turned
  off in prod if regressions surface.

## When to do this

Only when:
- LLM credits are restored on the dev environment so a real round-trip can
  validate the buffered path.
- Someone has a clear product reason for click-to-send-with-preview being
  user-facing (today the autosend variant is fine for the use cases I've
  seen).
