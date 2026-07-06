
/**
 * Output Format Utilities for WebMCP
 *
 * Provides helpers for formatting tool results in both WebMCP
 * and MCP protocol formats for maximum compatibility.
 *
 * WebMCP tools can return plain JSON objects, but when bridging
 * to MCP servers, results may need the MCP content array format.
 */

/**
 * MCP Content Block (MCP 2025-11-25)
 */
export interface MCPContentBlock {
  type: 'text' | 'image' | 'resource'
  text?: string
  data?: string
  mimeType?: string
  uri?: string
}

/**
 * MCP CallToolResult format
 */
export interface MCPCallToolResult {
  content: MCPContentBlock[]
  isError?: boolean
}

/**
 * Format a tool result for MCP protocol compatibility
 *
 * Converts plain objects to the MCP content array format.
 * Use this when bridging WebMCP tools to MCP servers.
 *
 * @param result - Plain JSON result from tool execution
 * @param isError - Whether this is an error response
 * @returns MCP-formatted CallToolResult
 *
 * @example
 * ```ts
 * const result = { ecosystems: [...], total: 10 }
 * const mcpResult = formatForMCP(result)
 * // { content: [{ type: 'text', text: '{"ecosystems":[...],"total":10}' }] }
 * ```
 */
export function formatForMCP(result: unknown, isError = false): MCPCallToolResult {
  if (result === null || result === undefined) {
    return {
      content: [{ type: 'text', text: '' }],
      isError
    }
  }

  // If already in MCP format, return as-is
  if (
    typeof result === 'object' &&
    'content' in result &&
    Array.isArray((result as MCPCallToolResult).content)
  ) {
    return result as MCPCallToolResult
  }

  // Convert to MCP text content
  const text = typeof result === 'string' ? result : JSON.stringify(result, null, 2)

  return {
    content: [{ type: 'text', text }],
    isError
  }
}

/**
 * Format an error for MCP protocol
 *
 * @param error - Error object or message
 * @returns MCP-formatted error result
 */
export function formatErrorForMCP(error: Error | string): MCPCallToolResult {
  const message = error instanceof Error ? error.message : error

  return {
    content: [{ type: 'text', text: JSON.stringify({ error: message }) }],
    isError: true
  }
}

/**
 * Extract plain result from MCP content format
 *
 * Use this when receiving results from MCP-formatted tools.
 *
 * @param mcpResult - MCP CallToolResult
 * @returns Parsed plain object or text content
 */
export function extractFromMCP(mcpResult: MCPCallToolResult): unknown {
  const textContent = mcpResult.content.find(c => c.type === 'text')

  if (!textContent?.text) {
    return null
  }

  try {
    return JSON.parse(textContent.text)
  } catch {
    return textContent.text
  }
}

/**
 * Create a navigation action hint for tool results
 *
 * Provides consistent navigation hints that AI models can use
 * to guide users to relevant pages.
 *
 * @param actions - Map of action names to URLs
 * @returns Navigation hint object
 */
export function createNavigationHint(
  actions: Record<string, string>
): Record<string, unknown> {
  return {
    _navigation: actions,
    _hint:
      'Use these URLs to help the user navigate. Prefix with platform base URL if needed.'
  }
}

/**
 * UI resource hint a WebMCP tool can attach to its result so the
 * calling agent can render an inline visualization alongside the
 * raw data. Mirrors the SEP-1865 MCP Apps shape (`_meta.ui`) used
 * by backend tool results, so a chat surface that already parses
 * `_meta.ui` from a tool result keeps working without a separate
 * code path. Two carry-modes:
 *
 *   1. ``resourceUri`` — reference to a ``ui://server/component``
 *      resource served by an MCP server. The host resolves and
 *      renders via the persistent MCP client session.
 *   2. ``content`` — inline content (HTML or Remote-DOM script).
 *      Convenient for small visualizations a tool can synthesize
 *      without standing up a UI resource on the server.
 *
 * WebMCP tools advertise this hint by returning a result built
 * with ``createToolResult(data, { ui: ... })`` or
 * ``createUIHint(...)`` and merging into the result object. The
 * browser itself does not auto-render WebMCP tool results — that
 * remains the calling agent's choice — but tools that expose the
 * hint enable any agent (or future inline renderer) to do so.
 */
export interface WebMCPUIHint {
  /** Full ``ui://server/path`` URI to dereference via MCP resources/read. */
  resourceUri?: string
  /** Inline UI content. Either ``text`` (HTML or remote-dom source) or ``blob`` (base64). */
  content?: WebMCPUIInlineContent
  /** Optional MIME hint when only ``resourceUri`` is supplied. */
  mimeType?: string
  /** Optional short label the agent can show before/around the render. */
  caption?: string
}

export interface WebMCPUIInlineContent {
  /** MIME type — e.g. ``text/html`` or ``application/vnd.mcp-ui.remote-dom+javascript; framework=react``. */
  mimeType?: string
  /** Body text — HTML or Remote-DOM script source. */
  text?: string
  /** Convenience: Remote-DOM script source (inferred MIME). */
  script?: string
  /** Convenience: Remote-DOM framework selector. */
  framework?: 'react' | 'webcomponents'
  /** Base64-encoded binary body (rare for UI). */
  blob?: string
}

/**
 * Build a typed UI hint object. Throws on a hint with neither
 * ``resourceUri`` nor any ``content`` field — those are no-op hints
 * that would confuse a renderer.
 */
export function createUIHint(hint: WebMCPUIHint): WebMCPUIHint {
  const hasResource = typeof hint.resourceUri === 'string' && hint.resourceUri.length > 0
  const hasContent =
    !!hint.content &&
    (typeof hint.content.text === 'string' ||
      typeof hint.content.script === 'string' ||
      typeof hint.content.blob === 'string')
  if (!hasResource && !hasContent) {
    throw new Error(
      'createUIHint requires either resourceUri or content with text/script/blob',
    )
  }
  if (hasResource && !hint.resourceUri!.startsWith('ui://')) {
    throw new Error(
      `createUIHint resourceUri must use the ui:// scheme; got: ${hint.resourceUri}`,
    )
  }
  return { ...hint }
}

/**
 * Create a structured tool result with metadata
 *
 * @param data - Main result data
 * @param options - Additional metadata
 * @returns Structured result object
 */
export function createToolResult<T extends Record<string, unknown>>(
  data: T,
  options: {
    navigation?: Record<string, string>
    pagination?: { page: number; total: number; hasMore: boolean }
    cache?: { maxAge: number; key: string }
    /**
     * Optional UI resource hint — surfaces under ``_meta.ui`` so the
     * shape matches SEP-1865 backend tool results. Calling agents that
     * already know how to render ``_meta.ui`` (e.g. our chat surface
     * via UIResourceRenderer.extractUIResourceMeta) can render the
     * visualization inline without parsing tool-specific shapes.
     */
    ui?: WebMCPUIHint
  } = {}
): T & Record<string, unknown> {
  const result: Record<string, unknown> = { ...data }

  if (options.navigation) {
    result._navigation = options.navigation
  }

  if (options.pagination) {
    result._pagination = options.pagination
  }

  if (options.cache) {
    result._cache = options.cache
  }

  if (options.ui) {
    const meta = (result._meta as Record<string, unknown>) || {}
    meta.ui = createUIHint(options.ui)
    result._meta = meta
  }

  return result as T & Record<string, unknown>
}
