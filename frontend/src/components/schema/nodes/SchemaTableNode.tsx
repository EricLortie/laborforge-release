import React, { memo } from 'react'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import KeyIcon from '@mui/icons-material/Key'
import LinkIcon from '@mui/icons-material/Link'
import PublicIcon from '@mui/icons-material/Public'
import StorageIcon from '@mui/icons-material/Storage'
import TableChartIcon from '@mui/icons-material/TableChart'
import {
  Box,
  Collapse,
  IconButton,
  Typography,
  alpha
} from '@mui/material'
import { Handle, NodeProps, Position } from 'reactflow'
import type { ColumnInfo, SchemaTableNodeData } from '../../../types/schema'
import { GameChip, GameTooltip } from '../../game'
/**
 * Schema Table Node Component
 *
 * Custom React Flow node for displaying database tables.
 * Features:
 * - Category-based styling (system vs ecosystem)
 * - Expandable column list
 * - Row count overlay
 * - Foreign key indicators
 */

// Category colors matching the plan
const CATEGORY_COLORS = {
  system: '#ff9800',    // Orange for system tables
  ecosystem: '#4caf50', // Green for ecosystem tables
};

// Shape styles by category
const getCategoryShape = (category: string) => {
  switch (category) {
    case 'system':
      return {
        borderRadius: '20px', // Rounded for system
      };
    case 'ecosystem':
      return {
        borderRadius: '8px', // Standard for ecosystem
      };
    default:
      return {
        borderRadius: '12px',
      };
  }
};

/**
 * Column type indicator with color coding
 */
const ColumnTypeChip: React.FC<{ column: ColumnInfo }> = ({ column }) => {
  const getTypeColor = () => {
    if (column.primary_key) return '#2196f3';
    if (column.foreign_key) return '#9c27b0';
    if (column.type.toLowerCase().includes('text')) return '#009688';
    if (column.type.toLowerCase().includes('int')) return '#ff5722';
    if (column.type.toLowerCase().includes('bool')) return '#795548';
    if (column.type.toLowerCase().includes('timestamp')) return '#607d8b';
    return '#757575';
  };

  return (
    <GameChip
      label={column.type.split('(')[0].toUpperCase()}
      size="small"
      sx={{
        height: 16,
        fontSize: '0.6rem',
        fontWeight: 600,
        fontFamily: 'monospace',
        bgcolor: alpha(getTypeColor(), 0.15),
        color: getTypeColor(),
        border: 1,
        borderColor: alpha(getTypeColor(), 0.3),
        '& .MuiChip-label': { px: 0.5 },
      }}
    />
  );
};

/**
 * Schema Table Node Component
 */
export const SchemaTableNode: React.FC<NodeProps<SchemaTableNodeData>> = memo(({
  data,
  selected,
}) => {
  const { table, stats, isExpanded, onToggleExpand, onSelect } = data;
  const color = CATEGORY_COLORS[table.category] || CATEGORY_COLORS.system;
  const shapeStyle = getCategoryShape(table.category);

  const handleExpandClick = (e: React.MouseEvent) => {
    e.stopPropagation();
    onToggleExpand?.();
  };

  const handleNodeClick = () => {
    onSelect?.();
  };

  return (
    <Box
      onClick={handleNodeClick}
      sx={{
        position: 'relative',
        minWidth: 220,
        maxWidth: 300,
        bgcolor: 'background.paper',
        overflow: 'visible',
        cursor: 'pointer',
        transition: 'all 0.3s cubic-bezier(0.4, 0, 0.2, 1)',
        '&:hover': {
          transform: 'translateY(-2px)',
          '& .node-glow': {
            opacity: 0.6,
          },
        },
      }}
    >
      {/* Glow Effect */}
      <Box
        className="node-glow"
        sx={{
          position: 'absolute',
          inset: -4,
          background: `radial-gradient(circle at 50% 0%, ${color}40, transparent 70%)`,
          borderRadius: '16px',
          opacity: selected ? 0.8 : 0,
          transition: 'opacity 0.3s ease',
          pointerEvents: 'none',
          zIndex: -1,
        }}
      />

      {/* Main Node Container */}
      <Box
        sx={{
          position: 'relative',
          border: 3,
          borderColor: selected
            ? color
            : (theme) => alpha(theme.palette.divider, 0.3),
          boxShadow: selected
            ? `0 8px 24px ${alpha(color, 0.3)}`
            : '0 2px 8px rgba(0,0,0,0.1)',
          ...shapeStyle,
        }}
      >
        {/* Input Handle (for incoming FKs) */}
        <Handle
          type="target"
          position={Position.Top}
          style={{
            background: `linear-gradient(135deg, ${color} 0%, ${alpha(color, 0.7)} 100%)`,
            width: 12,
            height: 12,
            border: '2px solid white',
            boxShadow: `0 2px 6px ${alpha(color, 0.4)}`,
            zIndex: 10,
          }}
        />

        {/* Header Section */}
        <Box
          sx={{
            background: `linear-gradient(135deg, ${alpha(color, 0.15)} 0%, ${alpha(color, 0.05)} 100%)`,
            p: 1.5,
            pb: 1,
            borderBottom: 2,
            borderColor: alpha(color, 0.2),
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1 }}>
            {/* Category Icon */}
            <Box
              sx={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                width: 32,
                height: 32,
                borderRadius: '8px',
                background: `linear-gradient(135deg, ${color} 0%, ${alpha(color, 0.8)} 100%)`,
                boxShadow: `0 2px 6px ${alpha(color, 0.3)}`,
                flexShrink: 0,
              }}
            >
              {table.category === 'system' ? (
                <StorageIcon sx={{ fontSize: '1rem', color: 'white' }} />
              ) : (
                <PublicIcon sx={{ fontSize: '1rem', color: 'white' }} />
              )}
            </Box>

            {/* Title and Category */}
            <Box sx={{ flex: 1, minWidth: 0 }}>
              <Typography
                variant="subtitle2"
                sx={{
                  fontWeight: 700,
                  fontSize: '0.85rem',
                  lineHeight: 1.3,
                  mb: 0.25,
                  color: 'text.primary',
                  fontFamily: 'monospace',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
              >
                {table.name}
              </Typography>
              <Box sx={{ display: 'flex', gap: 0.5, alignItems: 'center' }}>
                <GameChip
                  label={table.category}
                  size="small"
                  sx={{
                    height: 16,
                    fontSize: '0.6rem',
                    fontWeight: 700,
                    textTransform: 'uppercase',
                    letterSpacing: 0.5,
                    bgcolor: alpha(color, 0.15),
                    color: color,
                    border: 1,
                    borderColor: alpha(color, 0.3),
                    '& .MuiChip-label': { px: 0.75 },
                  }}
                />
                <Typography variant="caption" sx={{ color: 'text.secondary', fontSize: '0.65rem' }}>
                  {table.column_count} cols
                </Typography>
              </Box>
            </Box>

            {/* Expand Button */}
            {table.columns && table.columns.length > 0 && (
              <IconButton
                size="small"
                onClick={handleExpandClick}
                sx={{
                  width: 24,
                  height: 24,
                  bgcolor: alpha(color, 0.1),
                  '&:hover': { bgcolor: alpha(color, 0.2) },
                }}
              >
                {isExpanded ? (
                  <ExpandLessIcon sx={{ fontSize: '1rem' }} />
                ) : (
                  <ExpandMoreIcon sx={{ fontSize: '1rem' }} />
                )}
              </IconButton>
            )}
          </Box>
        </Box>

        {/* Body Section */}
        <Box sx={{ p: 1.5 }}>
          {/* Key Columns Preview */}
          <Box sx={{ mb: 1 }}>
            {table.key_columns.slice(0, 3).map((col) => {
              const colInfo = table.columns?.find(c => c.name === col);
              const isPK = table.primary_key.includes(col);
              const isFK = colInfo?.foreign_key;

              return (
                <Box
                  key={col}
                  sx={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 0.5,
                    mb: 0.25,
                    py: 0.25,
                  }}
                >
                  {isPK && (
                    <GameTooltip title="Primary Key" arrow>
                      <KeyIcon sx={{ fontSize: '0.75rem', color: '#2196f3' }} />
                    </GameTooltip>
                  )}
                  {isFK && (
                    <GameTooltip title="Foreign Key" arrow>
                      <LinkIcon sx={{ fontSize: '0.75rem', color: '#9c27b0' }} />
                    </GameTooltip>
                  )}
                  <Typography
                    variant="caption"
                    sx={{
                      fontFamily: 'monospace',
                      fontSize: '0.7rem',
                      color: isPK ? '#2196f3' : isFK ? '#9c27b0' : 'text.secondary',
                      fontWeight: isPK || isFK ? 600 : 400,
                    }}
                  >
                    {col}
                  </Typography>
                </Box>
              );
            })}
            {table.key_columns.length > 3 && (
              <Typography variant="caption" sx={{ color: 'text.disabled', fontSize: '0.65rem' }}>
                +{table.key_columns.length - 3} more key columns
              </Typography>
            )}
          </Box>

          {/* Row Count Stats */}
          {stats && stats.count >= 0 && (
            <GameChip
              icon={<TableChartIcon sx={{ fontSize: '0.75rem !important' }} />}
              label={`${stats.count.toLocaleString()} rows`}
              size="small"
              sx={{
                height: 20,
                fontSize: '0.65rem',
                fontWeight: 600,
                bgcolor: alpha('#2196f3', 0.1),
                color: '#2196f3',
                border: 1,
                borderColor: alpha('#2196f3', 0.3),
                '& .MuiChip-label': { px: 0.5 },
                '& .MuiChip-icon': { ml: 0.5 },
              }}
            />
          )}

          {/* Expanded Column List */}
          <Collapse in={isExpanded}>
            <Box
              sx={{
                mt: 1,
                pt: 1,
                borderTop: 1,
                borderColor: 'divider',
                maxHeight: 200,
                overflow: 'auto',
              }}
            >
              {table.columns?.map((col) => (
                <Box
                  key={col.name}
                  sx={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 1,
                    py: 0.5,
                    px: 0.5,
                    borderRadius: 1,
                    '&:hover': {
                      bgcolor: alpha(color, 0.05),
                    },
                  }}
                >
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, minWidth: 0 }}>
                    {col.primary_key && (
                      <KeyIcon sx={{ fontSize: '0.7rem', color: '#2196f3', flexShrink: 0 }} />
                    )}
                    {col.foreign_key && (
                      <LinkIcon sx={{ fontSize: '0.7rem', color: '#9c27b0', flexShrink: 0 }} />
                    )}
                    <Typography
                      variant="caption"
                      sx={{
                        fontFamily: 'monospace',
                        fontSize: '0.65rem',
                        color: col.primary_key ? '#2196f3' : col.foreign_key ? '#9c27b0' : 'text.primary',
                        fontWeight: col.primary_key || col.foreign_key ? 600 : 400,
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {col.name}
                    </Typography>
                    {col.nullable && (
                      <Typography
                        component="span"
                        sx={{ fontSize: '0.55rem', color: 'text.disabled', ml: 0.25 }}
                      >
                        ?
                      </Typography>
                    )}
                  </Box>
                  <ColumnTypeChip column={col} />
                </Box>
              ))}
            </Box>
          </Collapse>
        </Box>

        {/* Output Handle (for outgoing FKs) */}
        <Handle
          type="source"
          position={Position.Bottom}
          style={{
            background: `linear-gradient(135deg, ${color} 0%, ${alpha(color, 0.7)} 100%)`,
            width: 12,
            height: 12,
            border: '2px solid white',
            boxShadow: `0 2px 6px ${alpha(color, 0.4)}`,
            zIndex: 10,
          }}
        />
      </Box>
    </Box>
  );
});

SchemaTableNode.displayName = 'SchemaTableNode';

export default SchemaTableNode;
