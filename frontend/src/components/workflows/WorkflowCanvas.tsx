import React, { DragEvent, useCallback, useRef, useState } from 'react'
import MapIcon from '@mui/icons-material/Map'
import MapOutlinedIcon from '@mui/icons-material/MapOutlined'
import { Box, IconButton, useTheme } from '@mui/material'
import { GameTooltip } from '../game'
import ReactFlow, {
  Background,
  BackgroundVariant,
  Connection,
  Controls,
  Edge,
  MarkerType,
  MiniMap,
  Node,
  NodeTypes,
  OnConnect,
  OnEdgesChange,
  OnNodesChange,
  Panel,
  addEdge
} from 'reactflow'
import 'reactflow/dist/style.css'
import { getNodeTypeMetadata, NODE_TYPES } from '../../constants/nodeTypes'
import { resolveReactFlowShapeType } from '../../utils/workflowDiscover'
import { useWorkflowStore } from '../../stores/workflowStore'
import { useRegisterAction } from '../../hotkeys'
import type { NodeTypeMetadata, WorkflowNodeData } from '../../types/workflows'
import WorkflowNode from './nodes/WorkflowNode'
/**
 * Workflow Canvas Component
 * 
 * Main ReactFlow canvas for building workflows visually.
 * Integrates with Zustand store for state management.
 * 
 * Features:
 * - Drag-and-drop node placement
 * - Node and edge management
 * - Selection handling
 * - Auto-layout
 * - Mini-map and controls
 */

// Register custom node types: every NODE_TYPES key uses WorkflowNode so category styling applies.
// 'default' fallback ensures unknown or legacy types (e.g. workflow_node) still render with WorkflowNode,
// which can resolve metadata from data.type and show "Unknown node type" if needed.
const nodeTypes: NodeTypes = Object.keys(NODE_TYPES).reduce(
  (acc, nodeType) => {
    acc[nodeType] = WorkflowNode;
    return acc;
  },
  { default: WorkflowNode } as NodeTypes
);

// Add a version key to force React to re-render nodes when component changes
const NODE_VERSION = 'v2.0'; // Increment this when WorkflowNode design changes

interface WorkflowCanvasProps {
  onNodeClick?: (node: Node<WorkflowNodeData>) => void;
  onEdgeClick?: (edge: Edge) => void;
  onCanvasClick?: () => void;
}

/**
 * Generate unique node ID
 */
let nodeIdCounter = 0;
const generateNodeId = () => {
  nodeIdCounter += 1;
  return `node_${nodeIdCounter}_${Date.now()}`;
};

/**
 * Main Workflow Canvas Component
 */
export const WorkflowCanvas: React.FC<WorkflowCanvasProps> = ({
  onNodeClick,
  onEdgeClick,
  onCanvasClick,
}) => {
  const theme = useTheme();
  const reactFlowWrapper = useRef<HTMLDivElement>(null);
  const [reactFlowInstance, setReactFlowInstance] = React.useState<any>(null);
  const [showMiniMap, setShowMiniMap] = useState(false);

  // Zustand store
  const nodes = useWorkflowStore((state) => state.nodes);
  const edges = useWorkflowStore((state) => state.edges);
  const setNodes = useWorkflowStore((state) => state.setNodes);
  const setEdges = useWorkflowStore((state) => state.setEdges);
  const addEdgeAction = useWorkflowStore((state) => state.addEdge);
  const selectNode = useWorkflowStore((state) => state.selectNode);
  const selectEdge = useWorkflowStore((state) => state.selectEdge);
  // Undo/redo as registered, page-scoped hotkey actions. The dispatcher
  // (useHotkeys) is focus-aware and applies the configured bindings
  // (mod+z / mod+shift+z by default); read store state at run time to avoid
  // stale closures. Active only while the canvas is mounted.
  useRegisterAction(
    {
      id: 'undo',
      label: 'Undo',
      scope: 'workflow-canvas',
      defaultKeys: 'mod+z',
      run: () => {
        const s = useWorkflowStore.getState()
        if (s.canUndo) s.undo()
      },
    },
    [],
  )
  useRegisterAction(
    {
      id: 'redo',
      label: 'Redo',
      scope: 'workflow-canvas',
      defaultKeys: 'mod+shift+z',
      run: () => {
        const s = useWorkflowStore.getState()
        if (s.canRedo) s.redo()
      },
    },
    [],
  )

  /**
   * Handle node changes (position, selection, etc.)
   */
  const onNodesChange: OnNodesChange = useCallback(
    (changes) => {
      // Apply changes to nodes
      const updatedNodes = [...nodes];
      
      changes.forEach((change) => {
        const index = updatedNodes.findIndex((n) => n.id === change.id);
        if (index === -1) return;

        switch (change.type) {
          case 'position':
            if (change.position) {
              updatedNodes[index] = {
                ...updatedNodes[index],
                position: change.position,
              };
            }
            break;
          case 'dimensions':
            if (change.dimensions) {
              updatedNodes[index] = {
                ...updatedNodes[index],
                width: change.dimensions.width,
                height: change.dimensions.height,
              };
            }
            break;
          case 'remove':
            updatedNodes.splice(index, 1);
            break;
          case 'select':
            updatedNodes[index] = {
              ...updatedNodes[index],
              selected: change.selected,
            };
            if (change.selected) {
              selectNode(updatedNodes[index]);
            }
            break;
        }
      });

      setNodes(updatedNodes);
    },
    [nodes, setNodes, selectNode]
  );

  /**
   * Handle edge changes (selection, removal, etc.)
   */
  const onEdgesChange: OnEdgesChange = useCallback(
    (changes) => {
      const updatedEdges = [...edges];
      
      changes.forEach((change) => {
        const index = updatedEdges.findIndex((e) => e.id === change.id);
        if (index === -1) return;

        switch (change.type) {
          case 'remove':
            updatedEdges.splice(index, 1);
            break;
          case 'select':
            updatedEdges[index] = {
              ...updatedEdges[index],
              selected: change.selected,
            };
            if (change.selected) {
              selectEdge(updatedEdges[index]);
            }
            break;
        }
      });

      setEdges(updatedEdges);
    },
    [edges, setEdges, selectEdge]
  );

  /**
   * Handle new connection
   */
  const onConnect: OnConnect = useCallback(
    (connection: Connection) => {
      const newEdge: Edge = {
        id: `edge_${connection.source}_${connection.target}_${Date.now()}`,
        source: connection.source!,
        target: connection.target!,
        sourceHandle: connection.sourceHandle,
        targetHandle: connection.targetHandle,
        type: 'smoothstep',
        animated: false,
        markerEnd: {
          type: MarkerType.ArrowClosed,
          width: 20,
          height: 20,
        },
      };
      
      addEdgeAction(newEdge);
    },
    [addEdgeAction]
  );

  /**
   * Handle drag over (required for drop to work)
   */
  const onDragOver = useCallback((event: DragEvent) => {
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
  }, []);

  /**
   * Handle drop (add new node)
   */
  const onDrop = useCallback(
    (event: DragEvent) => {
      event.preventDefault();

      if (!reactFlowWrapper.current || !reactFlowInstance) return;

      // Get node type from drag data
      const nodeTypeData = event.dataTransfer.getData('application/reactflow');
      if (!nodeTypeData) return;

      const nodeMetadata: NodeTypeMetadata = JSON.parse(nodeTypeData);

      // Calculate position
      const reactFlowBounds = reactFlowWrapper.current.getBoundingClientRect();
      const position = reactFlowInstance.project({
        x: event.clientX - reactFlowBounds.left,
        y: event.clientY - reactFlowBounds.top,
      });

      // Create new node: ReactFlow node.type must match a key in nodeTypes so our
      // WorkflowNode component is used and can resolve metadata (color, icon, shape).
      const newNode: Node<WorkflowNodeData> = {
        id: generateNodeId(),
        type: nodeMetadata.type,
        position,
        data: {
          label: nodeMetadata.label,
          type: nodeMetadata.type,
          config: {},
        },
      };

      setNodes([...nodes, newNode]);
    },
    [reactFlowInstance, nodes, setNodes]
  );

  /**
   * Handle node click
   */
  const handleNodeClick = useCallback(
    (event: React.MouseEvent, node: Node<WorkflowNodeData>) => {
      selectNode(node);
      onNodeClick?.(node);
    },
    [selectNode, onNodeClick]
  );

  /**
   * Handle edge click
   */
  const handleEdgeClick = useCallback(
    (event: React.MouseEvent, edge: Edge) => {
      selectEdge(edge);
      onEdgeClick?.(edge);
    },
    [selectEdge, onEdgeClick]
  );

  /**
   * Handle canvas click (deselect)
   */
  const handlePaneClick = useCallback(() => {
    selectNode(null);
    selectEdge(null);
    onCanvasClick?.();
  }, [selectNode, selectEdge, onCanvasClick]);

  return (
    <Box
      ref={reactFlowWrapper}
      sx={{
        width: '100%',
        height: '100%',
        bgcolor: 'var(--game-surface-dark)',
      }}
    >
      <ReactFlow
        nodes={nodes}
        edges={edges}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        onConnect={onConnect}
        onInit={setReactFlowInstance}
        onDrop={onDrop}
        onDragOver={onDragOver}
        onNodeClick={handleNodeClick}
        onEdgeClick={handleEdgeClick}
        onPaneClick={handlePaneClick}
        nodeTypes={nodeTypes}
        fitView
        snapToGrid
        snapGrid={[15, 15]}
        defaultEdgeOptions={{
          type: 'smoothstep',
          animated: false,
          markerEnd: {
            type: MarkerType.ArrowClosed,
            width: 20,
            height: 20,
          },
        }}
        deleteKeyCode={['Backspace', 'Delete']}
        multiSelectionKeyCode="Shift"
      >
        <Background
          variant={BackgroundVariant.Dots}
          gap={15}
          size={1}
          color="var(--game-border-medium)"
        />
        <Controls />

        {/* Toggleable MiniMap */}
        {showMiniMap && (
          <MiniMap
            nodeColor={(node) => {
              const nodeData = node.data as WorkflowNodeData;
              const typeKey = resolveReactFlowShapeType(node.type, nodeData);
              const metadata = getNodeTypeMetadata(typeKey);
              return metadata?.color ?? '#2196f3';
            }}
            maskColor="rgba(0, 0, 0, 0.6)"
            style={{
              backgroundColor: 'var(--game-surface-medium)',
              border: '1px solid var(--game-border-subtle)',
            }}
            pannable
            zoomable
          />
        )}

        {/* MiniMap Toggle Button */}
        <Panel position="top-right">
          <GameTooltip title={showMiniMap ? "Hide Mini Map" : "Show Mini Map"} arrow>
            <IconButton
              onClick={() => setShowMiniMap(!showMiniMap)}
              size="small"
              sx={{
                bgcolor: 'var(--game-surface-medium)',
                border: '1px solid var(--game-border-subtle)',
                color: 'var(--game-text-primary)',
                boxShadow: 2,
                '&:hover': {
                  bgcolor: 'var(--game-surface-light)',
                  boxShadow: 4,
                },
              }}
            >
              {showMiniMap ? <MapIcon /> : <MapOutlinedIcon />}
            </IconButton>
          </GameTooltip>
        </Panel>
      </ReactFlow>
    </Box>
  );
};

export default WorkflowCanvas;

