import React, { useRef, useState } from 'react'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import ContentCopyIcon from '@mui/icons-material/ContentCopy'
import DeleteIcon from '@mui/icons-material/Delete'
import DownloadIcon from '@mui/icons-material/Download'
import FolderOpenIcon from '@mui/icons-material/FolderOpen'
import ForkRightIcon from '@mui/icons-material/ForkRight'
import HelpOutlineIcon from '@mui/icons-material/HelpOutline'
import KeyboardIcon from '@mui/icons-material/Keyboard'
import LockIcon from '@mui/icons-material/Lock'
import RedoIcon from '@mui/icons-material/Redo'
import SaveIcon from '@mui/icons-material/Save'
import SettingsIcon from '@mui/icons-material/Settings'
import UndoIcon from '@mui/icons-material/Undo'
import UploadIcon from '@mui/icons-material/Upload'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Box,
  Button,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  Divider,
  IconButton,
  ListItemIcon,
  ListItemText,
  MenuItem,
  alpha
} from '@mui/material'
import { useToast } from '../ToastContext'
import { useCreateWorkflow, useDeleteWorkflow, useUpdateWorkflow, useValidateWorkflow } from '../../hooks/useWorkflowsAPI'
import { useHistoryState, useWorkflowStore } from '../../stores/workflowStore'
import type { LangGraphWorkflow } from '../../types/workflows'
import { KeyboardShortcutsDialog } from './KeyboardShortcutsDialog'
import { WorkflowSettingsDialog } from './WorkflowSettingsDialog'
import { GameChip, GameDialog, GameMenu, GameTooltip } from '../game'
/**
 * Workflow Toolbar Component
 * 
 * Top toolbar for workflow actions:
 * - Save/Load workflow
 * - Validate workflow
 * - Export/Import JSON
 * - Workflow settings
 * - Help documentation
 * - Keyboard shortcuts
 * 
 * Professional toolbar with all essential actions.
 */

interface WorkflowToolbarProps {
  workflowId?: number;
  ecosystemId: number;
  onWorkflowChange?: (workflow: LangGraphWorkflow) => void;
}

/**
 * Workflow Toolbar Component
 */
export const WorkflowToolbar: React.FC<WorkflowToolbarProps> = ({
  workflowId,
  ecosystemId,
  onWorkflowChange,
}) => {
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [menuAnchor, setMenuAnchor] = useState<null | HTMLElement>(null);
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const { showToast } = useToast();

  // Zustand store
  const currentWorkflow = useWorkflowStore((state) => state.currentWorkflow);
  const nodes = useWorkflowStore((state) => state.nodes);
  const edges = useWorkflowStore((state) => state.edges);
  const updateWorkflowMetadata = useWorkflowStore((state) => state.updateWorkflowMetadata);
  const setWorkflow = useWorkflowStore((state) => state.setWorkflow);
  const undo = useWorkflowStore((state) => state.undo);
  const redo = useWorkflowStore((state) => state.redo);
  const { canUndo, canRedo } = useHistoryState();

  // API mutations
  const createWorkflow = useCreateWorkflow(ecosystemId);
  const updateWorkflow = useUpdateWorkflow(workflowId || 0, ecosystemId);
  const validateWorkflow = useValidateWorkflow(workflowId || 0);
  const deleteWorkflow = useDeleteWorkflow(ecosystemId);

  // Check if workflow has unsaved changes
  const hasUnsavedChanges = React.useMemo(() => {
    if (!currentWorkflow) return false;
    
    // Compare current nodes/edges with saved workflow
    const currentDef = { nodes, edges };
    const savedDef = currentWorkflow.reactflow_definition;
    
    return JSON.stringify(currentDef) !== JSON.stringify(savedDef);
  }, [currentWorkflow, nodes, edges]);

  /**
   * Handle save workflow
   */
  const handleSave = async () => {
    if (!currentWorkflow) {
      // New workflow - open settings dialog
      setSettingsOpen(true);
      return;
    }

    // Update existing workflow
    try {
      const updated = await updateWorkflow.mutateAsync({
        reactflow_definition: { nodes, edges },
        version: currentWorkflow.version,
      });
      
      setWorkflow(updated);
      onWorkflowChange?.(updated);
    } catch (error) {
      console.error('Failed to save workflow:', error);
    }
  };

  /**
   * Handle save settings (from dialog)
   */
  const handleSaveSettings = async (settings: any) => {
    if (currentWorkflow) {
      // Update existing workflow metadata
      try {
        const updated = await updateWorkflow.mutateAsync({
          ...settings,
          reactflow_definition: { nodes, edges },
          version: currentWorkflow.version,
        });
        
        setWorkflow(updated);
        onWorkflowChange?.(updated);
      } catch (error) {
        console.error('Failed to update workflow:', error);
      }
    } else {
      // Create new workflow
      try {
        const created = await createWorkflow.mutateAsync({
          ...settings,
          reactflow_definition: { nodes, edges },
        });
        
        setWorkflow(created);
        onWorkflowChange?.(created);
      } catch (error) {
        console.error('Failed to create workflow:', error);
      }
    }
  };

  /**
   * Handle validate workflow
   */
  const handleValidate = async () => {
    if (!workflowId) {
      showToast('Please save the workflow before validating', 'warning');
      return;
    }

    try {
      const result = await validateWorkflow.mutateAsync();

      if (result.valid) {
        showToast('Workflow is valid!', 'success');
      } else {
        showToast(`Workflow has ${result.errors.length} validation error${result.errors.length > 1 ? 's' : ''}`, 'error');
      }
    } catch (error) {
      console.error('Validation failed:', error);
      showToast('Validation failed', 'error');
    }
  };

  /**
   * Handle export workflow
   */
  const handleExport = () => {
    if (!currentWorkflow) {
      showToast('No workflow to export', 'warning');
      return;
    }

    const data = {
      ...currentWorkflow,
      reactflow_definition: { nodes, edges },
    };

    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${currentWorkflow.slug}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  /**
   * Handle import workflow
   */
  const handleImport = () => {
    fileInputRef.current?.click();
  };

  const handleFileChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (e) => {
      try {
        const data = JSON.parse(e.target?.result as string);
        
        // Load workflow data into store
        setWorkflow({
          ...data,
          id: 0, // New workflow
          ecosystem_id: ecosystemId,
        });
      } catch (error) {
        console.error('Failed to import workflow:', error);
        showToast('Invalid workflow file', 'error');
      }
    };
    reader.readAsText(file);

    // Reset input
    event.target.value = '';
  };

  /**
   * Handle duplicate workflow
   */
  const handleDuplicate = async () => {
    if (!currentWorkflow) return;

    try {
      const duplicated = await createWorkflow.mutateAsync({
        name: `${currentWorkflow.name} (Copy)`,
        slug: `${currentWorkflow.slug}-copy-${Date.now()}`,
        description: currentWorkflow.description,
        reactflow_definition: { nodes, edges },
        is_active: false,
        schedule_cron: currentWorkflow.schedule_cron,
        timeout_seconds: currentWorkflow.timeout_seconds,
        max_retries: currentWorkflow.max_retries,
      });

      setWorkflow(duplicated);
      onWorkflowChange?.(duplicated);
    } catch (error) {
      console.error('Failed to duplicate workflow:', error);
    }
  };

  /**
   * Handle delete workflow - opens confirmation dialog
   */
  const handleDeleteClick = () => {
    if (!currentWorkflow) return;
    setDeleteDialogOpen(true);
  };

  /**
   * Confirm delete workflow
   */
  const handleDeleteConfirm = async () => {
    if (!currentWorkflow) return;

    try {
      await deleteWorkflow.mutateAsync(currentWorkflow.id);
      setWorkflow(null);
      onWorkflowChange?.(null as any);
      showToast('Workflow deleted', 'success');
    } catch (error) {
      console.error('Failed to delete workflow:', error);
      showToast('Failed to delete workflow', 'error');
    } finally {
      setDeleteDialogOpen(false);
    }
  };

  /**
   * Handle menu open
   */
  const handleMenuOpen = (event: React.MouseEvent<HTMLElement>) => {
    setMenuAnchor(event.currentTarget);
  };

  const handleMenuClose = () => {
    setMenuAnchor(null);
  };

  const isSaving = createWorkflow.isPending || updateWorkflow.isPending;
  const isValidating = validateWorkflow.isPending;
  const isSystemWorkflow = currentWorkflow?.is_system ?? false;

  return (
    <>
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          px: 2,
          py: 1.5,
          borderBottom: 1,
          borderColor: 'divider',
          bgcolor: 'background.paper',
          boxShadow: 1,
        }}
      >
        {/* Left: Workflow Info */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
          <Box>
            {currentWorkflow ? (
              <>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <GameTooltip title="Workflow Name">
                    <span style={{ fontSize: '1.1rem', fontWeight: 'bold' }}>
                      {currentWorkflow.name}
                    </span>
                  </GameTooltip>
                  {hasUnsavedChanges && (
                    <GameChip
                      label="Unsaved"
                      size="small"
                      sx={{
                        height: 20,
                        fontSize: '0.7rem',
                        bgcolor: alpha('#ff9800', 0.1),
                        color: '#ff9800',
                      }}
                    />
                  )}
                  {!currentWorkflow.is_active && (
                    <GameChip
                      label="Inactive"
                      size="small"
                      sx={{
                        height: 20,
                        fontSize: '0.7rem',
                        bgcolor: alpha('#9e9e9e', 0.1),
                        color: '#9e9e9e',
                      }}
                    />
                  )}
                  {isSystemWorkflow && (
                    <GameTooltip title="Platform Workflow - Read Only (Fork to Edit)" arrow>
                      <GameChip
                        icon={<LockIcon sx={{ fontSize: '0.875rem' }} />}
                        label="Platform"
                        size="small"
                        color="warning"
                        variant="outlined"
                        sx={{
                          height: 20,
                          fontSize: '0.7rem',
                          fontWeight: 600,
                        }}
                      />
                    </GameTooltip>
                  )}
                </Box>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mt: 0.5 }}>
                  <GameChip
                    label={`${nodes.length} nodes`}
                    size="small"
                    sx={{ height: 18, fontSize: '0.65rem' }}
                  />
                  <GameChip
                    label={`${edges.length} connections`}
                    size="small"
                    sx={{ height: 18, fontSize: '0.65rem' }}
                  />
                </Box>
              </>
            ) : (
              <Box>
                <span style={{ fontSize: '1.1rem', fontWeight: 'bold' }}>
                  New Workflow
                </span>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mt: 0.5 }}>
                  <GameChip
                    label={`${nodes.length} nodes`}
                    size="small"
                    sx={{ height: 18, fontSize: '0.65rem' }}
                  />
                </Box>
              </Box>
            )}
          </Box>
        </Box>

        {/* Right: Actions */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          {/* Fork Button (for system workflows) */}
          {isSystemWorkflow && (
            <GameTooltip title="Fork this workflow to create an editable copy" arrow>
              <Button
                variant="outlined"
                size="small"
                startIcon={<ForkRightIcon />}
                onClick={handleDuplicate}
                color="warning"
              >
                Fork
              </Button>
            </GameTooltip>
          )}

          {/* Undo */}
          <GameTooltip title="Undo (Ctrl+Z)" arrow>
            <span>
              <IconButton
                size="small"
                onClick={undo}
                disabled={!canUndo}
              >
                <UndoIcon />
              </IconButton>
            </span>
          </GameTooltip>

          {/* Redo */}
          <GameTooltip title="Redo (Ctrl+Shift+Z)" arrow>
            <span>
              <IconButton
                size="small"
                onClick={redo}
                disabled={!canRedo}
              >
                <RedoIcon />
              </IconButton>
            </span>
          </GameTooltip>

          <Divider orientation="vertical" flexItem />

          {/* Save */}
          <GameTooltip
            title={
              isSystemWorkflow
                ? 'System workflows cannot be saved directly - Fork to edit'
                : (currentWorkflow ? 'Save Changes' : 'Save Workflow')
            }
            arrow
          >
            <span>
              <Button
                variant="contained"
                size="small"
                startIcon={isSaving ? <CircularProgress size={16} /> : <SaveIcon />}
                onClick={handleSave}
                disabled={isSystemWorkflow || isSaving || (!hasUnsavedChanges && !!currentWorkflow)}
              >
                Save
              </Button>
            </span>
          </GameTooltip>

          {/* Validate */}
          {currentWorkflow && (
            <GameTooltip title="Validate Workflow">
              <IconButton
                size="small"
                onClick={handleValidate}
                disabled={isValidating}
              >
                {isValidating ? <CircularProgress size={20} /> : <CheckCircleIcon />}
              </IconButton>
            </GameTooltip>
          )}

          <Divider orientation="vertical" flexItem />

          {/* Export */}
          <GameTooltip title="Export JSON">
            <IconButton size="small" onClick={handleExport} disabled={!currentWorkflow}>
              <DownloadIcon />
            </IconButton>
          </GameTooltip>

          {/* Import */}
          <GameTooltip title="Import JSON">
            <IconButton size="small" onClick={handleImport}>
              <UploadIcon />
            </IconButton>
          </GameTooltip>

          <Divider orientation="vertical" flexItem />

          {/* Settings */}
          <GameTooltip title="Workflow Settings">
            <IconButton size="small" onClick={() => setSettingsOpen(true)}>
              <SettingsIcon />
            </IconButton>
          </GameTooltip>

          {/* More Menu */}
          <GameTooltip title="More Actions">
            <IconButton size="small" onClick={handleMenuOpen}>
              <HelpOutlineIcon />
            </IconButton>
          </GameTooltip>
        </Box>
      </Box>

      {/* Settings Dialog */}
      <WorkflowSettingsDialog
        open={settingsOpen}
        workflow={currentWorkflow}
        onClose={() => setSettingsOpen(false)}
        onSave={handleSaveSettings}
      />

      {/* More Menu */}
      <GameMenu
        anchorEl={menuAnchor}
        open={Boolean(menuAnchor)}
        onClose={handleMenuClose}
      >
        <MenuItem onClick={() => { handleDuplicate(); handleMenuClose(); }} disabled={!currentWorkflow}>
          <ListItemIcon>
            <ContentCopyIcon fontSize="small" />
          </ListItemIcon>
          <ListItemText>Duplicate Workflow</ListItemText>
        </MenuItem>
        <MenuItem onClick={() => { handleDeleteClick(); handleMenuClose(); }} disabled={!currentWorkflow}>
          <ListItemIcon>
            <DeleteIcon fontSize="small" color="error" />
          </ListItemIcon>
          <ListItemText>Delete Workflow</ListItemText>
        </MenuItem>
        <Divider />
        <MenuItem onClick={() => { setShortcutsOpen(true); handleMenuClose(); }}>
          <ListItemIcon>
            <KeyboardIcon fontSize="small" />
          </ListItemIcon>
          <ListItemText>Keyboard Shortcuts</ListItemText>
        </MenuItem>
        <MenuItem
          onClick={() => {
            window.open('/docs/workflows', '_blank');
            handleMenuClose();
          }}
        >
          <ListItemIcon>
            <HelpOutlineIcon fontSize="small" />
          </ListItemIcon>
          <ListItemText>Help Documentation</ListItemText>
        </MenuItem>
      </GameMenu>

      {/* Keyboard Shortcuts Dialog */}
      <KeyboardShortcutsDialog
        open={shortcutsOpen}
        onClose={() => setShortcutsOpen(false)}
      />

      {/* Delete Confirmation Dialog */}
      <GameDialog compat
        open={deleteDialogOpen}
        onClose={() => setDeleteDialogOpen(false)}
        maxWidth="xs"
        fullWidth
      >
        <DialogTitle sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <WarningIcon color="warning" />
          Delete Workflow
        </DialogTitle>
        <DialogContent>
          <DialogContentText>
            Are you sure you want to delete <strong>"{currentWorkflow?.name}"</strong>?
            This action cannot be undone.
          </DialogContentText>
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2 }}>
          <Button onClick={() => setDeleteDialogOpen(false)} variant="outlined">
            Cancel
          </Button>
          <Button
            onClick={handleDeleteConfirm}
            variant="contained"
            color="error"
            startIcon={<DeleteIcon />}
          >
            Delete
          </Button>
        </DialogActions>
      </GameDialog>

      {/* Hidden File Input */}
      <input
        ref={fileInputRef}
        type="file"
        accept="application/json"
        style={{ display: 'none' }}
        onChange={handleFileChange}
      />
    </>
  );
};

export default WorkflowToolbar;

