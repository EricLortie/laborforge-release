import React, { useState } from 'react'
import RestoreIcon from '@mui/icons-material/Restore'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  TextField,
  Typography
} from '@mui/material'
import { formatDistanceToNow } from 'date-fns'
import { useRollbackWorkflow } from '../../../hooks/useWorkflowsAPI'
import type { WorkflowVersion } from '../../../types/workflows'
import { useEcosystem } from '../../EcosystemProvider'
import { GameChip, GameDialog } from '../../game'
/**
 * Rollback Dialog Component
 *
 * Confirmation dialog for rolling back a workflow to a previous version.
 */

interface RollbackDialogProps {
  open: boolean;
  workflowId: number;
  version: WorkflowVersion | null;
  onClose: () => void;
  onSuccess: () => void;
}

export function RollbackDialog({
  open,
  workflowId,
  version,
  onClose,
  onSuccess,
}: RollbackDialogProps) {
  const { id: ecosystemId } = useEcosystem();

  const [reason, setReason] = useState('');
  const [error, setError] = useState<string | null>(null);

  const rollbackMutation = useRollbackWorkflow(workflowId, ecosystemId);

  // Reset form when dialog opens
  React.useEffect(() => {
    if (open) {
      setReason('');
      setError(null);
    }
  }, [open]);

  const handleSubmit = async () => {
    if (!version) return;

    setError(null);

    try {
      await rollbackMutation.mutateAsync({
        target_version: version.version_number,
        reason: reason.trim() || undefined,
      });
      onSuccess();
    } catch (err) {
      setError((err as Error).message || 'Failed to rollback workflow');
    }
  };

  if (!version) return null;

  return (
    <GameDialog compat open={open} onClose={onClose} maxWidth="sm" fullWidth>
      <DialogTitle sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
        <RestoreIcon color="warning" />
        Rollback Workflow
      </DialogTitle>

      <DialogContent>
        {/* Warning */}
        <Alert severity="warning" sx={{ mb: 3 }} icon={<WarningIcon />}>
          <Typography variant="body2">
            Rolling back will restore the workflow to version {version.version_number}. This action
            creates a new version with the restored configuration.
          </Typography>
        </Alert>

        {/* Version info */}
        <Box
          sx={{
            bgcolor: 'action.hover',
            borderRadius: 1,
            p: 2,
            mb: 3,
          }}
        >
          <Typography variant="subtitle2" gutterBottom>
            Restoring to Version {version.version_number}
          </Typography>
          <Box sx={{ display: 'flex', gap: 0.5, mb: 1, flexWrap: 'wrap' }}>
            <GameChip
              label={formatDistanceToNow(new Date(version.created_at), { addSuffix: true })}
              size="small"
              variant="outlined"
            />
            {version.is_deployed && version.deployed_workspace && (
              <GameChip label={`Deployed: ${version.deployed_workspace}`} size="small" color="primary" />
            )}
          </Box>
          {version.change_summary && (
            <Typography variant="body2" color="text.secondary">
              {version.change_summary}
            </Typography>
          )}
        </Box>

        {/* Reason input */}
        <TextField
          label="Reason for Rollback"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          fullWidth
          multiline
          rows={3}
          placeholder="Optional: Explain why you're rolling back..."
          helperText="This will be recorded in the version history"
        />

        {error && (
          <Alert severity="error" sx={{ mt: 2 }}>
            {error}
          </Alert>
        )}
      </DialogContent>

      <DialogActions sx={{ px: 3, pb: 2 }}>
        <Button onClick={onClose} disabled={rollbackMutation.isPending}>
          Cancel
        </Button>
        <Button
          variant="contained"
          color="warning"
          onClick={handleSubmit}
          disabled={rollbackMutation.isPending}
          startIcon={
            rollbackMutation.isPending ? (
              <CircularProgress size={16} color="inherit" />
            ) : (
              <RestoreIcon />
            )
          }
        >
          {rollbackMutation.isPending ? 'Rolling Back...' : 'Rollback'}
        </Button>
      </DialogActions>
    </GameDialog>
  );
}

export default RollbackDialog;
