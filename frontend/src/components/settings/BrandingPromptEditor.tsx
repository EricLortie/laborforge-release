import React, { useEffect, useState } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import EditIcon from '@mui/icons-material/Edit'
import InfoIcon from '@mui/icons-material/Info'
import RefreshIcon from '@mui/icons-material/Refresh'
import SaveIcon from '@mui/icons-material/Save'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  IconButton,
  TextField,
  Typography
} from '@mui/material'
import axios from 'axios'
import { GameChip, GameDialog, GameTooltip } from '../game'
/**
 * Branding Prompt Editor Dialog
 * 
 * Allows users to view and edit the AI prompts used for generating
 * ecosystem branding images (logo and cover photo).
 * 
 * Shows inheritance chain and allows ecosystem-level overrides.
 */

interface BrandingPromptEditorProps {
  open: boolean;
  onClose: () => void;
  imageType: 'logo' | 'cover_photo';
  ecosystemId: number;
  ecosystemName: string;
  ecosystemDescription: string;
  onSave?: () => void;
}

interface TemplateData {
  content: string;
  variables: string[];
  inheritance_chain: {
    effective_source: string | null;
    ecosystem_override: any;
    system_default: any;
  };
  metadata: {
    name: string;
    description: string;
    template_type: string;
  } | null;
}

export default function BrandingPromptEditor({
  open,
  onClose,
  imageType,
  ecosystemId,
  ecosystemName,
  ecosystemDescription,
  onSave
}: BrandingPromptEditorProps) {
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [templateData, setTemplateData] = useState<TemplateData | null>(null);
  const [editedContent, setEditedContent] = useState('');
  const [hasChanges, setHasChanges] = useState(false);

  const templateKey = imageType === 'logo' ? 'branding.logo' : 'branding.header';
  const displayName = imageType === 'logo' ? 'Logo' : 'Cover Photo';

  useEffect(() => {
    if (open) {
      loadTemplate();
    }
  }, [open, templateKey, ecosystemId]);

  // Helper to extract error message from various API error formats
  // Always returns a string to prevent "Objects are not valid as React child" errors
  const extractErrorMessage = (err: any, fallback: string): string => {
    try {
      const detail = err.response?.data?.detail;
      if (!detail) return err.message || fallback;
      
      // String error
      if (typeof detail === 'string') return detail;
      
      // Pydantic validation error array: [{type, loc, msg, input}, ...]
      if (Array.isArray(detail)) {
        const messages = detail.map((e: any) => {
          if (typeof e === 'string') return e;
          if (typeof e === 'object') return e.msg || e.message || JSON.stringify(e);
          return String(e);
        });
        return messages.join(', ') || fallback;
      }
      
      // Object with message
      if (typeof detail === 'object') {
        if (detail.msg) return String(detail.msg);
        if (detail.message) return String(detail.message);
        return JSON.stringify(detail);
      }
      
      return String(detail);
    } catch (e) {
      console.error('[BrandingPromptEditor] Error extracting error message:', e);
      return fallback;
    }
  };

  const loadTemplate = async () => {
    setLoading(true);
    setError(null);
    try {
      // URL encode the template key to handle dots properly
      const encodedKey = encodeURIComponent(templateKey);
      console.log('[BrandingPromptEditor] Loading template:', templateKey, '-> encoded:', encodedKey);
      
      const response = await axios.get(`/api/prompts/templates/${encodedKey}`);
      console.log('[BrandingPromptEditor] Response:', response.data);
      
      // Validate response structure
      if (!response.data || typeof response.data !== 'object') {
        throw new Error('Invalid response format');
      }
      
      setTemplateData(response.data);
      setEditedContent(response.data.content || '');
      setHasChanges(false);
    } catch (err: any) {
      console.error('[BrandingPromptEditor] Error loading template:', err);
      console.error('[BrandingPromptEditor] Error response:', err.response?.data);
      setError(extractErrorMessage(err, 'Failed to load prompt template'));
    } finally {
      setLoading(false);
    }
  };

  const handleContentChange = (value: string) => {
    setEditedContent(value);
    setHasChanges(value !== templateData?.content);
  };

  const handleSave = async () => {
    setSaving(true);
    setError(null);
    try {
      await axios.put(`/api/prompts/templates/${encodeURIComponent(templateKey)}`, {
        content: editedContent
      });
      
      // Reload to get updated inheritance info
      await loadTemplate();
      setHasChanges(false);
      onSave?.();
    } catch (err: any) {
      console.error('Error saving template:', err);
      setError(extractErrorMessage(err, 'Failed to save prompt template'));
    } finally {
      setSaving(false);
    }
  };

  const handleResetToSystem = async () => {
    if (!window.confirm('Reset to system default? Your custom prompt will be deleted.')) {
      return;
    }
    
    setSaving(true);
    setError(null);
    try {
      await axios.delete(`/api/prompts/templates/${encodeURIComponent(templateKey)}`);
      
      // Reload to get system default
      await loadTemplate();
      setHasChanges(false);
      onSave?.();
    } catch (err: any) {
      console.error('Error resetting template:', err);
      setError(extractErrorMessage(err, 'Failed to reset prompt template'));
    } finally {
      setSaving(false);
    }
  };

  // Preview with variables substituted
  const getPreviewText = () => {
    if (!editedContent) return '';
    return editedContent
      .replace(/\{ecosystem_name\}/g, ecosystemName || '[Ecosystem Name]')
      .replace(/\{ecosystem_description\}/g, ecosystemDescription || '[Ecosystem Description]');
  };

  const isOverridden = templateData?.inheritance_chain?.effective_source === 'ecosystem_override';
  const isSystemEcosystem = ecosystemId === 1;

  return (
    <GameDialog compat 
      open={open} 
      onClose={onClose} 
      maxWidth="md" 
      fullWidth
      PaperProps={{ sx: { minHeight: '60vh' } }}
    >
      <DialogTitle sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <EditIcon />
          <Typography component="h3" variant="h6">
            Edit {displayName} Generation Prompt
          </Typography>
        </Box>
        <IconButton onClick={onClose} size="small">
          <CloseIcon />
        </IconButton>
      </DialogTitle>

      <DialogContent dividers>
        {loading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
            <CircularProgress />
          </Box>
        ) : error ? (
          <Alert severity="error" sx={{ mb: 2 }}>
            {typeof error === 'string' ? error : 'An error occurred'}
          </Alert>
        ) : !templateData ? (
          <Alert severity="warning" sx={{ mb: 2 }}>
            No template data loaded
          </Alert>
        ) : (
          <>
            {/* Inheritance Status */}
            <Box sx={{ mb: 3, display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
              {isSystemEcosystem ? (
                <GameChip 
                  label="System Default" 
                  color="primary" 
                  size="small" 
                  variant="outlined"
                />
              ) : isOverridden ? (
                <>
                  <GameChip 
                    label="Custom Override" 
                    color="success" 
                    size="small" 
                    variant="outlined"
                  />
                  <GameTooltip title="This ecosystem has a custom prompt that overrides the system default">
                    <InfoIcon fontSize="small" color="action" />
                  </GameTooltip>
                </>
              ) : (
                <>
                  <GameChip 
                    label="Using System Default" 
                    color="default" 
                    size="small" 
                    variant="outlined"
                  />
                  <GameTooltip title="Edit to create a custom override for this ecosystem">
                    <InfoIcon fontSize="small" color="action" />
                  </GameTooltip>
                </>
              )}
              {hasChanges && (
                <GameChip 
                  label="Unsaved Changes" 
                  color="warning" 
                  size="small"
                />
              )}
            </Box>

            {/* Template Variables Info */}
            <Alert severity="info" sx={{ mb: 2 }}>
              <Typography variant="body2">
                <strong>Available Variables:</strong> Use <code>{'{ecosystem_name}'}</code> and <code>{'{ecosystem_description}'}</code> in your prompt. 
                They will be replaced with the actual values when generating.
              </Typography>
            </Alert>

            {/* Prompt Editor */}
            <TextField
              label="Prompt Template"
              value={editedContent}
              onChange={(e) => handleContentChange(e.target.value)}
              fullWidth
              multiline
              rows={8}
              variant="outlined"
              placeholder="Enter the prompt used to generate the image..."
              sx={{ mb: 3 }}
            />

            <Divider sx={{ my: 2 }} />

            {/* Preview Section */}
            <Typography variant="subtitle2" gutterBottom sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              Preview (with current ecosystem values)
            </Typography>
            <Box 
              sx={{ 
                p: 2, 
                bgcolor: 'action.hover', 
                borderRadius: 1, 
                fontFamily: 'monospace',
                fontSize: '0.85rem',
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-word',
                maxHeight: 200,
                overflow: 'auto'
              }}
            >
              {getPreviewText() || <em style={{ opacity: 0.5 }}>No prompt content</em>}
            </Box>

            {/* Template Metadata */}
            {templateData?.metadata && typeof templateData.metadata === 'object' && (
              <Box sx={{ mt: 2 }}>
                <Typography variant="caption" color="text.secondary">
                  Template: {typeof templateData.metadata.name === 'string' ? templateData.metadata.name : 'Unknown'}
                </Typography>
                {templateData.metadata.description && typeof templateData.metadata.description === 'string' && (
                  <Typography variant="caption" color="text.secondary" display="block">
                    {templateData.metadata.description}
                  </Typography>
                )}
              </Box>
            )}
          </>
        )}
      </DialogContent>

      <DialogActions sx={{ px: 3, py: 2 }}>
        {!isSystemEcosystem && isOverridden && (
          <Button
            onClick={handleResetToSystem}
            disabled={saving}
            color="secondary"
            startIcon={<RefreshIcon />}
          >
            Reset to System Default
          </Button>
        )}
        <Box sx={{ flex: 1 }} />
        <Button onClick={onClose}>
          Cancel
        </Button>
        <Button
          onClick={handleSave}
          variant="contained"
          disabled={saving || !hasChanges}
          startIcon={saving ? <CircularProgress size={16} /> : <SaveIcon />}
        >
          {saving ? 'Saving...' : 'Save'}
        </Button>
      </DialogActions>
    </GameDialog>
  );
}

