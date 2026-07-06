import React from 'react'
import Delete from '@mui/icons-material/Delete'
import Download from '@mui/icons-material/Download'
import Edit from '@mui/icons-material/Edit'
import SmartToy from '@mui/icons-material/SmartToy'
import Visibility from '@mui/icons-material/Visibility'
import {
  Box,
  Card,
  CardActions,
  CardContent,
  Grid,
  IconButton,
  Typography
} from '@mui/material'
import { getGalleryImageUrl } from '../api/gallery'
import type { GalleryImage } from '../types/gallery'
import { formatDate, formatFileSize, formatTime } from '../utils/fileUtils'
import { ResponsiveImage } from './common/ResponsiveImage'
import { GameChip, GameTooltip } from './game'

export interface ImageCardProps {
  image: GalleryImage;
  onView?: (image: GalleryImage) => void;
  onEdit?: (image: GalleryImage) => void;
  onDownload?: (image: GalleryImage) => void;
  onDelete?: (image: GalleryImage) => void;
  showActions?: boolean;
}

export default function ImageCard({
  image,
  onView,
  onEdit,
  onDownload,
  onDelete,
  showActions = true
}: ImageCardProps) {
  const imageUrl = getGalleryImageUrl(image.canonical_key);
  const hasDimensions = image.dimensions && image.dimensions.width && image.dimensions.height;
  const shouldShowAgent = image.agent_name && image.agent_name !== 'Unknown';
  
  return (
    <Card
      sx={{
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
        position: 'relative',
        cursor: onView ? 'pointer' : 'default',
        '&:hover': {
          boxShadow: 3,
        },
        transition: 'box-shadow 0.2s ease',
      }}
      onClick={onView ? () => onView(image) : undefined}
    >
      {/* Image Thumbnail */}
      <Box sx={{ height: 200, position: 'relative', bgcolor: 'grey.100' }}>
        <ResponsiveImage
          src={imageUrl}
          alt={image.filename}
          defaultSize="small"
          srcSetSizes={['small', 'medium', 'large', 'xl']}
          sizes="(max-width: 600px) 100vw, 360px"
          boxProps={{
            sx: {
              width: '100%',
              height: '100%',
              objectFit: 'cover',
              display: 'block',
            },
          }}
          onError={(e: any) => {
            e.currentTarget.style.display = 'none'
          }}
        />
      </Box>
      
      <CardContent sx={{ flexGrow: 1, p: 2 }}>
        {/* Filename/Title */}
        <Typography
          variant="h6"
          component="div"
          sx={{
            fontSize: '1rem',
            fontWeight: 500,
            mb: 1,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          {image.title || image.filename}
        </Typography>
        
        {/* Agent Badge */}
        {shouldShowAgent && (
          <Box sx={{ mb: 1 }}>
            <GameChip
              icon={<SmartToy />}
              label={image.agent_name}
              size="small"
              variant="outlined"
              sx={{ fontSize: '0.75rem' }}
            />
          </Box>
        )}
        
        {/* Image Type Badge */}
        {image.lf_kind && (
          <Box sx={{ mb: 1.5 }}>
            <GameChip
              label={image.lf_kind}
              size="small"
              color="primary"
              variant="outlined"
              sx={{ fontSize: '0.75rem' }}
            />
          </Box>
        )}
        
        {/* Metadata Grid (2x2) */}
        <Grid container spacing={1} sx={{ mb: 2 }}>
          <Grid item xs={6}>
            <Typography
              variant="caption"
              color="text.secondary"
              display="block"
              sx={{ mb: 0.25 }}
            >
              Size
            </Typography>
            <Typography variant="body2" sx={{ fontWeight: 500 }}>
              {formatFileSize(image.size_bytes)}
            </Typography>
          </Grid>
          <Grid item xs={6}>
            <Typography
              variant="caption"
              color="text.secondary"
              display="block"
              sx={{ mb: 0.25 }}
            >
              Uploaded
            </Typography>
            <Typography variant="body2" sx={{ fontWeight: 500 }}>
              {`${formatDate(image.created_at)} ${formatTime(image.created_at)}`}
            </Typography>
          </Grid>
          {hasDimensions && (
            <Grid item xs={6}>
              <Typography
                variant="caption"
                color="text.secondary"
                display="block"
                sx={{ mb: 0.25 }}
              >
                Dimensions
              </Typography>
              <Typography
                variant="body2"
                sx={{
                  fontWeight: 500,
                  fontFamily: 'monospace'
                }}
              >
                {`${image.dimensions!.width} × ${image.dimensions!.height}`}
              </Typography>
            </Grid>
          )}
          {image.category && (
            <Grid item xs={6}>
              <Typography
                variant="caption"
                color="text.secondary"
                display="block"
                sx={{ mb: 0.25 }}
              >
                Category
              </Typography>
              <Typography variant="body2" sx={{ fontWeight: 500 }}>
                {image.category}
              </Typography>
            </Grid>
          )}
        </Grid>
        
        {/* Tags */}
        {image.tags && image.tags.length > 0 && (
          <Box sx={{ mb: 1 }}>
            {image.tags.slice(0, 3).map((tag, idx) => (
              <GameChip
                key={idx}
                label={tag}
                size="small"
                sx={{ mr: 0.5, mb: 0.5, fontSize: '0.7rem' }}
              />
            ))}
            {image.tags.length > 3 && (
              <Typography variant="caption" color="text.secondary">
                +{image.tags.length - 3} more
              </Typography>
            )}
          </Box>
        )}
      </CardContent>
      
      {showActions && (
        <CardActions sx={{ justifyContent: 'flex-end', pt: 0, pb: 1 }}>
          {onView && (
            <GameTooltip title="View full size">
              <IconButton
                size="small"
                onClick={(e) => {
                  e.stopPropagation();
                  onView(image);
                }}
              >
                <Visibility />
              </IconButton>
            </GameTooltip>
          )}
          {onEdit && (
            <GameTooltip title="Edit metadata">
              <IconButton
                size="small"
                onClick={(e) => {
                  e.stopPropagation();
                  onEdit(image);
                }}
              >
                <Edit />
              </IconButton>
            </GameTooltip>
          )}
          {onDownload && (
            <GameTooltip title="Download">
              <IconButton
                size="small"
                onClick={(e) => {
                  e.stopPropagation();
                  onDownload(image);
                }}
              >
                <Download />
              </IconButton>
            </GameTooltip>
          )}
          {onDelete && (
            <GameTooltip title="Delete">
              <IconButton
                size="small"
                color="error"
                onClick={(e) => {
                  e.stopPropagation();
                  onDelete(image);
                }}
              >
                <Delete />
              </IconButton>
            </GameTooltip>
          )}
        </CardActions>
      )}
    </Card>
  );
}

