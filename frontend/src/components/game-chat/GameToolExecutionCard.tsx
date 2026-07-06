import { useState } from 'react'
import ToolIcon from '@mui/icons-material/Build'
import SuccessIcon from '@mui/icons-material/CheckCircle'
import CodeIcon from '@mui/icons-material/Code'
import CopyIcon from '@mui/icons-material/ContentCopy'
import ErrorIcon from '@mui/icons-material/Error'
import CollapseIcon from '@mui/icons-material/ExpandLess'
import ExpandIcon from '@mui/icons-material/ExpandMore'
import WebIcon from '@mui/icons-material/Language'
import MemoryIcon from '@mui/icons-material/Memory'
import SearchIcon from '@mui/icons-material/Search'
import SendIcon from '@mui/icons-material/Send'
import DatabaseIcon from '@mui/icons-material/Storage'
import {
  Box,
  Chip,
  Collapse,
  IconButton,
  Typography,
  styled
} from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import { logger } from '../../utils/logger'
import { shouldForwardTransientProp } from '../../utils/styled'
import { GameChip, GameTooltip } from '../game'

const log = logger.scope('GameToolExecutionCard')

/**
 * GameToolExecutionCard Component
 *
 * Animated card showing tool execution progress and results.
 * Displays tool name, status, inputs, and outputs with game theme styling.
 */

// =============================================================================
// TYPES
// =============================================================================

export type ToolStatus = 'pending' | 'executing' | 'completed' | 'error'

export interface ToolUsageDetail {
  tool_name: string
  tool_input: string | Record<string, any>
  tool_output?: string
  status: string
  meta?: Record<string, any>
  started_at?: number
  completed_at?: number
}

export interface GameToolExecutionCardProps {
  /** Tool usage details */
  tool: ToolUsageDetail
  /** Whether to start expanded */
  defaultExpanded?: boolean
  /** Whether this is currently executing */
  isExecuting?: boolean
  /** Callback when copy is clicked */
  onCopy?: (content: string) => void
  /** Compact mode for inline display */
  compact?: boolean
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const CardContainer = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{ $status: ToolStatus; $compact: boolean }>(
  ({ $status, $compact }) => ({
    borderRadius: $compact ? '8px' : '12px',
    overflow: 'hidden',
    background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.9))',
    border: `1px solid ${
      $status === 'error'
        ? 'var(--game-error, #ff5252)'
        : $status === 'completed'
        ? 'var(--game-success, #00c853)'
        : $status === 'executing'
        ? 'var(--game-primary, #00f0ff)'
        : 'var(--game-border-subtle, rgba(0, 240, 255, 0.15))'
    }`,
    marginBottom: $compact ? '8px' : '12px',

    // Glow effect based on status
    boxShadow:
      $status === 'executing'
        ? '0 0 20px var(--game-primary-glow, rgba(0, 240, 255, 0.2))'
        : $status === 'error'
        ? '0 0 15px rgba(255, 82, 82, 0.2)'
        : $status === 'completed'
        ? '0 0 15px rgba(0, 200, 83, 0.15)'
        : 'none',

    transition: 'border-color 0.3s ease, box-shadow 0.3s ease',
  })
)

const CardHeader = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $status: ToolStatus }>(({ $status }) => ({
  display: 'flex',
  alignItems: 'center',
  gap: '10px',
  padding: '10px 14px',
  cursor: 'pointer',
  transition: 'background 0.2s ease',
  background:
    $status === 'executing'
      ? 'rgba(0, 240, 255, 0.05)'
      : $status === 'error'
      ? 'rgba(255, 82, 82, 0.05)'
      : $status === 'completed'
      ? 'rgba(0, 200, 83, 0.03)'
      : 'transparent',
  '&:hover': {
    background: 'rgba(0, 240, 255, 0.08)',
  },
}))

const ToolIconWrapper = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $status: ToolStatus }>(({ $status }) => ({
  width: '32px',
  height: '32px',
  borderRadius: '8px',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  background:
    $status === 'error'
      ? 'rgba(255, 82, 82, 0.15)'
      : $status === 'completed'
      ? 'rgba(0, 200, 83, 0.15)'
      : 'rgba(0, 240, 255, 0.1)',
  color:
    $status === 'error'
      ? 'var(--game-error, #ff5252)'
      : $status === 'completed'
      ? 'var(--game-success, #00c853)'
      : 'var(--game-primary, #00f0ff)',
  flexShrink: 0,

  // Animated pulse for executing state
  ...(($status === 'executing' || $status === 'pending') && {
    animation: 'iconPulse 2s ease-in-out infinite',
  }),

  '@keyframes iconPulse': {
    '0%, 100%': {
      boxShadow: '0 0 0 0 rgba(0, 240, 255, 0.4)',
    },
    '50%': {
      boxShadow: '0 0 0 8px rgba(0, 240, 255, 0)',
    },
  },
}))

const ToolName = styled(Typography)({
  flex: 1,
  fontWeight: 600,
  fontSize: '0.85rem',
  color: 'var(--game-text-primary, #ffffff)',
  fontFamily: 'var(--game-font-heading)',
})

const StatusChip = styled(Chip, { shouldForwardProp: shouldForwardTransientProp })<{ $status: ToolStatus }>(({ $status }) => ({
  height: '22px',
  fontSize: '0.65rem',
  fontWeight: 600,
  textTransform: 'uppercase',
  letterSpacing: '0.05em',
  background:
    $status === 'error'
      ? 'rgba(255, 82, 82, 0.15)'
      : $status === 'completed'
      ? 'rgba(0, 200, 83, 0.15)'
      : $status === 'executing'
      ? 'rgba(0, 240, 255, 0.15)'
      : 'rgba(100, 116, 139, 0.15)',
  color:
    $status === 'error'
      ? 'var(--game-error, #ff5252)'
      : $status === 'completed'
      ? 'var(--game-success, #00c853)'
      : $status === 'executing'
      ? 'var(--game-primary, #00f0ff)'
      : 'var(--game-text-muted, #64748b)',
  border: 'none',
  '& .MuiChip-label': {
    padding: '0 8px',
  },
  '& .MuiChip-icon': {
    marginLeft: '4px',
    fontSize: '0.9rem',
  },
}))

const CardContent = styled(motion.div)({
  borderTop: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
})

const ContentSection = styled(Box)({
  padding: '12px 14px',
  '&:not(:last-child)': {
    borderBottom: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.08))',
  },
})

const SectionLabel = styled(Typography)({
  fontSize: '0.65rem',
  fontWeight: 600,
  textTransform: 'uppercase',
  letterSpacing: '0.08em',
  color: 'var(--game-text-muted, #64748b)',
  marginBottom: '6px',
  fontFamily: 'var(--game-font-body)',
})

const CodeBlock = styled(Box)({
  background: 'rgba(0, 0, 0, 0.3)',
  borderRadius: '6px',
  padding: '10px 12px',
  fontFamily: 'monospace',
  fontSize: '0.8rem',
  color: 'var(--game-text-secondary, #a0aec0)',
  lineHeight: 1.5,
  overflow: 'auto',
  maxHeight: '200px',
  whiteSpace: 'pre-wrap',
  wordBreak: 'break-word',
  position: 'relative',
  '&::-webkit-scrollbar': {
    width: '6px',
    height: '6px',
  },
  '&::-webkit-scrollbar-track': {
    background: 'transparent',
  },
  '&::-webkit-scrollbar-thumb': {
    background: 'var(--game-border-subtle, rgba(0, 240, 255, 0.2))',
    borderRadius: '3px',
  },
})

const CopyButton = styled(IconButton)({
  position: 'absolute',
  top: '4px',
  right: '4px',
  padding: '4px',
  color: 'var(--game-text-muted, #64748b)',
  '&:hover': {
    color: 'var(--game-primary, #00f0ff)',
    background: 'rgba(0, 240, 255, 0.1)',
  },
})

const ExecutingDots = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '4px',
  padding: '8px 0',
})

const Dot = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $delay: number }>(({ $delay }) => ({
  width: '6px',
  height: '6px',
  borderRadius: '50%',
  backgroundColor: 'var(--game-primary, #00f0ff)',
  animation: 'dotPulse 1.4s ease-in-out infinite',
  animationDelay: `${$delay}s`,
  '@keyframes dotPulse': {
    '0%, 80%, 100%': {
      transform: 'scale(0.6)',
      opacity: 0.5,
    },
    '40%': {
      transform: 'scale(1)',
      opacity: 1,
    },
  },
}))

// =============================================================================
// HELPER FUNCTIONS
// =============================================================================

function getToolIcon(toolName: string) {
  const name = toolName.toLowerCase()
  if (name.includes('search') || name.includes('find') || name.includes('query')) {
    return <SearchIcon fontSize="small" />
  }
  if (name.includes('web') || name.includes('fetch') || name.includes('http')) {
    return <WebIcon fontSize="small" />
  }
  if (name.includes('code') || name.includes('execute') || name.includes('run')) {
    return <CodeIcon fontSize="small" />
  }
  if (name.includes('database') || name.includes('sql') || name.includes('db')) {
    return <DatabaseIcon fontSize="small" />
  }
  if (name.includes('memory') || name.includes('recall') || name.includes('remember')) {
    return <MemoryIcon fontSize="small" />
  }
  if (name.includes('send') || name.includes('email') || name.includes('message')) {
    return <SendIcon fontSize="small" />
  }
  return <ToolIcon fontSize="small" />
}

function getStatusLabel(status: string): string {
  switch (status.toLowerCase()) {
    case 'completed':
      return 'Done'
    case 'error':
      return 'Failed'
    case 'executing':
      return 'Running'
    case 'pending':
      return 'Pending'
    default:
      return status
  }
}

function getStatusIcon(status: ToolStatus) {
  switch (status) {
    case 'completed':
      return <SuccessIcon sx={{ fontSize: '0.9rem' }} />
    case 'error':
      return <ErrorIcon sx={{ fontSize: '0.9rem' }} />
    default:
      return null
  }
}

function formatToolInput(input: string | Record<string, any>): string {
  if (typeof input === 'string') {
    try {
      const parsed = JSON.parse(input)
      return JSON.stringify(parsed, null, 2)
    } catch {
      return input
    }
  }
  return JSON.stringify(input, null, 2)
}

function formatToolOutput(output: string | undefined): string {
  if (!output) return 'No output'
  // Truncate very long outputs
  if (output.length > 2000) {
    return output.substring(0, 2000) + '\n... (truncated)'
  }
  return output
}

// =============================================================================
// COMPONENT
// =============================================================================

export function GameToolExecutionCard({
  tool,
  defaultExpanded = false,
  isExecuting = false,
  onCopy,
  compact = false,
}: GameToolExecutionCardProps) {
  const [expanded, setExpanded] = useState(defaultExpanded)
  const [copiedField, setCopiedField] = useState<string | null>(null)

  const status: ToolStatus = isExecuting
    ? 'executing'
    : tool.status === 'error'
    ? 'error'
    : tool.status === 'completed'
    ? 'completed'
    : 'pending'

  const handleCopy = async (content: string, field: string) => {
    try {
      await navigator.clipboard.writeText(content)
      setCopiedField(field)
      setTimeout(() => setCopiedField(null), 2000)
      onCopy?.(content)
    } catch (error) {
      log.error('Failed to copy:', error)
    }
  }

  const formattedInput = formatToolInput(tool.tool_input)
  const formattedOutput = formatToolOutput(tool.tool_output)

  return (
    <CardContainer
      $status={status}
      $compact={compact}
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.2 }}
    >
      {/* Header */}
      <CardHeader $status={status} onClick={() => setExpanded(!expanded)}>
        <ToolIconWrapper $status={status}>
          {getToolIcon(tool.tool_name)}
        </ToolIconWrapper>

        <ToolName>{tool.tool_name}</ToolName>

        <StatusChip
          $status={status}
          label={getStatusLabel(status)}
          icon={getStatusIcon(status) || undefined}
          size="small"
        />

        <IconButton
          size="small"
          sx={{
            color: 'var(--game-text-muted)',
            padding: '4px',
            '&:hover': {
              color: 'var(--game-primary)',
              background: 'rgba(0, 240, 255, 0.1)',
            },
          }}
        >
          {expanded ? <CollapseIcon fontSize="small" /> : <ExpandIcon fontSize="small" />}
        </IconButton>
      </CardHeader>

      {/* Expandable Content */}
      <AnimatePresence>
        {expanded && (
          <CardContent
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2 }}
          >
            {/* Input Section */}
            <ContentSection>
              <SectionLabel>Input</SectionLabel>
              <Box sx={{ position: 'relative' }}>
                <CodeBlock>{formattedInput}</CodeBlock>
                <GameTooltip title={copiedField === 'input' ? 'Copied!' : 'Copy input'}>
                  <CopyButton
                    size="small"
                    onClick={(e) => {
                      e.stopPropagation()
                      handleCopy(formattedInput, 'input')
                    }}
                  >
                    <CopyIcon sx={{ fontSize: '0.9rem' }} />
                  </CopyButton>
                </GameTooltip>
              </Box>
            </ContentSection>

            {/* Output Section */}
            <ContentSection>
              <SectionLabel>Output</SectionLabel>
              {status === 'executing' ? (
                <ExecutingDots>
                  <Dot $delay={0} />
                  <Dot $delay={0.16} />
                  <Dot $delay={0.32} />
                  <Typography
                    variant="caption"
                    sx={{
                      ml: 1,
                      color: 'var(--game-text-muted)',
                      fontStyle: 'italic',
                    }}
                  >
                    Executing...
                  </Typography>
                </ExecutingDots>
              ) : (
                <Box sx={{ position: 'relative' }}>
                  <CodeBlock
                    sx={{
                      color:
                        status === 'error'
                          ? 'var(--game-error, #ff5252)'
                          : 'var(--game-text-secondary)',
                    }}
                  >
                    {formattedOutput}
                  </CodeBlock>
                  {tool.tool_output && (
                    <GameTooltip title={copiedField === 'output' ? 'Copied!' : 'Copy output'}>
                      <CopyButton
                        size="small"
                        onClick={(e) => {
                          e.stopPropagation()
                          handleCopy(tool.tool_output || '', 'output')
                        }}
                      >
                        <CopyIcon sx={{ fontSize: '0.9rem' }} />
                      </CopyButton>
                    </GameTooltip>
                  )}
                </Box>
              )}
            </ContentSection>

            {/* Duration (if available) */}
            {tool.started_at && tool.completed_at && (
              <ContentSection>
                <Typography
                  variant="caption"
                  sx={{
                    color: 'var(--game-text-muted)',
                    fontFamily: 'var(--game-font-body)',
                  }}
                >
                  Duration: {((tool.completed_at - tool.started_at) / 1000).toFixed(2)}s
                </Typography>
              </ContentSection>
            )}
          </CardContent>
        )}
      </AnimatePresence>
    </CardContainer>
  )
}

export default GameToolExecutionCard
