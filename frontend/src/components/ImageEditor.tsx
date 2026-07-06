import React, { useEffect, useState } from 'react'
import Add from '@mui/icons-material/Add'
import Cancel from '@mui/icons-material/Cancel'
import Close from '@mui/icons-material/Close'
import Save from '@mui/icons-material/Save'
import {
  Box,
  Button,
  FormControl,
  IconButton,
  InputLabel,
  MenuItem,
  Select,
  TextField,
  Typography
} from '@mui/material'
import type { GalleryImage, GalleryImageUpdateRequest } from '../types/gallery'
import { GameChip } from './game'

export interface ImageEditorProps {
  image: GalleryImage;
  categories?: Array<{ id: number; name: string; slug: string }>;
  agents?: Array<{ id: number; name: string }>;
  onSave: (updateData: GalleryImageUpdateRequest) => void;
  onCancel: () => void;
  saving?: boolean;
}

export default function ImageEditor({
  image,
  categories = [],
  agents = [],
  onSave,
  onCancel,
  saving = false
}: ImageEditorProps) {
  const [title, setTitle] = useState(image.title || '');
  const [description, setDescription] = useState(image.description || '');
  const [category, setCategory] = useState(image.category || '');
  const [agentId, setAgentId] = useState<number | null>(image.agent_id || null);
  const [tags, setTags] = useState<string[]>(image.tags || []);
  const [tagInput, setTagInput] = useState('');

  const handleAddTag = () => {
    const trimmed = tagInput.trim();
    if (trimmed && !tags.includes(trimmed)) {
      setTags([...tags, trimmed]);
      setTagInput('');
    }
  };

  const handleRemoveTag = (tagToRemove: string) => {
    setTags(tags.filter(tag => tag !== tagToRemove));
  };

  const handleKeyPress = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      handleAddTag();
    }
  };

  const handleSave = () => {
    onSave({
      title: title || null,
      description: description || null,
      tags: tags.length > 0 ? tags : null,
      category: category || null,
      agent_id: agentId
    });
  };

  return (
    <Box>
      <Typography variant="h6" gutterBottom>
        Edit Image Metadata
      </Typography>

      <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
        {/* Title */}
        <TextField
          fullWidth
          label="Title"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="Enter image title"
        />

        {/* Description */}
        <TextField
          fullWidth
          label="Description"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="Enter image description"
          multiline
          rows={4}
        />

        {/* Category */}
        {categories.length > 0 && (
          <FormControl fullWidth>
            <InputLabel>Category</InputLabel>
            <Select
              value={category}
              label="Category"
              onChange={(e) => setCategory(e.target.value)}
            >
              <MenuItem value="">
                <em>None</em>
              </MenuItem>
              {categories.map((cat) => (
                <MenuItem key={cat.id} value={cat.slug}>
                  {cat.name}
                </MenuItem>
              ))}
            </Select>
          </FormControl>
        )}

        {/* Agent Assignment */}
        {agents.length > 0 && (
          <FormControl fullWidth>
            <InputLabel>Agent</InputLabel>
            <Select
              value={agentId || 0}
              label="Agent"
              onChange={(e) => {
                const value = e.target.value as number;
                setAgentId(value === 0 ? null : value);
              }}
            >
              <MenuItem value={0}>
                <em>Ecosystem-level (no agent)</em>
              </MenuItem>
              {agents.map((agent) => (
                <MenuItem key={agent.id} value={agent.id}>
                  {agent.name}
                </MenuItem>
              ))}
            </Select>
          </FormControl>
        )}

        {/* Tags */}
        <Box>
          <Typography variant="subtitle2" gutterBottom>
            Tags
          </Typography>
          <Box sx={{ display: 'flex', gap: 1, mb: 1, flexWrap: 'wrap' }}>
            {tags.map((tag, idx) => (
              <GameChip
                key={idx}
                label={tag}
                onDelete={() => handleRemoveTag(tag)}
                size="small"
              />
            ))}
          </Box>
          <Box sx={{ display: 'flex', gap: 1 }}>
            <TextField
              size="small"
              placeholder="Add tag"
              value={tagInput}
              onChange={(e) => setTagInput(e.target.value)}
              onKeyPress={handleKeyPress}
              sx={{ flex: 1 }}
            />
            <Button
              size="small"
              variant="outlined"
              startIcon={<Add />}
              onClick={handleAddTag}
              disabled={!tagInput.trim()}
            >
              Add
            </Button>
          </Box>
        </Box>

        {/* Actions */}
        <Box sx={{ display: 'flex', gap: 1, justifyContent: 'flex-end', mt: 2 }}>
          <Button
            variant="outlined"
            startIcon={<Cancel />}
            onClick={onCancel}
            disabled={saving}
          >
            Cancel
          </Button>
          <Button
            variant="contained"
            startIcon={<Save />}
            onClick={handleSave}
            disabled={saving}
          >
            {saving ? 'Saving...' : 'Save Changes'}
          </Button>
        </Box>
      </Box>
    </Box>
  );
}

