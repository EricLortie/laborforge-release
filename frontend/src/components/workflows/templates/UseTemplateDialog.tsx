import React, { useEffect, useState } from 'react'
import WorkflowIcon from '@mui/icons-material/AccountTree'
import CopyIcon from '@mui/icons-material/ContentCopy'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  TextField,
  Typography
} from '@mui/material'
import { useInstantiateTemplate } from '../../../hooks/useWorkflowsAPI'
import type { TemplateListItem } from '../../../types/workflows'
import { useEcosystem } from '../../EcosystemProvider'
import { GameChip, GameDialog } from '../../game'
/**
 * Use Template Dialog Component
 *
 * Dialog for instantiating a workflow from a template.
 */

interface UseTemplateDialogProps {
  open: boolean;
  template: TemplateListItem | null;
  onClose: () => void;
  onSuccess: (workflowId: number) => void;
}

export function UseTemplateDialog({
  open,
  template,
  onClose,
  onSuccess,
}: UseTemplateDialogProps) {
  const { id: ecosystemId } = useEcosystem();

  const [name, setName] = useState('');
  const [slug, setSlug] = useState('');
  const [description, setDescription] = useState('');
  const [error, setError] = useState<string | null>(null);

  const instantiateMutation = useInstantiateTemplate(ecosystemId);

  // Reset form when dialog opens with new template
  useEffect(() => {
    if (template && open) {
      setName(`${template.name} Copy`);
      setSlug(generateSlug(`${template.name} Copy`));
      setDescription(template.description || '');
      setError(null);
    }
  }, [template, open]);

  // Auto-generate slug from name
  const generateSlug = (name: string): string => {
    return name
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-|-$/g, '');
  };

  const handleNameChange = (value: string) => {
    setName(value);
    setSlug(generateSlug(value));
  };

  const handleSubmit = async () => {
    if (!template) return;
    if (!name.trim()) {
      setError('Name is required');
      return;
    }

    setError(null);

    try {
      const result = await instantiateMutation.mutateAsync({
        templateId: template.id,
        data: {
          name: name.trim(),
          slug: slug.trim() || undefined,
          description: description.trim() || undefined,
        },
      });
      onSuccess(result.workflow_id);
    } catch (err) {
      setError((err as Error).message || 'Failed to create workflow from template');
    }
  };

  if (!template) return null;

  return (
    <GameDialog compat open={open} onClose={onClose} maxWidth="sm" fullWidth>
      <DialogTitle sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
        <CopyIcon color="primary" />
        Create from Template
      </DialogTitle>

      <DialogContent>
        {/* Template info */}
        <Box
          sx={{
            bgcolor: 'action.hover',
            borderRadius: 1,
            p: 2,
            mb: 3,
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
            <WorkflowIcon fontSize="small" color="primary" />
            <Typography variant="subtitle1" fontWeight={600}>
              {template.name}
            </Typography>
          </Box>
          <Box sx={{ display: 'flex', gap: 0.5, mb: 1 }}>
            {template.template_category && (
              <GameChip
                label={template.template_category}
                size="small"
                color="primary"
                variant="outlined"
                sx={{ textTransform: 'capitalize' }}
              />
            )}
            <GameChip label={`${template.node_count} nodes`} size="small" variant="outlined" />
          </Box>
          {template.template_description && (
            <Typography variant="body2" color="text.secondary">
              {template.template_description}
            </Typography>
          )}
        </Box>

        <Divider sx={{ mb: 3 }} />

        {/* Form fields */}
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          <TextField
            label="Workflow Name"
            value={name}
            onChange={(e) => handleNameChange(e.target.value)}
            fullWidth
            required
            autoFocus
            error={!!error && !name.trim()}
            helperText="Give your new workflow a unique name"
          />

          <TextField
            label="Slug"
            value={slug}
            onChange={(e) => setSlug(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, ''))}
            fullWidth
            helperText="URL-friendly identifier (auto-generated from name)"
          />

          <TextField
            label="Description"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            fullWidth
            multiline
            rows={3}
            helperText="Optional description for your workflow"
          />
        </Box>

        {error && (
          <Alert severity="error" sx={{ mt: 2 }}>
            {error}
          </Alert>
        )}
      </DialogContent>

      <DialogActions sx={{ px: 3, pb: 2 }}>
        <Button onClick={onClose} disabled={instantiateMutation.isPending}>
          Cancel
        </Button>
        <Button
          variant="contained"
          onClick={handleSubmit}
          disabled={instantiateMutation.isPending || !name.trim()}
          startIcon={
            instantiateMutation.isPending ? (
              <CircularProgress size={16} color="inherit" />
            ) : (
              <CopyIcon />
            )
          }
        >
          {instantiateMutation.isPending ? 'Creating...' : 'Create Workflow'}
        </Button>
      </DialogActions>
    </GameDialog>
  );
}

export default UseTemplateDialog;
