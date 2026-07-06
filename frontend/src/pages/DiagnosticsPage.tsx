import React from 'react'
import { Box } from '@mui/material'
import { useParams } from 'react-router-dom'
import { DiagnosticsView } from '../features/diagnostics'
/**
 * DiagnosticsPage
 *
 * Page wrapper for the conversation diagnostics dashboard.
 * Provides ecosystem context and layout integration.
 */



export const DiagnosticsPage: React.FC = () => {
  const { slug } = useParams<{ slug: string }>()

  return (
    <Box
      sx={{
        minHeight: '100vh',
        bgcolor: 'background.default',
      }}
    >
      <DiagnosticsView ecosystemSlug={slug} />
    </Box>
  )
}

export default DiagnosticsPage
