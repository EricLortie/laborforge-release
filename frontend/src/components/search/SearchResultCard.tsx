import React, { useState } from 'react'
import Article from '@mui/icons-material/Article'
import ContentCopy from '@mui/icons-material/ContentCopy'
import Person from '@mui/icons-material/Person'
import Schedule from '@mui/icons-material/Schedule'
import Star from '@mui/icons-material/Star'
import Visibility from '@mui/icons-material/Visibility'
import {
  Box,
  Card,
  CardContent,
  Grid,
  IconButton,
  Typography
} from '@mui/material'
import { SearchResult } from '../../api/vectorDb'
import { formatDate, formatTime } from '../../utils/dateUtils'
import { truncateText } from '../../utils/textUtils'
import {
  CardButtonLayout,
  CardDescription,
  CardHeader,
  CardMetricRow,
  CardSection
} from '../card'
import { SimilarityChip } from '../common/MetadataChips'
import ChunkDetailsModal from './ChunkDetailsModal'
import { GameChip, GameTooltip } from '../game'

interface SearchResultCardProps {
  result: SearchResult;
  index: number;
  onViewDocument?: (documentId: number) => void;
  onViewChunks?: (documentId: number) => void;
  onViewChunk?: (result: SearchResult) => void;
  onCopyContent?: (content: string) => void;
  onSelectResult?: (result: SearchResult) => void;
}

/**
 * Card-based display for search results
 * Consistent with the Documents tab design
 */
export const SearchResultCard: React.FC<SearchResultCardProps> = ({ 
  result, 
  index,
  onViewDocument, 
  onViewChunks, 
  onViewChunk,
  onCopyContent,
  onSelectResult
}) => {
  const [showModal, setShowModal] = useState(false);

  return (
    <>
      <Grid item xs={12} sm={6} md={6} lg={4} xl={3}>
        <Card sx={{ 
          height: '100%', 
          display: 'flex', 
          flexDirection: 'column',
          transition: 'all 0.2s ease-in-out',
          '&:hover': {
            transform: 'translateY(-2px)',
            boxShadow: 3
          }
        }}>
          <CardContent sx={{ flexGrow: 1, pb: 1 }}>
            {/* Header */}
            <CardHeader
              leadingIcon={<Article color="primary" />}
              leftBadges={[
                {
                  label: `Chunk ${result.chunk_id}`,
                  variant: 'outlined' as const
                },
                ...(result.source_document?.author && result.source_document.author !== 'Unknown Author' ? [{
                  label: result.source_document.author,
                  variant: 'outlined' as const,
                  icon: <Person />
                }] : [])
              ]}
              rightBadges={[
                {
                  label: `${(result.similarity_score * 100).toFixed(0)}%`,
                  color: result.similarity_score > 0.8 ? ('success' as const) : result.similarity_score > 0.5 ? ('primary' as const) : ('default' as const),
                  variant: 'filled' as const
                }
              ]}
            />
            
            {/* Title */}
            <Typography variant="h6" component="h3" noWrap gutterBottom>
              {result.source_document?.title || result.source_document?.filename || 'Untitled'}
            </Typography>
            
            {/* Upload Date */}
            {result.source_document?.uploaded_at && (
              <Typography variant="caption" color="text.secondary" display="block" mb={2}>
                <Schedule fontSize="inherit" sx={{ verticalAlign: 'middle', mr: 0.5 }} />
                {formatDate(result.source_document.uploaded_at)} {formatTime(result.source_document.uploaded_at)}
              </Typography>
            )}
            
            {/* Content Preview */}
            <CardSection>
              <CardDescription lines={3} variant="body2">
                {result.content}
              </CardDescription>
            </CardSection>
          </CardContent>
          
          {/* Actions */}
          <Box sx={{ p: 2, pt: 0 }}>
            <CardButtonLayout
              squareButtons={true}
              spacing={1}
              buttons={[
                {
                  label: 'View Chunk',
                  icon: <Visibility />,
                  onClick: () => setShowModal(true),
                  variant: 'outlined',
                  color: 'primary'
                },
                ...(onViewDocument ? [{
                  label: 'View Doc',
                  icon: <Article />,
                  onClick: () => onViewDocument(result.document_id),
                  variant: 'outlined' as const
                }] : []),
                ...(onViewChunks ? [{
                  label: 'All Chunks',
                  icon: <Article />,
                  onClick: () => onViewChunks(result.document_id),
                  variant: 'outlined' as const
                }] : []),
                ...(onCopyContent ? [{
                  label: 'Copy',
                  icon: <ContentCopy />,
                  onClick: () => onCopyContent(result.content),
                  variant: 'outlined' as const
                }] : []),
                ...(onSelectResult ? [{
                  label: 'Select',
                  icon: <Star />,
                  onClick: () => onSelectResult(result),
                  variant: 'outlined' as const,
                  color: 'warning' as const
                }] : [])
              ]}
            />
          </Box>
        </Card>
      </Grid>
      
      {/* Chunk Details Modal */}
      <ChunkDetailsModal
        open={showModal}
        onClose={() => setShowModal(false)}
        result={result}
      />
    </>
  );
}; 