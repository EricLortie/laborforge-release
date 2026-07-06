import React, { useState } from 'react'
import CheckCircle from '@mui/icons-material/CheckCircle'
import Close from '@mui/icons-material/Close'
import PlayArrow from '@mui/icons-material/PlayArrow'
import Storage from '@mui/icons-material/Storage'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  FormControl,
  InputLabel,
  MenuItem,
  Select,
  TextField,
  Typography
} from '@mui/material'
import { GameDialog } from './game'
import { ProcessingOptions, useVectorProcessing } from '../hooks/useVectorProcessing'


export interface VectorProcessingControlsProps {
  open: boolean
  onClose: () => void
  contentId: number
  filename: string
  currentStatus?: string
  ecosystemDefaults?: {
    default_embedding_model?: string
    default_chunk_size?: number
    default_chunk_overlap?: number
    default_vector_collection?: string
  }
  agents?: Array<{ id: number; name: string; slug?: string }>
  selectedAgentId?: number
  onAgentChange?: (agentId: number | null) => void
}

export const VectorProcessingControls: React.FC<VectorProcessingControlsProps> = ({
  open,
  onClose,
  contentId,
  filename,
  currentStatus,
  ecosystemDefaults,
  agents,
  selectedAgentId,
  onAgentChange
}) => {
  const [chunkingStrategy, setChunkingStrategy] = useState('smart')
  const [chunkSize, setChunkSize] = useState(ecosystemDefaults?.default_chunk_size || 1000)
  const [chunkOverlap, setChunkOverlap] = useState(ecosystemDefaults?.default_chunk_overlap || 200)
  const [agentId, setAgentId] = useState<number | null>(selectedAgentId || null)
  
  const {
    processContentForVector,
    isProcessing,
    error,
    resetProcessingStatus
  } = useVectorProcessing()

  // Auto-close modal when processing completes successfully
  React.useEffect(() => {
    if (currentStatus === 'completed' && !isProcessing) {
      // Small delay to show success state
      const timer = setTimeout(() => {
        onClose()
      }, 1500)
      return () => clearTimeout(timer)
    }
  }, [currentStatus, isProcessing, onClose])

  const handleProcess = () => {
    const options: ProcessingOptions = {
      chunking_strategy: chunkingStrategy,
      chunk_size: chunkingStrategy === 'fixed_size' ? chunkSize : undefined,
      chunk_overlap: chunkingStrategy === 'fixed_size' ? chunkOverlap : undefined,
      agent_id: agentId || undefined
    }
    
    processContentForVector({
      contentId,
      options
    })
  }

  const handleClose = () => {
    if (!isProcessing) {
      resetProcessingStatus(contentId)
      onClose()
    }
  }

  const isDisabled = isProcessing || 
                    currentStatus === 'completed' || 
                    currentStatus === 'queued' || 
                    currentStatus === 'processing' ||
                    !ecosystemDefaults?.default_embedding_model

  return (
    <GameDialog compat
      open={open}
      onClose={handleClose}
      maxWidth="sm"
      fullWidth
      disableEscapeKeyDown={isProcessing}
    >
      <DialogTitle>
        <Box display="flex" alignItems="center" justifyContent="space-between">
          <Box display="flex" alignItems="center" gap={1}>
            <Storage color="primary" />
            <Typography variant="h6">
              {currentStatus === 'completed' ? 'Vector Processing Complete' :
               currentStatus === 'failed' ? 'Retry Vector Processing' : 
               currentStatus === 'processing' ? 'Vector Processing in Progress' :
               'Process for Vector Search'}
            </Typography>
          </Box>
          {/* Only show close button in header if not processing */}
          {!isProcessing && (
            <Button
              onClick={handleClose}
              startIcon={<Close />}
              size="small"
            >
              Close
            </Button>
          )}
        </Box>
      </DialogTitle>
      
      <DialogContent>
        <Box mb={3}>
          <Typography variant="body1" gutterBottom>
            <strong>File:</strong> {filename}
          </Typography>
          <Typography variant="body2" color="textSecondary">
            This will process the file through the vector pipeline, creating embeddings 
            and chunks for RAG (Retrieval-Augmented Generation) capabilities. 
            A vector collection will be automatically created or selected based on your embedding model.
          </Typography>
          
          {/* Current Status Display */}
          {currentStatus && currentStatus !== 'not_started' && (
            <Box mt={2} p={2} bgcolor="action.hover" borderRadius={1}>
              <Typography variant="body2" color="textSecondary">
                <strong>Current Status:</strong> {currentStatus}
                {currentStatus === 'failed' && (
                  <Typography variant="caption" component="div" color="error">
                    Previous processing failed. This will retry with new settings.
                  </Typography>
                )}
                {currentStatus === 'queued' && (
                  <Typography variant="caption" component="div" color="info">
                    Processing is already queued. This will create a new task.
                  </Typography>
                )}
                {currentStatus === 'processing' && (
                  <Typography variant="caption" component="div" color="warning">
                    Processing is already in progress. This will create a new task.
                  </Typography>
                )}
              </Typography>
            </Box>
          )}
        </Box>

        {error && (
          <Alert severity="error" sx={{ mb: 2 }}>
            {error.message}
          </Alert>
        )}

        <Divider sx={{ my: 2 }} />

        {/* Embedding Model Warning */}
        {!ecosystemDefaults?.default_embedding_model && (
          <Alert severity="warning" sx={{ mb: 2 }}>
            <Typography variant="body2">
              <strong>Embedding Model Required:</strong> You must configure a default embedding model before processing documents for vector search.
              <br />
              <Typography variant="caption" component="span">
                Go to <strong>Settings → Model Configuration → Embedding</strong> to configure your embedding model.
              </Typography>
            </Typography>
          </Alert>
        )}

        <Box display="flex" flexDirection="column" gap={3}>
          {/* Chunking Strategy Selection */}
          <FormControl fullWidth>
            <InputLabel id="strategy-label">Chunking Strategy</InputLabel>
            <Select
              labelId="strategy-label"
              label="Chunking Strategy"
              value={chunkingStrategy}
              onChange={(e) => setChunkingStrategy(e.target.value)}
              disabled={isDisabled}
            >
              <MenuItem value="smart">
                <em>Smart (Auto-select best strategy)</em>
              </MenuItem>
              <MenuItem value="fixed_size">Fixed Size Chunking</MenuItem>
              <MenuItem value="semantic">Semantic Chunking</MenuItem>
              <MenuItem value="paragraph">Paragraph-based Chunking</MenuItem>
              <MenuItem value="code_aware">Code-aware Chunking</MenuItem>
              <MenuItem value="table_aware">Table-aware Chunking</MenuItem>
            </Select>
            <Typography variant="caption" color="textSecondary" sx={{ mt: 1, display: 'block' }}>
              {chunkingStrategy === 'smart' && 'Automatically selects the best chunking strategy based on content analysis.'}
              {chunkingStrategy === 'fixed_size' && 'Chunks text into fixed-size pieces with configurable overlap.'}
              {chunkingStrategy === 'semantic' && 'Chunks based on semantic meaning and content structure.'}
              {chunkingStrategy === 'paragraph' && 'Chunks at paragraph boundaries for natural text flow.'}
              {chunkingStrategy === 'code_aware' && 'Preserves code blocks and functions during chunking.'}
              {chunkingStrategy === 'table_aware' && 'Maintains table structure and relationships.'}
            </Typography>
          </FormControl>

          {/* Agent Selection */}
          {agents && agents.length > 0 && (
            <FormControl fullWidth>
              <InputLabel id="agent-label">Associate with Agent (Optional)</InputLabel>
              <Select
                labelId="agent-label"
                label="Associate with Agent (Optional)"
                value={agentId || ''}
                onChange={(e) => {
                  const value = e.target.value;
                  const newAgentId = value === '' ? null : Number(value);
                  setAgentId(newAgentId);
                  onAgentChange?.(newAgentId);
                }}
                disabled={isDisabled}
              >
                <MenuItem value="">
                  <em>No agent association (general ecosystem collection)</em>
                </MenuItem>
                {agents.map((agent) => (
                  <MenuItem key={agent.id} value={agent.id}>
                    {agent.name} {agent.slug ? `(${agent.slug})` : ''}
                  </MenuItem>
                ))}
              </Select>
              <Typography variant="caption" color="textSecondary" sx={{ mt: 1, display: 'block' }}>
                Associate this document with a specific agent to create agent-specific collections. 
                Leave unselected to use general ecosystem collections.
              </Typography>
            </FormControl>
          )}

          {/* Processing Options - Only show for fixed_size strategy */}
          {chunkingStrategy === 'fixed_size' && (
            <Box>
              <Typography variant="h6" gutterBottom>
                Processing Options
              </Typography>
              
              <Box display="flex" gap={2}>
                <TextField
                  label="Chunk Size (tokens)"
                  type="number"
                  value={chunkSize}
                  onChange={(e) => setChunkSize(Number(e.target.value))}
                  disabled={isDisabled}
                  helperText="Number of tokens per chunk"
                  sx={{ flex: 1 }}
                />
                
                <TextField
                  label="Chunk Overlap (tokens)"
                  type="number"
                  value={chunkOverlap}
                  onChange={(e) => setChunkOverlap(Number(e.target.value))}
                  disabled={isDisabled}
                  helperText="Overlap between chunks"
                  sx={{ flex: 1 }}
                />
              </Box>
            </Box>
          )}

          {/* Ecosystem Default Info */}
          <Box sx={{ p: 2, bgcolor: 'action.hover', borderRadius: 1 }}>
            <Typography variant="body2" color="textSecondary">
              <strong>Embedding Model:</strong> {ecosystemDefaults?.default_embedding_model || 'Not configured'}
              <br />
              <Typography variant="caption" component="span">
                All vector processing uses the ecosystem default embedding model configured in Settings → Model Configuration → Embedding
              </Typography>
            </Typography>
          </Box>
        </Box>

        {isProcessing && (
          <Box display="flex" alignItems="center" gap={2} mt={3} p={2} bgcolor="action.hover" borderRadius={1}>
            <CircularProgress size={20} />
            <Typography variant="body2">
              Processing file for vector search... This may take a few moments.
            </Typography>
          </Box>
        )}

        {/* Success message when processing completes */}
        {currentStatus === 'completed' && !isProcessing && (
          <Box display="flex" alignItems="center" gap={2} mt={3} p={2} bgcolor="success.light" borderRadius={1}>
            <CheckCircle color="success" />
            <Typography variant="body2" color="success.dark">
              Vector processing completed successfully! The file is now available for vector search.
            </Typography>
          </Box>
        )}
      </DialogContent>

      <DialogActions>
        {/* Only show Cancel button if not completed and not processing */}
        {currentStatus !== 'completed' && !isProcessing && (
          <Button onClick={handleClose}>
            Cancel
          </Button>
        )}
        
        {/* Show Close button for completed items */}
        {currentStatus === 'completed' && !isProcessing && (
          <Button onClick={onClose} variant="outlined">
            Close
          </Button>
        )}
        
        <Button
          variant="contained"
          onClick={handleProcess}
          disabled={isDisabled}
          startIcon={isProcessing ? <CircularProgress size={16} /> : <PlayArrow />}
        >
          {isProcessing ? 'Processing...' : 
           !ecosystemDefaults?.default_embedding_model ? 'Configure Embedding Model First' :
           currentStatus === 'failed' ? 'Retry Processing' : 'Process for Vector Search'}
        </Button>
      </DialogActions>
    </GameDialog>
  )
}

export default VectorProcessingControls 