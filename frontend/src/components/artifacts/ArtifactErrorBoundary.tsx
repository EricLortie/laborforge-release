import React, { Component, ErrorInfo, ReactNode } from 'react'
import ErrorIcon from '@mui/icons-material/Error'
import CollapseIcon from '@mui/icons-material/ExpandLess'
import ExpandIcon from '@mui/icons-material/ExpandMore'
import {
  Alert,
  AlertTitle,
  Box,
  Button,
  Collapse,
  Paper,
  Typography
} from '@mui/material'
import { Artifact } from '../../types/artifacts'
/**
 * Error Boundary for Artifact Components
 * 
 * Catches React errors during rendering, preventing full app crashes
 * when individual artifacts fail to render.
 * 
 * Usage:
 *   <ArtifactErrorBoundary artifact={artifact}>
 *     <TableArtifact artifact={artifact} />
 *   </ArtifactErrorBoundary>
 */



interface Props {
  children: ReactNode
  artifact?: Artifact
}

interface State {
  hasError: boolean
  error: Error | null
  errorInfo: ErrorInfo | null
  showDetails: boolean
}

export class ArtifactErrorBoundary extends Component<Props, State> {
  constructor(props: Props) {
    super(props)
    this.state = {
      hasError: false,
      error: null,
      errorInfo: null,
      showDetails: false
    }
  }

  static getDerivedStateFromError(error: Error): Partial<State> {
    // Update state so next render shows fallback UI
    return {
      hasError: true,
      error
    }
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    // Log error to console for debugging
    console.error('Artifact rendering error:', error, errorInfo)
    
    // Update state with error details
    this.setState({
      error,
      errorInfo
    })
    
    // TODO: Send to error tracking service (Sentry, LogRocket, etc.)
    // Example: Sentry.captureException(error, { contexts: { react: errorInfo } })
  }

  handleReset = () => {
    this.setState({
      hasError: false,
      error: null,
      errorInfo: null,
      showDetails: false
    })
  }

  toggleDetails = () => {
    this.setState(prev => ({ showDetails: !prev.showDetails }))
  }

  render() {
    if (this.state.hasError) {
      const { artifact } = this.props
      const { error, errorInfo, showDetails } = this.state
      
      return (
        <Paper
          elevation={2}
          sx={{
            mt: 2,
            p: 3,
            border: '1px solid var(--game-danger)',
            bgcolor: 'var(--game-danger-glow)',
            color: 'var(--game-text-primary)',
            backgroundImage: 'none',
            opacity: 0.9
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 2 }}>
            <ErrorIcon color="error" sx={{ mt: 0.5 }} />
            <Box sx={{ flex: 1 }}>
              <Typography variant="h6" color="error" gutterBottom>
                Failed to Render Artifact
              </Typography>
              
              <Typography variant="body2" color="text.secondary" paragraph>
                This artifact encountered an error during rendering. The error has been logged.
              </Typography>
              
              {artifact && (
                <Box sx={{ mb: 2 }}>
                  <Typography variant="caption" display="block" color="text.secondary">
                    <strong>Artifact Type:</strong> {artifact.display_type}
                  </Typography>
                  {artifact.title && (
                    <Typography variant="caption" display="block" color="text.secondary">
                      <strong>Title:</strong> {artifact.title}
                    </Typography>
                  )}
                  {artifact.artifact_id && (
                    <Typography variant="caption" display="block" color="text.secondary">
                      <strong>ID:</strong> {artifact.artifact_id}
                    </Typography>
                  )}
                </Box>
              )}
              
              <Box sx={{ display: 'flex', gap: 1, mb: 2 }}>
                <Button 
                  size="small" 
                  variant="outlined" 
                  onClick={this.handleReset}
                >
                  Try Again
                </Button>
                <Button 
                  size="small" 
                  variant="text"
                  onClick={this.toggleDetails}
                  endIcon={showDetails ? <CollapseIcon /> : <ExpandIcon />}
                >
                  {showDetails ? 'Hide' : 'Show'} Details
                </Button>
              </Box>
              
              <Collapse in={showDetails}>
                <Alert severity="error" sx={{ mt: 2 }}>
                  <AlertTitle>Error Details</AlertTitle>
                  
                  <Typography variant="body2" component="pre" sx={{ 
                    fontSize: '0.75rem',
                    fontFamily: 'monospace',
                    overflow: 'auto',
                    maxHeight: 200,
                    bgcolor: 'var(--game-surface-dark)',
                    p: 1,
                    borderRadius: 1,
                    mt: 1
                  }}>
                    {error?.toString()}
                  </Typography>
                  
                  {errorInfo && errorInfo.componentStack && (
                    <Typography variant="body2" component="pre" sx={{ 
                      fontSize: '0.7rem',
                      fontFamily: 'monospace',
                      overflow: 'auto',
                      maxHeight: 150,
                      bgcolor: 'var(--game-surface-dark)',
                      p: 1,
                      borderRadius: 1,
                      mt: 1
                    }}>
                      {errorInfo.componentStack}
                    </Typography>
                  )}
                </Alert>
              </Collapse>
            </Box>
          </Box>
        </Paper>
      )
    }

    return this.props.children
  }
}

export default ArtifactErrorBoundary


