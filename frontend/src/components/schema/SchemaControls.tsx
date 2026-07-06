import React from 'react'
import ClearIcon from '@mui/icons-material/Clear'
import ErrorIcon from '@mui/icons-material/Error'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import InfoIcon from '@mui/icons-material/Info'
import PublicIcon from '@mui/icons-material/Public'
import SearchIcon from '@mui/icons-material/Search'
import StorageIcon from '@mui/icons-material/Storage'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Box,
  Collapse,
  Divider,
  FormControlLabel,
  IconButton,
  InputAdornment,
  Paper,
  Switch,
  TextField,
  Typography,
  alpha
} from '@mui/material'
import type { DriftResponse, SchemaFilterState, SchemaSummary } from '../../types/schema'
import { GameChip, GameTooltip } from '../game'
/**
 * Schema Controls Component
 *
 * Filter and search panel for the schema visualizer.
 * Features:
 * - Category toggles (system/ecosystem)
 * - Search by table name
 * - Drift detection display
 */

interface SchemaControlsProps {
  filterState: SchemaFilterState;
  onFilterChange: (updates: Partial<SchemaFilterState>) => void;
  summary?: SchemaSummary;
  drift?: DriftResponse | null;
  showDrift?: boolean;
}

export const SchemaControls: React.FC<SchemaControlsProps> = ({
  filterState,
  onFilterChange,
  summary,
  drift,
  showDrift = false,
}) => {
  const [driftExpanded, setDriftExpanded] = React.useState(false);

  const handleSearchChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    onFilterChange({ searchQuery: e.target.value });
  };

  const handleClearSearch = () => {
    onFilterChange({ searchQuery: '' });
  };

  const handleSystemToggle = () => {
    onFilterChange({ showSystemTables: !filterState.showSystemTables });
  };

  const handleEcosystemToggle = () => {
    onFilterChange({ showEcosystemTables: !filterState.showEcosystemTables });
  };

  return (
    <Paper
      elevation={0}
      sx={{
        p: 2,
        bgcolor: 'background.paper',
        border: 1,
        borderColor: 'divider',
        borderRadius: 2,
      }}
    >
      {/* Search */}
      <Box sx={{ mb: 2 }}>
        <TextField
          fullWidth
          size="small"
          placeholder="Search tables..."
          value={filterState.searchQuery}
          onChange={handleSearchChange}
          InputProps={{
            startAdornment: (
              <InputAdornment position="start">
                <SearchIcon sx={{ color: 'text.secondary', fontSize: '1.2rem' }} />
              </InputAdornment>
            ),
            endAdornment: filterState.searchQuery && (
              <InputAdornment position="end">
                <IconButton size="small" onClick={handleClearSearch}>
                  <ClearIcon sx={{ fontSize: '1rem' }} />
                </IconButton>
              </InputAdornment>
            ),
          }}
          sx={{
            '& .MuiOutlinedInput-root': {
              borderRadius: 1.5,
            },
          }}
        />
      </Box>

      {/* Category Filters */}
      <Box sx={{ mb: 2 }}>
        <Typography
          variant="caption"
          sx={{
            fontWeight: 600,
            textTransform: 'uppercase',
            letterSpacing: 0.5,
            color: 'text.secondary',
            display: 'block',
            mb: 1,
          }}
        >
          Categories
        </Typography>

        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.5 }}>
          <FormControlLabel
            control={
              <Switch
                checked={filterState.showSystemTables}
                onChange={handleSystemToggle}
                size="small"
                sx={{
                  '& .MuiSwitch-switchBase.Mui-checked': {
                    color: '#ff9800',
                    '& + .MuiSwitch-track': {
                      bgcolor: alpha('#ff9800', 0.5),
                    },
                  },
                }}
              />
            }
            label={
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                <StorageIcon sx={{ fontSize: '1rem', color: '#ff9800' }} />
                <Typography variant="body2">
                  System Tables
                  {summary && (
                    <Typography
                      component="span"
                      variant="caption"
                      sx={{ ml: 0.5, color: 'text.secondary' }}
                    >
                      ({summary.system_tables})
                    </Typography>
                  )}
                </Typography>
              </Box>
            }
            sx={{ ml: 0 }}
          />

          <FormControlLabel
            control={
              <Switch
                checked={filterState.showEcosystemTables}
                onChange={handleEcosystemToggle}
                size="small"
                sx={{
                  '& .MuiSwitch-switchBase.Mui-checked': {
                    color: '#4caf50',
                    '& + .MuiSwitch-track': {
                      bgcolor: alpha('#4caf50', 0.5),
                    },
                  },
                }}
              />
            }
            label={
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                <PublicIcon sx={{ fontSize: '1rem', color: '#4caf50' }} />
                <Typography variant="body2">
                  Ecosystem Tables
                  {summary && (
                    <Typography
                      component="span"
                      variant="caption"
                      sx={{ ml: 0.5, color: 'text.secondary' }}
                    >
                      ({summary.ecosystem_tables})
                    </Typography>
                  )}
                </Typography>
              </Box>
            }
            sx={{ ml: 0 }}
          />
        </Box>
      </Box>

      {/* Summary Stats */}
      {summary && (
        <>
          <Divider sx={{ my: 2 }} />
          <Box>
            <Typography
              variant="caption"
              sx={{
                fontWeight: 600,
                textTransform: 'uppercase',
                letterSpacing: 0.5,
                color: 'text.secondary',
                display: 'block',
                mb: 1,
              }}
            >
              Summary
            </Typography>

            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.75 }}>
              <GameChip
                size="small"
                label={`${summary.total_tables} tables`}
                sx={{ fontSize: '0.7rem' }}
              />
              <GameChip
                size="small"
                label={`${summary.total_relationships} relationships`}
                sx={{ fontSize: '0.7rem' }}
              />
            </Box>
          </Box>
        </>
      )}

      {/* Drift Detection */}
      {showDrift && drift && (
        <>
          <Divider sx={{ my: 2 }} />
          <Box>
            <Box
              sx={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                cursor: drift.has_drift ? 'pointer' : 'default',
              }}
              onClick={() => drift.has_drift && setDriftExpanded(!driftExpanded)}
            >
              <Typography
                variant="caption"
                sx={{
                  fontWeight: 600,
                  textTransform: 'uppercase',
                  letterSpacing: 0.5,
                  color: 'text.secondary',
                  display: 'flex',
                  alignItems: 'center',
                  gap: 0.5,
                }}
              >
                Schema Drift
                {drift.has_drift ? (
                  <WarningIcon sx={{ fontSize: '1rem', color: 'warning.main' }} />
                ) : (
                  <InfoIcon sx={{ fontSize: '1rem', color: 'success.main' }} />
                )}
              </Typography>
              {drift.has_drift && (
                <IconButton size="small">
                  {driftExpanded ? <ExpandLessIcon /> : <ExpandMoreIcon />}
                </IconButton>
              )}
            </Box>

            {!drift.has_drift ? (
              <Alert severity="success" sx={{ mt: 1, py: 0 }}>
                <Typography variant="caption">Schema is in sync</Typography>
              </Alert>
            ) : (
              <>
                <Box sx={{ display: 'flex', gap: 0.5, mt: 1, flexWrap: 'wrap' }}>
                  {drift.high_severity_count > 0 && (
                    <GameChip
                      size="small"
                      icon={<ErrorIcon sx={{ fontSize: '0.9rem !important' }} />}
                      label={`${drift.high_severity_count} high`}
                      color="error"
                      sx={{ fontSize: '0.65rem' }}
                    />
                  )}
                  {drift.medium_severity_count > 0 && (
                    <GameChip
                      size="small"
                      icon={<WarningIcon sx={{ fontSize: '0.9rem !important' }} />}
                      label={`${drift.medium_severity_count} medium`}
                      color="warning"
                      sx={{ fontSize: '0.65rem' }}
                    />
                  )}
                  {drift.low_severity_count > 0 && (
                    <GameChip
                      size="small"
                      label={`${drift.low_severity_count} low`}
                      sx={{ fontSize: '0.65rem' }}
                    />
                  )}
                </Box>

                <Collapse in={driftExpanded}>
                  <Box
                    sx={{
                      mt: 1,
                      maxHeight: 200,
                      overflow: 'auto',
                      bgcolor: alpha('#000', 0.02),
                      borderRadius: 1,
                      p: 1,
                    }}
                  >
                    {drift.drift_items.map((item, idx) => (
                      <Box
                        key={idx}
                        sx={{
                          py: 0.5,
                          borderBottom: idx < drift.drift_items.length - 1 ? 1 : 0,
                          borderColor: 'divider',
                        }}
                      >
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                          {item.severity === 'high' && (
                            <ErrorIcon sx={{ fontSize: '0.8rem', color: 'error.main' }} />
                          )}
                          {item.severity === 'medium' && (
                            <WarningIcon sx={{ fontSize: '0.8rem', color: 'warning.main' }} />
                          )}
                          <Typography
                            variant="caption"
                            sx={{
                              fontWeight: 600,
                              color:
                                item.severity === 'high'
                                  ? 'error.main'
                                  : item.severity === 'medium'
                                  ? 'warning.main'
                                  : 'text.secondary',
                            }}
                          >
                            {item.type.replace(/_/g, ' ')}
                          </Typography>
                        </Box>
                        <Typography variant="caption" sx={{ color: 'text.secondary', fontSize: '0.65rem' }}>
                          {item.description}
                        </Typography>
                      </Box>
                    ))}
                  </Box>
                </Collapse>
              </>
            )}
          </Box>
        </>
      )}
    </Paper>
  );
};

export default SchemaControls;
