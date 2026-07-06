import React, { useCallback, useEffect, useMemo } from 'react'
import { Box, Typography, useTheme } from '@mui/material'
import ReactFlow, {
  Background,
  BackgroundVariant,
  Controls,
  type Edge,
  MarkerType,
  MiniMap,
  type NodeTypes,
  ReactFlowProvider,
  useEdgesState,
  useNodesState,
  type ReactFlowInstance,
  type Node,
} from 'reactflow'
import 'reactflow/dist/style.css'
import { NODE_TYPES, getNodeTypeMetadata } from '../../constants/nodeTypes'
import type { WorkflowNodeData } from '../../types/workflows'
import WorkflowNode from './nodes/WorkflowNode'
import {
  coerceReactFlowDefinition,
  filterEdgesForNodeSet,
  prepareReactFlowNodesForPublicDiscover,
  resolveReactFlowShapeType,
} from '../../utils/workflowDiscover'

const nodeTypes: NodeTypes = Object.keys(NODE_TYPES).reduce(
  (acc, nodeType) => {
    acc[nodeType] = WorkflowNode
    return acc
  },
  { default: WorkflowNode } as NodeTypes,
)

export interface PublicWorkflowGraphPreviewProps {
  /** Saved editor state from the workflow record */
  reactflowDefinition: unknown
  /** Shown in empty / error states */
  title?: string
  /** Used to replace literal ecosystem ids in node config previews */
  ecosystemName?: string
  ecosystemSlug?: string
}

function PublicWorkflowGraphPreviewInner({
  reactflowDefinition,
  title = 'Workflow graph',
  ecosystemName,
  ecosystemSlug,
}: PublicWorkflowGraphPreviewProps) {
  const theme = useTheme()
  const coerced = useMemo(() => coerceReactFlowDefinition(reactflowDefinition), [reactflowDefinition])
  const initialNodes = useMemo(() => {
    if (!coerced?.nodes?.length) return [] as Node<WorkflowNodeData>[]
    return prepareReactFlowNodesForPublicDiscover(coerced.nodes as Node<WorkflowNodeData>[], {
      ecosystemName,
      ecosystemSlug,
    })
  }, [coerced, ecosystemName, ecosystemSlug])
  const initialEdges = useMemo(() => {
    const edges = (coerced?.edges || []) as Edge[]
    const ids = new Set(initialNodes.map((n) => String(n.id)))
    return filterEdgesForNodeSet(edges, ids)
  }, [coerced, initialNodes])

  const [nodes, setNodes, onNodesChange] = useNodesState(initialNodes)
  const [edges, setEdges, onEdgesChange] = useEdgesState(initialEdges)

  useEffect(() => {
    setNodes(initialNodes)
    setEdges(initialEdges)
  }, [initialNodes, initialEdges, setNodes, setEdges])

  const onInit = useCallback((instance: ReactFlowInstance) => {
    if (initialNodes.length === 0) return
    window.requestAnimationFrame(() => {
      instance.fitView({ padding: 0.2, maxZoom: 1.25, minZoom: 0.15 })
    })
  }, [initialNodes.length])

  if (!coerced || initialNodes.length === 0) {
    return (
      <Box
        sx={{
          minHeight: 200,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          px: 2,
          py: 4,
          bgcolor: 'rgba(0,0,0,0.2)',
          borderRadius: 1,
          border: '1px dashed',
          borderColor: 'divider',
        }}
      >
        <Typography variant="body2" sx={{ color: 'var(--game-text-muted)', textAlign: 'center' }}>
          {title}: no visual graph is stored for this workflow, or the saved layout is empty.
        </Typography>
      </Box>
    )
  }

  return (
    <Box
      sx={{
        width: '100%',
        height: { xs: 360, sm: 440 },
        minHeight: 320,
        borderRadius: 'var(--game-radius-md)',
        overflow: 'hidden',
        border: '1px solid var(--game-border-subtle)',
        bgcolor: 'var(--game-surface-dark)',
      }}
    >
      <ReactFlow
        nodes={nodes}
        edges={edges}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        onInit={onInit}
        nodeTypes={nodeTypes}
        nodesDraggable={false}
        nodesConnectable={false}
        elementsSelectable
        panOnScroll
        zoomOnScroll
        zoomOnPinch
        fitView={false}
        deleteKeyCode={null}
        multiSelectionKeyCode={null}
        defaultEdgeOptions={{
          type: 'smoothstep',
          animated: false,
          markerEnd: {
            type: MarkerType.ArrowClosed,
            width: 20,
            height: 20,
          },
        }}
        proOptions={{ hideAttribution: true }}
      >
        <Background
          variant={BackgroundVariant.Dots}
          gap={15}
          size={1}
          color="var(--game-border-medium)"
        />
        <Controls showInteractive={false} />
        <MiniMap
          pannable
          zoomable
          nodeColor={(node) => {
            const data = node.data as WorkflowNodeData | undefined
            const typeKey = resolveReactFlowShapeType(node.type, data)
            return getNodeTypeMetadata(typeKey)?.color ?? '#2196f3'
          }}
          maskColor="rgba(0, 0, 0, 0.55)"
          style={{
            backgroundColor: 'var(--game-surface-medium)',
            border: '1px solid var(--game-border-subtle)',
          }}
        />
      </ReactFlow>
    </Box>
  )
}

/**
 * Read-only React Flow preview for public discover (pan/zoom only; no edit or execute).
 */
export function PublicWorkflowGraphPreview(props: PublicWorkflowGraphPreviewProps) {
  return (
    <ReactFlowProvider>
      <PublicWorkflowGraphPreviewInner {...props} />
    </ReactFlowProvider>
  )
}
