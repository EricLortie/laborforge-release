import React from 'react'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import ErrorIcon from '@mui/icons-material/Error'
import HourglassEmptyIcon from '@mui/icons-material/HourglassEmpty'
import PlayCircleFilledIcon from '@mui/icons-material/PlayCircleFilled'
import {
  Box,
  Typography,
  alpha
} from '@mui/material'
import { Handle, NodeProps, Position } from 'reactflow'
import { getNodeTypeMetadata } from '../../../constants/nodeTypes'
import { resolveReactFlowShapeType } from '../../../utils/workflowDiscover'
import type { NodeExecutionStatus, WorkflowNodeData } from '../../../types/workflows'
import { GameChip, GameTooltip } from '../../game'
/**
 * Enhanced Workflow Node Component
 * 
 * Visually striking, industry-standard workflow nodes with:
 * - Category-specific shapes and styling
 * - Prominent iconography
 * - Clear visual hierarchy
 * - Professional aesthetic
 * - Animated states
 * - Accessibility features
 */

/**
 * Status icon mapping with better visual hierarchy
 */
const STATUS_ICONS: Record<NodeExecutionStatus, React.ReactNode> = {
  pending: <HourglassEmptyIcon fontSize="small" />,
  running: <PlayCircleFilledIcon fontSize="small" />,
  completed: <CheckCircleIcon fontSize="small" />,
  failed: <ErrorIcon fontSize="small" />,
  skipped: <HourglassEmptyIcon fontSize="small" />,
};

/**
 * Status color mapping
 */
const STATUS_COLORS: Record<NodeExecutionStatus, string> = {
  pending: '#9e9e9e',
  running: '#2196f3',
  completed: '#4caf50',
  failed: '#f44336',
  skipped: '#ff9800',
};

/**
 * Get shape style based on category
 * Simplified for better rendering and cohesion
 */
const getCategoryShape = (category: string) => {
  switch (category) {
    case 'triggers':
      return {
        borderRadius: '16px 16px 4px 4px', // Rounded top, sharp bottom
      };
    case 'agents':
      return {
        borderRadius: '4px 16px 16px 4px', // Asymmetric for distinction
      };
    case 'ai_services':
      return {
        borderRadius: '20px', // Fully rounded for AI/services
      };
    case 'data_sources':
      return {
        borderRadius: '4px 12px 4px 12px', // Alternating corners
      };
    case 'transformations':
      return {
        borderRadius: '8px', // Standard rounded
      };
    case 'io':
      return {
        borderRadius: '12px 4px 12px 4px', // Alternating opposite
      };
    case 'control_flow':
      return {
        borderRadius: '4px', // Sharp for control flow
      };
    case 'system':
      return {
        borderRadius: '8px',
      };
    default:
      return {
        borderRadius: '12px',
      };
  }
};

/**
 * Enhanced workflow node component
 */
export const WorkflowNode: React.FC<NodeProps<WorkflowNodeData>> = ({ 
  data, 
  selected,
  id,
  type,
}) => {
  const nodeType = resolveReactFlowShapeType(type, data)
  const metadata =
    getNodeTypeMetadata(nodeType) ?? getNodeTypeMetadata('manual_trigger')!

  const hasError = data.status === 'failed' || !!data.error;
  const isRunning = data.status === 'running';
  const isCompleted = data.status === 'completed';

  const shapeStyle = getCategoryShape(metadata.category);

  return (
    <Box
      sx={{
        position: 'relative',
        minWidth: 240,
        maxWidth: 320,
        bgcolor: 'background.paper',
        overflow: 'visible',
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
          background: `radial-gradient(circle at 50% 0%, ${metadata.color}40, transparent 70%)`,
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
            ? metadata.color
            : hasError 
              ? STATUS_COLORS.failed
              : isRunning
                ? STATUS_COLORS.running
                : (theme) => alpha(theme.palette.divider, 0.3),
          boxShadow: selected 
            ? `0 8px 24px ${alpha(metadata.color, 0.3)}` 
            : hasError
              ? `0 4px 12px ${alpha(STATUS_COLORS.failed, 0.2)}`
              : '0 2px 8px rgba(0,0,0,0.1)',
          ...shapeStyle,
          // Animated border for running state
          ...(isRunning && {
            animation: 'pulse-border 2s ease-in-out infinite',
            '@keyframes pulse-border': {
              '0%, 100%': {
                borderColor: STATUS_COLORS.running,
                boxShadow: `0 4px 16px ${alpha(STATUS_COLORS.running, 0.4)}`,
              },
              '50%': {
                borderColor: alpha(STATUS_COLORS.running, 0.6),
                boxShadow: `0 6px 20px ${alpha(STATUS_COLORS.running, 0.6)}`,
              },
            },
          }),
        }}
      >
        {/* Input Handle */}
        <Handle 
          type="target" 
          position={Position.Top}
          style={{
            background: `linear-gradient(135deg, ${metadata.color} 0%, ${alpha(metadata.color, 0.7)} 100%)`,
            width: 14,
            height: 14,
            border: '3px solid white',
            boxShadow: `0 2px 8px ${alpha(metadata.color, 0.4)}`,
            zIndex: 10,
          }}
        />
        
        {/* Header Section with Gradient */}
        <Box
          sx={{
            background: `linear-gradient(135deg, ${alpha(metadata.color, 0.15)} 0%, ${alpha(metadata.color, 0.05)} 100%)`,
            p: 2,
            pb: 1.5,
            borderBottom: 2,
            borderColor: (theme) => alpha(metadata.color, 0.2),
          }}
        >
          {/* Icon and Title Row */}
          <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1.5 }}>
            {/* Large Category Icon */}
            <Box
              sx={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                width: 40,
                height: 40,
                borderRadius: '10px',
                background: `linear-gradient(135deg, ${metadata.color} 0%, ${alpha(metadata.color, 0.8)} 100%)`,
                fontSize: '1.5rem',
                boxShadow: `0 3px 8px ${alpha(metadata.color, 0.3)}`,
                flexShrink: 0,
                position: 'relative',
                '&::after': {
                  content: '""',
                  position: 'absolute',
                  inset: 0,
                  borderRadius: '10px',
                  background: 'linear-gradient(135deg, rgba(255,255,255,0.2) 0%, transparent 100%)',
                },
              }}
            >
              <Box sx={{ position: 'relative', zIndex: 1, filter: 'drop-shadow(0 2px 4px rgba(0,0,0,0.2))' }}>
                {metadata.icon}
              </Box>
            </Box>
            
            {/* Title and Type */}
            <Box sx={{ flex: 1, minWidth: 0 }}>
              <Typography 
                variant="h6" 
                sx={{ 
                  fontWeight: 700,
                  fontSize: '0.95rem',
                  lineHeight: 1.3,
                  mb: 0.5,
                  color: 'text.primary',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  display: '-webkit-box',
                  WebkitLineClamp: 2,
                  WebkitBoxOrient: 'vertical',
                }}
              >
                {data.label || metadata.label}
              </Typography>
              <GameChip
                label={metadata.category.replace(/_/g, ' ')}
                size="small"
                sx={{
                  height: 18,
                  fontSize: '0.65rem',
                  fontWeight: 700,
                  textTransform: 'uppercase',
                  letterSpacing: 0.5,
                  bgcolor: (theme) => alpha(metadata.color, 0.15),
                  color: metadata.color,
                  border: 1,
                  borderColor: (theme) => alpha(metadata.color, 0.3),
                  '& .MuiChip-label': {
                    px: 1,
                  },
                }}
              />
            </Box>
            
            {/* Status Icon */}
            {data.status && (
              <GameTooltip title={data.status.toUpperCase()} arrow>
                <Box
                  sx={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    width: 32,
                    height: 32,
                    borderRadius: '50%',
                    bgcolor: (theme) => alpha(STATUS_COLORS[data.status], 0.15),
                    color: STATUS_COLORS[data.status],
                    border: 2,
                    borderColor: (theme) => alpha(STATUS_COLORS[data.status], 0.3),
                    ...(isRunning && {
                      animation: 'spin 2s linear infinite',
                      '@keyframes spin': {
                        '0%': { transform: 'rotate(0deg)' },
                        '100%': { transform: 'rotate(360deg)' },
                      },
                    }),
                  }}
                >
                  {STATUS_ICONS[data.status]}
                </Box>
              </GameTooltip>
            )}
          </Box>
        </Box>
        
        {/* Body Section */}
        <Box sx={{ p: 2 }}>
          {/* Configuration Preview */}
          {Object.keys(data.config || {}).length > 0 && (
            <Box
              sx={{
                mb: 1.5,
                p: 1.5,
                bgcolor: (theme) => alpha(theme.palette.background.default, 0.5),
                borderRadius: '8px',
                border: 1,
                borderColor: (theme) => alpha(metadata.color, 0.15),
                borderLeft: 3,
                borderLeftColor: metadata.color,
              }}
            >
              {Object.entries(data.config).slice(0, 2).map(([key, value]) => {
                if (!value || typeof value === 'object') return null;
                
                const displayValue = String(value);
                const truncated = displayValue.length > 35 
                  ? displayValue.substring(0, 35) + '...' 
                  : displayValue;
                
                return (
                  <Box key={key} sx={{ mb: 0.5, '&:last-child': { mb: 0 } }}>
                    <Typography
                      variant="caption"
                      sx={{
                        display: 'block',
                        color: 'text.secondary',
                        fontSize: '0.7rem',
                        fontWeight: 600,
                        textTransform: 'uppercase',
                        letterSpacing: 0.3,
                        mb: 0.25,
                      }}
                    >
                      {key.replace(/_/g, ' ')}
                    </Typography>
                    <Typography
                      variant="body2"
                      sx={{
                        fontSize: '0.8rem',
                        color: 'text.primary',
                        fontFamily: 'monospace',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {truncated}
                    </Typography>
                  </Box>
                );
              })}
            </Box>
          )}
          
          {/* Execution Time */}
          {data.executionTime !== undefined && (
            <GameChip
              label={`⚡ ${data.executionTime}ms`}
              size="small"
              sx={{
                height: 22,
                fontSize: '0.7rem',
                fontWeight: 600,
                bgcolor: (theme) => alpha(STATUS_COLORS.completed, 0.1),
                color: STATUS_COLORS.completed,
                border: 1,
                borderColor: (theme) => alpha(STATUS_COLORS.completed, 0.3),
              }}
            />
          )}
          
          {/* Error Message */}
          {data.error && (
            <Box
              sx={{
                mt: 1.5,
                p: 1.5,
                bgcolor: (theme) => alpha(STATUS_COLORS.failed, 0.1),
                borderRadius: '8px',
                border: 1,
                borderColor: (theme) => alpha(STATUS_COLORS.failed, 0.3),
                borderLeft: 3,
                borderLeftColor: STATUS_COLORS.failed,
              }}
            >
              <Typography
                variant="caption"
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 0.5,
                  color: 'error.main',
                  fontWeight: 600,
                  fontSize: '0.7rem',
                }}
              >
                <ErrorIcon sx={{ fontSize: '0.9rem' }} />
                {data.error}
              </Typography>
            </Box>
          )}
        </Box>
        
        {/* Output Handle */}
        <Handle 
          type="source" 
          position={Position.Bottom}
          style={{
            background: `linear-gradient(135deg, ${metadata.color} 0%, ${alpha(metadata.color, 0.7)} 100%)`,
            width: 14,
            height: 14,
            border: '3px solid white',
            boxShadow: `0 2px 8px ${alpha(metadata.color, 0.4)}`,
            zIndex: 10,
          }}
        />
      </Box>
    </Box>
  );
};

export default WorkflowNode;