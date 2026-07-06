import React from 'react'
import SkillIcon from '@mui/icons-material/AutoFixHigh'
import ToolIcon from '@mui/icons-material/Build'
import HelpIcon from '@mui/icons-material/HelpOutline'
import MemoryIcon from '@mui/icons-material/Memory'
import WorkflowIcon from '@mui/icons-material/Schema'
import ControlIcon from '@mui/icons-material/TerminalRounded'
import {
  Box,
  CircularProgress,
  List,
  ListItem,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  Paper,
  Typography,
  useTheme,
} from '@mui/material'
import { CommandCatalogItem, CommandKind } from '../../api/chatCommands'
import { GameChip } from '../game'

/**
 * SlashCommandAutocomplete
 *
 * Popover for the `/` slash-command palette in GameChatInput.
 * Mirrors MentionAutocomplete in layout, theming, and keyboard semantics.
 */

export interface SlashCommandAutocompleteProps {
  open: boolean
  suggestions: CommandCatalogItem[]
  selectedIndex: number
  query: string
  isLoading?: boolean
  onSelect: (item: CommandCatalogItem) => void
  position?: { top: number; left: number }
}

const KIND_ICON: Record<CommandKind, React.ComponentType<any>> = {
  skill: SkillIcon,
  workflow: WorkflowIcon,
  tool: ToolIcon,
  memory: MemoryIcon,
  control: ControlIcon,
}

const KIND_LABEL: Record<CommandKind, string> = {
  skill: 'Skill',
  workflow: 'Workflow',
  tool: 'Tool',
  memory: 'Memory',
  control: 'Control',
}

export const SlashCommandAutocomplete: React.FC<SlashCommandAutocompleteProps> = ({
  open,
  suggestions,
  selectedIndex,
  query,
  isLoading = false,
  onSelect,
  position = { top: 0, left: 0 },
}) => {
  const theme = useTheme()
  if (!open) return null

  const showLoading = isLoading && suggestions.length === 0
  const showEmpty = !isLoading && suggestions.length === 0 && !query
  const showNoResults = !isLoading && suggestions.length === 0 && !!query

  return (
    <Paper
      elevation={8}
      sx={{
        position: 'absolute',
        top: position.top,
        left: position.left,
        zIndex: theme.zIndex.modal + 1,
        minWidth: 340,
        maxWidth: 460,
        maxHeight: 340,
        overflow: 'auto',
        borderRadius: 'var(--game-radius-md)',
        background: 'var(--game-surface-medium)',
        border: '1px solid var(--game-border-medium)',
        backdropFilter: 'blur(var(--game-blur-medium))',
      }}
    >
      <Box
        sx={{
          p: 1.5,
          borderBottom: '1px solid var(--game-border-subtle)',
          bgcolor: 'var(--game-surface-dark)',
        }}
      >
        <Typography variant="caption" color="text.secondary">
          {query ? `Commands matching "${query}"` : 'Slash commands — type to filter'}
        </Typography>
      </Box>

      {showLoading && (
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'center', p: 3 }}>
          <CircularProgress size={22} />
          <Typography variant="body2" color="text.secondary" sx={{ ml: 2 }}>
            Loading commands…
          </Typography>
        </Box>
      )}

      {showEmpty && (
        <Box sx={{ p: 3, textAlign: 'center' }}>
          <HelpIcon sx={{ fontSize: 38, color: 'text.disabled', mb: 1 }} />
          <Typography variant="body2" color="text.secondary">
            Start typing to filter, or pick a built-in command below.
          </Typography>
        </Box>
      )}

      {showNoResults && (
        <Box sx={{ p: 3, textAlign: 'center' }}>
          <Typography variant="body2" color="text.secondary">
            No commands found matching "{query}"
          </Typography>
        </Box>
      )}

      {!showLoading && !showEmpty && !showNoResults && (
        <List dense sx={{ p: 0 }} role="listbox" id="slash-listbox" aria-label="Slash commands">
          {suggestions.map((item, index) => {
            const Icon = KIND_ICON[item.kind] ?? ControlIcon
            const isSelected = index === selectedIndex
            return (
              <ListItem key={`${item.kind}:${item.ref}`} disablePadding role="presentation">
                <ListItemButton
                  onClick={() => onSelect(item)}
                  selected={isSelected}
                  id={`slash-opt-${index}`}
                  role="option"
                  aria-selected={isSelected}
                  sx={{
                    '&.Mui-selected': {
                      bgcolor: 'var(--game-primary-glow)',
                      borderLeft: '2px solid var(--game-primary)',
                    },
                    '&.Mui-selected:hover': {
                      bgcolor: 'var(--game-primary-glow)',
                      filter: 'brightness(1.15)',
                    },
                  }}
                >
                  <ListItemIcon sx={{ minWidth: 36 }}>
                    <Icon fontSize="small" color={isSelected ? 'primary' : 'action'} />
                  </ListItemIcon>
                  <ListItemText
                    primary={
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                        <Typography variant="body2" fontWeight={600}>
                          /{item.ref}
                        </Typography>
                        <GameChip
                          label={KIND_LABEL[item.kind]}
                          size="small"
                          sx={{
                            height: 18,
                            fontSize: '0.65rem',
                            '& .MuiChip-label': { px: 0.75 },
                          }}
                        />
                        {item.name && item.name.toLowerCase() !== item.ref.toLowerCase() && (
                          <Typography variant="caption" color="text.secondary">
                            ({item.name})
                          </Typography>
                        )}
                      </Box>
                    }
                    secondary={
                      item.description ? (
                        <Typography
                          variant="caption"
                          color="text.secondary"
                          sx={{
                            display: '-webkit-box',
                            WebkitLineClamp: 2,
                            WebkitBoxOrient: 'vertical',
                            overflow: 'hidden',
                          }}
                        >
                          {item.description}
                        </Typography>
                      ) : null
                    }
                  />
                </ListItemButton>
              </ListItem>
            )
          })}
        </List>
      )}

      <Box
        sx={{
          p: 1,
          borderTop: '1px solid var(--game-border-subtle)',
          bgcolor: 'var(--game-surface-dark)',
        }}
      >
        <Typography variant="caption" color="text.secondary">
          ↑↓ to navigate • Enter to select • Esc to close
        </Typography>
      </Box>
    </Paper>
  )
}

export default SlashCommandAutocomplete
