
/**
 * MCP 2025-11-25 UI Components
 *
 * Components for integrating MCP protocol features into the LaborForge UI:
 * - Task progress tracking
 * - Elicitation dialogs
 * - Tool annotations
 * - Curator artifact rendering
 * - Global MCP state management
 */

// Components
export { ElicitationDialog } from './ElicitationDialog'
export type { ElicitationDialogProps } from './ElicitationDialog'

export { ToolAnnotationDisplay, shouldShowConfirmation, getConfirmationMessage } from './ToolAnnotationDisplay'
export type { ToolAnnotationDisplayProps } from './ToolAnnotationDisplay'

export { MCPTaskProgress, MCPTaskList } from './MCPTaskProgress'
export type { MCPTaskProgressProps, MCPTaskListProps } from './MCPTaskProgress'

export { CuratorArtifactRenderer, CuratorArtifactList } from './CuratorArtifactRenderer'
export type { CuratorArtifactRendererProps, CuratorArtifactListProps } from './CuratorArtifactRenderer'

export { CustomFieldFormModal } from './CustomFieldFormModal'

// Provider and Hooks
export {
  MCPUIProvider,
  useMCPUI,
  useMCPSession,
  useMCPActiveTasks,
  useMCPElicitations,
  useMCPTools,
} from './MCPUIProvider'
