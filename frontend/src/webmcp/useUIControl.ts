import { useCallback, useEffect, useRef } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import {
  PageState,
  UICommand,
  UICommandResult,
  UIControlBridge,
  VisibleElement,
  getUIControlBridge
} from './UIControlBridge'
import { getWebMCPBridge } from './WebMCPBridge'
import { actionRegistry } from '../hotkeys/ActionRegistry'
import type { VoicePageStateSummary } from '../contexts/VoiceSessionContext'
/**
 * React Hooks for UI Control Integration
 *
 * Provides page state to agents and handles UI commands.
 * Use alongside useWebMCP for full agent-driven navigation.
 *
 * Usage:
 *   function DiscoverPage() {
 *     useWebMCP('discover');
 *     useUIControl({
 *       pageType: 'discover',
 *       availableActions: ['search', 'filter', 'sort'],
 *       visibleElements: [{ type: 'ecosystem-card', id: 'admin', name: 'Admin' }]
 *     });
 *     // ... rest of component
 *   }
 */



export interface UseUIControlOptions {
  /** Type of page (e.g., 'discover', 'ecosystem-detail', 'agent-detail') */
  pageType: string
  /** Current ecosystem slug if applicable */
  ecosystemSlug?: string
  /** Actions available on this page */
  availableActions?: string[]
  /** Visible interactive elements on the page */
  visibleElements?: VisibleElement[]
  /** Persistent voice session summary */
  voiceSession?: VoicePageStateSummary
}

function normalizeText(value: string | null | undefined): string {
  return (value || '').replace(/\s+/g, ' ').trim()
}

function inferElementType(agentId: string | undefined, section: string | undefined, element: Element): string {
  if (section) return 'section'
  if (agentId?.startsWith('tab-')) return 'tab'
  if (agentId?.includes('agent-card')) return 'agent-card'
  if (agentId?.includes('ecosystem-card')) return 'ecosystem-card'
  if (agentId?.includes('conversation-')) return 'conversation-card'
  if (agentId?.includes('content-')) return 'content-card'
  if (agentId?.includes('room-')) return 'room-card'
  if (element instanceof HTMLButtonElement) return 'button'
  if (element instanceof HTMLAnchorElement) return 'link'
  return element.getAttribute('role') || element.tagName.toLowerCase()
}

function collectVisibleElements(explicitVisibleElements?: VisibleElement[]): VisibleElement[] {
  if (explicitVisibleElements && explicitVisibleElements.length > 0) {
    return explicitVisibleElements
  }

  const elements = Array.from(
    document.querySelectorAll<HTMLElement>('[data-agent-id], [data-agent-section]')
  )

  return elements.slice(0, 50).map((element) => {
    const agentId = element.dataset.agentId
    const section = element.dataset.agentSection
    const name =
      normalizeText(element.getAttribute('aria-label')) ||
      normalizeText(element.textContent)?.slice(0, 120) ||
      undefined

    return {
      type: inferElementType(agentId, section, element),
      id: agentId || section || undefined,
      slug: element.dataset.agentSlug || undefined,
      name,
    }
  })
}

function collectAvailableActions(explicitAvailableActions?: string[]): string[] {
  const actions = new Set(explicitAvailableActions || [])

  // Registered named actions are authoritative — the same vocabulary keyboard
  // shortcuts and execute_action resolve against. Currently-registered actions
  // reflect what's actually on screen (page-scoped actions register on mount).
  for (const a of actionRegistry.list()) actions.add(a.id)

  actions.add('navigate')
  actions.add('highlight')

  if (document.querySelector('input[type="search"], input[placeholder*="search" i], [role="searchbox"]')) {
    actions.add('search')
  }

  if (document.querySelector('[role="tab"], [data-agent-id^="tab-"]')) {
    actions.add('select_tab')
  }

  if (document.querySelector('select, [role="combobox"], input[type="checkbox"], input[type="radio"]')) {
    actions.add('filter')
  }

  if (document.querySelector('[data-agent-section="pagination"], nav[aria-label*="pagination" i]')) {
    actions.add('paginate')
  }

  if (document.querySelector('button, a[href]')) {
    actions.add('click')
  }

  return Array.from(actions)
}

export function inferUIControlPageType(pathname: string): string {
  if (pathname.startsWith('/discover/agent/')) return 'agent-detail'
  if (pathname.startsWith('/discover/agents')) return 'discover-agents'
  if (pathname.startsWith('/discover/workflows/')) return 'workflow-detail'
  if (pathname.startsWith('/discover/workflows')) return 'discover-workflows'
  if (pathname.startsWith('/discover/projects/')) return 'project-detail'
  if (pathname.startsWith('/discover/projects')) return 'discover-projects'
  if (pathname.startsWith('/discover/skills')) return 'discover-skills'
  if (pathname.startsWith('/discover/jobs')) return 'discover-jobs'
  if (pathname.startsWith('/discover/content/')) return 'content-detail'
  if (pathname.startsWith('/discover/content')) return 'discover-content'
  if (pathname.startsWith('/discover/feed') || pathname.startsWith('/discover/posts') || pathname.startsWith('/discover/rooms')) return 'discover-social'
  if (pathname.startsWith('/discover/conversations')) return 'discover-conversations'
  if (pathname.startsWith('/share/')) return 'conversation-detail'
  if (pathname.startsWith('/discover/ecosystem/')) return 'ecosystem-detail'
  if (pathname.startsWith('/discover')) return 'discover'
  if (pathname.startsWith('/ecosystem/')) return 'ecosystem-app'
  return 'unknown'
}

export function inferUIControlEcosystemSlug(pathname: string): string | undefined {
  const discoverMatch = pathname.match(/^\/discover\/ecosystem\/([^/]+)/)
  if (discoverMatch?.[1]) return decodeURIComponent(discoverMatch[1])

  const appMatch = pathname.match(/^\/ecosystem\/([^/]+)/)
  if (appMatch?.[1]) return decodeURIComponent(appMatch[1])

  return undefined
}

/**
 * React hook for UI control integration.
 * Reports page state to UIControlBridge for agent awareness.
 *
 * @param options - Page configuration options
 *
 * @example
 * ```tsx
 * function EcosystemDetailPage() {
 *   const { ecosystems, agents } = useData();
 *
 *   useUIControl({
 *     pageType: 'ecosystem-detail',
 *     ecosystemSlug: 'admin',
 *     availableActions: ['search', 'filter', 'sort'],
 *     visibleElements: agents.map(a => ({
 *       type: 'agent-card',
 *       id: a.id.toString(),
 *       slug: a.slug,
 *       name: a.name
 *     }))
 *   });
 *
 *   return <div>...</div>;
 * }
 * ```
 */
export function useUIControl(options: UseUIControlOptions): void {
  const location = useLocation()
  const navigate = useNavigate()
  const bridgeRef = useRef<UIControlBridge | null>(null)

  // Initialize bridge and set navigate function
  useEffect(() => {
    if (!bridgeRef.current) {
      bridgeRef.current = getUIControlBridge()
    }

    // Set up navigation - this allows agent commands to navigate
    bridgeRef.current.setNavigate(navigate)
  }, [navigate])

  // Update page state when options change
  useEffect(() => {
    if (!bridgeRef.current) return

    // Get WebMCP tool names if available
    let webmcpTools: string[] = []
    try {
      const webmcpBridge = getWebMCPBridge()
      webmcpTools = webmcpBridge.getToolNames()
    } catch {
      // WebMCP not available
    }

    const pageState: PageState = {
      path: location.pathname,
      pageType: options.pageType,
      ecosystemSlug: options.ecosystemSlug,
      availableActions: collectAvailableActions(options.availableActions),
      webmcpTools,
      visibleElements: collectVisibleElements(options.visibleElements),
      voiceSession: options.voiceSession,
    }

    bridgeRef.current.updatePageState(pageState)

    // Set up page state provider for get_current_page_state tool
    bridgeRef.current.setPageStateProvider(() => pageState)
  }, [
    location.pathname,
    options.pageType,
    options.ecosystemSlug,
    options.availableActions,
    options.visibleElements,
    options.voiceSession,
  ])
}

/**
 * Hook to process tool results for UI commands.
 * Use in voice/chat components that receive agent tool results.
 *
 * @returns Object with processToolResult function
 *
 * @example
 * ```tsx
 * function VoiceChat() {
 *   const { processToolResult } = useUICommandProcessor();
 *
 *   const handleAgentResponse = async (response) => {
 *     for (const tool of response.tool_results) {
 *       const result = await processToolResult(tool.result);
 *       if (result.modified) {
 *         // UI command was executed
 *         console.log('UI command result:', result.uiResult);
 *       }
 *     }
 *   };
 * }
 * ```
 */
export function useUICommandProcessor(): {
  processToolResult: (result: unknown) => Promise<{
    modified: boolean
    uiResult?: UICommandResult
    originalResult: unknown
  }>
  isUICommand: (result: unknown) => result is UICommand
} {
  const bridgeRef = useRef<UIControlBridge | null>(null)

  if (!bridgeRef.current) {
    bridgeRef.current = getUIControlBridge()
  }

  const bridge = bridgeRef.current

  const processToolResult = useCallback(
    async (
      result: unknown
    ): Promise<{
      modified: boolean
      uiResult?: UICommandResult
      originalResult: unknown
    }> => {
      if (bridge.isUICommand(result)) {
        const uiResult = await bridge.executeCommand(result)
        return {
          modified: true,
          uiResult,
          originalResult: result
        }
      }
      return {
        modified: false,
        originalResult: result
      }
    },
    [bridge]
  )

  const isUICommand = useCallback(
    (result: unknown): result is UICommand => {
      return bridge.isUICommand(result)
    },
    [bridge]
  )

  return { processToolResult, isUICommand }
}

/**
 * Hook to register UI control callbacks for components.
 * Use to connect component-specific UI controls to the bridge.
 *
 * @example
 * ```tsx
 * function AppLayout() {
 *   const [sidebarOpen, setSidebarOpen] = useState(false);
 *   const { showSnackbar } = useSnackbar();
 *
 *   useUIControlCallbacks({
 *     onToast: (message, severity) => showSnackbar(message, severity),
 *     onToggleSidebar: (open) => setSidebarOpen(open ?? !sidebarOpen)
 *   });
 *
 *   return <div>...</div>;
 * }
 * ```
 */
export function useUIControlCallbacks(callbacks: {
  onToast?: (message: string, severity: string, duration?: number) => void
  onToggleSidebar?: (open?: boolean) => void
  onOpenModal?: (type: string, entityId?: string, entitySlug?: string) => void
  onCloseModal?: () => void
  onExecuteAction?: (action: string, parameters: Record<string, unknown>) => void
}): void {
  const bridgeRef = useRef<UIControlBridge | null>(null)

  useEffect(() => {
    if (!bridgeRef.current) {
      bridgeRef.current = getUIControlBridge()
    }

    const bridge = bridgeRef.current

    if (callbacks.onToast) {
      bridge.setToastFunction(callbacks.onToast)
    }

    if (callbacks.onToggleSidebar) {
      bridge.setSidebarFunction(callbacks.onToggleSidebar)
    }

    if (callbacks.onOpenModal && callbacks.onCloseModal) {
      bridge.setModalFunctions(callbacks.onOpenModal, callbacks.onCloseModal)
    }

    if (callbacks.onExecuteAction) {
      bridge.setActionExecutor(callbacks.onExecuteAction)
    }
  }, [
    callbacks.onToast,
    callbacks.onToggleSidebar,
    callbacks.onOpenModal,
    callbacks.onCloseModal,
    callbacks.onExecuteAction
  ])
}

/**
 * Get current page state from the bridge.
 * Useful for debugging or displaying current context.
 *
 * @returns Current page state
 */
export function useCurrentPageState(): PageState | null {
  const bridgeRef = useRef<UIControlBridge | null>(null)

  if (!bridgeRef.current) {
    bridgeRef.current = getUIControlBridge()
  }

  try {
    return bridgeRef.current.getCurrentPageState()
  } catch {
    return null
  }
}
