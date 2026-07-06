import React from 'react'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import CodeIcon from '@mui/icons-material/Code'
import ErrorIcon from '@mui/icons-material/Error'
import SettingsIcon from '@mui/icons-material/Settings'
import VisibilityIcon from '@mui/icons-material/Visibility'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Box,
  IconButton,
  Typography
} from '@mui/material'

import { GameChip, GameDataTable, GameTooltip } from './game'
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

interface MCPTableViewProps {
  servers: MCPServerInstance[];
  serverTools: Record<number, MCPTool[]>;
  onServerClick?: (server: MCPServerInstance) => void;
  onToolClick?: (server: MCPServerInstance, tool: MCPTool) => void;
}

// ============================================================================
// Helper Functions
// ============================================================================

const getStatusIcon = (status: string) => {
  switch (status?.toLowerCase()) {
    case 'active':
      return <CheckCircleIcon color="success" />;
    case 'error':
      return <ErrorIcon color="error" />;
    case 'warning':
      return <WarningIcon color="warning" />;
    default:
      return <WarningIcon color="disabled" />;
  }
};

const getStatusColor = (status: string): 'success' | 'error' | 'warning' | 'default' => {
  switch (status?.toLowerCase()) {
    case 'active':
      return 'success';
    case 'error':
      return 'error';
    case 'warning':
      return 'warning';
    default:
      return 'default';
  }
};

const formatDate = (dateString?: string) => {
  if (!dateString) return 'Never';
  try {
    return new Date(dateString).toLocaleString();
  } catch {
    return dateString;
  }
};

// ============================================================================
// Component
// ============================================================================

export default function MCPTableView({
  servers,
  serverTools,
  onServerClick,
  onToolClick
}: MCPTableViewProps) {
  const handleServerDetailsClick = (server: MCPServerInstance) => {
    if (onServerClick) onServerClick(server);
  };

  const renderToolsTable = (server: MCPServerInstance) => {
    const tools = serverTools[server.id] || [];
    return (
      <Box sx={{ p: 2, pl: 4 }}>
        <GameDataTable<MCPTool>
          size="sm"
          data={tools}
          getRowKey={(tool) => tool.tool_name}
          onRowClick={(tool) => onToolClick?.(server, tool)}
          emptyMessage="No tools discovered for this server."
          columns={[
            {
              key: 'icon',
              label: '',
              width: 40,
              render: () => <CodeIcon fontSize="small" sx={{ color: 'var(--game-text-muted)' }} />,
            },
            {
              key: 'tool_name',
              label: 'Tool Name',
              width: '20%',
              render: (_v, tool) => (
                <Typography
                  variant="body2"
                  fontWeight="medium"
                  noWrap
                  sx={{ color: 'var(--game-text-primary)' }}
                >
                  {tool.tool_name}
                </Typography>
              ),
            },
            {
              key: 'description',
              label: 'Description',
              width: '40%',
              render: (_v, tool) => (
                <GameTooltip title={tool.description || 'No description'}>
                  <Typography
                    variant="body2"
                    sx={{
                      color: 'var(--game-text-secondary)',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      display: '-webkit-box',
                      WebkitLineClamp: 2,
                      WebkitBoxOrient: 'vertical',
                      width: '100%',
                    }}
                  >
                    {tool.description || 'No description'}
                  </Typography>
                </GameTooltip>
              ),
            },
            {
              key: 'enabled',
              label: 'Status',
              align: 'center',
              width: '12%',
              render: (_v, tool) => (
                <GameChip
                  label={tool.enabled ? 'Enabled' : 'Disabled'}
                  color={tool.enabled ? 'success' : 'default'}
                  size="small"
                  variant="outlined"
                />
              ),
            },
            {
              key: 'input_schema',
              label: 'Schema',
              width: '20%',
              render: (_v, tool) =>
                tool.input_schema ? (
                  <GameTooltip
                    title={
                      <Box>
                        <Typography variant="caption" component="div">
                          {JSON.stringify(tool.input_schema, null, 2)}
                        </Typography>
                      </Box>
                    }
                  >
                    <Typography
                      variant="body2"
                      fontFamily="monospace"
                      sx={{
                        color: 'var(--game-text-secondary)',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                        width: '100%',
                        display: 'block',
                      }}
                    >
                      {Object.keys(tool.input_schema.properties || {}).length} properties
                    </Typography>
                  </GameTooltip>
                ) : (
                  <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
                    No schema
                  </Typography>
                ),
            },
            {
              key: 'actions',
              label: 'Actions',
              align: 'center',
              width: '8%',
              render: (_v, tool) => (
                <GameTooltip title="View tool details">
                  <IconButton
                    size="small"
                    onClick={(e) => {
                      e.stopPropagation();
                      onToolClick?.(server, tool);
                    }}
                  >
                    <VisibilityIcon fontSize="small" />
                  </IconButton>
                </GameTooltip>
              ),
            },
          ]}
        />
      </Box>
    );
  };

  return (
    <GameDataTable<MCPServerInstance>
      size="sm"
      data={servers}
      getRowKey={(server) => server.id}
      isRowExpandable={(server) => (serverTools[server.id]?.length ?? 0) > 0}
      renderExpandedRow={renderToolsTable}
      emptyMessage="No MCP servers configured."
      columns={[
        {
          key: 'instance_name',
          label: 'Server',
          width: '20%',
          render: (_v, server) => (
            <Box display="flex" alignItems="center" gap={1}>
              {getStatusIcon(server.status)}
              <Typography
                variant="body2"
                fontWeight="medium"
                noWrap
                sx={{ color: 'var(--game-text-primary)' }}
              >
                {server.instance_name}
              </Typography>
            </Box>
          ),
        },
        {
          key: 'definition_name',
          label: 'Definition',
          width: '15%',
          render: (_v, server) => (
            <Typography
              variant="body2"
              noWrap
              sx={{ color: 'var(--game-text-secondary)' }}
            >
              {server.definition_name || 'N/A'}
            </Typography>
          ),
        },
        {
          key: 'url',
          label: 'URL',
          width: '25%',
          render: (_v, server) => {
            const url = server.connection_config?.url || 'N/A';
            return (
              <GameTooltip title={url}>
                <Typography
                  variant="body2"
                  fontFamily="monospace"
                  sx={{
                    color: 'var(--game-text-secondary)',
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                    width: '100%',
                    display: 'block',
                  }}
                >
                  {url}
                </Typography>
              </GameTooltip>
            );
          },
        },
        {
          key: 'status',
          label: 'Status',
          align: 'center',
          width: '12%',
          render: (_v, server) => (
            <Box display="flex" gap={0.5} justifyContent="center" flexWrap="wrap">
              <GameChip
                label={server.status}
                color={getStatusColor(server.status)}
                size="small"
                variant="filled"
              />
              <GameChip
                label={server.enabled ? 'Enabled' : 'Disabled'}
                color={server.enabled ? 'success' : 'default'}
                size="small"
                variant="outlined"
              />
            </Box>
          ),
        },
        {
          key: 'discovered_tool_count',
          label: 'Tools',
          align: 'center',
          width: '8%',
          render: (_v, server) => (
            <Box display="flex" alignItems="center" justifyContent="center" gap={0.5}>
              <SettingsIcon fontSize="small" sx={{ color: 'var(--game-text-muted)' }} />
              <Typography
                variant="body2"
                fontWeight="medium"
                sx={{ color: 'var(--game-text-primary)' }}
              >
                {server.discovered_tool_count || 0}
              </Typography>
            </Box>
          ),
        },
        {
          key: 'last_tool_sync',
          label: 'Last Synced',
          width: '12%',
          render: (_v, server) => (
            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
              {formatDate(server.last_tool_sync)}
            </Typography>
          ),
        },
        {
          key: 'actions',
          label: 'Actions',
          align: 'center',
          width: '8%',
          render: (_v, server) => (
            <GameTooltip title="View details">
              <IconButton
                size="small"
                onClick={(e) => {
                  e.stopPropagation();
                  handleServerDetailsClick(server);
                }}
              >
                <VisibilityIcon fontSize="small" />
              </IconButton>
            </GameTooltip>
          ),
        },
      ]}
    />
  );
}

