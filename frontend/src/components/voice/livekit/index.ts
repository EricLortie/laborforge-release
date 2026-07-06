
/**
 * LiveKit Voice Components
 *
 * WebRTC-based real-time voice chat components using LiveKit.
 * Provides room-based multi-tenant voice sessions with pluggable
 * STT/TTS providers (Deepgram, ElevenLabs, OpenAI).
 *
 * Usage:
 * ```tsx
 * import {
 *   LiveKitVoiceProvider,
 *   LiveKitVoiceButton,
 *   LiveKitAudioVisualizer,
 *   useLiveKitVoiceContext,
 *   useLiveKitAudioAnalysis,
 * } from '@/components/voice/livekit'
 *
 * // Simple usage with built-in visualizer
 * function VoiceChat({ agentId, ecosystemId }) {
 *   return (
 *     <LiveKitVoiceProvider
 *       agentId={agentId}
 *       ecosystemId={ecosystemId}
 *       onConnected={(session) => console.log('Connected', session)}
 *     >
 *       <ChatMessages />
 *       <LiveKitVoiceButton />
 *       <LiveKitAudioVisualizer variant="bars" />
 *     </LiveKitVoiceProvider>
 *   )
 * }
 *
 * // Advanced: Integration with GameAvatarLayout
 * function AvatarVoiceChat({ agentId, ecosystemId }) {
 *   const { audioData, isActive } = useLiveKitAudioAnalysis()
 *
 *   return (
 *     <LiveKitVoiceProvider agentId={agentId} ecosystemId={ecosystemId}>
 *       <GameAvatarLayout
 *         agentId={agentId}
 *         ecosystemId={ecosystemId}
 *         audioData={audioData}
 *         isActive={isActive}
 *       >
 *         <ChatMessages />
 *       </GameAvatarLayout>
 *     </LiveKitVoiceProvider>
 *   )
 * }
 * ```
 */

export {
  LiveKitVoiceProvider,
  useLiveKitVoiceContext,
  type LiveKitVoiceProviderProps,
  type VoiceSessionInfo,
  type LiveKitVoiceContextValue,
} from '../LiveKitVoiceProvider'

export {
  LiveKitVoiceButton,
  type LiveKitVoiceButtonProps,
} from '../LiveKitVoiceButton'

export {
  LiveKitAudioVisualizer,
  type LiveKitAudioVisualizerProps,
  type VisualizerVariant,
  type VisualizerSize,
} from '../LiveKitAudioVisualizer'

// Re-export audio analysis hook for avatar integration
export {
  useLiveKitAudioAnalysis,
  useLiveKitAudioLevel,
  type UseLiveKitAudioAnalysisOptions,
  type LiveKitAudioAnalysisResult,
} from '../../../hooks/useLiveKitAudioAnalysis'
