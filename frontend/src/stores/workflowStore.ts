import { Edge, Node, addEdge as reactFlowAddEdge } from 'reactflow'
import { create } from 'zustand'
import { devtools } from 'zustand/middleware'
import { resolveReactFlowShapeType } from '../utils/workflowDiscover'
import type { Agent, ExecutionProgress, FileProvider, LangGraphWorkflow, NodeExecutionStatus, Prompt, Tool, ValidationError, ValidationWarning, VectorProvider, WorkflowNodeData, WorkflowStore } from '../types/workflows'
/**
 * Zustand Store for Workflow State Management
 * 
 * This store manages the complete state of the workflow builder,
 * including nodes, edges, execution state, and ecosystem resources.
 * 
 * Following Zustand best practices:
 * - Single store for workflow-related state
 * - Immutable state updates
 * - Selector-based subscriptions
 * - TypeScript for type safety
 */



/**
 * Create the workflow store with devtools middleware for debugging
 */
export const useWorkflowStore = create<WorkflowStore>()(
  devtools(
    (set, get) => ({
      // ─── Initial State ────────────────────────────────────────────────

      currentWorkflow: null,
      nodes: [],
      edges: [],
      selectedNode: null,
      selectedEdge: null,
      isExecuting: false,
      executionProgress: null,
      validationErrors: [],
      validationWarnings: [],
      agents: [],
      tools: [],
      prompts: [],
      vectorProviders: [],
      fileProviders: [],

      // History for undo/redo
      history: [],
      historyIndex: -1,
      canUndo: false,
      canRedo: false,

      // ─── Workflow Management ──────────────────────────────────────────

      setWorkflow: (workflow) => {
        const rawNodes = workflow?.reactflow_definition?.nodes || [];
        // Align React Flow `type` with palette keys (handles default/workflow_node and backend names).
        const nodes = rawNodes.map((node) => {
          const effectiveType = resolveReactFlowShapeType(node.type, node.data as WorkflowNodeData);
          return { ...node, type: effectiveType };
        });
        set({
          currentWorkflow: workflow,
          nodes,
          edges: workflow?.reactflow_definition?.edges || [],
          selectedNode: null,
          selectedEdge: null,
          validationErrors: [],
          validationWarnings: [],
        }, false, 'setWorkflow');
      },

      updateWorkflowMetadata: (metadata) => {
        const { currentWorkflow } = get();
        if (!currentWorkflow) return;

        set({
          currentWorkflow: {
            ...currentWorkflow,
            ...metadata,
          },
        }, false, 'updateWorkflowMetadata');
      },

      // ─── Node Management ──────────────────────────────────────────────

      addNode: (node) => {
        get().pushHistory();
        set((state) => ({
          nodes: [...state.nodes, node],
        }), false, 'addNode');
      },

      updateNode: (id, data) => {
        // Don't push history for status updates (execution state)
        // Only push for actual data changes
        if (!('status' in data) && !('executionTime' in data) && !('error' in data)) {
          get().pushHistory();
        }
        set((state) => ({
          nodes: state.nodes.map((node) =>
            node.id === id
              ? { ...node, data: { ...node.data, ...data } }
              : node
          ),
        }), false, 'updateNode');
      },

      deleteNode: (id) => {
        get().pushHistory();
        set((state) => ({
          nodes: state.nodes.filter((node) => node.id !== id),
          edges: state.edges.filter(
            (edge) => edge.source !== id && edge.target !== id
          ),
          selectedNode: state.selectedNode?.id === id ? null : state.selectedNode,
        }), false, 'deleteNode');
      },

      setNodes: (nodes) => {
        // Only push history if this is a significant change (not just position updates)
        const { nodes: currentNodes } = get();
        const nodesChanged = nodes.length !== currentNodes.length ||
          nodes.some((n, i) => currentNodes[i]?.id !== n.id);
        if (nodesChanged) {
          get().pushHistory();
        }
        set({ nodes }, false, 'setNodes');
      },

      // ─── Edge Management ──────────────────────────────────────────────

      addEdge: (edge) => {
        get().pushHistory();
        set((state) => ({
          edges: reactFlowAddEdge(edge, state.edges),
        }), false, 'addEdge');
      },

      deleteEdge: (id) => {
        get().pushHistory();
        set((state) => ({
          edges: state.edges.filter((edge) => edge.id !== id),
          selectedEdge: state.selectedEdge?.id === id ? null : state.selectedEdge,
        }), false, 'deleteEdge');
      },

      setEdges: (edges) => {
        // Only push history if edges actually changed
        const { edges: currentEdges } = get();
        const edgesChanged = edges.length !== currentEdges.length ||
          edges.some((e, i) => currentEdges[i]?.id !== e.id);
        if (edgesChanged) {
          get().pushHistory();
        }
        set({ edges }, false, 'setEdges');
      },

      // ─── Selection ────────────────────────────────────────────────────

      selectNode: (node) => {
        set({
          selectedNode: node,
          selectedEdge: null,
        }, false, 'selectNode');
      },

      selectEdge: (edge) => {
        set({
          selectedEdge: edge,
          selectedNode: null,
        }, false, 'selectEdge');
      },

      // ─── Execution ────────────────────────────────────────────────────

      setExecuting: (isExecuting) => {
        set({ isExecuting }, false, 'setExecuting');
      },

      setExecutionProgress: (progress) => {
        set({ executionProgress: progress }, false, 'setExecutionProgress');
      },

      updateNodeStatus: (nodeId, status, executionTime, error) => {
        set((state) => ({
          nodes: state.nodes.map((node) =>
            node.id === nodeId
              ? {
                  ...node,
                  data: {
                    ...node.data,
                    status,
                    executionTime,
                    error,
                  },
                }
              : node
          ),
        }), false, 'updateNodeStatus');
      },

      // ─── Validation ───────────────────────────────────────────────────

      setValidationErrors: (errors) => {
        set({ validationErrors: errors }, false, 'setValidationErrors');
      },

      setValidationWarnings: (warnings) => {
        set({ validationWarnings: warnings }, false, 'setValidationWarnings');
      },

      // ─── Resources ────────────────────────────────────────────────────

      setAgents: (agents) => {
        set({ agents }, false, 'setAgents');
      },

      setTools: (tools) => {
        set({ tools }, false, 'setTools');
      },

      setPrompts: (prompts) => {
        set({ prompts }, false, 'setPrompts');
      },

      setVectorProviders: (providers) => {
        set({ vectorProviders: providers }, false, 'setVectorProviders');
      },

      setFileProviders: (providers) => {
        set({ fileProviders: providers }, false, 'setFileProviders');
      },

      // ─── Actions ──────────────────────────────────────────────────────

      saveWorkflow: async () => {
        // This will be implemented with React Query mutations
        // Placeholder for now
        console.log('saveWorkflow called');
      },

      executeWorkflow: async (inputState) => {
        // This will be implemented with SSE streaming
        // Placeholder for now
        console.log('executeWorkflow called with input:', inputState);
      },

      validateWorkflow: async () => {
        // This will be implemented with API validation
        // Placeholder for now
        console.log('validateWorkflow called');
      },

      resetWorkflow: () => {
        set({
          currentWorkflow: null,
          nodes: [],
          edges: [],
          selectedNode: null,
          selectedEdge: null,
          isExecuting: false,
          executionProgress: null,
          validationErrors: [],
          validationWarnings: [],
          history: [],
          historyIndex: -1,
          canUndo: false,
          canRedo: false,
        }, false, 'resetWorkflow');
      },

      // ─── History (Undo/Redo) ──────────────────────────────────────────

      pushHistory: () => {
        const { nodes, edges, history, historyIndex } = get();
        // Create snapshot of current state
        const snapshot = {
          nodes: JSON.parse(JSON.stringify(nodes)),
          edges: JSON.parse(JSON.stringify(edges)),
        };
        // Truncate any future history if we're not at the end
        const newHistory = history.slice(0, historyIndex + 1);
        newHistory.push(snapshot);
        // Limit history size to prevent memory issues
        const maxHistory = 50;
        if (newHistory.length > maxHistory) {
          newHistory.shift();
        }
        set({
          history: newHistory,
          historyIndex: newHistory.length - 1,
          canUndo: newHistory.length > 1,
          canRedo: false,
        }, false, 'pushHistory');
      },

      undo: () => {
        const { history, historyIndex } = get();
        if (historyIndex <= 0) return;

        const newIndex = historyIndex - 1;
        const snapshot = history[newIndex];
        if (!snapshot) return;

        set({
          nodes: JSON.parse(JSON.stringify(snapshot.nodes)),
          edges: JSON.parse(JSON.stringify(snapshot.edges)),
          historyIndex: newIndex,
          canUndo: newIndex > 0,
          canRedo: true,
          selectedNode: null,
          selectedEdge: null,
        }, false, 'undo');
      },

      redo: () => {
        const { history, historyIndex } = get();
        if (historyIndex >= history.length - 1) return;

        const newIndex = historyIndex + 1;
        const snapshot = history[newIndex];
        if (!snapshot) return;

        set({
          nodes: JSON.parse(JSON.stringify(snapshot.nodes)),
          edges: JSON.parse(JSON.stringify(snapshot.edges)),
          historyIndex: newIndex,
          canUndo: true,
          canRedo: newIndex < history.length - 1,
          selectedNode: null,
          selectedEdge: null,
        }, false, 'redo');
      },

      clearHistory: () => {
        set({
          history: [],
          historyIndex: -1,
          canUndo: false,
          canRedo: false,
        }, false, 'clearHistory');
      },
    }),
    {
      name: 'workflow-store',
      enabled: process.env.NODE_ENV === 'development',
    }
  )
);

// ─── Selector Hooks ─────────────────────────────────────────────────

/**
 * Custom hooks for selecting specific parts of the store
 * These prevent unnecessary re-renders by only subscribing to what's needed
 */

export const useCurrentWorkflow = () =>
  useWorkflowStore((state) => state.currentWorkflow);

export const useWorkflowNodes = () =>
  useWorkflowStore((state) => state.nodes);

export const useWorkflowEdges = () =>
  useWorkflowStore((state) => state.edges);

export const useSelectedNode = () =>
  useWorkflowStore((state) => state.selectedNode);

export const useSelectedEdge = () =>
  useWorkflowStore((state) => state.selectedEdge);

export const useIsExecuting = () =>
  useWorkflowStore((state) => state.isExecuting);

export const useExecutionProgress = () =>
  useWorkflowStore((state) => state.executionProgress);

export const useValidationState = () =>
  useWorkflowStore((state) => ({
    errors: state.validationErrors,
    warnings: state.validationWarnings,
  }));

export const useHistoryState = () =>
  useWorkflowStore((state) => ({
    canUndo: state.canUndo,
    canRedo: state.canRedo,
  }));

export const useEcosystemResources = () =>
  useWorkflowStore((state) => ({
    agents: state.agents,
    tools: state.tools,
    prompts: state.prompts,
    vectorProviders: state.vectorProviders,
    fileProviders: state.fileProviders,
  }));

// ─── Action Hooks ───────────────────────────────────────────────────

/**
 * Hooks for accessing store actions
 * These are stable and won't cause re-renders
 */

export const useWorkflowActions = () =>
  useWorkflowStore((state) => ({
    setWorkflow: state.setWorkflow,
    updateWorkflowMetadata: state.updateWorkflowMetadata,
    addNode: state.addNode,
    updateNode: state.updateNode,
    deleteNode: state.deleteNode,
    setNodes: state.setNodes,
    addEdge: state.addEdge,
    deleteEdge: state.deleteEdge,
    setEdges: state.setEdges,
    selectNode: state.selectNode,
    selectEdge: state.selectEdge,
    setExecuting: state.setExecuting,
    setExecutionProgress: state.setExecutionProgress,
    updateNodeStatus: state.updateNodeStatus,
    setValidationErrors: state.setValidationErrors,
    setValidationWarnings: state.setValidationWarnings,
    setAgents: state.setAgents,
    setTools: state.setTools,
    setPrompts: state.setPrompts,
    setVectorProviders: state.setVectorProviders,
    setFileProviders: state.setFileProviders,
    saveWorkflow: state.saveWorkflow,
    executeWorkflow: state.executeWorkflow,
    validateWorkflow: state.validateWorkflow,
    resetWorkflow: state.resetWorkflow,
    // History actions
    undo: state.undo,
    redo: state.redo,
    pushHistory: state.pushHistory,
    clearHistory: state.clearHistory,
  }));


