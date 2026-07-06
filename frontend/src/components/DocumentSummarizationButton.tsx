import React, { useState } from 'react'
import SummarizeIcon from '@mui/icons-material/Summarize'
import {
  Alert,
  Button,
  CircularProgress,
  Snackbar
} from '@mui/material'
import { api } from '../api'
import { GameTooltip } from './game'

interface DocumentSummarizationButtonProps {
  documentId: number
  variant?: 'contained' | 'outlined' | 'text'
  size?: 'small' | 'medium' | 'large'
  fullWidth?: boolean
  forceRefresh?: boolean
  onSuccess?: () => void
  showWhenSummaryExists?: boolean
  summaryExists?: boolean
}

export const DocumentSummarizationButton: React.FC<DocumentSummarizationButtonProps> = ({
  documentId,
  variant = 'outlined',
  size = 'medium',
  fullWidth = false,
  forceRefresh = false,
  onSuccess,
  showWhenSummaryExists = false,
  summaryExists = false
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
      const response = await api.post(`/api/summaries/trigger/document/${documentId}`, {
        force_refresh: forceRefresh
      })
      
      const result = response.data
      
      if (result.success) {
        setSnackbar({
          open: true,
          message: result.message || 'Document summarization queued successfully! The Summarizer agent will analyze this document.',
          severity: 'success'
        })
        // Call onSuccess callback if provided (e.g., to close dialog)
        if (onSuccess) {
          onSuccess()
        }
      } else {
        setSnackbar({
          open: true,
          message: result.message || 'Failed to trigger document summarization',
          severity: 'error'
        })
      }
    } catch (error: any) {
      console.error('Document summarization error:', error)
      setSnackbar({
        open: true,
        message: error.response?.data?.detail || error.message || 'Failed to trigger document summarization',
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

  return (
    <>
      <GameTooltip title={forceRefresh ? "Regenerate document summary" : "Generate document summary"}>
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
          {loading ? 'Processing...' : forceRefresh ? 'Regenerate Summary' : 'Summarize Document'}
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

export default DocumentSummarizationButton

