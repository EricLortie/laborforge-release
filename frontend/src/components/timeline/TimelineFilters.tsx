import React, { useMemo, useState } from 'react'
import CheckBoxIcon from '@mui/icons-material/CheckBox'
import CheckBoxOutlineBlankIcon from '@mui/icons-material/CheckBoxOutlineBlank'
import DateRangeIcon from '@mui/icons-material/DateRange'
import DoneAllIcon from '@mui/icons-material/DoneAll'
import FilterAltOffIcon from '@mui/icons-material/FilterAltOff'
import FilterListIcon from '@mui/icons-material/FilterList'
import PeopleAltIcon from '@mui/icons-material/PeopleAlt'
import PersonIcon from '@mui/icons-material/Person'
import RefreshIcon from '@mui/icons-material/Refresh'
import SearchIcon from '@mui/icons-material/Search'
import {
  Avatar,
  Badge,
  Box,
  Button,
  Checkbox,
  Divider,
  FormControl,
  FormControlLabel,
  IconButton,
  InputAdornment,
  InputLabel,
  List,
  ListItem,
  ListItemAvatar,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  MenuItem,
  OutlinedInput,
  Popover,
  Select,
  Switch,
  TextField,
  Typography,
  alpha
} from '@mui/material'
import { AdapterDateFns } from '@mui/x-date-pickers/AdapterDateFns'
import { DateTimePicker } from '@mui/x-date-pickers/DateTimePicker'
import { LocalizationProvider } from '@mui/x-date-pickers/LocalizationProvider'
import { GameChip, GameTooltip } from '../game'
/**
 * Timeline Filter Controls
 * 
 * Provides filtering options for the timeline view including:
 * - Category toggles
 * - Time range selection
 * - Agent filter (for ecosystem view)
 * - Search/filter by event type
 */

// Category colors for chips - ensure good contrast in both themes
// NOTE: Red (#f44336) is RESERVED for errors/failures - not used for categories
const CATEGORY_COLORS: Record<string, string> = {
  conversation: '#2196f3', // Blue
  task: '#9c27b0',         // Purple
  tool: '#ff9800',         // Orange
  memory: '#4caf50',       // Green
  action: '#3f51b5',       // Indigo (NOT red - red is reserved for errors)
  workflow: '#00bcd4',     // Cyan
  state: '#78909c',        // Blue Grey (lighter for dark theme contrast)
  system: '#8d6e63',       // Brown (lighter for dark theme contrast)
  model: '#546e7a',        // Blue Grey (models/catalog/snapshots)
  social: '#00897b',       // Teal (NOT pink - too close to red)
  document: '#607d8b',     // Blue Grey
  content: '#795548',      // Brown
  summary: '#9c27b0',      // Purple
  notification: '#ff5722', // Deep Orange
  avatar: '#e91e63',       // Pink
  vector: '#26c6da',       // Cyan (lighter than workflow)
  file: '#9e9e9e',         // Grey
};

// All available categories
export const ALL_TIMELINE_CATEGORIES = [
  'conversation',
  'task',
  'tool',
  'memory',
  'action',
  'workflow',
  'state',
  'system',
  'model',
  'social',
  'document',
  'content',
  'summary',
  'notification',
  'avatar',
  'vector',
  'file',
];

export interface TimelineFiltersProps {
  categories: string[];
  onCategoriesChange: (categories: string[]) => void;
  startTime?: Date | null;
  endTime?: Date | null;
  onStartTimeChange: (date: Date | null) => void;
  onEndTimeChange: (date: Date | null) => void;
  agents?: { id: number; name: string; display_name?: string }[];
  selectedAgentIds?: number[];
  onAgentsChange?: (agentIds: number[]) => void;
  showChildren: boolean;
  onShowChildrenChange: (show: boolean) => void;
  spacing: 'compact' | 'normal' | 'spacious';
  onSpacingChange: (spacing: 'compact' | 'normal' | 'spacious') => void;
  onRefresh: () => void;
  isLoading?: boolean;
}

export const TimelineFilters: React.FC<TimelineFiltersProps> = ({
  categories,
  onCategoriesChange,
  startTime,
  endTime,
  onStartTimeChange,
  onEndTimeChange,
  agents,
  selectedAgentIds,
  onAgentsChange,
  showChildren,
  onShowChildrenChange,
  spacing,
  onSpacingChange,
  onRefresh,
  isLoading,
}) => {
  const [anchorEl, setAnchorEl] = React.useState<HTMLButtonElement | null>(null);
  const [dateAnchorEl, setDateAnchorEl] = React.useState<HTMLButtonElement | null>(null);
  const [agentAnchorEl, setAgentAnchorEl] = React.useState<HTMLButtonElement | null>(null);
  const [agentSearchQuery, setAgentSearchQuery] = useState('');
  const allSelected = categories.length === ALL_TIMELINE_CATEGORIES.length;

  // Filter agents by search query
  const filteredAgents = useMemo(() => {
    if (!agents) return [];
    if (!agentSearchQuery.trim()) return agents;
    const query = agentSearchQuery.toLowerCase();
    return agents.filter(
      (a) =>
        a.name.toLowerCase().includes(query) ||
        (a.display_name && a.display_name.toLowerCase().includes(query))
    );
  }, [agents, agentSearchQuery]);

  const handleAgentToggle = (agentId: number) => {
    if (!onAgentsChange || !selectedAgentIds) return;
    if (selectedAgentIds.includes(agentId)) {
      onAgentsChange(selectedAgentIds.filter((id) => id !== agentId));
    } else {
      onAgentsChange([...selectedAgentIds, agentId]);
    }
  };

  const handleSelectAllAgents = () => {
    if (!onAgentsChange || !agents) return;
    onAgentsChange(agents.map((a) => a.id));
  };

  const handleClearAllAgents = () => {
    if (!onAgentsChange) return;
    onAgentsChange([]);
  };

  const openAgentSelector = Boolean(agentAnchorEl);

  const handleCategoryToggle = (category: string) => {
    if (categories.includes(category)) {
      onCategoriesChange(categories.filter(c => c !== category));
    } else {
      onCategoriesChange([...categories, category]);
    }
  };

  const handleSelectAll = () => {
    onCategoriesChange([...ALL_TIMELINE_CATEGORIES]);
  };

  const handleClearAll = () => {
    onCategoriesChange([]);
  };

  const openFilters = Boolean(anchorEl);
  const openDatePicker = Boolean(dateAnchorEl);

  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: 1,
        p: 1,
        bgcolor: 'background.paper',
        borderBottom: '1px solid',
        borderColor: 'divider',
        flexWrap: 'wrap',
      }}
    >
      {/* Category chips (quick toggle) */}
      <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap', flex: 1 }}>
        {ALL_TIMELINE_CATEGORIES.map((category) => {
          const isActive = categories.includes(category);
          const categoryColor = CATEGORY_COLORS[category] || '#757575';
          
          return (
            <GameChip
              key={category}
              label={category}
              size="small"
              onClick={() => handleCategoryToggle(category)}
              sx={{
                bgcolor: isActive ? categoryColor : 'var(--game-surface-light)',
                color: isActive ? 'white' : 'var(--game-text-secondary)',
                fontWeight: 500,
                fontSize: '0.7rem',
                height: 24,
                cursor: 'pointer',
                transition: 'all 0.2s',
                border: isActive ? 'none' : '1px solid var(--game-border-medium)',
                '&:hover': {
                  bgcolor: isActive ? categoryColor : 'var(--game-primary-glow)',
                  opacity: isActive ? 0.9 : 1,
                },
              }}
            />
          );
        })}
      </Box>

      {/* All on/off toggle */}
      <GameTooltip title={allSelected ? 'Hide all categories' : 'Show all categories'}>
        <Button
          size="small"
          variant="outlined"
          onClick={() => onCategoriesChange(allSelected ? [] : [...ALL_TIMELINE_CATEGORIES])}
          disabled={isLoading}
          startIcon={allSelected ? <FilterAltOffIcon fontSize="small" /> : <DoneAllIcon fontSize="small" />}
          sx={{
            minWidth: 120,
            textTransform: 'none',
            fontWeight: 600,
          }}
        >
          {allSelected ? 'All off' : 'All on'}
        </Button>
      </GameTooltip>

      {/* Agent filter button (visible when agents available) */}
      {agents && agents.length > 0 && onAgentsChange && (
        <GameTooltip title="Filter by agents">
          <Button
            size="small"
            variant={selectedAgentIds && selectedAgentIds.length > 0 ? 'contained' : 'outlined'}
            color={selectedAgentIds && selectedAgentIds.length > 0 ? 'primary' : 'inherit'}
            startIcon={
              <Badge 
                badgeContent={selectedAgentIds?.length || 0} 
                color="secondary"
                max={99}
                sx={{ '& .MuiBadge-badge': { fontSize: '0.65rem', minWidth: 16, height: 16 } }}
              >
                <PeopleAltIcon fontSize="small" />
              </Badge>
            }
            onClick={(e) => setAgentAnchorEl(e.currentTarget)}
            sx={{ 
              minWidth: 100,
              textTransform: 'none',
              fontWeight: 500,
            }}
          >
            {selectedAgentIds && selectedAgentIds.length > 0
              ? `${selectedAgentIds.length} Agent${selectedAgentIds.length > 1 ? 's' : ''}`
              : 'All Agents'}
          </Button>
        </GameTooltip>
      )}

      {/* Spacing control */}
      <FormControl size="small" sx={{ minWidth: 110 }}>
        <InputLabel>Spacing</InputLabel>
        <Select
          value={spacing}
          onChange={(e) => onSpacingChange(e.target.value as 'compact' | 'normal' | 'spacious')}
          label="Spacing"
          sx={{ height: 36 }}
        >
          <MenuItem value="compact">Compact</MenuItem>
          <MenuItem value="normal">Normal</MenuItem>
          <MenuItem value="spacious">Spacious</MenuItem>
        </Select>
      </FormControl>

      {/* Show branches toggle */}
      <FormControlLabel
        control={
          <Switch
            size="small"
            checked={showChildren}
            onChange={(e) => onShowChildrenChange(e.target.checked)}
          />
        }
        label={
          <Typography variant="caption" color="text.secondary">
            Branches
          </Typography>
        }
        sx={{ mr: 1 }}
      />

      {/* Date range button */}
      <GameTooltip title="Filter by time range">
        <IconButton
          size="small"
          onClick={(e) => setDateAnchorEl(e.currentTarget)}
          color={startTime || endTime ? 'primary' : 'default'}
        >
          <DateRangeIcon fontSize="small" />
        </IconButton>
      </GameTooltip>

      {/* Advanced filters button */}
      <GameTooltip title="More filters">
        <IconButton
          size="small"
          onClick={(e) => setAnchorEl(e.currentTarget)}
        >
          <FilterListIcon fontSize="small" />
        </IconButton>
      </GameTooltip>

      {/* Refresh button */}
      <GameTooltip title="Refresh timeline">
        <IconButton
          size="small"
          onClick={onRefresh}
          disabled={isLoading}
        >
          <RefreshIcon
            fontSize="small"
            sx={{
              animation: isLoading ? 'spin 1s linear infinite' : 'none',
              '@keyframes spin': {
                '0%': { transform: 'rotate(0deg)' },
                '100%': { transform: 'rotate(360deg)' },
              },
            }}
          />
        </IconButton>
      </GameTooltip>

      {/* Advanced filters popover */}
      <Popover
        open={openFilters}
        anchorEl={anchorEl}
        onClose={() => setAnchorEl(null)}
        anchorOrigin={{
          vertical: 'bottom',
          horizontal: 'right',
        }}
        transformOrigin={{
          vertical: 'top',
          horizontal: 'right',
        }}
      >
        <Box sx={{ p: 2, minWidth: 250 }}>
          <Typography variant="subtitle2" gutterBottom>
            Filter by Categories
          </Typography>
          
          <Box sx={{ mb: 2 }}>
            <Button size="small" onClick={handleSelectAll} sx={{ mr: 1 }}>
              Select All
            </Button>
            <Button size="small" onClick={handleClearAll}>
              Clear All
            </Button>
          </Box>

          {ALL_TIMELINE_CATEGORIES.map((category) => (
            <FormControlLabel
              key={category}
              control={
                <Checkbox
                  checked={categories.includes(category)}
                  onChange={() => handleCategoryToggle(category)}
                  size="small"
                  sx={{ color: CATEGORY_COLORS[category] }}
                />
              }
              label={
                <Typography variant="body2" sx={{ textTransform: 'capitalize' }}>
                  {category}
                </Typography>
              }
            />
          ))}
        </Box>
      </Popover>

      {/* Date range popover */}
      <Popover
        open={openDatePicker}
        anchorEl={dateAnchorEl}
        onClose={() => setDateAnchorEl(null)}
        anchorOrigin={{
          vertical: 'bottom',
          horizontal: 'right',
        }}
        transformOrigin={{
          vertical: 'top',
          horizontal: 'right',
        }}
      >
        <LocalizationProvider dateAdapter={AdapterDateFns}>
          <Box sx={{ p: 2, display: 'flex', flexDirection: 'column', gap: 2 }}>
            <Typography variant="subtitle2">Time Range</Typography>
            
            <DateTimePicker
              label="Start Time"
              value={startTime}
              onChange={onStartTimeChange}
              slotProps={{ textField: { size: 'small' } }}
            />
            
            <DateTimePicker
              label="End Time"
              value={endTime}
              onChange={onEndTimeChange}
              slotProps={{ textField: { size: 'small' } }}
            />

            <Box sx={{ display: 'flex', gap: 1 }}>
              <Button
                size="small"
                onClick={() => {
                  const now = new Date();
                  onStartTimeChange(new Date(now.getTime() - 24 * 60 * 60 * 1000));
                  onEndTimeChange(now);
                }}
              >
                Last 24h
              </Button>
              <Button
                size="small"
                onClick={() => {
                  const now = new Date();
                  onStartTimeChange(new Date(now.getTime() - 7 * 24 * 60 * 60 * 1000));
                  onEndTimeChange(now);
                }}
              >
                Last 7d
              </Button>
              <Button
                size="small"
                onClick={() => {
                  onStartTimeChange(null);
                  onEndTimeChange(null);
                }}
              >
                Clear
              </Button>
            </Box>
          </Box>
        </LocalizationProvider>
      </Popover>

      {/* Agent selector popover */}
      <Popover
        open={openAgentSelector}
        anchorEl={agentAnchorEl}
        onClose={() => {
          setAgentAnchorEl(null);
          setAgentSearchQuery('');
        }}
        anchorOrigin={{
          vertical: 'bottom',
          horizontal: 'left',
        }}
        transformOrigin={{
          vertical: 'top',
          horizontal: 'left',
        }}
        PaperProps={{
          sx: {
            width: 320,
            maxHeight: 480,
            display: 'flex',
            flexDirection: 'column',
          },
        }}
      >
        {/* Header with search */}
        <Box sx={{ p: 2, borderBottom: 1, borderColor: 'divider' }}>
          <Typography variant="subtitle2" gutterBottom>
            Filter by Agents
          </Typography>
          <TextField
            size="small"
            fullWidth
            placeholder="Search agents..."
            value={agentSearchQuery}
            onChange={(e) => setAgentSearchQuery(e.target.value)}
            autoFocus
            InputProps={{
              startAdornment: (
                <InputAdornment position="start">
                  <SearchIcon fontSize="small" color="action" />
                </InputAdornment>
              ),
            }}
            sx={{ mt: 1 }}
          />
          
          {/* Quick actions */}
          <Box sx={{ display: 'flex', gap: 1, mt: 1.5 }}>
            <Button
              size="small"
              variant="outlined"
              onClick={handleSelectAllAgents}
              disabled={!agents || agents.length === 0}
              sx={{ flex: 1, textTransform: 'none' }}
            >
              Select All ({agents?.length || 0})
            </Button>
            <Button
              size="small"
              variant="outlined"
              onClick={handleClearAllAgents}
              disabled={!selectedAgentIds || selectedAgentIds.length === 0}
              sx={{ flex: 1, textTransform: 'none' }}
            >
              Clear
            </Button>
          </Box>
        </Box>

        {/* Agent list */}
        <List
          dense
          sx={{
            flex: 1,
            overflow: 'auto',
            py: 0,
          }}
        >
          {filteredAgents.length === 0 ? (
            <ListItem>
              <ListItemText
                primary={
                  <Typography variant="body2" color="text.secondary" align="center">
                    {agentSearchQuery ? 'No agents match search' : 'No agents available'}
                  </Typography>
                }
              />
            </ListItem>
          ) : (
            filteredAgents.map((agent) => {
              const isSelected = selectedAgentIds?.includes(agent.id) || false;
              return (
                <ListItemButton
                  key={agent.id}
                  onClick={() => handleAgentToggle(agent.id)}
                  selected={isSelected}
                  sx={(theme) => ({
                    py: 0.75,
                    borderLeft: isSelected ? 3 : 0,
                    borderColor: 'primary.main',
                    bgcolor: isSelected
                      ? alpha(theme.palette.primary.main, 0.08)
                      : 'transparent',
                    '&:hover': {
                      bgcolor: isSelected
                        ? alpha(theme.palette.primary.main, 0.12)
                        : alpha(theme.palette.action.hover, 0.08),
                    },
                  })}
                >
                  <ListItemIcon sx={{ minWidth: 36 }}>
                    <Checkbox
                      edge="start"
                      checked={isSelected}
                      icon={<CheckBoxOutlineBlankIcon fontSize="small" />}
                      checkedIcon={<CheckBoxIcon fontSize="small" />}
                      disableRipple
                      size="small"
                      sx={{ p: 0 }}
                    />
                  </ListItemIcon>
                  <ListItemAvatar sx={{ minWidth: 36 }}>
                    <Avatar
                      sx={{
                        width: 28,
                        height: 28,
                        bgcolor: isSelected ? 'primary.main' : 'grey.400',
                        fontSize: '0.75rem',
                      }}
                    >
                      {(agent.display_name || agent.name).charAt(0).toUpperCase()}
                    </Avatar>
                  </ListItemAvatar>
                  <ListItemText
                    primary={agent.display_name || agent.name}
                    secondary={agent.display_name && agent.name !== agent.display_name ? agent.name : null}
                    primaryTypographyProps={{
                      variant: 'body2',
                      fontWeight: isSelected ? 600 : 400,
                    }}
                    secondaryTypographyProps={{
                      variant: 'caption',
                    }}
                  />
                </ListItemButton>
              );
            })
          )}
        </List>

        {/* Footer with selection count */}
        {agents && agents.length > 0 && (
          <Box
            sx={{
              p: 1.5,
              borderTop: 1,
              borderColor: 'divider',
              bgcolor: 'background.default',
            }}
          >
            <Typography variant="caption" color="text.secondary">
              {selectedAgentIds && selectedAgentIds.length > 0
                ? `${selectedAgentIds.length} of ${agents.length} agents selected`
                : `Showing all ${agents.length} agents`}
            </Typography>
          </Box>
        )}
      </Popover>
    </Box>
  );
};

export default TimelineFilters;

