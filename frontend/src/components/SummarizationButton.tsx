import React, { useState } from 'react'
import SummarizeIcon from '@mui/icons-material/Summarize'
import {
  Alert,
  Button,
  CircularProgress,
  Snackbar
} from '@mui/material'
import { triggerConversationSummarization } from '../api'
import { GameTooltip } from './game'

interface SummarizationButtonProps {
  conversationId: number
  variant?: 'contained' | 'outlined' | 'text'
  size?: 'small' | 'medium' | 'large'
  fullWidth?: boolean
  forceRefresh?: boolean
}

export const SummarizationButton: React.FC<SummarizationButtonProps> = ({
  conversationId,
  variant = 'outlined',
  size = 'medium',
  fullWidth = false,
  forceRefresh = false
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

  const handleSummarize = async () => {
    setLoading(true)
    try {
      const result = await triggerConversationSummarization(conversationId, forceRefresh)
      
      if (result.success) {
        setSnackbar({
          open: true,
          message: result.message || 'Summarization queued successfully! The Summarizer agent will analyze this conversation.',
          severity: 'success'
        })
      } else {
        setSnackbar({
          open: true,
          message: result.message || 'Failed to trigger summarization',
          severity: 'error'
        })
      }
    } catch (error: any) {
      console.error('Summarization error:', error)
      setSnackbar({
        open: true,
        message: error.response?.data?.detail || error.message || 'Failed to trigger summarization',
        severity: 'error'
      })
    } finally {
      setLoading(false)
    }
  }

  const handleCloseSnackbar = () => {
    setSnackbar(prev => ({ ...prev, open: false }))
  }

  return (
    <>
      <GameTooltip title={forceRefresh ? "Regenerate conversation summary" : "Generate conversation summary"}>
        <Button
          variant={variant}
          size={size}
          fullWidth={fullWidth}
          startIcon={loading ? <CircularProgress size={20} /> : <SummarizeIcon />}
          onClick={handleSummarize}
          disabled={loading}
          sx={{
            borderRadius: 1,
            textTransform: 'none',
            fontWeight: 500
          }}
        >
          {loading ? 'Processing...' : forceRefresh ? 'Regenerate Summary' : 'Generate Summary'}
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

