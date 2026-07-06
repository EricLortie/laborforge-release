import html2canvas from 'html2canvas'
import { actionRegistry } from '../hotkeys/ActionRegistry'

/**
 * UIControlBridge - Handles agent UI control commands
 *
 * Listens for _ui_command markers in tool results and executes
 * corresponding UI actions (navigation, scrolling, highlighting).
 *
 * Used primarily during voice/video conversations to create
 * guided navigation experiences where agents help users explore
 * the platform.
 *
 * Architecture:
 * 1. Backend UI Control MCP Server returns _ui_command markers
 * 2. Voice/chat service detects markers in tool results
 * 3. UIControlBridge executes the commands on the frontend
 * 4. Results are returned to the agent for confirmation
 */

export type UICommandType =
  | 'navigate'
  | 'scroll'
  | 'highlight'
  | 'open_modal'
  | 'close_modal'
  | 'open_custom_field_form'
  | 'get_page_state'
  | 'execute_action'
  | 'toast'
  | 'toggle_sidebar'
  | 'capture_screenshot'
  | 'get_accessibility_tree'

export interface UICommand {
  _ui_command: true
  command: UICommandType
  [key: string]: unknown
}

export interface PageState {
  /** Current URL path */
  path: string
  /** Page type identifier */
  pageType: string
  /** Current ecosystem context */
  ecosystemSlug?: string
  /** Actions available on this page */
  availableActions: string[]
  /** WebMCP tools registered for this page */
  webmcpTools: string[]
  /** Visible interactive elements */
  visibleElements: VisibleElement[]
  /** Current persistent voice session, if any */
  voiceSession?: {
    active: boolean
    backend?: string
    conversationId?: number
    agentName?: string
    ecosystemSlug?: string
    isPublic?: boolean
    connectionState?: string
    chatPath?: string
    surface?: string
  }
}

export interface VisibleElement {
  type: string
  id?: string
  slug?: string
  name?: string
}

export interface UICommandResult {
  success: boolean
  error?: string
  [key: string]: unknown
}

type NavigateFunction = (path: string) => void
type PageStateProvider = () => PageState
type ToastFunction = (message: string, severity: string, duration?: number) => void
type ModalFunction = (type: string, entityId?: string, entitySlug?: string) => void
type SidebarFunction = (open?: boolean) => void
type ActionFunction = (action: string, parameters: Record<string, unknown>) => void

/**
 * Singleton bridge for executing UI commands from agents.
 * Manages navigation, highlighting, modals, and page state.
 */
export class UIControlBridge {
  private static instance: UIControlBridge

  // Function callbacks set by React components
  private navigate: NavigateFunction | null = null
  private pageStateProvider: PageStateProvider | null = null
  private showToast: ToastFunction | null = null
  private openModal: ModalFunction | null = null
  private closeModal: (() => void) | null = null
  private toggleSidebar: SidebarFunction | null = null
  private executeAction: ActionFunction | null = null

  // State
  private currentPageState: PageState | null = null
  private highlightTimeout: number | null = null
  private debugMode: boolean

  private constructor() {
    this.debugMode = process.env.NODE_ENV === 'development'
    this.log('UIControlBridge initialized')
  }

  static getInstance(): UIControlBridge {
    if (!this.instance) {
      this.instance = new UIControlBridge()
    }
    return this.instance
  }

  /**
   * Set the React Router navigate function.
   * Call from App.tsx or a high-level layout component.
   */
  setNavigate(navigate: NavigateFunction): void {
    this.navigate = navigate
    this.log('Navigate function set')
  }

  /**
   * Set callback to get current page state.
   * Updated by useUIControl hook on each page.
   */
  setPageStateProvider(provider: PageStateProvider): void {
    this.pageStateProvider = provider
  }

  /**
   * Set toast notification function.
   * Typically uses MUI Snackbar or similar.
   */
  setToastFunction(showToast: ToastFunction): void {
    this.showToast = showToast
  }

  /**
   * Set modal control functions.
   */
  setModalFunctions(open: ModalFunction, close: () => void): void {
    this.openModal = open
    this.closeModal = close
  }

  /**
   * Set sidebar control function.
   */
  setSidebarFunction(toggle: SidebarFunction): void {
    this.toggleSidebar = toggle
  }

  /**
   * Set page action executor.
   */
  setActionExecutor(executor: ActionFunction): void {
    this.executeAction = executor
  }

  /**
   * Update current page state (called by useUIControl hook).
   */
  updatePageState(state: PageState): void {
    this.currentPageState = state
    this.log(`Page state updated: ${state.pageType} at ${state.path}`)
  }

  /**
   * Get current page state.
   */
  getCurrentPageState(): PageState {
    if (this.pageStateProvider) {
      return this.pageStateProvider()
    }
    return (
      this.currentPageState || {
        path: window.location.pathname,
        pageType: 'unknown',
        availableActions: [],
        webmcpTools: [],
        visibleElements: []
      }
    )
  }

  /**
   * Check if a tool result contains a UI command.
   */
  isUICommand(result: unknown): result is UICommand {
    return (
      typeof result === 'object' &&
      result !== null &&
      '_ui_command' in result &&
      (result as Record<string, unknown>)._ui_command === true
    )
  }

  /**
   * Execute a UI command from agent tool result.
   * Returns a result object that can be sent back to the agent.
   */
  async executeCommand(command: UICommand): Promise<UICommandResult> {
    this.log(`Executing command: ${command.command}`)

    try {
      switch (command.command) {
        case 'navigate':
          return this.handleNavigate(command)
        case 'scroll':
          return this.handleScroll(command)
        case 'highlight':
          return this.handleHighlight(command)
        case 'open_modal':
          return this.handleOpenModal(command)
        case 'close_modal':
          return this.handleCloseModal()
        case 'open_custom_field_form':
          return this.handleOpenCustomFieldForm(command)
        case 'get_page_state':
          return this.handleGetPageState()
        case 'execute_action':
          return this.handleExecuteAction(command)
        case 'toast':
          return this.handleToast(command)
        case 'toggle_sidebar':
          return this.handleToggleSidebar(command)
        case 'capture_screenshot':
          return this.handleCaptureScreenshot(command)
        case 'get_accessibility_tree':
          return this.handleGetAccessibilityTree(command)
        default:
          this.log(`Unknown command: ${command.command}`, 'warn')
          return { success: false, error: `Unknown command: ${command.command}` }
      }
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : 'Unknown error'
      this.log(`Command error: ${errorMessage}`, 'error')
      return { success: false, error: errorMessage }
    }
  }

  private handleNavigate(command: UICommand): UICommandResult {
    if (!this.navigate) {
      return { success: false, error: 'Navigation not available' }
    }

    const path = command.path as string | undefined
    const reason = command.reason as string | undefined
    const announce = command.announce as string | undefined

    if (!path || typeof path !== 'string') {
      return { success: false, error: 'Invalid path' }
    }

    // Announce navigation for accessibility
    if (announce) {
      this.announceAction(announce)
    }

    this.navigate(path)

    return {
      success: true,
      navigated_to: path,
      reason
    }
  }

  private handleScroll(command: UICommand): UICommandResult {
    const { section_id, section_name } = command as {
      section_id?: string
      section_name?: string
    }

    let element: Element | null = null

    if (section_id) {
      element = document.getElementById(section_id)
    } else if (section_name) {
      element = document.querySelector(`[data-section="${section_name}"]`)
    }

    if (element) {
      element.scrollIntoView({ behavior: 'smooth', block: 'center' })
      return { success: true, scrolled_to: section_id || section_name }
    }

    return { success: false, error: 'Section not found' }
  }

  private handleHighlight(command: UICommand): UICommandResult {
    const { selector, element_type, element_id, duration_ms = 3000 } = command as {
      selector?: string
      element_type?: string
      element_id?: string
      duration_ms?: number
    }

    // Clear any existing highlight
    this.clearHighlight()

    // Find the element
    let element: Element | null = null

    if (selector) {
      element = document.querySelector(selector)
    } else if (element_type && element_id) {
      // Try common patterns for data attributes
      element =
        document.querySelector(`[data-${element_type}-id="${element_id}"]`) ||
        document.querySelector(`[data-id="${element_id}"][data-type="${element_type}"]`) ||
        document.querySelector(`[data-testid="${element_type}-${element_id}"]`)
    }

    if (!element) {
      return { success: false, error: 'Element not found' }
    }

    // Add highlight class
    element.classList.add('agent-highlight')

    // Scroll to element
    element.scrollIntoView({ behavior: 'smooth', block: 'center' })

    // Remove highlight after duration
    this.highlightTimeout = window.setTimeout(() => {
      this.clearHighlight()
    }, duration_ms)

    return { success: true, highlighted: true, element_type, element_id }
  }

  private clearHighlight(): void {
    if (this.highlightTimeout) {
      clearTimeout(this.highlightTimeout)
      this.highlightTimeout = null
    }

    document.querySelectorAll('.agent-highlight').forEach(el => {
      el.classList.remove('agent-highlight')
    })
  }

  private handleOpenModal(command: UICommand): UICommandResult {
    const modal_type = command.modal_type as string | undefined
    const entity_id = command.entity_id as string | undefined
    const entity_slug = command.entity_slug as string | undefined

    if (!modal_type) {
      return { success: false, error: 'modal_type is required' }
    }

    if (this.openModal) {
      this.openModal(modal_type, entity_id, entity_slug)
      return { success: true, modal_opened: modal_type }
    }

    // Fall back to custom event for components to handle
    const event = new CustomEvent('agent-open-modal', {
      detail: { modal_type, entity_id, entity_slug }
    })
    window.dispatchEvent(event)

    return { success: true, modal_opened: modal_type, via_event: true }
  }

  private handleCloseModal(): UICommandResult {
    if (this.closeModal) {
      this.closeModal()
      return { success: true, modal_closed: true }
    }

    const event = new CustomEvent('agent-close-modal')
    window.dispatchEvent(event)

    return { success: true, modal_closed: true, via_event: true }
  }

  private handleOpenCustomFieldForm(command: UICommand): UICommandResult {
    const entity_type = command.entity_type as string | undefined
    const entity_id = command.entity_id as number | undefined
    const context_message = command.context_message as string | undefined
    const title = command.title as string | undefined
    const field_names = command.field_names as string[] | undefined
    const ecosystem_id = command.ecosystem_id as number | undefined

    if (!entity_type) {
      return { success: false, error: 'entity_type is required' }
    }

    // Dispatch custom event for the custom field form modal
    const event = new CustomEvent('agent-open-custom-field-form', {
      detail: {
        entity_type,
        entity_id,
        context_message,
        title,
        field_names,
        ecosystem_id,
      }
    })
    window.dispatchEvent(event)

    // Announce for accessibility
    this.announceAction(title || `Opening ${entity_type} form`)

    return {
      success: true,
      form_opened: true,
      entity_type,
      entity_id,
    }
  }

  private handleGetPageState(): UICommandResult {
    const state = this.getCurrentPageState()
    return {
      success: true,
      ...state
    }
  }

  private handleExecuteAction(command: UICommand): UICommandResult {
    const action = command.action as string | undefined
    const parameters = (command.parameters as Record<string, unknown>) || {}

    if (!action) {
      return { success: false, error: 'action is required' }
    }

    // The ActionRegistry is the shared, named-action vocabulary — the same one
    // keyboard shortcuts dispatch against. Resolve here first so an agent's
    // execute_action and a user's hotkey run the identical handler.
    if (actionRegistry.has(action)) {
      actionRegistry.run(action, parameters)
      return { success: true, action_executed: action, via_registry: true }
    }

    if (this.executeAction) {
      this.executeAction(action, parameters)
      return { success: true, action_executed: action }
    }

    const domActionResult = this.tryExecuteDomAction(action, parameters)
    if (domActionResult.success) {
      return domActionResult
    }

    // Fall back to custom event
    const event = new CustomEvent('agent-execute-action', {
      detail: { action, parameters }
    })
    window.dispatchEvent(event)

    return { success: true, action_executed: action, via_event: true }
  }

  private handleToast(command: UICommand): UICommandResult {
    const message = command.message as string | undefined
    const severity = (command.severity as string) || 'info'
    const duration_ms = (command.duration_ms as number) || 4000

    if (!message) {
      return { success: false, error: 'message is required' }
    }

    if (this.showToast) {
      this.showToast(message, severity, duration_ms)
      return { success: true, toast_shown: true }
    }

    // Fall back to alert for basic feedback
    console.log(`[Agent Toast] ${severity}: ${message}`)
    return { success: true, toast_shown: true, fallback: true }
  }

  private handleToggleSidebar(command: UICommand): UICommandResult {
    const { open } = command as { open?: boolean }

    if (this.toggleSidebar) {
      this.toggleSidebar(open)
      return { success: true, sidebar_toggled: true }
    }

    // Fall back to custom event
    const event = new CustomEvent('agent-toggle-sidebar', {
      detail: { open }
    })
    window.dispatchEvent(event)

    return { success: true, sidebar_toggled: true, via_event: true }
  }

  private async handleCaptureScreenshot(command: UICommand): Promise<UICommandResult> {
    const hideSelector = command.hide_selector as string | undefined
    const hiddenElements: HTMLElement[] = []

    try {
      if (hideSelector) {
        document.querySelectorAll<HTMLElement>(hideSelector).forEach((element) => {
          if (element.style.visibility !== 'hidden') {
            element.style.visibility = 'hidden'
            hiddenElements.push(element)
          }
        })
      }

      await new Promise((resolve) => setTimeout(resolve, 100))

      const canvas = await html2canvas(document.body, {
        useCORS: true,
        allowTaint: true,
        logging: false,
        scale: Math.min(window.devicePixelRatio || 1, 2),
        windowWidth: document.documentElement.scrollWidth,
        windowHeight: document.documentElement.scrollHeight,
      })

      return {
        success: true,
        width: canvas.width,
        height: canvas.height,
        screenshot_data_url: canvas.toDataURL('image/jpeg', 0.85),
      }
    } finally {
      hiddenElements.forEach((element) => {
        element.style.visibility = ''
      })
    }
  }

  private handleGetAccessibilityTree(command: UICommand): UICommandResult {
    const maxNodes = Math.min(Number(command.max_nodes) || 150, 500)
    const tree = this.buildAccessibilityTree(document.body, maxNodes)

    return {
      success: true,
      accessibility_tree: tree,
      node_count: tree.length,
    }
  }

  private tryExecuteDomAction(action: string, parameters: Record<string, unknown>): UICommandResult {
    switch (action) {
      case 'search': {
        const value = String(parameters.query ?? parameters.value ?? '').trim()
        if (!value) {
          return { success: false, error: 'search action requires a query' }
        }

        const input = document.querySelector<HTMLInputElement>(
          'input[type="search"], input[placeholder*="search" i], [role="searchbox"]'
        )

        if (!input) {
          return { success: false, error: 'No searchable input found' }
        }

        input.focus()
        input.value = value
        input.dispatchEvent(new Event('input', { bubbles: true }))
        input.dispatchEvent(new Event('change', { bubbles: true }))
        return { success: true, action_executed: action, value }
      }
      case 'select_tab': {
        const target = String(parameters.tab ?? parameters.label ?? parameters.value ?? '').trim().toLowerCase()
        if (!target) {
          return { success: false, error: 'select_tab requires a tab label or value' }
        }

        const tab = Array.from(
          document.querySelectorAll<HTMLElement>('[role="tab"], [data-agent-id^="tab-"]')
        ).find((element) => {
          const text = (element.textContent || '').trim().toLowerCase()
          const agentId = (element.dataset.agentId || '').toLowerCase()
          return text === target || text.includes(target) || agentId === `tab-${target}`
        })

        if (!tab) {
          return { success: false, error: `Tab "${target}" not found` }
        }

        tab.click()
        return { success: true, action_executed: action, tab: target }
      }
      default:
        return { success: false, error: `Unsupported DOM action: ${action}` }
    }
  }

  private buildAccessibilityTree(root: HTMLElement, maxNodes: number): Array<Record<string, unknown>> {
    let count = 0

    const walk = (element: Element): Array<Record<string, unknown>> => {
      if (count >= maxNodes) return []

      const node = this.serializeAccessibilityNode(element)
      let children: Array<Record<string, unknown>> = []

      Array.from(element.children).forEach((child) => {
        if (count < maxNodes) {
          children = children.concat(walk(child))
        }
      })

      if (!node) {
        return children
      }

      count += 1
      if (children.length > 0) {
        node.children = children
      }

      return [node]
    }

    return walk(root)
  }

  private serializeAccessibilityNode(element: Element): Record<string, unknown> | null {
    const role = this.getElementRole(element)
    const agentSection = element.getAttribute('data-agent-section')
    const agentId = element.getAttribute('data-agent-id')

    if (!role && !agentSection && !agentId) {
      return null
    }

    const name = this.getAccessibleName(element)
    const node: Record<string, unknown> = {
      tag: element.tagName.toLowerCase(),
    }

    if (role) node.role = role
    if (name) node.name = name
    if (element.id) node.id = element.id
    if (agentId) node.agent_id = agentId
    if (agentSection) node.agent_section = agentSection

    return node
  }

  private getElementRole(element: Element): string | null {
    const explicitRole = element.getAttribute('role')
    if (explicitRole) return explicitRole

    switch (element.tagName.toLowerCase()) {
      case 'main':
      case 'nav':
      case 'header':
      case 'footer':
      case 'section':
      case 'article':
      case 'button':
        return element.tagName.toLowerCase()
      case 'a':
        return (element as HTMLAnchorElement).href ? 'link' : null
      case 'input': {
        const input = element as HTMLInputElement
        return input.type === 'search' ? 'searchbox' : 'textbox'
      }
      case 'select':
        return 'combobox'
      case 'textarea':
        return 'textbox'
      default:
        return null
    }
  }

  private getAccessibleName(element: Element): string | undefined {
    const ariaLabel = element.getAttribute('aria-label')
    if (ariaLabel) return ariaLabel.trim()

    const labelledBy = element.getAttribute('aria-labelledby')
    if (labelledBy) {
      const label = labelledBy
        .split(/\s+/)
        .map((id) => document.getElementById(id)?.textContent?.trim())
        .filter(Boolean)
        .join(' ')
      if (label) return label
    }

    if (element instanceof HTMLImageElement && element.alt) {
      return element.alt.trim()
    }

    const text = (element.textContent || '').replace(/\s+/g, ' ').trim()
    return text ? text.slice(0, 160) : undefined
  }

  /**
   * Announce action for accessibility (screen readers).
   */
  private announceAction(text: string): void {
    const announcement = document.createElement('div')
    announcement.setAttribute('role', 'status')
    announcement.setAttribute('aria-live', 'polite')
    announcement.className = 'sr-only agent-announcement'
    announcement.textContent = text
    document.body.appendChild(announcement)

    setTimeout(() => {
      announcement.remove()
    }, 1000)
  }

  private log(message: string, level: 'log' | 'warn' | 'error' = 'log'): void {
    if (this.debugMode) {
      const prefix = '[UIControl]'
      switch (level) {
        case 'warn':
          console.warn(prefix, message)
          break
        case 'error':
          console.error(prefix, message)
          break
        default:
          // console.debug so dev tools hide these by default — verbose filter reveals.
          // Without this, init / setNavigate / page-state-update fires on every nav and
          // floods the console.
          console.debug(prefix, message)
      }
    }
  }
}

/**
 * Get singleton bridge instance.
 */
export const getUIControlBridge = (): UIControlBridge => UIControlBridge.getInstance()
