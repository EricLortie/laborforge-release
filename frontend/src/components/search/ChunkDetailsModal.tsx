import React from 'react'
import Article from '@mui/icons-material/Article'
import CloseIcon from '@mui/icons-material/Close'
import ContentCopy from '@mui/icons-material/ContentCopy'
import Schedule from '@mui/icons-material/Schedule'
import Visibility from '@mui/icons-material/Visibility'
import {
  Box,
  Button,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  Grid,
  IconButton,
  Paper,
  Typography
} from '@mui/material'
import { SearchResult } from '../../api/vectorDb'
import { formatDate, formatTime } from '../../utils/dateUtils'
import { SimilarityChip } from '../common/MetadataChips'
import { GameChip, GameDialog, GameTooltip } from '../game'

interface ChunkDetailsModalProps {
  open: boolean;
  onClose: () => void;
  result: SearchResult;
}

export default function ChunkDetailsModal({ 
  open, 
  onClose, 
  result 
}: ChunkDetailsModalProps) {
  
  const handleCopyContent = () => {
    navigator.clipboard.writeText(result.content);
  };

  return (
    <GameDialog compat 
      open={open} 
      onClose={onClose}
      maxWidth="lg"
      fullWidth
    >
      <DialogTitle>
        <Box display="flex" alignItems="center" justifyContent="space-between">
          <Typography variant="h6">
            Chunk Details
          </Typography>
          <IconButton onClick={onClose} size="small">
            <CloseIcon />
          </IconButton>
        </Box>
      </DialogTitle>
      
      <DialogContent>
        {/* Header Information */}
        <Box mb={3}>
          <Box display="flex" alignItems="center" justifyContent="space-between" mb={2}>
            <Typography variant="h5" gutterBottom>
              {result.source_document?.title || result.source_document?.filename || 'Untitled'}
            </Typography>
            <SimilarityChip score={result.similarity_score} size="medium" />
          </Box>
          
          <Grid container spacing={2}>
            <Grid item xs={12} md={6}>
              <Typography variant="subtitle2" color="textSecondary">
                Document
              </Typography>
              <Typography variant="body2">
                {result.source_document?.filename || 'Unknown'}
              </Typography>
            </Grid>
            
            <Grid item xs={12} md={6}>
              <Typography variant="subtitle2" color="textSecondary">
                Author
              </Typography>
              <Typography variant="body2">
                {result.source_document?.author || 'Unknown Author'}
              </Typography>
            </Grid>
            
            <Grid item xs={12} md={6}>
              <Typography variant="subtitle2" color="textSecondary">
                Chunk ID
              </Typography>
              <Typography variant="body2">
                {result.chunk_id}
              </Typography>
            </Grid>
            
            <Grid item xs={12} md={6}>
              <Typography variant="subtitle2" color="textSecondary">
                Uploaded
              </Typography>
              <Box display="flex" flexDirection="column">
                <Typography variant="body2">
                  {result.source_document?.uploaded_at ? formatDate(result.source_document.uploaded_at) : 'Unknown'}
                </Typography>
                <Typography variant="caption" color="textSecondary">
                  {result.source_document?.uploaded_at ? formatTime(result.source_document.uploaded_at) : ''}
                </Typography>
              </Box>
            </Grid>
          </Grid>
        </Box>
        
        <Divider sx={{ my: 2 }} />
        
        {/* Full Content */}
        <Box mb={3}>
          <Typography variant="h6" gutterBottom>
            Full Content
          </Typography>
          <Paper sx={{ 
            p: 2, 
            backgroundColor: 'background.paper',
            border: '1px solid',
            borderColor: 'divider',
            maxHeight: '400px',
            overflow: 'auto'
          }}>
            <Typography variant="body2" whiteSpace="pre-wrap">
              {result.content}
            </Typography>
          </Paper>
        </Box>
        
        {/* Metadata */}
        {result.metadata && Object.keys(result.metadata).length > 0 && (
          <Box>
            <Typography variant="h6" gutterBottom>
              Metadata
            </Typography>
            <Grid container spacing={1}>
              {Object.entries(result.metadata).map(([key, value]) => (
                <Grid item xs={12} sm={6} key={key}>
                  <GameChip 
                    label={`${key}: ${value}`}
                    size="small"
                    variant="outlined"
                    sx={{ mb: 1 }}
                  />
                </Grid>
              ))}
            </Grid>
          </Box>
        )}
      </DialogContent>
      
      <DialogActions>
        <Button onClick={onClose}>
          Close
        </Button>
        <Button 
          startIcon={<ContentCopy />}
          onClick={handleCopyContent}
          variant="outlined"
        >
          Copy Content
        </Button>
      </DialogActions>
    </GameDialog>
  );
} 