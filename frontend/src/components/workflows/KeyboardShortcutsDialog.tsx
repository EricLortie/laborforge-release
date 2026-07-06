import React from 'react'
import KeyboardIcon from '@mui/icons-material/Keyboard'
import {
  Box,
  DialogContent,
  DialogTitle,
  Divider,
  IconButton,
  Stack,
  Typography
} from '@mui/material'
import CloseIcon from '@mui/icons-material/Close'
import { GameChip, GameDialog } from '../game'

/**
 * Keyboard Shortcuts Dialog
 *
 * Displays available keyboard shortcuts for the workflow builder.
 */

interface KeyboardShortcutsDialogProps {
  open: boolean;
  onClose: () => void;
}

interface ShortcutItem {
  keys: string[];
  description: string;
}

interface ShortcutSection {
  title: string;
  shortcuts: ShortcutItem[];
}

// Detect if running on Mac
const isMac = typeof navigator !== 'undefined' && navigator.platform.toUpperCase().indexOf('MAC') >= 0;

// Keyboard shortcut sections
const shortcutSections: ShortcutSection[] = [
  {
    title: 'General',
    shortcuts: [
      { keys: [isMac ? '⌘' : 'Ctrl', 'S'], description: 'Save workflow' },
      { keys: [isMac ? '⌘' : 'Ctrl', 'Z'], description: 'Undo' },
      { keys: [isMac ? '⌘' : 'Ctrl', 'Shift', 'Z'], description: 'Redo' },
      { keys: ['Esc'], description: 'Deselect / Close panel' },
    ],
  },
  {
    title: 'Canvas',
    shortcuts: [
      { keys: ['Delete'], description: 'Delete selected node or edge' },
      { keys: ['Backspace'], description: 'Delete selected node or edge' },
      { keys: ['Shift', 'Click'], description: 'Multi-select nodes' },
      { keys: ['Drag'], description: 'Move node' },
      { keys: ['Scroll'], description: 'Zoom in/out' },
    ],
  },
  {
    title: 'Node Palette',
    shortcuts: [
      { keys: ['Drag'], description: 'Drag node to canvas' },
      { keys: ['Click'], description: 'Open category (when collapsed)' },
    ],
  },
];

/**
 * Keyboard shortcut key chip
 */
const KeyChip: React.FC<{ keyLabel: string }> = ({ keyLabel }) => {
  return (
    <GameChip
      label={keyLabel}
      size="small"
      sx={{
        height: 24,
        minWidth: 28,
        fontSize: '0.75rem',
        fontWeight: 600,
        fontFamily: 'var(--game-font-body), monospace',
        bgcolor: 'var(--game-surface-light)',
        color: 'var(--game-text-primary)',
        border: '1px solid var(--game-border-medium)',
        borderRadius: 'var(--game-radius-sm)',
        '& .MuiChip-label': {
          px: 1,
        },
      }}
    />
  );
};

/**
 * Shortcut row component
 */
const ShortcutRow: React.FC<{ shortcut: ShortcutItem }> = ({ shortcut }) => {
  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        py: 1,
      }}
    >
      <Typography variant="body2" color="text.secondary">
        {shortcut.description}
      </Typography>
      <Stack direction="row" spacing={0.5} alignItems="center">
        {shortcut.keys.map((key, index) => (
          <React.Fragment key={index}>
            {index > 0 && (
              <Typography variant="caption" color="text.disabled" sx={{ px: 0.25 }}>
                +
              </Typography>
            )}
            <KeyChip keyLabel={key} />
          </React.Fragment>
        ))}
      </Stack>
    </Box>
  );
};

/**
 * Keyboard Shortcuts Dialog Component
 */
export const KeyboardShortcutsDialog: React.FC<KeyboardShortcutsDialogProps> = ({
  open,
  onClose,
}) => {
  return (
    <GameDialog compat
      open={open}
      onClose={onClose}
      maxWidth="sm"
      fullWidth
      PaperProps={{
        sx: {
          borderRadius: 'var(--game-radius-lg)',
          background: 'var(--game-surface-medium)',
          backgroundImage: 'none',
          color: 'var(--game-text-primary)',
          border: '1px solid var(--game-border-medium)',
        },
      }}
    >
      <DialogTitle
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          pb: 1,
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <KeyboardIcon color="primary" />
          <Typography variant="h6">Keyboard Shortcuts</Typography>
        </Box>
        <IconButton size="small" onClick={onClose}>
          <CloseIcon />
        </IconButton>
      </DialogTitle>

      <DialogContent dividers>
        <Stack spacing={3}>
          {shortcutSections.map((section, sectionIndex) => (
            <Box key={section.title}>
              <Typography
                variant="subtitle2"
                fontWeight="bold"
                color="primary"
                gutterBottom
              >
                {section.title}
              </Typography>
              <Box
                sx={{
                  bgcolor: 'var(--game-surface-dark)',
                  borderRadius: 'var(--game-radius-sm)',
                  border: '1px solid var(--game-border-subtle)',
                  px: 2,
                  py: 0.5,
                }}
              >
                {section.shortcuts.map((shortcut, index) => (
                  <React.Fragment key={index}>
                    <ShortcutRow shortcut={shortcut} />
                    {index < section.shortcuts.length - 1 && (
                      <Divider sx={{ opacity: 0.5 }} />
                    )}
                  </React.Fragment>
                ))}
              </Box>
            </Box>
          ))}
        </Stack>

        <Box sx={{ mt: 3, textAlign: 'center' }}>
          <Typography variant="caption" color="text.disabled">
            {isMac ? '⌘ = Command key' : 'Ctrl = Control key'}
          </Typography>
        </Box>
      </DialogContent>
    </GameDialog>
  );
};

export default KeyboardShortcutsDialog;
