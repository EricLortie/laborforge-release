import React, { useEffect } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import SaveIcon from '@mui/icons-material/Save'
import ScheduleIcon from '@mui/icons-material/Schedule'
import {
  Alert,
  Box,
  Button,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControlLabel,
  Stack,
  Switch,
  TextField,
  Typography,
  alpha
} from '@mui/material'
import { Controller, useForm } from 'react-hook-form'
import type { LangGraphWorkflow } from '../../types/workflows'
import { AuthenticatedSectionCard } from '../authenticated'
import { GameChip, GameDialog } from '../game'
/**
 * Workflow Settings Dialog
 * 
 * Modal dialog for configuring workflow metadata:
 * - Name and description
 * - Schedule (cron expression)
 * - Timeout and retries
 * - Active/inactive toggle
 * 
 * Professional workflow configuration.
 */

interface WorkflowSettingsDialogProps {
  open: boolean;
  workflow: LangGraphWorkflow | null;
  onClose: () => void;
  onSave: (settings: WorkflowSettings) => void;
}

interface WorkflowSettings {
  name: string;
  slug: string;
  description: string;
  is_active: boolean;
  schedule_cron: string;
  timeout_seconds: number;
  max_retries: number;
}

/**
 * Generate slug from name
 */
const generateSlug = (name: string): string => {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-|-$/g, '');
};

/**
 * Validate cron expression (basic)
 */
const validateCron = (value: string): boolean | string => {
  if (!value) return true; // Optional
  
  const parts = value.trim().split(/\s+/);
  if (parts.length !== 5) {
    return 'Cron expression must have 5 parts (minute hour day month weekday)';
  }
  
  return true;
};

/**
 * Workflow Settings Dialog Component
 */
export const WorkflowSettingsDialog: React.FC<WorkflowSettingsDialogProps> = ({
  open,
  workflow,
  onClose,
  onSave,
}) => {
  const {
    control,
    handleSubmit,
    reset,
    watch,
    setValue,
    formState: { errors, isDirty },
  } = useForm<WorkflowSettings>({
    defaultValues: {
      name: '',
      slug: '',
      description: '',
      is_active: true,
      schedule_cron: '',
      timeout_seconds: 3600,
      max_retries: 3,
    },
  });

  // Watch name to auto-generate slug
  const name = watch('name');

  // Auto-generate slug from name
  useEffect(() => {
    if (name && !workflow) {
      // Only auto-generate for new workflows
      setValue('slug', generateSlug(name), { shouldDirty: true });
    }
  }, [name, workflow, setValue]);

  // Load workflow data when dialog opens
  useEffect(() => {
    if (open && workflow) {
      reset({
        name: workflow.name,
        slug: workflow.slug,
        description: workflow.description || '',
        is_active: workflow.is_active,
        schedule_cron: workflow.schedule_cron || '',
        timeout_seconds: workflow.timeout_seconds,
        max_retries: workflow.max_retries,
      });
    } else if (open && !workflow) {
      // Reset to defaults for new workflow
      reset({
        name: '',
        slug: '',
        description: '',
        is_active: true,
        schedule_cron: '',
        timeout_seconds: 3600,
        max_retries: 3,
      });
    }
  }, [open, workflow, reset]);

  // Handle form submission
  const onSubmit = (data: WorkflowSettings) => {
    onSave(data);
    onClose();
  };

  return (
    <GameDialog compat
      open={open}
      onClose={onClose}
      maxWidth="sm"
      fullWidth
      PaperProps={{
        sx: {
          borderRadius: 2,
        },
      }}
    >
      <DialogTitle>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <ScheduleIcon />
          <Typography variant="h6" fontWeight="bold">
            {workflow ? 'Workflow Settings' : 'New Workflow'}
          </Typography>
        </Box>
      </DialogTitle>

      <DialogContent>
        <Stack spacing={3} sx={{ mt: 1 }}>
          {/* Basic Info */}
          <AuthenticatedSectionCard
            title="Basic Information"
            description="Core workflow metadata used for naming, routing, and activation."
          >
            <Stack spacing={2}>
              {/* Name */}
              <Controller
                name="name"
                control={control}
                rules={{
                  required: 'Workflow name is required',
                  minLength: { value: 3, message: 'Name must be at least 3 characters' },
                }}
                render={({ field }) => (
                  <TextField
                    {...field}
                    label="Workflow Name"
                    placeholder="My Workflow"
                    error={!!errors.name}
                    helperText={errors.name?.message || 'A descriptive name for your workflow'}
                    fullWidth
                    size="small"
                  />
                )}
              />

              {/* Slug */}
              <Controller
                name="slug"
                control={control}
                rules={{
                  required: 'Slug is required',
                  pattern: {
                    value: /^[a-z0-9-]+$/,
                    message: 'Slug must contain only lowercase letters, numbers, and hyphens',
                  },
                }}
                render={({ field }) => (
                  <TextField
                    {...field}
                    label="Slug"
                    placeholder="my-workflow"
                    error={!!errors.slug}
                    helperText={errors.slug?.message || 'URL-friendly identifier (auto-generated)'}
                    fullWidth
                    size="small"
                    disabled={!!workflow} // Can't change slug after creation
                  />
                )}
              />

              {/* Description */}
              <Controller
                name="description"
                control={control}
                render={({ field }) => (
                  <TextField
                    {...field}
                    label="Description"
                    placeholder="What does this workflow do?"
                    multiline
                    rows={3}
                    fullWidth
                    size="small"
                  />
                )}
              />

              {/* Active Toggle */}
              <Controller
                name="is_active"
                control={control}
                render={({ field }) => (
                  <FormControlLabel
                    control={<Switch {...field} checked={field.value} />}
                    label={
                      <Box>
                        <Typography variant="body2">Active</Typography>
                        <Typography variant="caption" color="text.secondary">
                          Inactive workflows cannot be executed
                        </Typography>
                      </Box>
                    }
                  />
                )}
              />
            </Stack>
          </AuthenticatedSectionCard>

          {/* Schedule */}
          <AuthenticatedSectionCard
            title="Schedule"
            description="Optional recurring execution cadence for automated workflows."
          >
            <Controller
              name="schedule_cron"
              control={control}
              rules={{ validate: validateCron }}
              render={({ field }) => (
                <TextField
                  {...field}
                  label="Cron Expression"
                  placeholder="0 9 * * * (daily at 9am)"
                  error={!!errors.schedule_cron}
                  helperText={errors.schedule_cron?.message || 'Leave empty for manual execution only'}
                  fullWidth
                  size="small"
                />
              )}
            />

            {/* Cron Help */}
            <Box
              sx={{
                mt: 1,
                p: 1,
                bgcolor: alpha('#2196f3', 0.05),
                borderRadius: 1,
                borderLeft: 3,
                borderColor: '#2196f3',
              }}
            >
              <Typography variant="caption" color="primary">
                <strong>Cron Format:</strong> minute hour day month weekday
              </Typography>
              <Typography variant="caption" color="text.secondary" display="block">
                Examples: <GameChip label="0 9 * * *" size="small" sx={{ mx: 0.5, height: 16 }} /> Daily at 9am,{' '}
                <GameChip label="*/15 * * * *" size="small" sx={{ mx: 0.5, height: 16 }} /> Every 15 minutes
              </Typography>
            </Box>
          </AuthenticatedSectionCard>

          {/* Execution Settings */}
          <AuthenticatedSectionCard
            title="Execution Settings"
            description="Timeout and retry controls for workflow execution."
          >
            <Stack spacing={2}>
              {/* Timeout */}
              <Controller
                name="timeout_seconds"
                control={control}
                rules={{
                  required: 'Timeout is required',
                  min: { value: 1, message: 'Timeout must be at least 1 second' },
                  max: { value: 86400, message: 'Timeout cannot exceed 24 hours' },
                }}
                render={({ field }) => (
                  <TextField
                    {...field}
                    type="number"
                    label="Timeout (seconds)"
                    error={!!errors.timeout_seconds}
                    helperText={errors.timeout_seconds?.message || 'Maximum execution time'}
                    fullWidth
                    size="small"
                    inputProps={{ min: 1, max: 86400 }}
                  />
                )}
              />

              {/* Max Retries */}
              <Controller
                name="max_retries"
                control={control}
                rules={{
                  required: 'Max retries is required',
                  min: { value: 0, message: 'Cannot be negative' },
                  max: { value: 10, message: 'Cannot exceed 10 retries' },
                }}
                render={({ field }) => (
                  <TextField
                    {...field}
                    type="number"
                    label="Max Retries"
                    error={!!errors.max_retries}
                    helperText={errors.max_retries?.message || 'Number of retry attempts on failure'}
                    fullWidth
                    size="small"
                    inputProps={{ min: 0, max: 10 }}
                  />
                )}
              />
            </Stack>
          </AuthenticatedSectionCard>

          {/* Validation Summary */}
          {Object.keys(errors).length > 0 && (
            <Alert severity="error">
              Please fix {Object.keys(errors).length} validation error
              {Object.keys(errors).length > 1 ? 's' : ''} before saving.
            </Alert>
          )}
        </Stack>
      </DialogContent>

      <DialogActions sx={{ p: 2, gap: 1 }}>
        <Button
          onClick={onClose}
          startIcon={<CloseIcon />}
          variant="outlined"
        >
          Cancel
        </Button>
        <Button
          onClick={handleSubmit(onSubmit)}
          startIcon={<SaveIcon />}
          variant="contained"
          disabled={!isDirty && !!workflow}
        >
          {workflow ? 'Save Changes' : 'Create Workflow'}
        </Button>
      </DialogActions>
    </GameDialog>
  );
};

export default WorkflowSettingsDialog;

