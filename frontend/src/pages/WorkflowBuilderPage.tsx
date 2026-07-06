import React, { DragEvent, useEffect, useState } from 'react'
import { Alert, Box, CircularProgress } from '@mui/material'
import { useParams } from 'react-router-dom'
import { ReactFlowProvider } from 'reactflow'
import { useEcosystem } from '../components/EcosystemProvider'
import { ExecutionPanel } from '../components/workflows/ExecutionPanel'
import { NodeConfigPanel } from '../components/workflows/NodeConfigPanel'
import { NodePalette } from '../components/workflows/NodePalette'
import { WorkflowCanvas } from '../components/workflows/WorkflowCanvas'
import { WorkflowExecuteButton } from '../components/workflows/WorkflowExecuteButton'
import { WorkflowToolbar } from '../components/workflows/WorkflowToolbar'
import { useEcosystemResources } from '../hooks/useEcosystemResources'
import { useWorkflowExecution } from '../hooks/useWorkflowExecution'
import { useValidateWorkflowExecution, useWorkflow } from '../hooks/useWorkflowsAPI'
import { useWorkflowStore } from '../stores/workflowStore'
import type { NodeTypeMetadata } from '../types/workflows'
/**
 * Workflow Builder Page
 * 
 * Main page for the LangGraph Visual Workflow System.
 * Combines all workflow components into a unified interface.
 * 
 * Layout:
 * - Left: Node Palette
 * - Center: Workflow Canvas
 * - Right: Configuration Panel (Phase 5C)
 * - Bottom: Execution Panel (Phase 5D)
 * - Top: Toolbar (Phase 5E)
 */



/**
 * Main Workflow Builder Page
 */
const WorkflowBuilderPage: React.FC = () => {
  const { workflowSlug } = useParams<{ workflowSlug?: string }>();
  const { id: ecosystemId } = useEcosystem();
  const [executionPanelOpen, setExecutionPanelOpen] = useState(false);

  // Zustand store
  const setWorkflow = useWorkflowStore((state) => state.setWorkflow);
  const resetWorkflow = useWorkflowStore((state) => state.resetWorkflow);

  // Fetch ecosystem resources (agents, tools, etc.)
  const {
    isLoading: resourcesLoading,
    isError: resourcesError,
    error: resourcesErrorDetails,
  } = useEcosystemResources({
    ecosystemId,
    enabled: true,
  });

  // Fetch workflow if editing existing (using slug)
  const {
    data: workflow,
    isLoading: workflowLoading,
    isError: workflowError,
    error: workflowErrorDetails,
  } = useWorkflow(workflowSlug ?? null);

  // Execution hook
  const { execute, cancel } = useWorkflowExecution({
    workflowSlug: workflow?.slug || '',
    onComplete: (_finalState) => {
      // Workflow execution completed
    },
    onError: (_error) => {
      // Workflow execution error - errors are displayed in ExecutionPanel
    },
  });
  const validateExecution = useValidateWorkflowExecution(workflow?.slug || '');
  const [executionValidationMessage, setExecutionValidationMessage] = useState<string | null>(null);

  // Load workflow into store
  useEffect(() => {
    if (workflow) {
      setWorkflow(workflow);
    } else if (!workflowSlug) {
      // New workflow - reset store
      resetWorkflow();
    }
  }, [workflow, workflowSlug, setWorkflow, resetWorkflow]);

  /**
   * Handle node drag start from palette
   */
  const handleNodeDragStart = (event: DragEvent, nodeType: NodeTypeMetadata) => {
    event.dataTransfer.setData('application/reactflow', JSON.stringify(nodeType));
    event.dataTransfer.effectAllowed = 'move';
  };

  /**
   * Handle workflow execution
   */
  const handleExecute = async () => {
    if (!workflow?.slug) return;

    const validation = await validateExecution.mutateAsync({});
    if (!validation.can_execute) {
      setExecutionValidationMessage(
        validation.errors[0] || 'Workflow cannot be executed in its current state.'
      );
      return;
    }

    setExecutionValidationMessage(
      validation.warnings[0] || null
    );
    setExecutionPanelOpen(true);
    await execute({});
  };

  /**
   * Handle execution cancel
   */
  const handleCancel = async () => {
    await cancel();
  };

  // Loading state
  if (resourcesLoading || (workflowSlug && workflowLoading)) {
    return (
      <Box
        sx={{
          display: 'flex',
          justifyContent: 'center',
          alignItems: 'center',
          height: '100vh',
        }}
      >
        <CircularProgress />
      </Box>
    );
  }

  // Error state
  if (resourcesError || workflowError) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error">
          {resourcesError && (
            <>
              Failed to load ecosystem resources:{' '}
              {resourcesErrorDetails instanceof Error
                ? resourcesErrorDetails.message
                : 'Unknown error'}
            </>
          )}
          {workflowError && (
            <>
              Failed to load workflow:{' '}
              {workflowErrorDetails instanceof Error
                ? workflowErrorDetails.message
                : 'Unknown error'}
            </>
          )}
        </Alert>
      </Box>
    );
  }

  return (
    <ReactFlowProvider>
      <Box
        sx={{
          display: 'flex',
          flexDirection: 'column',
          height: '100vh',
          overflow: 'hidden',
        }}
      >
        {/* Toolbar */}
        <WorkflowToolbar
          workflowId={workflow?.id}
          ecosystemId={ecosystemId}
          onWorkflowChange={(newWorkflow) => {
            if (newWorkflow) {
              setWorkflow(newWorkflow);
            }
          }}
        />
        
        {/* Main Content Area */}
        <Box
          sx={{
            display: 'flex',
            flex: 1,
            overflow: 'hidden',
          }}
        >
          {/* Left: Node Palette */}
          <NodePalette onNodeDragStart={handleNodeDragStart} />
          
          {/* Center: Workflow Canvas */}
          <Box sx={{ flex: 1, position: 'relative' }}>
            {executionValidationMessage && (
              <Alert severity="warning" sx={{ m: 2, mb: 0 }}>
                {executionValidationMessage}
              </Alert>
            )}
            <WorkflowCanvas />
          </Box>
          
          {/* Right: Execute Button + Configuration Panel */}
          <Box
            sx={{
              display: 'flex',
              flexDirection: 'column',
              height: '100%',
              overflow: 'hidden',
            }}
          >
            {/* Execute Workflow Button */}
            <WorkflowExecuteButton
              onExecute={handleExecute}
              onCancel={handleCancel}
              disabled={!workflow}
              helperText={
                workflow?.input_schema
                  ? 'Execution will be prevalidated against the workflow input schema and runtime policy.'
                  : null
              }
            />
            
            {/* Configuration Panel */}
            <NodeConfigPanel />
          </Box>
        </Box>
        
        {/* Execution Panel (Floating/Drawer) - Now controlled by execute button */}
        {workflow && executionPanelOpen && (
          <ExecutionPanel 
            workflowSlug={workflow.slug}
            open={executionPanelOpen}
            onClose={() => setExecutionPanelOpen(false)}
          />
        )}
      </Box>
    </ReactFlowProvider>
  );
};

export default WorkflowBuilderPage;
