import React, { useState } from 'react'
import ToolIcon from '@mui/icons-material/Build'
import CheckIcon from '@mui/icons-material/CheckCircle'
import ErrorIcon from '@mui/icons-material/Error'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import {
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Paper,
  Typography
} from '@mui/material'
import { Artifact } from '../../types/artifacts'
import { GameAccordion, GameChip } from '../game'
/**
 * Tool Output Artifact Component
 * 
 * Renders tool execution results with timing and status.
 * Integrates with existing tool usage display patterns in MessageRenderer.
 */

interface ToolOutputArtifactProps {
  artifact: Artifact
}

export const ToolOutputArtifact: React.FC<ToolOutputArtifactProps> = ({ artifact }) => {
  const { title, description, data } = artifact
  const { tool_name, result, execution_time_ms, success, error_message } = data

  const [expanded, setExpanded] = useState(false)

  return (
    <Paper elevation={2} sx={{ mt: 2, overflow: 'hidden' }}>
      <GameAccordion compat expanded={expanded} onChange={() => setExpanded(!expanded)} disableGutters>
        <AccordionSummary expandIcon={<ExpandMoreIcon />}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flex: 1 }}>
            <ToolIcon fontSize="small" color={success ? 'success' : 'error'} />
            <Typography variant="subtitle2">
              {title}
            </Typography>
            <GameChip 
              label={success ? 'Success' : 'Error'} 
              size="small" 
              color={success ? 'success' : 'error'}
              icon={success ? <CheckIcon /> : <ErrorIcon />}
            />
            {execution_time_ms !== undefined && (
              <GameChip 
                label={`${execution_time_ms}ms`} 
                size="small" 
                variant="outlined"
              />
            )}
          </Box>
        </AccordionSummary>
        
        <AccordionDetails>
          {description && (
            <Typography variant="body2" color="text.secondary" gutterBottom>
              {description}
            </Typography>
          )}

          {/* Tool Name */}
          <Box sx={{ mb: 2 }}>
            <Typography variant="caption" color="text.secondary">
              Tool
            </Typography>
            <Typography variant="body2" sx={{ fontFamily: 'monospace' }}>
              {tool_name}
            </Typography>
          </Box>

          {/* Error Message */}
          {!success && error_message && (
            <Alert severity="error" sx={{ mb: 2 }}>
              {error_message}
            </Alert>
          )}

          {/* Result */}
          <Box>
            <Typography variant="caption" color="text.secondary">
              Result
            </Typography>
            <Box sx={{ 
              mt: 1, 
              p: 1.5, 
              backgroundColor: 'grey.100', 
              borderRadius: 1,
              maxHeight: 300,
              overflow: 'auto'
            }}>
              <pre style={{ 
                margin: 0, 
                fontFamily: 'monospace', 
                fontSize: '0.875rem',
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-word'
              }}>
                {typeof result === 'string' ? result : JSON.stringify(result, null, 2)}
              </pre>
            </Box>
          </Box>
        </AccordionDetails>
      </GameAccordion>
    </Paper>
  )
}

export default ToolOutputArtifact

