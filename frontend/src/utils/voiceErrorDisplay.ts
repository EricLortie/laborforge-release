import { classifyChatError, getChatErrorMessage, type ChatErrorCategory } from './chatErrorMessages'

type VoiceDisplayTone = 'warning' | 'error'

export interface VoiceErrorDisplay {
  category: ChatErrorCategory
  kind: 'agent_unavailable' | 'transport_error'
  label: string
  message: string
  tone: VoiceDisplayTone
}

const AGENT_UNAVAILABLE_CATEGORIES = new Set<ChatErrorCategory>([
  'quota_exceeded',
  'authentication',
  'provider_unavailable',
  'model_unavailable',
  'configuration',
  'degraded',
  'disabled',
  'maintenance',
])

export function getVoiceErrorDisplay(error: string | null | undefined): VoiceErrorDisplay | null {
  if (!error) return null

  const classified = classifyChatError(error)
  const isAgentUnavailable = AGENT_UNAVAILABLE_CATEGORIES.has(classified.category)

  return {
    category: classified.category,
    kind: isAgentUnavailable ? 'agent_unavailable' : 'transport_error',
    label: isAgentUnavailable ? 'Agent unavailable' : 'Connection issue',
    message: getChatErrorMessage(error, {
      isAuthenticated: true,
      userRole: 'member',
    }),
    tone: isAgentUnavailable ? 'warning' : 'error',
  }
}
