import React, { useState } from 'react'
import CheckIcon from '@mui/icons-material/Check'
import CloseIcon from '@mui/icons-material/Close'
import EditIcon from '@mui/icons-material/Edit'
import {
  Box,
  Button,
  CircularProgress,
  FormControl,
  IconButton,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Typography
} from '@mui/material'
import { ModelNameParser } from '../utils/modelNameParser'
import CapabilityModelSelector from './CapabilityModelSelector'
import { GameChip, GameTooltip } from './game'

interface StaticModelSelectorProps {
  capability: string;
  value: string; // Format: "provider:model" or just "model"
  onChange: (value: string) => void;
  label?: string;
  placeholder?: string;
  disabled?: boolean;
  fullWidth?: boolean;
  size?: 'small' | 'medium' | 'large';
  showProvider?: boolean;
  // Additional props for static display
  staticLabel?: string;
  displayFormat?: 'full' | 'compact'; // How to display the saved values
  forcedProvider?: string;
  forcedProviderInfo?: {
    display_name?: string;
    type?: string;
    is_active?: boolean;
  };
  prefetchedModels?: Array<{ [key: string]: any }>;
  // Capability-specific fields
  extraFields?: {
    voice?: string; // For audio_generation
    voiceOptions?: Array<{ id: string; name: string }>; // Available voices
    onVoiceChange?: (voice: string) => void;
  };
}

export default function StaticModelSelector({
  capability,
  value,
  onChange,
  label = 'Model',
  placeholder = 'Select a model...',
  disabled = false,
  fullWidth = true,
  size = 'medium',
  showProvider = true,
  staticLabel,
  displayFormat = 'full',
  forcedProvider,
  forcedProviderInfo,
  prefetchedModels,
  extraFields,
}: StaticModelSelectorProps) {
  const [isEditing, setIsEditing] = useState(false);
  const [editValue, setEditValue] = useState(value);
  const [editVoice, setEditVoice] = useState(extraFields?.voice || '');

  // Use centralized ModelNameParser for consistent parsing
  const parseValue = (val: string) => {
    return ModelNameParser.parseProviderModel(val);
  };

  const { provider, model } = parseValue(value);

  const handleEdit = () => {
    setEditValue(value);
    setEditVoice(extraFields?.voice || '');
    setIsEditing(true);
  };

  const handleSave = () => {
    console.log('🔍 STATIC MODEL SELECTOR: CHECKMARK CLICKED!');
    console.log('🔍 STATIC MODEL SELECTOR: editValue =', editValue);
    console.log('🔍 STATIC MODEL SELECTOR: Calling onChange with editValue =', editValue);
    onChange(editValue);
    if (extraFields?.onVoiceChange && editVoice) {
      extraFields.onVoiceChange(editVoice);
    }
    setIsEditing(false);
  };

  const handleCancel = () => {
    setEditValue(value);
    setEditVoice(extraFields?.voice || '');
    setIsEditing(false);
  };

  const handleEditChange = (newValue: string) => {
    console.log('🔍 STATIC MODEL SELECTOR: handleEditChange called with newValue =', newValue);
    setEditValue(newValue);
    console.log('🔍 STATIC MODEL SELECTOR: Set editValue to', newValue);
    // Propagate immediately so outer form state stays in sync even if user doesn't click the check icon
    console.log('🔍 STATIC MODEL SELECTOR: Calling onChange with', newValue);
    onChange(newValue);
  };

  const handleVoiceChange = (newVoice: string) => {
    setEditVoice(newVoice);
    if (extraFields?.onVoiceChange) {
      extraFields.onVoiceChange(newVoice);
    }
  };

  // Render static display
  if (!isEditing) {
    return (
      <Box sx={{ width: '100%' }}>
        {/* Label */}
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
          {staticLabel || label}
        </Typography>

        {/* Static display - compact, fits content */}
        <Paper
          variant="outlined"
          sx={{
            p: 1.5,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            backgroundColor: 'background.paper',
            borderColor: 'divider',
            transition: 'all 0.2s',
            '&:hover': {
              borderColor: 'primary.main',
              backgroundColor: 'action.hover'
            }
          }}
        >
          <Box sx={{ flexGrow: 1, display: 'flex', flexDirection: 'column', gap: 0.5 }}>
            {value ? (
              <>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
                  {showProvider && provider && (
                    <GameChip
                      label={provider}
                      size="small"
                      color="primary"
                      variant="outlined"
                    />
                  )}
                  <Typography variant="body2" color="text.primary">
                    {model || value}
                  </Typography>
                </Box>
                {/* Show voice if this is audio and voice is configured */}
                {extraFields?.voice && (
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                    <Typography variant="caption" color="text.secondary">
                      Voice:
                    </Typography>
                    <GameChip
                      label={extraFields.voice}
                      size="small"
                      variant="outlined"
                      sx={{ height: 20, fontSize: '0.7rem' }}
                    />
                  </Box>
                )}
              </>
            ) : (
              <Typography variant="body2" color="text.disabled">
                {placeholder}
              </Typography>
            )}
          </Box>

          {/* Edit button */}
          <GameTooltip title="Edit model selection">
            <IconButton
              size="small"
              onClick={handleEdit}
              disabled={disabled}
              sx={{ ml: 1 }}
            >
              <EditIcon fontSize="small" />
            </IconButton>
          </GameTooltip>
        </Paper>
      </Box>
    );
  }

  // Render editing mode
  return (
    <Box sx={{ width: '100%' }}>
      {/* Label */}
      <Typography variant="body2" color="text.secondary" sx={{ mb: 0.5 }}>
        {staticLabel || label}
      </Typography>

      {/* Edit controls */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, mb: 0.5, minHeight: 'auto' }}>
        <Typography variant="body2" color="primary" sx={{ flexGrow: 1 }}>
          Select model{extraFields?.voiceOptions ? ' & voice' : ''}:
        </Typography>
        <GameTooltip title="Save changes">
          <IconButton
            size="small"
            onClick={handleSave}
            disabled={disabled}
            color="primary"
          >
            <CheckIcon fontSize="small" />
          </IconButton>
        </GameTooltip>
        <GameTooltip title="Cancel">
          <IconButton
            size="small"
            onClick={handleCancel}
            disabled={disabled}
          >
            <CloseIcon fontSize="small" />
          </IconButton>
        </GameTooltip>
      </Box>

      {/* Interactive selector */}
      <CapabilityModelSelector
        capability={capability}
        value={editValue}
        onChange={handleEditChange}
        label=""
        placeholder={placeholder}
        disabled={disabled}
        fullWidth={fullWidth}
        size={size}
        showProvider={showProvider && !forcedProvider}
        forcedProvider={forcedProvider}
        forcedProviderInfo={forcedProviderInfo}
        prefetchedModels={prefetchedModels}
      />

      {/* Voice selector for audio models */}
      {extraFields?.voiceOptions && extraFields.voiceOptions.length > 0 && (
        <FormControl fullWidth size="small" sx={{ mt: 2 }}>
          <InputLabel>Voice</InputLabel>
          <Select
            value={editVoice}
            onChange={(e) => handleVoiceChange(e.target.value)}
            label="Voice"
            disabled={disabled}
          >
            {extraFields.voiceOptions.map((voice) => (
              <MenuItem key={voice.id} value={voice.id}>
                {voice.name}
              </MenuItem>
            ))}
          </Select>
        </FormControl>
      )}
    </Box>
  );
}
