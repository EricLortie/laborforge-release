import React, { useCallback, useRef, useState } from 'react'
import Close from '@mui/icons-material/Close'
import CloudUpload from '@mui/icons-material/CloudUpload'
import ImageIcon from '@mui/icons-material/Image'
import {
  Box,
  Button,
  FormControl,
  Grid,
  IconButton,
  InputLabel,
  LinearProgress,
  MenuItem,
  Paper,
  Select,
  TextField,
  Typography
} from '@mui/material'
import { uploadGalleryImage } from '../api/gallery'
import type { GalleryImageUploadResponse } from '../types/gallery'
import { ResponsiveImage } from './common/ResponsiveImage'
import { GameChip } from './game'

export interface ImageUploadZoneProps {
  onUploadSuccess?: (image: GalleryImageUploadResponse) => void;
  onUploadError?: (error: string) => void;
  agentId?: number | null;
  category?: string | null;
  categories?: Array<{ id: number; name: string; slug: string }>;
  disabled?: boolean;
}

export default function ImageUploadZone({
  onUploadSuccess,
  onUploadError,
  agentId: initialAgentId,
  category: initialCategory,
  categories = [],
  disabled = false
}: ImageUploadZoneProps) {
  const [dragActive, setDragActive] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [previews, setPreviews] = useState<Record<string, string>>({});
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [tags, setTags] = useState('');
  const [category, setCategory] = useState<string>(initialCategory || '');
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Generate preview URLs for selected files
  const handleFileSelect = useCallback((files: FileList | null) => {
    if (!files || files.length === 0) return;

    const fileArray = Array.from(files).filter(file => 
      file.type.startsWith('image/')
    );

    if (fileArray.length === 0) {
      onUploadError?.('No image files selected');
      return;
    }

    setSelectedFiles(fileArray);

    // Generate preview URLs
    const newPreviews: Record<string, string> = {};
    fileArray.forEach(file => {
      const reader = new FileReader();
      reader.onload = (e) => {
        if (e.target?.result) {
          newPreviews[file.name] = e.target.result as string;
          setPreviews(prev => ({ ...prev, ...newPreviews }));
        }
      };
      reader.readAsDataURL(file);
    });
  }, [onUploadError]);

  const handleDrag = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (e.type === 'dragenter' || e.type === 'dragover') {
      setDragActive(true);
    } else if (e.type === 'dragleave') {
      setDragActive(false);
    }
  }, []);

  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);

    if (disabled) return;

    const files = e.dataTransfer.files;
    handleFileSelect(files);
  }, [disabled, handleFileSelect]);

  const handleFileInputChange = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    handleFileSelect(e.target.files);
  }, [handleFileSelect]);

  const handleRemoveFile = useCallback((filename: string) => {
    setSelectedFiles(prev => prev.filter(f => f.name !== filename));
    setPreviews(prev => {
      const newPreviews = { ...prev };
      delete newPreviews[filename];
      return newPreviews;
    });
  }, []);

  const handleUpload = useCallback(async () => {
    if (selectedFiles.length === 0) {
      onUploadError?.('No files selected');
      return;
    }

    setUploading(true);
    setUploadProgress(0);

    try {
      // Upload files sequentially (can be parallelized later if needed)
      for (let i = 0; i < selectedFiles.length; i++) {
        const file = selectedFiles[i];
        setUploadProgress((i / selectedFiles.length) * 100);

        const result = await uploadGalleryImage(file, {
          agent_id: initialAgentId,
          category: category || undefined,
          title: title || undefined,
          description: description || undefined,
          tags: tags ? tags.split(',').map(t => t.trim()) : undefined
        });

        onUploadSuccess?.(result);
      }

      setUploadProgress(100);
      
      // Clear form after successful upload
      setSelectedFiles([]);
      setPreviews({});
      setTitle('');
      setDescription('');
      setTags('');
      
      // Reset file input
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
    } catch (error: any) {
      onUploadError?.(error.response?.data?.detail || error.message || 'Upload failed');
    } finally {
      setUploading(false);
      setUploadProgress(0);
    }
  }, [selectedFiles, initialAgentId, category, title, description, tags, onUploadSuccess, onUploadError]);

  return (
    <Box>
      {/* Drag & Drop Zone */}
      <Paper
        onDragEnter={handleDrag}
        onDragLeave={handleDrag}
        onDragOver={handleDrag}
        onDrop={handleDrop}
        sx={{
          p: 4,
          border: '2px dashed',
          borderColor: dragActive ? 'primary.main' : 'divider',
          backgroundColor: dragActive ? 'action.hover' : 'background.paper',
          textAlign: 'center',
          cursor: disabled ? 'not-allowed' : 'pointer',
          opacity: disabled ? 0.6 : 1,
          transition: 'all 0.2s ease',
          mb: 2
        }}
        onClick={() => !disabled && fileInputRef.current?.click()}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept="image/*"
          multiple
          onChange={handleFileInputChange}
          style={{ display: 'none' }}
          disabled={disabled}
        />
        <CloudUpload sx={{ fontSize: 48, color: 'text.secondary', mb: 2 }} />
        <Typography variant="h6" gutterBottom>
          {dragActive ? 'Drop images here' : 'Drag & drop images here or click to browse'}
        </Typography>
        <Typography variant="body2" color="text.secondary">
          Supports: JPG, PNG, GIF, WebP, SVG
        </Typography>
      </Paper>

      {/* Upload Form */}
      {selectedFiles.length > 0 && (
        <Paper sx={{ p: 2, mb: 2 }}>
          <Typography variant="h6" gutterBottom>
            Upload {selectedFiles.length} image{selectedFiles.length > 1 ? 's' : ''}
          </Typography>

          {/* File Previews */}
          <Grid container spacing={2} sx={{ mb: 2 }}>
            {selectedFiles.map((file) => (
              <Grid item xs={6} sm={4} md={3} key={file.name}>
                <Box sx={{ position: 'relative' }}>
                  <ResponsiveImage
                    src={previews[file.name]}
                    alt={file.name}
                    defaultSize="full"
                    boxProps={{
                      sx: {
                        width: '100%',
                        height: 150,
                        objectFit: 'cover',
                        borderRadius: 1,
                        backgroundColor: 'grey.100',
                        display: 'block',
                      },
                    }}
                  />
                  <IconButton
                    size="small"
                    onClick={() => handleRemoveFile(file.name)}
                    sx={{
                      position: 'absolute',
                      top: 4,
                      right: 4,
                      backgroundColor: 'background.paper',
                      '&:hover': { backgroundColor: 'action.hover' }
                    }}
                  >
                    <Close fontSize="small" />
                  </IconButton>
                  <Typography
                    variant="caption"
                    sx={{
                      display: 'block',
                      mt: 0.5,
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap'
                    }}
                  >
                    {file.name}
                  </Typography>
                </Box>
              </Grid>
            ))}
          </Grid>

          {/* Metadata Fields */}
          <Grid container spacing={2} sx={{ mb: 2 }}>
            {categories.length > 0 && (
              <Grid item xs={12} sm={6}>
                <FormControl fullWidth size="small">
                  <InputLabel>Category</InputLabel>
                  <Select
                    value={category}
                    label="Category"
                    onChange={(e) => setCategory(e.target.value)}
                  >
                    {categories.map((cat) => (
                      <MenuItem key={cat.id} value={cat.slug}>
                        {cat.name}
                      </MenuItem>
                    ))}
                  </Select>
                </FormControl>
              </Grid>
            )}
            <Grid item xs={12}>
              <TextField
                fullWidth
                size="small"
                label="Title (optional)"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Enter image title"
              />
            </Grid>
            <Grid item xs={12}>
              <TextField
                fullWidth
                size="small"
                label="Description (optional)"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Enter image description"
                multiline
                rows={2}
              />
            </Grid>
            <Grid item xs={12}>
              <TextField
                fullWidth
                size="small"
                label="Tags (optional, comma-separated)"
                value={tags}
                onChange={(e) => setTags(e.target.value)}
                placeholder="tag1, tag2, tag3"
                helperText="Separate tags with commas"
              />
            </Grid>
          </Grid>

          {/* Upload Progress */}
          {uploading && (
            <Box sx={{ mb: 2 }}>
              <LinearProgress variant="determinate" value={uploadProgress} />
              <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5, display: 'block' }}>
                Uploading... {Math.round(uploadProgress)}%
              </Typography>
            </Box>
          )}

          {/* Upload Button */}
          <Box sx={{ display: 'flex', gap: 1, justifyContent: 'flex-end' }}>
            <Button
              variant="outlined"
              onClick={() => {
                setSelectedFiles([]);
                setPreviews({});
                setTitle('');
                setDescription('');
                setTags('');
                if (fileInputRef.current) {
                  fileInputRef.current.value = '';
                }
              }}
              disabled={uploading}
            >
              Cancel
            </Button>
            <Button
              variant="contained"
              startIcon={<CloudUpload />}
              onClick={handleUpload}
              disabled={uploading || disabled}
            >
              {uploading ? 'Uploading...' : `Upload ${selectedFiles.length} image${selectedFiles.length > 1 ? 's' : ''}`}
            </Button>
          </Box>
        </Paper>
      )}
    </Box>
  );
}

