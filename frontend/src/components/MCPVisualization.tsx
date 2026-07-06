import React, { useEffect, useRef, useState } from 'react'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import CodeIcon from '@mui/icons-material/Code'
import ErrorIcon from '@mui/icons-material/Error'
import SettingsIcon from '@mui/icons-material/Settings'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Box,
  Button,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  Grid,
  Paper,
  Typography,
  useTheme
} from '@mui/material'
import { ArcElement, Chart as ChartJS, Legend, Tooltip } from 'chart.js'
import { Doughnut } from 'react-chartjs-2'
import { GameChip, GameDialog } from './game'

// Register Chart.js components
ChartJS.register(ArcElement, Tooltip, Legend);

// ============================================================================
// Types
// ============================================================================

interface MCPServerInstance {
  id: number;
  instance_name: string;
  definition_name?: string;
  status: string;
  enabled: boolean;
  discovered_tool_count: number;
  connection_config?: any;
  region?: string;
  last_tool_sync?: string;
  last_error?: string;
}

interface MCPTool {
  tool_name: string;
  description: string;
  enabled: boolean;
  input_schema?: any;
  first_discovered?: string;
  last_discovered?: string;
}

interface MCPVisualizationProps {
  servers: MCPServerInstance[];
  serverTools: Record<number, MCPTool[]>;
  onServerClick?: (server: MCPServerInstance) => void;
  onToolClick?: (server: MCPServerInstance, tool: MCPTool) => void;
  height?: number | string;
  maxToolsToDisplay?: number; // Performance: limit tools displayed
}

interface ModalData {
  type: 'server' | 'tool';
  server: MCPServerInstance;
  tool?: MCPTool;
}

// ============================================================================
// Color Palette (Darker, more saturated Material Design colors)
// ============================================================================

const SERVER_COLORS = [
  '#1976D2', // Blue
  '#388E3C', // Green
  '#F57C00', // Orange
  '#7B1FA2', // Purple
  '#D32F2F', // Red
  '#0097A7', // Cyan
  '#FBC02D', // Yellow
  '#C2185B', // Pink
  '#303F9F', // Indigo
  '#689F38', // Light Green
  '#FFA000', // Amber
  '#512DA8', // Deep Purple
  '#00796B', // Teal
  '#5D4037', // Brown
  '#455A64', // Blue Grey
  '#E64A19', // Deep Orange
  '#1565C0', // Dark Blue
  '#6A1B9A', // Dark Purple
  '#AD1457', // Dark Pink
  '#00838F', // Dark Cyan
];

const lighten = (color: string, amount: number = 0.3): string => {
  // Lighten by mixing with white - convert hex to RGB, interpolate with white
  const hex = color.replace('#', '');
  const r = parseInt(hex.substr(0, 2), 16);
  const g = parseInt(hex.substr(2, 2), 16);
  const b = parseInt(hex.substr(4, 2), 16);
  
  // Mix with white (255, 255, 255)
  const newR = Math.round(r + (255 - r) * amount);
  const newG = Math.round(g + (255 - g) * amount);
  const newB = Math.round(b + (255 - b) * amount);
  
  return `#${newR.toString(16).padStart(2, '0')}${newG.toString(16).padStart(2, '0')}${newB.toString(16).padStart(2, '0')}`;
};

const darken = (color: string, amount: number = 0.2): string => {
  // Darken by mixing with black
  const hex = color.replace('#', '');
  const r = parseInt(hex.substr(0, 2), 16);
  const g = parseInt(hex.substr(2, 2), 16);
  const b = parseInt(hex.substr(4, 2), 16);
  
  const newR = Math.round(r * (1 - amount));
  const newG = Math.round(g * (1 - amount));
  const newB = Math.round(b * (1 - amount));
  
  return `#${newR.toString(16).padStart(2, '0')}${newG.toString(16).padStart(2, '0')}${newB.toString(16).padStart(2, '0')}`;
};

// ============================================================================
// Main Component
// ============================================================================

export default function MCPVisualization({
  servers,
  serverTools,
  onServerClick,
  onToolClick,
  height = 500,
  maxToolsToDisplay = 100 // Default: limit to 100 tools for performance
}: MCPVisualizationProps) {
  const [modalData, setModalData] = useState<ModalData | null>(null);
  const chartRef = useRef<any>(null);
  const theme = useTheme();

  // Calculate total tools
  const totalTools = servers.reduce((sum, server) => sum + server.discovered_tool_count, 0);
  const isLargeDataset = totalTools > maxToolsToDisplay;

  // Cleanup chart instance on unmount to prevent memory leaks
  useEffect(() => {
    return () => {
      if (chartRef.current) {
        try {
          chartRef.current.destroy();
        } catch (error) {
          console.error('Error destroying chart:', error);
        }
      }
    };
  }, []);

  // Generate chart data
  const generateChartData = () => {
    // Create server color mapping
    const serverColorMap = new Map<number, string>();
    servers.forEach((server, index) => {
      serverColorMap.set(server.id, SERVER_COLORS[index % SERVER_COLORS.length]);
    });

    // Inner circle: Servers
    const innerLabels: string[] = [];
    const innerData: number[] = [];
    const innerColors: string[] = [];
    const innerBorderColors: string[] = [];
    const innerServerMap: MCPServerInstance[] = [];

    servers.forEach((server) => {
      innerLabels.push(server.instance_name);
      innerData.push(server.discovered_tool_count || 1); // At least 1 to show even if no tools
      const color = serverColorMap.get(server.id) || '#999';
      innerColors.push(color);
      // Use darker border for contrast
      innerBorderColors.push('#1a1a1a');
      innerServerMap.push(server);
    });

    // Outer circle: Tools
    const outerLabels: string[] = [];
    const outerData: number[] = [];
    const outerColors: string[] = [];
    const outerBorderColors: string[] = [];
    const outerToolMap: Array<{ server: MCPServerInstance; tool: MCPTool | null }> = [];

    servers.forEach((server) => {
      const tools = serverTools[server.id] || [];
      const baseColor = serverColorMap.get(server.id) || '#999';

      if (tools.length === 0) {
        // Show server with no tools
        outerLabels.push(`${server.instance_name} (no tools)`);
        outerData.push(1);
        outerColors.push(lighten(baseColor, 0.2));
        outerBorderColors.push('#1a1a1a');
        outerToolMap.push({ server, tool: null });
      } else {
        // Performance optimization: limit tools per server if dataset is large
        const displayTools = isLargeDataset ? tools.slice(0, Math.ceil(maxToolsToDisplay / servers.length)) : tools;
        const hasMoreTools = tools.length > displayTools.length;

        displayTools.forEach((tool, toolIndex) => {
          outerLabels.push(`${tool.tool_name} (${server.instance_name})`);
          outerData.push(1); // Each tool has equal weight
          // Conservative lightening - small increments to avoid going too light
          const lightAmount = 0.03 + (toolIndex * 0.05);
          // Cap at 0.4 to prevent colors from becoming too light/white
          const cappedLightAmount = Math.min(lightAmount, 0.4);
          outerColors.push(lighten(baseColor, cappedLightAmount));
          outerBorderColors.push('#1a1a1a');
          outerToolMap.push({ server, tool });
        });

        // Add an indicator for remaining tools if truncated
        if (hasMoreTools) {
          const remaining = tools.length - displayTools.length;
          outerLabels.push(`+${remaining} more tools (${server.instance_name})`);
          outerData.push(remaining);
          outerColors.push(lighten(baseColor, 0.3));
          outerBorderColors.push('#1a1a1a');
          outerToolMap.push({ server, tool: null }); // null indicates "more tools" segment
        }
      }
    });

    return {
      inner: {
        labels: innerLabels,
        datasets: [
          {
            data: innerData,
            backgroundColor: innerColors,
            borderColor: innerBorderColors,
            borderWidth: 2,
            hoverOffset: 10,
          }
        ],
        serverMap: innerServerMap
      },
      outer: {
        labels: outerLabels,
        datasets: [
          {
            data: outerData,
            backgroundColor: outerColors,
            borderColor: outerBorderColors,
            borderWidth: 2,
            hoverOffset: 8,
          }
        ],
        toolMap: outerToolMap
      }
    };
  };

  const chartData = generateChartData();

  // Combined chart data for nested doughnut
  const combinedData = {
    labels: [...chartData.inner.labels, ...chartData.outer.labels],
    datasets: [
      {
        label: 'MCP Servers',
        data: chartData.inner.datasets[0].data,
        backgroundColor: chartData.inner.datasets[0].backgroundColor,
        borderColor: chartData.inner.datasets[0].borderColor,
        borderWidth: chartData.inner.datasets[0].borderWidth,
        hoverOffset: chartData.inner.datasets[0].hoverOffset,
      },
      {
        label: 'Tools',
        data: chartData.outer.datasets[0].data,
        backgroundColor: chartData.outer.datasets[0].backgroundColor,
        borderColor: chartData.outer.datasets[0].borderColor,
        borderWidth: chartData.outer.datasets[0].borderWidth,
        hoverOffset: chartData.outer.datasets[0].hoverOffset,
      }
    ]
  };

  const options = {
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: {
        display: false, // Hide default legend, we'll create a custom one
      },
      tooltip: {
        callbacks: {
          label: (context: any) => {
            if (context.datasetIndex === 0) {
              // Inner circle (servers)
              const server = chartData.inner.serverMap[context.dataIndex];
              return `${server.instance_name}: ${server.discovered_tool_count} tools`;
            } else {
              // Outer circle (tools)
              const { server, tool } = chartData.outer.toolMap[context.dataIndex];
              if (tool) {
                return `${tool.tool_name} (${server.instance_name})`;
              } else {
                return `${server.instance_name}: No tools`;
              }
            }
          }
        }
      }
    },
    onClick: (event: any, elements: any[]) => {
      if (elements.length > 0) {
        const element = elements[0];
        if (element.datasetIndex === 0) {
          // Clicked on inner circle (server)
          const server = chartData.inner.serverMap[element.index];
          setModalData({ type: 'server', server });
          if (onServerClick) {
            onServerClick(server);
          }
          } else {
            // Clicked on outer circle (tool)
            const { server, tool } = chartData.outer.toolMap[element.index];
            if (tool) {
              setModalData({ type: 'tool', server, tool });
              if (onToolClick) {
                onToolClick(server, tool);
              }
            } else {
              // No tool (either no tools or "more tools" indicator), show server info
              setModalData({ type: 'server', server });
              if (onServerClick) {
                onServerClick(server);
              }
            }
          }
      }
    }
  };

  const handleCloseModal = () => {
    setModalData(null);
  };

  const getStatusIcon = (status: string) => {
    switch (status.toLowerCase()) {
      case 'running':
      case 'active':
        return <CheckCircleIcon color="success" fontSize="small" />;
      case 'stopped':
      case 'inactive':
        return <ErrorIcon color="error" fontSize="small" />;
      default:
        return <WarningIcon color="warning" fontSize="small" />;
    }
  };

  if (servers.length === 0) {
    return (
      <Alert severity="info">
        No MCP servers configured. Add a server to see the visualization.
      </Alert>
    );
  }

  return (
    <Box>
      {/* Performance Warning for Large Datasets */}
      {isLargeDataset && (
        <Alert severity="warning" sx={{ mb: 2 }}>
          Large dataset detected ({totalTools} tools). Showing up to {maxToolsToDisplay} tools for optimal performance.
          Use the table view or filter servers for complete data.
        </Alert>
      )}
      {/* Chart Container */}
      <Box
        sx={{
          height,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          position: 'relative'
        }}
      >
        <Box sx={{ width: '100%', height: '100%', maxWidth: '600px' }}>
          <Doughnut ref={chartRef} data={combinedData} options={options} />
        </Box>
        
        {/* Center Text */}
        <Box
          sx={{
            position: 'absolute',
            top: '50%',
            left: '50%',
            transform: 'translate(-50%, -50%)',
            textAlign: 'center',
            pointerEvents: 'none'
          }}
        >
          <Typography variant="h3" component="div" sx={{ fontWeight: 'bold', color: 'text.primary' }}>
            {totalTools}
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Total Tools
          </Typography>
          <Typography variant="caption" color="text.secondary">
            from {servers.length} {servers.length === 1 ? 'server' : 'servers'}
          </Typography>
        </Box>
      </Box>

      {/* Custom Legend */}
      <Box sx={{ mt: 3, display: 'flex', flexWrap: 'wrap', gap: 1, justifyContent: 'center' }}>
        {servers.map((server, index) => {
          const color = SERVER_COLORS[index % SERVER_COLORS.length];
          return (
            <GameChip
              key={server.id}
              icon={getStatusIcon(server.status)}
              label={`${server.instance_name} (${server.discovered_tool_count} tools)`}
              size="small"
              sx={{
                backgroundColor: color,
                color: '#ffffff',
                borderLeft: `4px solid ${darken(color, 0.3)}`,
                cursor: 'pointer',
                fontWeight: 600,
                '& .MuiChip-icon': {
                  color: '#ffffff'
                },
                '&:hover': {
                  backgroundColor: lighten(color, 0.1),
                  transform: 'scale(1.05)',
                  transition: 'all 0.2s'
                }
              }}
              onClick={() => setModalData({ type: 'server', server })}
            />
          );
        })}
      </Box>

      {/* Detail Modal */}
      <GameDialog compat
        open={!!modalData}
        onClose={handleCloseModal}
        maxWidth="md"
        fullWidth
      >
        {modalData && (
          <>
            <DialogTitle>
              <Box display="flex" alignItems="center" gap={1}>
                {modalData.type === 'server' ? (
                  <>
                    {getStatusIcon(modalData.server.status)}
                    <Typography variant="h6">
                      {modalData.server.instance_name}
                    </Typography>
                  </>
                ) : (
                  <>
                    <CodeIcon color="primary" />
                    <Typography variant="h6">
                      {modalData.tool?.tool_name}
                    </Typography>
                  </>
                )}
              </Box>
            </DialogTitle>
            <DialogContent>
              {modalData.type === 'server' ? (
                // Server Details
                <Box sx={{ pt: 1 }}>
                  <Grid container spacing={2}>
                    <Grid item xs={12}>
                      <Box display="flex" gap={1} mb={2}>
                        <GameChip
                          label={modalData.server.status}
                          size="small"
                          color={modalData.server.status === 'running' ? 'success' : 'default'}
                        />
                        <GameChip
                          label={modalData.server.enabled ? 'Enabled' : 'Disabled'}
                          size="small"
                          color={modalData.server.enabled ? 'success' : 'default'}
                          variant="outlined"
                        />
                        {modalData.server.region && (
                          <GameChip
                            label={modalData.server.region}
                            size="small"
                            variant="outlined"
                          />
                        )}
                      </Box>
                    </Grid>

                    <Grid item xs={12} sm={6}>
                      <Typography variant="subtitle2" color="text.secondary" gutterBottom>
                        Definition
                      </Typography>
                      <Typography variant="body1">
                        {modalData.server.definition_name || 'N/A'}
                      </Typography>
                    </Grid>

                    <Grid item xs={12} sm={6}>
                      <Typography variant="subtitle2" color="text.secondary" gutterBottom>
                        Tools Discovered
                      </Typography>
                      <Box display="flex" alignItems="center" gap={0.5}>
                        <SettingsIcon fontSize="small" color="action" />
                        <Typography variant="body1" color="success.main">
                          {modalData.server.discovered_tool_count || 0}
                        </Typography>
                      </Box>
                    </Grid>

                    {modalData.server.connection_config?.url && (
                      <Grid item xs={12}>
                        <Typography variant="subtitle2" color="text.secondary" gutterBottom>
                          Connection URL
                        </Typography>
                        <Paper sx={{
                          p: 1,
                          bgcolor: 'var(--game-surface-dark)',
                          fontFamily: 'var(--game-font-body), monospace',
                          fontSize: '0.875rem',
                          backgroundImage: 'none',
                        }}>
                          {modalData.server.connection_config.url}
                        </Paper>
                      </Grid>
                    )}

                    {modalData.server.last_tool_sync && (
                      <Grid item xs={12}>
                        <Typography variant="subtitle2" color="text.secondary" gutterBottom>
                          Last Tool Sync
                        </Typography>
                        <Typography variant="body2">
                          {new Date(modalData.server.last_tool_sync).toLocaleString()}
                        </Typography>
                      </Grid>
                    )}

                    {modalData.server.last_error && (
                      <Grid item xs={12}>
                        <Alert severity="error">
                          {modalData.server.last_error}
                        </Alert>
                      </Grid>
                    )}

                    {/* List tools from this server */}
                    {serverTools[modalData.server.id] && serverTools[modalData.server.id].length > 0 && (
                      <Grid item xs={12}>
                        <Divider sx={{ my: 2 }} />
                        <Typography variant="subtitle1" gutterBottom>
                          Available Tools ({serverTools[modalData.server.id].length})
                        </Typography>
                        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, mt: 1 }}>
                          {serverTools[modalData.server.id].map((tool) => (
                            <GameChip
                              key={tool.tool_name}
                              label={tool.tool_name}
                              icon={<CodeIcon />}
                              size="small"
                              color={tool.enabled ? 'primary' : 'default'}
                              variant={tool.enabled ? 'filled' : 'outlined'}
                              onClick={() => setModalData({ type: 'tool', server: modalData.server, tool })}
                              sx={{ cursor: 'pointer' }}
                            />
                          ))}
                        </Box>
                      </Grid>
                    )}
                  </Grid>
                </Box>
              ) : (
                // Tool Details
                <Box sx={{ pt: 1 }}>
                  <Grid container spacing={2}>
                    <Grid item xs={12}>
                      <Box display="flex" gap={1} mb={2}>
                        <GameChip
                          label={modalData.tool?.enabled ? 'Enabled' : 'Disabled'}
                          size="small"
                          color={modalData.tool?.enabled ? 'success' : 'default'}
                        />
                        <GameChip
                          label={`Server: ${modalData.server.instance_name}`}
                          size="small"
                          variant="outlined"
                        />
                      </Box>
                    </Grid>

                    {modalData.tool?.description && (
                      <Grid item xs={12}>
                        <Typography variant="subtitle2" color="text.secondary" gutterBottom>
                          Description
                        </Typography>
                        <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap' }}>
                          {modalData.tool.description}
                        </Typography>
                      </Grid>
                    )}

                    {modalData.tool?.input_schema && (
                      <Grid item xs={12}>
                        <Typography variant="subtitle2" color="text.secondary" gutterBottom>
                          Input Schema
                        </Typography>
                        <Paper
                          sx={{
                            p: 1.5,
                            bgcolor: 'var(--game-surface-dark)',
                            backgroundImage: 'none',
                            overflowX: 'auto',
                            maxHeight: '300px',
                            overflowY: 'auto'
                          }}
                        >
                          <pre style={{
                            margin: 0,
                            fontSize: '0.75rem',
                            color: 'var(--game-text-secondary)',
                          }}>
                            {JSON.stringify(modalData.tool.input_schema, null, 2)}
                          </pre>
                        </Paper>
                      </Grid>
                    )}

                    {(modalData.tool?.first_discovered || modalData.tool?.last_discovered) && (
                      <Grid item xs={12}>
                        <Divider sx={{ my: 1 }} />
                        <Box display="flex" gap={3}>
                          {modalData.tool.first_discovered && (
                            <Box>
                              <Typography variant="caption" color="text.secondary">
                                First Discovered
                              </Typography>
                              <Typography variant="body2">
                                {new Date(modalData.tool.first_discovered).toLocaleString()}
                              </Typography>
                            </Box>
                          )}
                          {modalData.tool.last_discovered && modalData.tool.last_discovered !== modalData.tool.first_discovered && (
                            <Box>
                              <Typography variant="caption" color="text.secondary">
                                Last Seen
                              </Typography>
                              <Typography variant="body2">
                                {new Date(modalData.tool.last_discovered).toLocaleString()}
                              </Typography>
                            </Box>
                          )}
                        </Box>
                      </Grid>
                    )}
                  </Grid>
                </Box>
              )}
            </DialogContent>
            <DialogActions>
              <Button onClick={handleCloseModal}>Close</Button>
            </DialogActions>
          </>
        )}
      </GameDialog>
    </Box>
  );
}

