import { getAuthenticatedTools } from './tools/authTools'
import { generateEcosystemTools } from './tools/ecosystemTools'
import { getPublicDiscoveryTools } from './tools/publicTools'
/**
 * WebMCP Bridge Module
 *
 * Bridge between browser WebMCP API (navigator.modelContext) and LaborForge backend.
 * Provides structured tool discovery for external AI agents browsing the platform.
 *
 * Design principles:
 * 1. Public tools work without auth (read-only discovery)
 * 2. Authenticated tools require session (write operations)
 * 3. Ecosystem tools are dynamically registered based on page context
 * 4. All tools flow through existing API client (automatic headers)
 *
 * References:
 * - WebMCP Spec: https://webmachinelearning.github.io/webmcp/
 * - MCP Apps (SEP-1865): https://spec.modelcontextprotocol.io/apps/
 */



// Type declarations for WebMCP API (W3C Draft Community Group Report - Feb 2026)
// Spec: https://webmachinelearning.github.io/webmcp/
declare global {
  interface Navigator {
    modelContext?: ModelContext
  }
}

/**
 * Browser ModelContext API for WebMCP
 * Provides two registration patterns:
 * - provideContext(): Replaces all tools (context-aware, page-specific)
 * - registerTool(): Persists independently (persistent tools)
 */
export interface ModelContext {
  /** Replace all registered tools with the provided set */
  provideContext(options: ProvideContextOptions): void
  /** Register a single tool that persists independently */
  registerTool(tool: WebMCPTool): void
  /** Unregister a specific tool by name */
  unregisterTool(name: string): void
  /** Clear all registered tools */
  clearContext(): void
}

export interface ProvideContextOptions {
  tools: WebMCPTool[]
  /** Optional context metadata for the AI model */
  context?: {
    page?: string
    url?: string
    [key: string]: unknown
  }
}

/**
 * Client interface provided to tool execute functions
 * Enables human-in-the-loop confirmations for sensitive operations
 */
export interface ModelContextClient {
  /** Request user interaction for confirmation dialogs */
  requestUserInteraction<T>(callback: () => Promise<T>): Promise<T>
}

/**
 * WebMCP Tool Definition
 * Based on MCP 2025-11-25 spec with WebMCP browser extensions
 */
export interface WebMCPTool {
  /** Unique tool identifier (alphanumeric, underscores, dashes) */
  name: string
  /** Human-readable description for AI model context */
  description: string
  /** Optional display title (MCP 2025-11-25) */
  title?: string
  /** JSON Schema for input validation */
  inputSchema: WebMCPInputSchema
  /** Optional output schema for structured responses (MCP 2025-11-25) */
  outputSchema?: object
  /** Behavioral hints for AI model decision-making */
  annotations?: WebMCPToolAnnotations
  /** Tool execution function - returns JSON-serializable result */
  execute: (inputs: Record<string, unknown>, agent: ModelContextClient) => Promise<unknown>
}

export interface WebMCPInputSchema {
  type: 'object'
  properties?: Record<string, WebMCPPropertySchema>
  required?: string[]
}

export interface WebMCPPropertySchema {
  type: 'string' | 'number' | 'integer' | 'boolean' | 'array' | 'object'
  description?: string
  enum?: string[]
  items?: WebMCPPropertySchema
  default?: unknown
}

/**
 * Tool annotations for AI model behavior hints (MCP 2025-11-25)
 */
export interface WebMCPToolAnnotations {
  /** Tool only reads data, no side effects */
  readOnlyHint?: boolean
  /** Tool has destructive/irreversible side effects */
  destructive?: boolean
  /** Expected execution duration */
  estimatedDuration?: 'instant' | 'fast' | 'moderate' | 'slow' | 'long'
  /** Requires human confirmation before execution */
  confirmationRequired?: boolean
  /** Repeated calls produce same result */
  idempotent?: boolean
  /** Results can be cached */
  cacheable?: boolean
  /** Tool supports progress updates */
  progress?: boolean
}

export interface WebMCPContext {
  page: string
  ecosystemSlug?: string
  isAuthenticated: boolean
  pathname: string
}

/**
 * Singleton bridge between WebMCP and LaborForge.
 * Manages tool registration lifecycle based on page context.
 */
export class WebMCPBridge {
  private static instance: WebMCPBridge
  private publicTools: WebMCPTool[] = []
  private ecosystemToolsCache: Map<
    string,
    { tools: WebMCPTool[]; expiresAt: number; authState: boolean }
  > = new Map()
  private authTools: WebMCPTool[] = []
  private registeredTools: WebMCPTool[] = []
  private isSupported: boolean
  private currentContext: WebMCPContext | null = null
  private debugMode: boolean
  private static readonly ECO_TOOLS_CACHE_TTL_MS = 5 * 60 * 1000
  private static readonly PAGE_TOOL_PATTERNS: Record<string, RegExp[]> = {
    discover: [
      /^laborforge_search_ecosystems$/,
      /^laborforge_search_agents$/,
      /^laborforge_search_content$/,
      /^laborforge_browse_social_feed$/,
      /^laborforge_browse_public_rooms$/,
      /^laborforge_browse_shared_conversations$/,
      /^laborforge_search_skills$/,
      /^laborforge_browse_media$/,
      /^laborforge_browse_projects$/,
      /^laborforge_browse_workflows$/,
      /^laborforge_browse_jobs$/,
      /^laborforge_get_platform_stats$/,
    ],
    'discover-agents': [
      /^laborforge_search_agents$/,
      /^laborforge_get_agent_detail$/,
      /^laborforge_start_agent_chat$/,
      /^laborforge_get_ecosystem_detail$/,
    ],
    'agent-detail': [
      /^laborforge_get_agent_detail$/,
      /^laborforge_start_agent_chat$/,
      /^laborforge_search_agents$/,
      /^laborforge_get_ecosystem_detail$/,
    ],
    'discover-content': [
      /^laborforge_search_content$/,
      /^laborforge_bookmark_content$/,
      /^laborforge_get_ecosystem_detail$/,
    ],
    'content-detail': [
      /^laborforge_search_content$/,
      /^laborforge_bookmark_content$/,
      /^laborforge_get_ecosystem_detail$/,
      /^laborforge_get_agent_detail$/,
    ],
    'discover-social': [
      /^laborforge_browse_social_feed$/,
      /^laborforge_browse_public_rooms$/,
      /^laborforge_join_social_room$/,
      /^laborforge_get_ecosystem_detail$/,
    ],
    'room-detail': [
      /^laborforge_browse_public_rooms$/,
      /^laborforge_join_social_room$/,
      /^laborforge_browse_social_feed$/,
      /^laborforge_get_ecosystem_detail$/,
    ],
    'social-post-detail': [
      /^laborforge_browse_social_feed$/,
      /^laborforge_join_social_room$/,
      /^laborforge_get_ecosystem_detail$/,
    ],
    'discover-conversations': [
      /^laborforge_browse_shared_conversations$/,
    ],
    'conversation-detail': [
      /^laborforge_browse_shared_conversations$/,
    ],
    'discover-workflows': [
      /^laborforge_browse_workflows$/,
      /^laborforge_get_workflow_detail$/,
      /^laborforge_browse_projects$/,
    ],
    'workflow-detail': [
      /^laborforge_get_workflow_detail$/,
      /^laborforge_browse_workflows$/,
      /^laborforge_browse_projects$/,
    ],
    'discover-projects': [
      /^laborforge_browse_projects$/,
      /^laborforge_browse_workflows$/,
    ],
    'project-detail': [
      /^laborforge_browse_projects$/,
      /^laborforge_browse_workflows$/,
    ],
    'discover-media': [
      /^laborforge_browse_media$/,
    ],
    'discover-skills': [
      /^laborforge_search_skills$/,
    ],
    'discover-jobs': [
      /^laborforge_browse_jobs$/,
    ],
  }

  private constructor() {
    this.isSupported = 'modelContext' in navigator && navigator.modelContext !== undefined
    this.debugMode = process.env.NODE_ENV === 'development'

    if (this.isSupported) {
      this.initializePublicTools()
      this.initializeAuthTools()
      this.log('WebMCP supported, tools initialized')
    } else {
      this.log('WebMCP not supported in this browser')
    }
  }

  static getInstance(): WebMCPBridge {
    if (!this.instance) {
      this.instance = new WebMCPBridge()
    }
    return this.instance
  }

  /**
   * Check if WebMCP is supported in current browser
   */
  get supported(): boolean {
    return this.isSupported
  }

  /**
   * Get the current registered context
   */
  get context(): WebMCPContext | null {
    return this.currentContext
  }

  /**
   * Register tools for current page context.
   * Called by React components via useWebMCP hook.
   */
  async registerForContext(context: WebMCPContext): Promise<void> {
    if (!this.isSupported) return

    const authChanged =
      this.currentContext !== null &&
      this.currentContext.isAuthenticated !== context.isAuthenticated
    if (authChanged) {
      this.invalidateCatalogCache('auth-state-changed')
    }

    this.currentContext = context
    const tools: WebMCPTool[] = [...this.publicTools]

    // Add ecosystem-specific tools if viewing an ecosystem
    if (context.ecosystemSlug) {
      try {
        const ecoTools = await this.getEcosystemTools(
          context.ecosystemSlug,
          context.isAuthenticated
        )
        tools.push(...ecoTools)
        this.log(`Added ${ecoTools.length} ecosystem tools for ${context.ecosystemSlug}`)
      } catch (error) {
        this.log(`Failed to load ecosystem tools: ${error}`, 'warn')
      }
    }

    // Add authenticated tools if user is logged in
    if (context.isAuthenticated) {
      tools.push(...this.authTools)
      this.log(`Added ${this.authTools.length} authenticated tools`)
    }

    // Filter based on page context
    const filteredTools = this.filterToolsForPage(tools, context.page)
    this.registeredTools = filteredTools

    this.log(`Registering ${filteredTools.length} tools for page: ${context.page}`)
    navigator.modelContext!.provideContext({
      tools: filteredTools,
      context: {
        page: context.page,
        url: context.pathname,
        ecosystemSlug: context.ecosystemSlug,
        isAuthenticated: context.isAuthenticated,
      }
    })
  }

  /**
   * Clear all registered tools
   */
  clearContext(): void {
    if (this.isSupported) {
      navigator.modelContext?.clearContext()
      this.currentContext = null
      this.registeredTools = []
      this.log('Context cleared')
    }
  }

  invalidateCatalogCache(reason: string = 'manual'): void {
    this.ecosystemToolsCache.clear()
    this.log(`Cleared WebMCP catalog cache (${reason})`)
  }

  /**
   * Get count of currently available tools
   */
  getToolCount(): number {
    return this.registeredTools.length
  }

  /**
   * List all currently registered tool names
   */
  getToolNames(): string[] {
    return this.registeredTools.map(t => t.name)
  }

  private initializePublicTools(): void {
    this.publicTools = getPublicDiscoveryTools()
    this.log(`Loaded ${this.publicTools.length} public discovery tools`)
  }

  private initializeAuthTools(): void {
    this.authTools = getAuthenticatedTools()
    this.log(`Loaded ${this.authTools.length} authenticated tools`)
  }

  private async getEcosystemTools(
    ecosystemSlug: string,
    isAuthenticated: boolean
  ): Promise<WebMCPTool[]> {
    const cacheKey = `${ecosystemSlug}:${isAuthenticated ? 'auth' : 'anon'}`
    const now = Date.now()

    // Check cache first
    const cached = this.ecosystemToolsCache.get(cacheKey)
    if (cached && cached.expiresAt > now && cached.authState === isAuthenticated) {
      return cached.tools
    }

    // Generate ecosystem-specific tools
    const tools = await generateEcosystemTools(ecosystemSlug)
    this.ecosystemToolsCache.set(cacheKey, {
      tools,
      authState: isAuthenticated,
      expiresAt: now + WebMCPBridge.ECO_TOOLS_CACHE_TTL_MS,
    })
    return tools
  }

  private filterToolsForPage(tools: WebMCPTool[], page: string): WebMCPTool[] {
    if (page === 'ecosystem-detail') {
      return tools
    }

    const patterns = WebMCPBridge.PAGE_TOOL_PATTERNS[page]
    if (!patterns || patterns.length === 0) {
      return tools
    }

    return tools.filter((tool) => {
      if (patterns.some((pattern) => pattern.test(tool.name))) {
        return true
      }

      const isEcosystemTool = !tool.name.startsWith('laborforge_')
      if (!isEcosystemTool) {
        return false
      }

      return (
        page === 'discover-agents' ||
        page === 'agent-detail' ||
        page === 'discover-content' ||
        page === 'content-detail' ||
        page === 'discover-social' ||
        page === 'room-detail' ||
        page === 'social-post-detail' ||
        page === 'discover-workflows' ||
        page === 'workflow-detail' ||
        page === 'discover-projects' ||
        page === 'project-detail'
      )
    })
  }

  private log(message: string, level: 'log' | 'warn' | 'error' = 'log'): void {
    if (this.debugMode) {
      const prefix = '[WebMCP]'
      switch (level) {
        case 'warn':
          console.warn(prefix, message)
          break
        case 'error':
          console.error(prefix, message)
          break
        default:
          // console.debug so dev tools hide these by default — verbose filter reveals.
          // "WebMCP not supported in this browser" and "tools registered" should not
          // appear in the default console view on every page load.
          console.debug(prefix, message)
      }
    }
  }
}

/**
 * Get singleton bridge instance
 */
export const getWebMCPBridge = (): WebMCPBridge => WebMCPBridge.getInstance()

/**
 * Check if WebMCP is available
 */
export const isWebMCPSupported = (): boolean => {
  return 'modelContext' in navigator && navigator.modelContext !== undefined
}
