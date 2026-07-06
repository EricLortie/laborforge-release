import React from 'react'
import { Alert, Box, Paper, Typography } from '@mui/material'
import { Artifact } from '../../types/artifacts'
/**
 * Chart Artifact Component
 * 
 * Renders data visualizations using Chart.js (via react-chartjs-2).
 * Note: This is a minimal implementation. Install react-chartjs-2 and chart.js for full functionality.
 */



interface ChartArtifactProps {
  artifact: Artifact
}

export const ChartArtifact: React.FC<ChartArtifactProps> = ({ artifact }) => {
  const { title, description, data } = artifact
  const { chart_type, labels, datasets } = data

  // TODO: Implement with react-chartjs-2 when package is installed
  // For now, show a placeholder with chart data
  
  return (
    <Paper elevation={2} sx={{ mt: 2, overflow: 'hidden' }}>
      {/* Header */}
      <Box sx={{ p: 2, pb: 1 }}>
        <Typography variant="h6" component="div">
          {title}
        </Typography>
        {description && (
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
            {description}
          </Typography>
        )}
      </Box>

      {/* Chart Placeholder */}
      <Box sx={{ p: 2 }}>
        <Alert severity="info">
          <Typography variant="subtitle2">Chart: {chart_type}</Typography>
          <Typography variant="body2" sx={{ mt: 1 }}>
            <strong>Labels:</strong> {labels.join(', ')}
          </Typography>
          {datasets.map((dataset, index) => (
            <Typography key={index} variant="body2" sx={{ mt: 0.5 }}>
              <strong>{dataset.label}:</strong> {dataset.data.join(', ')}
            </Typography>
          ))}
          <Typography variant="caption" color="text.secondary" sx={{ mt: 1, display: 'block' }}>
            Install react-chartjs-2 and chart.js for full chart rendering
          </Typography>
        </Alert>
      </Box>
    </Paper>
  )
}

export default ChartArtifact


