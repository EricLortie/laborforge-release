
/**
 * WebMCP Module
 *
 * Provides WebMCP (Web Model Context Protocol) integration for LaborForge.
 * Enables external AI agents to discover and interact with the platform
 * through structured tools.
 *
 * @module webmcp
 *
 * @example
 * ```tsx
 * // In a discover page component
 * import { useWebMCP } from '../webmcp';
 *
 * function DiscoverPage() {
 *   useWebMCP('discover');
 *   return <div>...</div>;
 * }
 * ```
 *
 * @example
 * ```tsx
 * // Check WebMCP support
 * import { useWebMCPSupported } from '../webmcp';
 *
 * function MyComponent() {
 *   const supported = useWebMCPSupported();
 *   // ...
 * }
 * ```
 */

// Core bridge
export {
  WebMCPBridge,
  getWebMCPBridge,
  isWebMCPSupported
} from './WebMCPBridge'

// Types
export type {
  ModelContext,
  ModelContextClient,
  WebMCPTool,
  WebMCPToolAnnotations,
  WebMCPContext,
  WebMCPInputSchema,
  WebMCPPropertySchema,
  ProvideContextOptions
} from './WebMCPBridge'

// React hooks
export {
  useWebMCP,
  useWebMCPSupported,
  useWebMCPToolCount,
  useWebMCPDebug
} from './useWebMCP'

export type { WebMCPPage } from './useWebMCP'

// Tool generators (for advanced use cases)
export { getPublicDiscoveryTools } from './tools/publicTools'
export { getAuthenticatedTools } from './tools/authTools'
export { generateEcosystemTools } from './tools/ecosystemTools'

// Output format utilities (for MCP protocol compatibility)
export {
  formatForMCP,
  formatErrorForMCP,
  extractFromMCP,
  createNavigationHint,
  createToolResult,
  createUIHint
} from './utils/format'

export type {
  MCPContentBlock,
  MCPCallToolResult,
  WebMCPUIHint,
  WebMCPUIInlineContent
} from './utils/format'

// UI Control bridge (for agent-driven UI navigation)
export {
  UIControlBridge,
  getUIControlBridge
} from './UIControlBridge'

export type {
  UICommand,
  UICommandType,
  UICommandResult,
  PageState,
  VisibleElement
} from './UIControlBridge'

// UI Control React hooks
export {
  useUIControl,
  useUICommandProcessor,
  useUIControlCallbacks,
  useCurrentPageState
} from './useUIControl'

export type { UseUIControlOptions } from './useUIControl'
