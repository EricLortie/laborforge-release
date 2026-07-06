import React, { useState } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import Delete from '@mui/icons-material/Delete'
import Download from '@mui/icons-material/Download'
import Edit from '@mui/icons-material/Edit'
import ImageIcon from '@mui/icons-material/Image'
import SmartToy from '@mui/icons-material/SmartToy'
import {
  Box,
  Button,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  FormControl,
  Grid,
  IconButton,
  InputLabel,
  MenuItem,
  Select,
  TextField,
  Typography
} from '@mui/material'
import { deleteGalleryImage, getGalleryImageUrl, updateGalleryImage } from '../api/gallery'
import type { GalleryImage, GalleryImageUpdateRequest } from '../types/gallery'
import { formatDate, formatFileSize, formatTime } from '../utils/fileUtils'
import { ResponsiveImage } from './common/ResponsiveImage'
import ImageEditor from './ImageEditor'
import { GameChip, GameDialog, GameTooltip } from './game'

export interface ImageDetailsDialogProps {
  open: boolean;
  onClose: () => void;
  image: GalleryImage;
  categories?: Array<{ id: number; name: string; slug: string }>;
  agents?: Array<{ id: number; name: string }>;
  onUpdate?: (image: GalleryImage) => void;
  onDelete?: (image: GalleryImage) => void;
  onDownload?: (image: GalleryImage) => void;
}

export default function ImageDetailsDialog({
  open,
  onClose,
  image,
  categories = [],
  agents = [],
  onUpdate,
  onDelete,
  onDownload
}: ImageDetailsDialogProps) {
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const imageUrl = getGalleryImageUrl(image.canonical_key);
  const hasDimensions = image.dimensions && image.dimensions.width && image.dimensions.height;

  const handleEdit = () => {
    setEditing(true);
  };

  const handleSave = async (updateData: GalleryImageUpdateRequest) => {
    setSaving(true);
    try {
      const updated = await updateGalleryImage(image.id, updateData);
      onUpdate?.(updated);
      setEditing(false);
    } catch (error: any) {
      console.error('Failed to update image:', error);
      alert(error.response?.data?.detail || error.message || 'Failed to update image');
    } finally {
      setSaving(false);
    }
  };

  const handleCancel = () => {
    setEditing(false);
  };

  const handleDelete = () => {
    if (window.confirm(`Delete "${image.filename}"? This action cannot be undone.`)) {
      deleteGalleryImage(image.id)
        .then(() => {
          onDelete?.(image);
          onClose();
        })
        .catch((error: any) => {
          console.error('Failed to delete image:', error);
          alert(error.response?.data?.detail || error.message || 'Failed to delete image');
        });
    }
  };

  const handleDownload = () => {
    if (onDownload) {
      onDownload(image);
    } else {
      // Fallback: create download link
      const link = document.createElement('a');
      link.href = imageUrl;
      link.download = image.filename;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
    }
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
          <Typography variant="h6" sx={{ flex: 1, mr: 2 }}>
            {image.title || image.filename}
          </Typography>
          <Box display="flex" gap={1}>
            {!editing && (
              <>
                <GameTooltip title="Edit metadata">
                  <IconButton onClick={handleEdit} size="small">
                    <Edit />
                  </IconButton>
                </GameTooltip>
                {onDownload && (
                  <GameTooltip title="Download">
                    <IconButton onClick={handleDownload} size="small">
                      <Download />
                    </IconButton>
                  </GameTooltip>
                )}
                {onDelete && (
                  <GameTooltip title="Delete">
                    <IconButton onClick={handleDelete} size="small" color="error">
                      <Delete />
                    </IconButton>
                  </GameTooltip>
                )}
              </>
            )}
            <IconButton onClick={onClose} size="small">
              <CloseIcon />
            </IconButton>
          </Box>
        </Box>
      </DialogTitle>
      
      <DialogContent>
        {editing ? (
          <ImageEditor
            image={image}
            categories={categories}
            agents={agents}
            onSave={handleSave}
            onCancel={handleCancel}
            saving={saving}
          />
        ) : (
          <>
            {/* Full-size Image */}
            <Box
              sx={{
                mb: 3,
                textAlign: 'center',
                backgroundColor: 'grey.100',
                borderRadius: 1,
                p: 2,
                maxHeight: '60vh',
                overflow: 'auto'
              }}
            >
              <ResponsiveImage
                src={imageUrl}
                alt={image.filename}
                defaultSize="full"
                srcSetSizes={['medium', 'large', 'xl']}
                sizes="95vw"
                boxProps={{
                  sx: {
                    maxWidth: '100%',
                    maxHeight: '60vh',
                    objectFit: 'contain',
                    borderRadius: 1,
                  },
                }}
              />
            </Box>

            <Divider sx={{ mb: 3 }} />

            {/* Image Information */}
            <Box mb={3}>
              <Typography variant="h6" gutterBottom>
                Image Information
              </Typography>
              <Grid container spacing={2}>
                <Grid item xs={12} md={6}>
                  <Typography variant="subtitle2" color="textSecondary">
                    File ID
                  </Typography>
                  <Typography variant="body2" sx={{ fontFamily: 'monospace' }}>
                    {image.id}
                  </Typography>
                </Grid>
                
                <Grid item xs={12} md={6}>
                  <Typography variant="subtitle2" color="textSecondary">
                    Filename
                  </Typography>
                  <Typography variant="body2">
                    {image.filename}
                  </Typography>
                </Grid>
                
                <Grid item xs={12} md={6}>
                  <Typography variant="subtitle2" color="textSecondary">
                    File Size
                  </Typography>
                  <Typography variant="body2">
                    {formatFileSize(image.size_bytes)}
                  </Typography>
                </Grid>
                
                {hasDimensions && (
                  <Grid item xs={12} md={6}>
                    <Typography variant="subtitle2" color="textSecondary">
                      Dimensions
                    </Typography>
                    <Typography variant="body2" sx={{ fontFamily: 'monospace' }}>
                      {image.dimensions!.width} × {image.dimensions!.height} pixels
                    </Typography>
                  </Grid>
                )}
                
                <Grid item xs={12} md={6}>
                  <Typography variant="subtitle2" color="textSecondary">
                    Format
                  </Typography>
                  <Typography variant="body2">
                    {image.content_type}
                  </Typography>
                </Grid>
                
                <Grid item xs={12} md={6}>
                  <Typography variant="subtitle2" color="textSecondary">
                    Uploaded
                  </Typography>
                  <Typography variant="body2">
                    {formatDate(image.created_at)} {formatTime(image.created_at)}
                  </Typography>
                </Grid>
                
                {image.agent_name && (
                  <Grid item xs={12} md={6}>
                    <Typography variant="subtitle2" color="textSecondary">
                      Agent
                    </Typography>
                    <GameChip
                      icon={<SmartToy />}
                      label={image.agent_name}
                      size="small"
                      variant="outlined"
                    />
                  </Grid>
                )}
                
                {image.lf_kind && (
                  <Grid item xs={12} md={6}>
                    <Typography variant="subtitle2" color="textSecondary">
                      Type
                    </Typography>
                    <GameChip
                      label={image.lf_kind}
                      size="small"
                      color="primary"
                      variant="outlined"
                    />
                  </Grid>
                )}
                
                {image.category && (
                  <Grid item xs={12} md={6}>
                    <Typography variant="subtitle2" color="textSecondary">
                      Category
                    </Typography>
                    <Typography variant="body2">
                      {image.category}
                    </Typography>
                  </Grid>
                )}
              </Grid>
            </Box>

            {/* Metadata */}
            {(image.title || image.description || image.tags) && (
              <>
                <Divider sx={{ mb: 3 }} />
                <Box mb={3}>
                  <Typography variant="h6" gutterBottom>
                    Metadata
                  </Typography>
                  
                  {image.title && (
                    <Box mb={2}>
                      <Typography variant="subtitle2" color="textSecondary" gutterBottom>
                        Title
                      </Typography>
                      <Typography variant="body2">
                        {image.title}
                      </Typography>
                    </Box>
                  )}
                  
                  {image.description && (
                    <Box mb={2}>
                      <Typography variant="subtitle2" color="textSecondary" gutterBottom>
                        Description
                      </Typography>
                      <Typography variant="body2">
                        {image.description}
                      </Typography>
                    </Box>
                  )}
                  
                  {image.tags && image.tags.length > 0 && (
                    <Box>
                      <Typography variant="subtitle2" color="textSecondary" gutterBottom>
                        Tags
                      </Typography>
                      <Box display="flex" flexWrap="wrap" gap={1}>
                        {image.tags.map((tag, idx) => (
                          <GameChip key={idx} label={tag} size="small" />
                        ))}
                      </Box>
                    </Box>
                  )}
                </Box>
              </>
            )}

            {/* Generation Prompt (if workflow-generated) */}
            {image.generation_prompt && (
              <>
                <Divider sx={{ mb: 3 }} />
                <Box>
                  <Typography variant="h6" gutterBottom>
                    Generation Prompt
                  </Typography>
                  <Typography
                    variant="body2"
                    sx={{
                      p: 2,
                      backgroundColor: 'action.hover',
                      borderRadius: 1,
                      fontStyle: 'italic'
                    }}
                  >
                    {image.generation_prompt}
                  </Typography>
                </Box>
              </>
            )}

            {/* Storage Information */}
            <Divider sx={{ my: 3 }} />
            <Box>
              <Typography variant="h6" gutterBottom>
                Storage Information
              </Typography>
              <Grid container spacing={2}>
                <Grid item xs={12}>
                  <Typography variant="subtitle2" color="textSecondary">
                    Canonical Key
                  </Typography>
                  <Typography variant="body2" sx={{ fontFamily: 'monospace', wordBreak: 'break-all' }}>
                    {image.canonical_key}
                  </Typography>
                </Grid>
              </Grid>
            </Box>
          </>
        )}
      </DialogContent>
      
      {!editing && (
        <DialogActions>
          <Button onClick={onClose}>Close</Button>
        </DialogActions>
      )}
    </GameDialog>
  );
}

