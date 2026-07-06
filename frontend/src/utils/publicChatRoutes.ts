import { getEcosystemFromHost } from './ecosystemFromHost'

type ChatRouteMode = 'text' | 'voice'

interface ChatRouteOptions {
  mode?: ChatRouteMode
  voiceSurface?: 'full-chat' | 'sidebar-chat'
  agentId?: number
}

export function getPublicAgentsBasePath(): string {
  const { usePathRouting } = getEcosystemFromHost()
  return usePathRouting ? '/discover/agents' : '/agents'
}

export function buildPublicAgentChatPath(agentSlug?: string | null): string {
  const base = getPublicAgentsBasePath()
  return agentSlug ? `${base}/${agentSlug}` : base
}

export function buildPublicAgentProfilePath(agentSlug: string): string {
  const { usePathRouting } = getEcosystemFromHost()
  return usePathRouting ? `/discover/agent/${agentSlug}` : `/agents/${agentSlug}`
}

export function buildPublicAgentChatLaunchPath(
  agentSlug: string,
  options: ChatRouteOptions = {}
): string {
  const base = buildPublicAgentChatPath(agentSlug)
  const params = new URLSearchParams()
  if (options.mode) {
    // Carry the explicit mode (text|voice) so the chat page honours the user's
    // choice and does not pop the agent's launchpad mode-selector over it.
    params.set('mode', options.mode)
  }
  if (options.voiceSurface) {
    params.set('voice_surface', options.voiceSurface)
  }
  const query = params.toString()
  return query ? `${base}?${query}` : base
}

export function buildTenantAgentChatLaunchPath(
  basePath: string,
  agentId: number,
  options: ChatRouteOptions = {}
): string {
  const params = new URLSearchParams({
    agent: String(options.agentId ?? agentId),
  })
  if (options.mode) {
    // Carry the explicit mode (text|voice) so the chat page honours the user's
    // choice and does not pop the agent's launchpad mode-selector over it.
    params.set('mode', options.mode)
  }
  if (options.voiceSurface) {
    params.set('voice_surface', options.voiceSurface)
  }
  return `${basePath}/chat?${params.toString()}`
}

export function isPublicAgentChatPath(pathname: string): boolean {
  const base = getPublicAgentsBasePath()
  return pathname === base || pathname.startsWith(`${base}/`)
}

export function isPublicAgentSessionPath(pathname: string): boolean {
  const base = getPublicAgentsBasePath()
  if (!pathname.startsWith(`${base}/`)) {
    return false
  }
  const remainder = pathname.slice(base.length + 1)
  return remainder.length > 0 && !remainder.includes('/')
}
