import React from 'react'
import RefreshIcon from '@mui/icons-material/Refresh'
import {
  Box,
  FormControl,
  FormHelperText,
  InputLabel,
  MenuItem,
  Select,
  ToggleButton,
  ToggleButtonGroup,
  Typography
} from '@mui/material'
import { GameButton, GameCard } from '../../../components/game'
import { type DashboardScopeType, type DashboardTimeRange } from '../hooks/useDashboardScope'



const TIME_RANGE_LABELS: Record<DashboardTimeRange, string> = {
  '1d': '24 hours',
  '7d': '7 days',
  '30d': '30 days',
  '90d': '90 days'
}

interface DashboardFiltersProps {
  scopeType: DashboardScopeType
  onScopeChange: (scopeType: DashboardScopeType) => void
  showPlatformToggle: boolean
  timeRange: DashboardTimeRange
  onTimeRangeChange: (timeRange: DashboardTimeRange) => void
  allowedTimeRanges?: DashboardTimeRange[]
  disableTimeRange?: boolean
  timeRangeHelperText?: string
  heading: string
  subheading?: string
  snapshotAt?: string
  rightActions?: React.ReactNode
  onRefresh: () => void
  refreshing?: boolean
}

export const DashboardFilters: React.FC<DashboardFiltersProps> = ({
  scopeType,
  onScopeChange,
  showPlatformToggle,
  timeRange,
  onTimeRangeChange,
  allowedTimeRanges,
  disableTimeRange,
  timeRangeHelperText,
  heading,
  subheading,
  snapshotAt,
  rightActions,
  onRefresh,
  refreshing
}) => {
  // Format snapshot timestamp
  const snapshotTime = snapshotAt ? new Date(snapshotAt).toLocaleString() : null
  const availableRanges = (allowedTimeRanges && allowedTimeRanges.length > 0)
    ? allowedTimeRanges
    : (Object.keys(TIME_RANGE_LABELS) as DashboardTimeRange[])
  return (
    <GameCard
      variant="ghost"
      size="md"
      glowIntensity="none"
      disableAnimations
      sx={{ mb: 3 }}
      data-game-component="dashboard-header"
      data-agent-section="dashboard-controls"
    >
      <Box
        sx={{
          display: 'flex',
          alignItems: { xs: 'flex-start', md: 'center' },
          flexDirection: { xs: 'column', md: 'row' },
          justifyContent: 'space-between',
          gap: 2,
          mb: 2,
        }}
      >
        <Box>
          <Typography
            variant="h4"
            component="h1"
            sx={{
              fontWeight: 700,
              fontFamily: 'var(--game-font-heading)',
              letterSpacing: '0.05em',
              textTransform: 'uppercase',
              color: 'var(--game-text-primary)',
              textShadow: '0 0 20px var(--game-primary-glow)',
            }}
            data-agent-id="dashboard-heading"
          >
            {heading}
          </Typography>
          {subheading && (
            <Typography
              variant="body2"
              sx={{ color: 'var(--game-text-secondary)', mt: 0.5 }}
            >
              {subheading}
            </Typography>
          )}
          {snapshotTime && (
            <Typography
              variant="caption"
              sx={{
                display: 'block',
                mt: 0.5,
                color: 'var(--game-text-muted)',
                fontFamily: 'var(--game-font-body)',
              }}
            >
              Last updated: {snapshotTime}
            </Typography>
          )}
        </Box>

        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          {rightActions}
          <GameButton
            variant="secondary"
            size="sm"
            startIcon={<RefreshIcon />}
            onClick={onRefresh}
            disabled={refreshing}
            loading={refreshing}
            agentId="dashboard-refresh"
            agentAction="refresh"
          >
            Refresh
          </GameButton>
        </Box>
      </Box>

      <Box
        sx={{
          display: 'flex',
          gap: 2,
          alignItems: 'center',
          flexWrap: 'wrap',
        }}
      >
        {showPlatformToggle && (
          <ToggleButtonGroup
            value={scopeType}
            exclusive
            onChange={(_, value: DashboardScopeType | null) => value && onScopeChange(value)}
            size="small"
            sx={{
              '& .MuiToggleButton-root': {
                fontFamily: 'var(--game-font-heading)',
                letterSpacing: '0.05em',
                textTransform: 'uppercase',
                borderColor: 'var(--game-border-medium)',
                color: 'var(--game-text-secondary)',
                '&.Mui-selected': {
                  bgcolor: 'var(--game-primary)',
                  color: 'var(--game-surface-dark)',
                  borderColor: 'var(--game-primary)',
                  boxShadow: '0 0 10px var(--game-primary-glow)',
                  '&:hover': {
                    bgcolor: 'var(--game-primary)',
                  },
                },
                '&:hover': {
                  bgcolor: 'var(--game-surface-light)',
                },
              },
            }}
            data-agent-id="scope-toggle"
          >
            <ToggleButton value="platform" data-agent-action="set-scope-platform">Platform</ToggleButton>
            <ToggleButton value="ecosystem" data-agent-action="set-scope-ecosystem">Ecosystem</ToggleButton>
          </ToggleButtonGroup>
        )}

        <FormControl
          size="small"
          sx={{
            minWidth: 160,
            '& .MuiOutlinedInput-root': {
              fontFamily: 'var(--game-font-body)',
              '& fieldset': {
                borderColor: 'var(--game-border-medium)',
              },
              '&:hover fieldset': {
                borderColor: 'var(--game-primary)',
              },
              '&.Mui-focused fieldset': {
                borderColor: 'var(--game-primary)',
                boxShadow: '0 0 10px var(--game-primary-glow)',
              },
            },
            '& .MuiInputLabel-root': {
              fontFamily: 'var(--game-font-heading)',
              letterSpacing: '0.05em',
              textTransform: 'uppercase',
              fontSize: '0.75rem',
            },
          }}
        >
          <InputLabel id="dashboard-time-range">Time range</InputLabel>
          <Select
            labelId="dashboard-time-range"
            value={timeRange}
            label="Time range"
            onChange={(event) => onTimeRangeChange(event.target.value as DashboardTimeRange)}
            disabled={!!disableTimeRange}
            data-agent-id="time-range-select"
          >
            {availableRanges.map((value) => (
              <MenuItem key={value} value={value} data-agent-action={`set-time-${value}`}>
                {TIME_RANGE_LABELS[value]}
              </MenuItem>
            ))}
          </Select>
          {timeRangeHelperText && (
            <FormHelperText>{timeRangeHelperText}</FormHelperText>
          )}
        </FormControl>
      </Box>
    </GameCard>
  )
}

export default DashboardFilters
