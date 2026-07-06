import React from 'react'
import AgentIcon from '@mui/icons-material/SmartToy'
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
  useTheme
} from '@mui/material'
import { AgentListItem } from '../../api/a2a'
import { GameChip } from '../game'
/**
 * MentionAutocomplete Component
 * 
 * Displays @mention autocomplete suggestions for agent tagging.
 */

export interface MentionAutocompleteProps {
  /** Whether autocomplete is open */
  open: boolean;
  /** Agent suggestions */
  suggestions: AgentListItem[];
  /** Currently selected index */
  selectedIndex: number;
  /** Search query */
  query: string;
  /** Whether agents are being loaded */
  isLoading?: boolean;
  /** Callback when agent is selected */
  onSelect: (agent: AgentListItem) => void;
  /** Position for the popover (relative to textarea) */
  position?: { top: number; left: number };
}

export const MentionAutocomplete: React.FC<MentionAutocompleteProps> = ({
  open,
  suggestions,
  selectedIndex,
  query,
  isLoading = false,
  onSelect,
  position = { top: 0, left: 0 },
}) => {
  const theme = useTheme();

  if (!open) {
    return null;
  }
  
  // Show loading state
  const showLoading = isLoading && suggestions.length === 0;
  // Show empty state when no query yet
  const showEmpty = !isLoading && suggestions.length === 0 && !query;
  // Show no results when query exists but no matches
  const showNoResults = !isLoading && suggestions.length === 0 && query;

  return (
    <Paper
      elevation={8}
      sx={{
        position: 'absolute',
        top: position.top,
        left: position.left,
        zIndex: theme.zIndex.modal + 1,
        minWidth: 300,
        maxWidth: 400,
        maxHeight: 300,
        overflow: 'auto',
        borderRadius: 'var(--game-radius-md)',
        background: 'var(--game-surface-medium)',
        border: '1px solid var(--game-border-medium)',
        backdropFilter: 'blur(var(--game-blur-medium))',
      }}
    >
      {/* Header */}
      <Box
        sx={{
          p: 1.5,
          borderBottom: '1px solid var(--game-border-subtle)',
          bgcolor: 'var(--game-surface-dark)',
        }}
      >
        <Typography variant="caption" color="text.secondary">
          {query ? `Agents matching "${query}"` : 'Type to search agents'}
        </Typography>
      </Box>

      {/* Loading State */}
      {showLoading && (
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'center', p: 3 }}>
          <CircularProgress size={24} />
          <Typography variant="body2" color="text.secondary" sx={{ ml: 2 }}>
            Searching agents...
          </Typography>
        </Box>
      )}

      {/* Empty State */}
      {showEmpty && (
        <Box sx={{ p: 3, textAlign: 'center' }}>
          <AgentIcon sx={{ fontSize: 40, color: 'text.disabled', mb: 1 }} />
          <Typography variant="body2" color="text.secondary">
            Start typing to search for agents
          </Typography>
        </Box>
      )}

      {/* No Results */}
      {showNoResults && (
        <Box sx={{ p: 3, textAlign: 'center' }}>
          <Typography variant="body2" color="text.secondary">
            No agents found matching "{query}"
          </Typography>
        </Box>
      )}

      {/* Agent List */}
      {!showLoading && !showEmpty && !showNoResults && (
        <List dense sx={{ p: 0 }} role="listbox" id="mention-listbox" aria-label="Agent mentions">
        {suggestions.map((agent, index) => (
          <ListItem
            key={agent.id}
            disablePadding
            role="presentation"
          >
            <ListItemButton
              onClick={() => onSelect(agent)}
              selected={index === selectedIndex}
              id={`mention-opt-${index}`}
              role="option"
              aria-selected={index === selectedIndex}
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
                <AgentIcon
                  fontSize="small"
                  color={index === selectedIndex ? 'primary' : 'action'}
                />
              </ListItemIcon>
              <ListItemText
                primary={
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                    <Typography variant="body2" fontWeight={600}>
                      @{agent.id}
                    </Typography>
                    {agent.name && agent.name !== agent.id && (
                      <Typography variant="caption" color="text.secondary">
                        ({agent.name})
                      </Typography>
                    )}
                  </Box>
                }
                secondary={
                  <Box>
                    {agent.description && (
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
                        {agent.description}
                      </Typography>
                    )}
                    {agent.capabilities.length > 0 && (
                      <Box sx={{ display: 'flex', gap: 0.5, mt: 0.5, flexWrap: 'wrap' }}>
                        {agent.capabilities.slice(0, 3).map((cap) => (
                          <GameChip
                            key={cap}
                            label={cap}
                            size="small"
                            sx={{
                              height: 18,
                              fontSize: '0.65rem',
                              '& .MuiChip-label': {
                                px: 0.75,
                              },
                            }}
                          />
                        ))}
                        {agent.capabilities.length > 3 && (
                          <GameChip
                            label={`+${agent.capabilities.length - 3}`}
                            size="small"
                            sx={{
                              height: 18,
                              fontSize: '0.65rem',
                              '& .MuiChip-label': {
                                px: 0.75,
                              },
                            }}
                          />
                        )}
                      </Box>
                    )}
                  </Box>
                }
              />
            </ListItemButton>
          </ListItem>
        ))}
        </List>
      )}

      {/* Footer hint */}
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
  );
};

export default MentionAutocomplete;

