import React, { useCallback, useEffect, useMemo, useState } from 'react'
import CenterFocusStrongIcon from '@mui/icons-material/CenterFocusStrong'
import MapIcon from '@mui/icons-material/Map'
import MapOutlinedIcon from '@mui/icons-material/MapOutlined'
import {
  Box,
  CircularProgress,
  Fade,
  IconButton,
  ToggleButton,
  ToggleButtonGroup,
  Typography,
  alpha,
  useTheme
} from '@mui/material'
import ReactFlow, {
  Background,
  BackgroundVariant,
  ConnectionLineType,
  Controls,
  Edge,
  MiniMap,
  Node,
  NodeTypes,
  Panel,
  ReactFlowProvider,
  useReactFlow
} from 'reactflow'
import 'reactflow/dist/style.css'
import type { SchemaFilterState, SchemaMetadataResponse, SchemaPublicResponse, SchemaTableNodeData, TableStatsResponse } from '../../types/schema'
import {
  LAYOUT_OPTIONS,
  applyLayout,
  createSchemaEdges,
  createSchemaNodes,
  filterEdges,
  filterTables,
  type LayoutType
} from '../../utils/schemaLayout'
import SchemaTableNode from './nodes/SchemaTableNode'
import { GameTooltip } from '../game'
/**
 * Schema Viewer Component
 *
 * React Flow canvas for visualizing database schema.
 * Features:
 * - Interactive node graph
 * - Multiple layout algorithms (Radial, Force, Dagre, Tiered)
 * - Filtering and search
 * - MiniMap and controls
 */

// Register custom node types
const nodeTypes: NodeTypes = {
  schemaTable: SchemaTableNode,
};

interface SchemaViewerInnerProps {
  schema: SchemaMetadataResponse | SchemaPublicResponse;
  stats?: TableStatsResponse;
  filterState: SchemaFilterState;
  onTableSelect?: (tableName: string) => void;
  onTableExpand?: (tableName: string) => void;
  expandedTables: Set<string>;
}

/**
 * Inner component with access to React Flow instance
 */
const SchemaViewerInner: React.FC<SchemaViewerInnerProps> = ({
  schema,
  stats,
  filterState,
  onTableSelect,
  onTableExpand,
  expandedTables,
}) => {
  const theme = useTheme();
  const { fitView } = useReactFlow();

  const [showMiniMap, setShowMiniMap] = useState(false);
  const [layoutType, setLayoutType] = useState<LayoutType>('radial'); // Default to beautiful radial layout

  // Filter tables based on filter state
  const filteredTables = useMemo(() => {
    return filterTables(
      schema.tables,
      filterState.showSystemTables,
      filterState.showEcosystemTables,
      filterState.searchQuery
    );
  }, [schema.tables, filterState]);

  // Create nodes with callbacks
  const nodes = useMemo(() => {
    const baseNodes = createSchemaNodes(
      filteredTables,
      stats?.tables,
      expandedTables,
      filterState.highlightedTable
    );

    // Add callbacks to node data
    return baseNodes.map((node) => ({
      ...node,
      data: {
        ...node.data,
        onToggleExpand: () => onTableExpand?.(node.id),
        onSelect: () => onTableSelect?.(node.id),
      },
    }));
  }, [filteredTables, stats?.tables, expandedTables, filterState.highlightedTable, onTableExpand, onTableSelect]);

  // Filter edges to only visible tables
  const visibleTableNames = useMemo(
    () => new Set(filteredTables.map((t) => t.name)),
    [filteredTables]
  );

  // Create edges with styling based on layout type
  const edges = useMemo(() => {
    const allEdges = createSchemaEdges(schema.relationships);
    const filteredEdgeList = filterEdges(allEdges, visibleTableNames);

    // Use bezier curves for organic layouts (radial/force), smoothstep for structured layouts
    const edgeType = layoutType === 'radial' || layoutType === 'force' ? 'default' : 'smoothstep';
    const strokeWidth = layoutType === 'radial' || layoutType === 'force' ? 1.5 : 2;
    const opacity = layoutType === 'radial' || layoutType === 'force' ? 0.6 : 0.8;

    return filteredEdgeList.map(edge => ({
      ...edge,
      type: edgeType,
      style: {
        ...edge.style,
        strokeWidth,
        opacity,
      },
    }));
  }, [schema.relationships, visibleTableNames, layoutType]);

  // Apply layout using unified layout function
  const { nodes: layoutedNodes, edges: layoutedEdges } = useMemo(() => {
    return applyLayout(nodes, edges, layoutType);
  }, [nodes, edges, layoutType]);

  // Fit view when layout changes
  useEffect(() => {
    const timer = setTimeout(() => {
      fitView({ padding: 0.2, duration: 500 });
    }, 100);
    return () => clearTimeout(timer);
  }, [layoutedNodes.length, layoutType, fitView]);

  const handleFitView = useCallback(() => {
    fitView({ padding: 0.2, duration: 300 });
  }, [fitView]);

  const handleLayoutChange = useCallback(
    (_: React.MouseEvent<HTMLElement>, newLayout: LayoutType | null) => {
      if (newLayout) {
        setLayoutType(newLayout);
      }
    },
    []
  );

  return (
    <Box
      sx={{
        width: '100%',
        height: '100%',
        bgcolor: 'background.default',
      }}
    >
      <ReactFlow
        nodes={layoutedNodes}
        edges={layoutedEdges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.1 }}
        minZoom={0.1}
        maxZoom={2}
        defaultEdgeOptions={{
          type: 'smoothstep',
          animated: false,
        }}
        proOptions={{ hideAttribution: true }}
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
              const nodeData = node.data as SchemaTableNodeData;
              return nodeData.table.category === 'system' ? '#ff9800' : '#4caf50';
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

        {/* Control Panel */}
        <Panel position="top-right">
          <Box
            sx={{
              display: 'flex',
              flexDirection: 'column',
              gap: 1,
              alignItems: 'flex-end',
            }}
          >
            {/* Layout Toggle */}
            <Box
              sx={{
                bgcolor: alpha(theme.palette.background.paper, 0.95),
                backdropFilter: 'blur(8px)',
                borderRadius: 2,
                border: 1,
                borderColor: 'divider',
                boxShadow: 3,
                p: 0.5,
              }}
            >
              <ToggleButtonGroup
                value={layoutType}
                exclusive
                onChange={handleLayoutChange}
                size="small"
                sx={{
                  '& .MuiToggleButton-root': {
                    px: 1.5,
                    py: 0.5,
                    fontSize: '0.75rem',
                    fontWeight: 600,
                    textTransform: 'none',
                    border: 'none',
                    borderRadius: '8px !important',
                    '&.Mui-selected': {
                      bgcolor: alpha(theme.palette.primary.main, 0.15),
                      color: theme.palette.primary.main,
                      '&:hover': {
                        bgcolor: alpha(theme.palette.primary.main, 0.25),
                      },
                    },
                  },
                }}
              >
                {LAYOUT_OPTIONS.map((option) => (
                  <ToggleButton key={option.type} value={option.type}>
                    <GameTooltip title={option.description} arrow placement="bottom">
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                        <span>{option.icon}</span>
                        <span>{option.label}</span>
                      </Box>
                    </GameTooltip>
                  </ToggleButton>
                ))}
              </ToggleButtonGroup>
            </Box>

            {/* View Controls */}
            <Box sx={{ display: 'flex', gap: 0.5 }}>
              <GameTooltip title={showMiniMap ? 'Hide Mini Map' : 'Show Mini Map'} arrow>
                <IconButton
                  onClick={() => setShowMiniMap(!showMiniMap)}
                  size="small"
                  sx={{
                    bgcolor: alpha(theme.palette.background.paper, 0.95),
                    backdropFilter: 'blur(8px)',
                    border: 1,
                    borderColor: 'divider',
                    boxShadow: 2,
                    '&:hover': {
                      bgcolor: 'action.hover',
                      boxShadow: 4,
                    },
                  }}
                >
                  {showMiniMap ? <MapIcon /> : <MapOutlinedIcon />}
                </IconButton>
              </GameTooltip>

              <GameTooltip title="Fit View" arrow>
                <IconButton
                  onClick={handleFitView}
                  size="small"
                  sx={{
                    bgcolor: alpha(theme.palette.background.paper, 0.95),
                    backdropFilter: 'blur(8px)',
                    border: 1,
                    borderColor: 'divider',
                    boxShadow: 2,
                    '&:hover': {
                      bgcolor: 'action.hover',
                      boxShadow: 4,
                    },
                  }}
                >
                  <CenterFocusStrongIcon />
                </IconButton>
              </GameTooltip>
            </Box>
          </Box>
        </Panel>

        {/* Summary Panel */}
        <Panel position="bottom-left">
          <Box
            sx={{
              bgcolor: alpha(theme.palette.background.paper, 0.95),
              backdropFilter: 'blur(8px)',
              border: 1,
              borderColor: 'divider',
              borderRadius: 2,
              p: 1.5,
              boxShadow: 3,
              minWidth: 280,
            }}
          >
            <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}>
              <Typography variant="caption" sx={{ fontWeight: 700, fontSize: '0.75rem' }}>
                Schema Overview
              </Typography>
              <Typography
                variant="caption"
                sx={{
                  px: 1,
                  py: 0.25,
                  borderRadius: 1,
                  bgcolor: alpha(theme.palette.primary.main, 0.1),
                  color: theme.palette.primary.main,
                  fontWeight: 600,
                  fontSize: '0.65rem',
                }}
              >
                {LAYOUT_OPTIONS.find(o => o.type === layoutType)?.icon}{' '}
                {LAYOUT_OPTIONS.find(o => o.type === layoutType)?.label} Layout
              </Typography>
            </Box>
            <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap' }}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                <Box
                  sx={{
                    width: 10,
                    height: 10,
                    borderRadius: '3px',
                    bgcolor: '#ff9800',
                    boxShadow: `0 0 4px ${alpha('#ff9800', 0.5)}`,
                  }}
                />
                <Typography variant="caption" sx={{ color: 'text.secondary', fontWeight: 500 }}>
                  {schema.summary.system_tables} System
                </Typography>
              </Box>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                <Box
                  sx={{
                    width: 10,
                    height: 10,
                    borderRadius: '3px',
                    bgcolor: '#4caf50',
                    boxShadow: `0 0 4px ${alpha('#4caf50', 0.5)}`,
                  }}
                />
                <Typography variant="caption" sx={{ color: 'text.secondary', fontWeight: 500 }}>
                  {schema.summary.ecosystem_tables} Ecosystem
                </Typography>
              </Box>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                <Box
                  sx={{
                    width: 10,
                    height: 2,
                    bgcolor: '#9c27b0',
                    borderRadius: 1,
                  }}
                />
                <Typography variant="caption" sx={{ color: 'text.secondary', fontWeight: 500 }}>
                  {schema.summary.total_relationships} Relations
                </Typography>
              </Box>
            </Box>
            {filteredTables.length !== schema.tables.length && (
              <Typography
                variant="caption"
                sx={{
                  color: 'text.disabled',
                  display: 'block',
                  mt: 0.75,
                  pt: 0.75,
                  borderTop: 1,
                  borderColor: 'divider',
                }}
              >
                Filtered: {filteredTables.length} of {schema.tables.length} tables visible
              </Typography>
            )}
          </Box>
        </Panel>
      </ReactFlow>
    </Box>
  );
};

/**
 * Schema Viewer with Loading State
 */
interface SchemaViewerProps {
  schema: SchemaMetadataResponse | SchemaPublicResponse | null;
  stats?: TableStatsResponse | null;
  isLoading?: boolean;
  error?: string | null;
  filterState: SchemaFilterState;
  onTableSelect?: (tableName: string) => void;
  onTableExpand?: (tableName: string) => void;
  expandedTables: Set<string>;
}

export const SchemaViewer: React.FC<SchemaViewerProps> = ({
  schema,
  stats,
  isLoading,
  error,
  filterState,
  onTableSelect,
  onTableExpand,
  expandedTables,
}) => {
  if (isLoading) {
    return (
      <Box
        sx={{
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          height: '100%',
          gap: 2,
        }}
      >
        <CircularProgress />
        <Typography variant="body2" color="text.secondary">
          Loading schema...
        </Typography>
      </Box>
    );
  }

  if (error) {
    return (
      <Box
        sx={{
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          height: '100%',
          gap: 2,
        }}
      >
        <Typography variant="h6" color="error">
          Error Loading Schema
        </Typography>
        <Typography variant="body2" color="text.secondary">
          {error}
        </Typography>
      </Box>
    );
  }

  if (!schema) {
    return (
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          height: '100%',
        }}
      >
        <Typography variant="body2" color="text.secondary">
          No schema data available
        </Typography>
      </Box>
    );
  }

  return (
    <ReactFlowProvider>
      <SchemaViewerInner
        schema={schema}
        stats={stats || undefined}
        filterState={filterState}
        onTableSelect={onTableSelect}
        onTableExpand={onTableExpand}
        expandedTables={expandedTables}
      />
    </ReactFlowProvider>
  );
};

export default SchemaViewer;
