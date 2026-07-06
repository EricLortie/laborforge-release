import React, { useState } from 'react'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import SaveIcon from '@mui/icons-material/Save'
import UndoIcon from '@mui/icons-material/Undo'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Snackbar,
  Typography
} from '@mui/material'
import axios from 'axios'
import { useEcosystem } from '../../components/EcosystemProvider'
import { useSettings } from '../../contexts/SettingsContext'
import { GameChip, GameTooltip } from '../game'

export default function SettingsSaveBar() {
  const {
    form,
    isDirty,
    isSaving,
    saveError,
    lastSaved,
    setIsSaving,
    setSaveError,
    markAsSaved,
    resetChanges,
    getCustomSaveHandler
  } = useSettings();
  
  const {
    id: ecosystemId,
    system_prompt: ecosystemSystemPrompt,
    refreshEcosystem
  } = useEcosystem();

  const [snackbar, setSnackbar] = useState<{
    open: boolean;
    message: string;
    severity: 'success' | 'error';
  }>({ open: false, message: '', severity: 'success' });

  const handleSave = async () => {
    setIsSaving(true);
    setSaveError(null);
    
    try {
      // Check if there's a custom save handler registered (for tabs like Privacy)
      const customSaveHandler = getCustomSaveHandler();
      
      if (customSaveHandler) {
        // Use the custom save handler
        await customSaveHandler();
        markAsSaved();
        setSnackbar({
          open: true,
          message: 'Settings saved successfully',
          severity: 'success'
        });
      } else {
        // Default: save ecosystem settings
        const updatePayload = {
          system_prompt: ecosystemSystemPrompt,
          settings: {
            ...form,
            system_prompt: ecosystemSystemPrompt
          }
        };

        const response = await axios.put(`/api/admin/ecosystems/${ecosystemId}`, updatePayload);
        
        if (response.status === 200) {
          markAsSaved();
          await refreshEcosystem();
          setSnackbar({
            open: true,
            message: 'Settings saved successfully',
            severity: 'success'
          });
        } else {
          throw new Error('Failed to save settings');
        }
      }
    } catch (error: any) {
      console.error('Error saving settings:', error);
      const errorMessage = error.response?.data?.detail || error.message || 'Failed to save settings';
      setSaveError(errorMessage);
      setSnackbar({
        open: true,
        message: errorMessage,
        severity: 'error'
      });
    } finally {
      setIsSaving(false);
    }
  };

  const handleDiscard = () => {
    if (window.confirm('Discard all unsaved changes? This cannot be undone.')) {
      resetChanges();
      setSnackbar({
        open: true,
        message: 'Changes discarded',
        severity: 'success'
      });
    }
  };

  const formatLastSaved = (date: Date | null) => {
    if (!date) return null;
    const now = new Date();
    const diff = now.getTime() - date.getTime();
    const minutes = Math.floor(diff / 60000);
    
    if (minutes < 1) return 'just now';
    if (minutes < 60) return `${minutes}m ago`;
    
    const hours = Math.floor(minutes / 60);
    if (hours < 24) return `${hours}h ago`;
    
    return date.toLocaleDateString();
  };

  return (
    <>
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          py: 1.5,
          px: 3,
          mb: 2,
          bgcolor: 'background.default',
          borderBottom: 1,
          borderColor: isDirty ? 'warning.main' : 'divider',
          position: 'sticky',
          top: -24, // Offset for parent padding (p: 3 = 24px)
          mx: -3, // Extend to edges (counteract parent padding)
          zIndex: 10,
          boxShadow: 1,
          transition: 'border-color 0.2s ease-in-out'
        }}
      >
        {/* Status Section */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
          {isDirty ? (
            <GameChip
              icon={<WarningIcon />}
              label="Unsaved Changes"
              color="warning"
              size="small"
              variant="filled"
            />
          ) : (
            <GameChip
              icon={<CheckCircleIcon />}
              label="All Saved"
              color="success"
              size="small"
              variant="outlined"
            />
          )}
          
          {lastSaved && !isDirty && (
            <Typography variant="caption" color="text.secondary">
              Last saved {formatLastSaved(lastSaved)}
            </Typography>
          )}
          
          {saveError && (
            <Typography variant="caption" color="error">
              {saveError}
            </Typography>
          )}
        </Box>

        {/* Actions Section */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          {isDirty && (
            <GameTooltip title="Discard all changes">
              <Button
                variant="text"
                color="inherit"
                size="small"
                startIcon={<UndoIcon />}
                onClick={handleDiscard}
                disabled={isSaving}
              >
                Discard
              </Button>
            </GameTooltip>
          )}
          
          <Button
            variant="contained"
            color="primary"
            size="small"
            startIcon={isSaving ? <CircularProgress size={16} color="inherit" /> : <SaveIcon />}
            onClick={handleSave}
            disabled={isSaving || !isDirty}
            sx={{
              // Improve disabled state contrast for accessibility (WCAG AA)
              '&.Mui-disabled': {
                bgcolor: 'action.disabledBackground',
                color: 'text.disabled',
                opacity: 0.7,
              },
            }}
          >
            {isSaving ? 'Saving...' : 'Save Changes'}
          </Button>
        </Box>
      </Box>

      {/* Success/Error Snackbar */}
      <Snackbar
        open={snackbar.open}
        autoHideDuration={4000}
        onClose={() => setSnackbar(prev => ({ ...prev, open: false }))}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
      >
        <Alert
          onClose={() => setSnackbar(prev => ({ ...prev, open: false }))}
          severity={snackbar.severity}
          variant="filled"
          sx={{ width: '100%' }}
        >
          {snackbar.message}
        </Alert>
      </Snackbar>
    </>
  );
}

