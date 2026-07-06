import { useRef } from 'react'

import { useVoiceSession } from '../contexts/VoiceSessionContext'
import { useRegisterAction } from './useRegisterAction'

/**
 * Register voice-related hotkey actions, wired to the existing voice session.
 * Mounted once in the authenticated Layout (inside VoiceSessionProvider).
 *
 * - push-to-talk: a `hold` action — record while held, stop on release. The
 *   natural binding is a gamepad shoulder button (Phase 2) or a hold key.
 * - toggle-voice: discrete toggle of recording for the current turn.
 *
 * Both no-op unless a voice session is connected; starting a *new* persistent
 * session needs agent context and stays with the chat UI for now.
 */
export function useVoiceHotkeyActions(): void {
  const voice = useVoiceSession()
  // Read connection state at run time so the registered handlers don't go stale.
  const connectedRef = useRef(voice.isConnected)
  connectedRef.current = voice.isConnected

  useRegisterAction(
    {
      id: 'push-to-talk',
      label: 'Push to talk',
      scope: 'global',
      // gamepad shoulder button is the natural binding (Phase 2).
      onHoldStart: () => {
        if (connectedRef.current) void voice.startRecording()
      },
      onHoldEnd: () => {
        if (connectedRef.current) void voice.stopRecording()
      },
      // Press fallback (if bound as a press): toggle a single turn.
      run: () => {
        if (connectedRef.current) void voice.toggleRecording()
      },
    },
    [voice.startRecording, voice.stopRecording, voice.toggleRecording],
  )

  useRegisterAction(
    {
      id: 'toggle-voice',
      label: 'Toggle voice recording',
      scope: 'global',
      run: () => {
        if (connectedRef.current) void voice.toggleRecording()
      },
    },
    [voice.toggleRecording],
  )
}
