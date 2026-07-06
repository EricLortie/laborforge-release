import React, { useState } from 'react'
import CategoryIcon from '@mui/icons-material/Category'
import PublishIcon from '@mui/icons-material/Publish'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  InputLabel,
  MenuItem,
  Select,
  TextField,
  Typography
} from '@mui/material'
import { usePublishTemplate } from '../../../hooks/useWorkflowsAPI'
import type { LangGraphWorkflow } from '../../../types/workflows'
import { GameChip, GameDialog } from '../../game'
/**
 * Publish Template Dialog Component
 *
 * Dialog for publishing a workflow as a template.
 */

// Available template categories
const TEMPLATE_CATEGORIES = [
  { value: 'automation', label: 'Automation', description: 'Automated workflows and processes' },
  { value: 'analysis', label: 'Analysis', description: 'Data analysis and insights' },
  { value: 'content', label: 'Content', description: 'Content generation and processing' },
  { value: 'integration', label: 'Integration', description: 'System integrations and APIs' },
  { value: 'monitoring', label: 'Monitoring', description: 'Monitoring and alerting' },
  { value: 'communication', label: 'Communication', description: 'Messaging and notifications' },
  { value: 'data', label: 'Data', description: 'Data transformation and ETL' },
  { value: 'system', label: 'System', description: 'System utilities and maintenance' },
];

interface PublishTemplateDialogProps {
  open: boolean;
  workflow: LangGraphWorkflow | null;
  ecosystemId: number;
  onClose: () => void;
  onSuccess: () => void;
}

export function PublishTemplateDialog({
  open,
  workflow,
  ecosystemId,
  onClose,
  onSuccess,
}: PublishTemplateDialogProps) {
  const [category, setCategory] = useState('automation');
  const [description, setDescription] = useState('');
  const [error, setError] = useState<string | null>(null);

  const publishMutation = usePublishTemplate(workflow?.id || 0, ecosystemId);

  // Reset form when dialog opens
  React.useEffect(() => {
    if (workflow && open) {
      setCategory(workflow.template_category || 'automation');
      setDescription(workflow.template_description || workflow.description || '');
      setError(null);
    }
  }, [workflow, open]);

  const handleSubmit = async () => {
    if (!workflow) return;

    setError(null);

    try {
      await publishMutation.mutateAsync({
        template_category: category,
        template_description: description.trim() || undefined,
      });
      onSuccess();
    } catch (err) {
      setError((err as Error).message || 'Failed to publish template');
    }
  };

  if (!workflow) return null;

  const selectedCategory = TEMPLATE_CATEGORIES.find((c) => c.value === category);

  return (
    <GameDialog compat open={open} onClose={onClose} maxWidth="sm" fullWidth>
      <DialogTitle sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
        <PublishIcon color="primary" />
        Publish as Template
      </DialogTitle>

      <DialogContent>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
          Publishing "{workflow.name}" as a template will make it available for other users to
          discover and create their own workflows from it.
        </Typography>

        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2.5 }}>
          {/* Category selector */}
          <FormControl fullWidth>
            <InputLabel>Category</InputLabel>
            <Select
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              label="Category"
              startAdornment={<CategoryIcon sx={{ ml: 1, mr: 0.5, color: 'action.active' }} />}
            >
              {TEMPLATE_CATEGORIES.map((cat) => (
                <MenuItem key={cat.value} value={cat.value}>
                  <Box>
                    <Typography variant="body1">{cat.label}</Typography>
                    <Typography variant="caption" color="text.secondary">
                      {cat.description}
                    </Typography>
                  </Box>
                </MenuItem>
              ))}
            </Select>
          </FormControl>

          {selectedCategory && (
            <Alert severity="info" icon={false}>
              <Typography variant="body2">
                <strong>{selectedCategory.label}:</strong> {selectedCategory.description}
              </Typography>
            </Alert>
          )}

          {/* Template description */}
          <TextField
            label="Template Description"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            fullWidth
            multiline
            rows={4}
            placeholder="Describe what this template does and when to use it..."
            helperText="A detailed description helps users understand when to use this template"
          />
        </Box>

        {/* Preview info */}
        <Box
          sx={{
            mt: 3,
            p: 2,
            bgcolor: 'action.hover',
            borderRadius: 1,
          }}
        >
          <Typography variant="subtitle2" gutterBottom>
            Template Preview
          </Typography>
          <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>
            <GameChip label={category} size="small" color="primary" sx={{ textTransform: 'capitalize' }} />
            <GameChip
              label={`${workflow.reactflow_definition?.nodes?.length || 0} nodes`}
              size="small"
              variant="outlined"
            />
            {workflow.is_public && <GameChip label="Public" size="small" color="success" />}
          </Box>
        </Box>

        {error && (
          <Alert severity="error" sx={{ mt: 2 }}>
            {error}
          </Alert>
        )}
      </DialogContent>

      <DialogActions sx={{ px: 3, pb: 2 }}>
        <Button onClick={onClose} disabled={publishMutation.isPending}>
          Cancel
        </Button>
        <Button
          variant="contained"
          onClick={handleSubmit}
          disabled={publishMutation.isPending}
          startIcon={
            publishMutation.isPending ? (
              <CircularProgress size={16} color="inherit" />
            ) : (
              <PublishIcon />
            )
          }
        >
          {publishMutation.isPending ? 'Publishing...' : 'Publish Template'}
        </Button>
      </DialogActions>
    </GameDialog>
  );
}

export default PublishTemplateDialog;
