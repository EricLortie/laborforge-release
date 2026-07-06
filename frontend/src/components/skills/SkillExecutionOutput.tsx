import React, { useState } from 'react'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import ContentCopyIcon from '@mui/icons-material/ContentCopy'
import ErrorIcon from '@mui/icons-material/Error'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import PendingIcon from '@mui/icons-material/Pending'
import PlayArrowIcon from '@mui/icons-material/PlayArrow'
import {
  Alert,
  Box,
  CircularProgress,
  Collapse,
  IconButton,
  Paper,
  Typography,
  useTheme
} from '@mui/material'
import type { SkillExecuteResponse, SkillExecution } from '../../types/skills'
import MarkdownRenderer from '../chat/MarkdownRenderer'
import { GameChip, GameTooltip } from '../game'
/**
 * SkillExecutionOutput Component
 *
 * Displays skill execution results with markdown rendering.
 * Handles different execution states (pending, running, completed, failed)
 * and provides expandable views for resolved prompts.
 */

// Status configuration for visual styling
const STATUS_CONFIG = {
  pending: {
    color: 'warning',
    icon: PendingIcon,
    label: 'Pending',
  },
  running: {
    color: 'info',
    icon: PlayArrowIcon,
    label: 'Running',
  },
  completed: {
    color: 'success',
    icon: CheckCircleIcon,
    label: 'Completed',
  },
  failed: {
    color: 'error',
    icon: ErrorIcon,
    label: 'Failed',
  },
} as const

interface SkillExecutionOutputProps {
  /** Full execution record from the API */
  execution?: SkillExecution
  /** Quick execution response (for inline results) */
  response?: SkillExecuteResponse
  /** Whether to show the resolved prompt section */
  showResolvedPrompt?: boolean
  /** Whether to show timing/cost metrics */
  showMetrics?: boolean
  /** Whether the output is currently loading */
  loading?: boolean
  /** Custom title for the output section */
  title?: string
  /** Maximum height before scrolling (e.g., '400px') */
  maxHeight?: string
  /** Compact mode for inline display */
  compact?: boolean
}

export function SkillExecutionOutput({
  execution,
  response,
  showResolvedPrompt = true,
  showMetrics = true,
  loading = false,
  title = 'Execution Output',
  maxHeight,
  compact = false,
}: SkillExecutionOutputProps) {
  const theme = useTheme()
  const [promptExpanded, setPromptExpanded] = useState(false)
  const [copied, setCopied] = useState(false)

  // Combine data from execution or response
  const status = execution?.status || response?.status || 'pending'
  const output = execution?.output || response?.output || null
  const errorMessage = execution?.error_message || response?.error_message || null
  const resolvedPrompt = execution?.resolved_prompt || response?.resolved_prompt || null
  const durationMs = execution?.duration_ms || response?.duration_ms || null
  const inputTokens = execution?.input_tokens || response?.input_tokens || 0
  const outputTokens = execution?.output_tokens || response?.output_tokens || 0
  const totalCost = execution?.total_cost_usd || response?.total_cost_usd || 0

  const statusConfig = STATUS_CONFIG[status as keyof typeof STATUS_CONFIG] || STATUS_CONFIG.pending
  const StatusIcon = statusConfig.icon

  const handleCopyOutput = async () => {
    if (output) {
      await navigator.clipboard.writeText(output)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    }
  }

  // Loading state
  if (loading) {
    return (
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, py: 3 }}>
        <CircularProgress size={24} />
        <Typography color="text.secondary">Executing skill...</Typography>
      </Box>
    )
  }

  // No data state
  if (!execution && !response) {
    return null
  }

  return (
    <Paper
      variant="outlined"
      sx={{
        overflow: 'hidden',
        bgcolor: 'var(--game-surface-dark)',
        border: '1px solid var(--game-border-subtle)',
        backgroundImage: 'none',
      }}
    >
      {/* Header */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          px: compact ? 1.5 : 2,
          py: compact ? 1 : 1.5,
          borderBottom: '1px solid var(--game-border-subtle)',
          bgcolor: 'var(--game-surface-medium)',
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
          <Typography
            variant={compact ? 'body2' : 'subtitle2'}
            fontWeight={600}
          >
            {title}
          </Typography>
          <GameChip
            icon={<StatusIcon sx={{ fontSize: 16 }} />}
            label={statusConfig.label}
            size="small"
            color={statusConfig.color as any}
            variant="outlined"
            sx={{ height: 24 }}
          />
        </Box>

        {output && (
          <GameTooltip title={copied ? 'Copied!' : 'Copy output'}>
            <IconButton size="small" onClick={handleCopyOutput}>
              {copied ? (
                <CheckCircleIcon sx={{ fontSize: 18, color: 'success.main' }} />
              ) : (
                <ContentCopyIcon sx={{ fontSize: 18 }} />
              )}
            </IconButton>
          </GameTooltip>
        )}
      </Box>

      {/* Metrics Bar */}
      {showMetrics && (durationMs || inputTokens > 0 || totalCost > 0) && (
        <Box
          sx={{
            display: 'flex',
            flexWrap: 'wrap',
            gap: compact ? 1.5 : 2,
            px: compact ? 1.5 : 2,
            py: 1,
            borderBottom: '1px solid var(--game-border-subtle)',
            bgcolor: 'var(--game-surface-transparent)',
          }}
        >
          {durationMs !== null && (
            <Typography variant="caption" color="text.secondary">
              Duration: <strong>{durationMs.toFixed(0)}ms</strong>
            </Typography>
          )}
          {inputTokens > 0 && (
            <Typography variant="caption" color="text.secondary">
              Tokens: <strong>{inputTokens} in / {outputTokens} out</strong>
            </Typography>
          )}
          {totalCost > 0 && (
            <Typography variant="caption" color="text.secondary">
              Cost: <strong>${totalCost.toFixed(4)}</strong>
            </Typography>
          )}
        </Box>
      )}

      {/* Resolved Prompt (collapsible) */}
      {showResolvedPrompt && resolvedPrompt && (
        <>
          <Box
            onClick={() => setPromptExpanded(!promptExpanded)}
            sx={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              px: compact ? 1.5 : 2,
              py: 1,
              cursor: 'pointer',
              borderBottom: promptExpanded ? '1px solid var(--game-border-subtle)' : 'none',
              '&:hover': {
                bgcolor: 'var(--game-surface-light)',
              },
            }}
          >
            <Typography variant="caption" color="text.secondary" fontWeight={500}>
              Resolved Prompt
            </Typography>
            <IconButton size="small" sx={{ p: 0.5 }}>
              {promptExpanded ? (
                <ExpandLessIcon sx={{ fontSize: 18 }} />
              ) : (
                <ExpandMoreIcon sx={{ fontSize: 18 }} />
              )}
            </IconButton>
          </Box>
          <Collapse in={promptExpanded}>
            <Box
              sx={{
                px: compact ? 1.5 : 2,
                py: 1.5,
                maxHeight: '200px',
                overflow: 'auto',
                bgcolor: 'var(--game-surface-dark)',
                borderBottom: '1px solid var(--game-border-subtle)',
              }}
            >
              <Typography
                variant="body2"
                component="pre"
                sx={{
                  fontFamily: 'monospace',
                  fontSize: '0.8rem',
                  whiteSpace: 'pre-wrap',
                  wordBreak: 'break-word',
                  m: 0,
                }}
              >
                {resolvedPrompt}
              </Typography>
            </Box>
          </Collapse>
        </>
      )}

      {/* Error Message */}
      {status === 'failed' && errorMessage && (
        <Alert
          severity="error"
          sx={{
            borderRadius: 0,
            borderBottom: output ? '1px solid' : 'none',
            borderColor: 'divider',
          }}
        >
          {errorMessage}
        </Alert>
      )}

      {/* Output Content */}
      {output && (
        <Box
          sx={{
            px: compact ? 1.5 : 2,
            py: compact ? 1.5 : 2,
            maxHeight: maxHeight,
            overflow: maxHeight ? 'auto' : undefined,
          }}
        >
          <MarkdownRenderer content={output} source="llm" />
        </Box>
      )}

      {/* Empty state for running/pending */}
      {!output && status !== 'failed' && (
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            py: 4,
            color: 'text.secondary',
          }}
        >
          {status === 'running' ? (
            <>
              <CircularProgress size={20} sx={{ mr: 1.5 }} />
              <Typography variant="body2">Executing...</Typography>
            </>
          ) : (
            <Typography variant="body2">Waiting to execute...</Typography>
          )}
        </Box>
      )}
    </Paper>
  )
}

export default SkillExecutionOutput
