import React from 'react'
import {
  Alert,
  Box,
  Paper,
  Typography
} from '@mui/material'
import { Artifact } from '../../types/artifacts'
import { formatDateTime } from '../../utils/dateTime'
import { GameChip } from '../game'
/**
 * SummaryUpdateArtifact - renders conversation summary update/status artifact.
 */

export const SummaryUpdateArtifact: React.FC<{ artifact: Artifact }> = ({ artifact }) => {
  const data: any = (artifact as any)?.data || {}
  const revisionSuggested = Boolean(data?.revision_suggested)
  const updatedAt = data?.summary_updated_at ? formatDateTime(data.summary_updated_at) : null

  return (
    <Paper variant="outlined" sx={{ p: 2 }}>
      <Box sx={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 2 }}>
        <Box sx={{ minWidth: 0 }}>
          <Typography variant="subtitle1" fontWeight={600}>
            {artifact.title || 'Summary update'}
          </Typography>
          {data?.summary_title && (
            <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
              {data.summary_title}
            </Typography>
          )}
          {updatedAt && (
            <Typography variant="caption" color="text.secondary" display="block" sx={{ mt: 0.5 }}>
              Updated: {updatedAt}
            </Typography>
          )}
        </Box>
        <GameChip
          size="small"
          label={revisionSuggested ? 'Revision suggested' : 'Up to date'}
          color={revisionSuggested ? 'warning' : 'success'}
          variant="outlined"
        />
      </Box>

      {revisionSuggested && data?.revision_instructions && (
        <Alert severity="warning" sx={{ mt: 2 }}>
          <Typography variant="subtitle2">Revision guidance</Typography>
          <Typography variant="body2">{String(data.revision_instructions)}</Typography>
        </Alert>
      )}
    </Paper>
  )
}

