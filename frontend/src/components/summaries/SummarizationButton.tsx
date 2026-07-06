import React, { useState } from 'react'
import AutoAwesomeIcon from '@mui/icons-material/AutoAwesome'
import SummarizeIcon from '@mui/icons-material/Summarize'
import {
  Alert,
  Button,
  CircularProgress,
  Snackbar
} from '@mui/material'
import { api } from '../../api'
import { GameTooltip } from '../game'

// Supported subject types for summarization
export const SUMMARIZABLE_TYPES = [
  'conversation',
  'content',
  'document',
  'task',
  'agent',
  'ecosystem',
  'social_post',
  'social_activity',
  'workflow_execution',
] as const;

export type SummarizableType = typeof SUMMARIZABLE_TYPES[number];

interface SummarizationButtonProps {
  /** Type of content to summarize */
  subjectType: SummarizableType
  /** ID of the content */
  subjectId: number
  /** Button variant */
  variant?: 'contained' | 'outlined' | 'text'
  /** Button size */
  size?: 'small' | 'medium' | 'large'
  /** Full width button */
  fullWidth?: boolean
  /** Force regeneration even if summary exists */
  forceRefresh?: boolean
  /** Callback on successful trigger */
  onSuccess?: () => void
  /** Show when summary already exists */
  showWhenSummaryExists?: boolean
  /** Whether a summary already exists */
  summaryExists?: boolean
  /** Custom button label */
  label?: string
  /** Use sparkle icon instead of summarize icon */
  useSparkleIcon?: boolean
}

/**
 * Generic summarization button that works for any summarizable content type.
 * 
 * Usage:
 * ```tsx
 * <SummarizationButton subjectType="social_post" subjectId={post.id} />
 * <SummarizationButton subjectType="task" subjectId={task.id} forceRefresh />
 * ```
 */
export const SummarizationButton: React.FC<SummarizationButtonProps> = ({
  subjectType,
  subjectId,
  variant = 'outlined',
  size = 'medium',
  fullWidth = false,
  forceRefresh = false,
  onSuccess,
  showWhenSummaryExists = false,
  summaryExists = false,
  label,
  useSparkleIcon = false,
}) => {
  const [loading, setLoading] = useState(false)
  const [snackbar, setSnackbar] = useState<{
    open: boolean
    message: string
    severity: 'success' | 'error' | 'info'
  }>({
    open: false,
    message: '',
    severity: 'info'
  })

  // Generate user-friendly type name
  const typeName = subjectType.replace(/_/g, ' ')

  const handleSummarize = async () => {
    setLoading(true)
    try {
      const response = await api.post(`/api/summaries/trigger/generic/${subjectType}/${subjectId}`, {
        force_refresh: forceRefresh
      })
      
      const result = response.data
      
      if (result.success) {
        setSnackbar({
          open: true,
          message: result.message || `${typeName} summarization queued successfully!`,
          severity: 'success'
        })
        if (onSuccess) {
          onSuccess()
        }
      } else {
        setSnackbar({
          open: true,
          message: result.message || `Failed to trigger ${typeName} summarization`,
          severity: 'error'
        })
      }
    } catch (error: any) {
      console.error(`${typeName} summarization error:`, error)
      setSnackbar({
        open: true,
        message: error.response?.data?.detail || error.message || `Failed to trigger ${typeName} summarization`,
        severity: 'error'
      })
    } finally {
      setLoading(false)
    }
  }

  const handleCloseSnackbar = () => {
    setSnackbar(prev => ({ ...prev, open: false }))
  }

  // Hide button if summary exists and we don't want to show it
  if (summaryExists && !showWhenSummaryExists) {
    return null
  }

  const buttonLabel = label || (forceRefresh ? 'Regenerate Summary' : 'Generate Summary')
  const tooltipText = forceRefresh 
    ? `Regenerate ${typeName} summary` 
    : `Generate ${typeName} summary`
  const Icon = useSparkleIcon ? AutoAwesomeIcon : SummarizeIcon

  return (
    <>
      <GameTooltip title={tooltipText}>
        <Button
          variant={variant}
          size={size}
          fullWidth={fullWidth}
          startIcon={loading ? <CircularProgress size={20} /> : <Icon />}
          onClick={handleSummarize}
          disabled={loading}
          sx={{
            borderRadius: 1,
            textTransform: 'none',
            fontWeight: 500
          }}
        >
          {loading ? 'Processing...' : buttonLabel}
        </Button>
      </GameTooltip>

      <Snackbar
        open={snackbar.open}
        autoHideDuration={6000}
        onClose={handleCloseSnackbar}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
      >
        <Alert onClose={handleCloseSnackbar} severity={snackbar.severity} sx={{ width: '100%' }}>
          {snackbar.message}
        </Alert>
      </Snackbar>
    </>
  )
}

export default SummarizationButton
