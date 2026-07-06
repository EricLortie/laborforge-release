import React from 'react'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import ArrowForwardIcon from '@mui/icons-material/ArrowForward'
import CloseIcon from '@mui/icons-material/Close'
import KeyIcon from '@mui/icons-material/Key'
import LinkIcon from '@mui/icons-material/Link'
import ListAltIcon from '@mui/icons-material/ListAlt'
import PublicIcon from '@mui/icons-material/Public'
import StorageIcon from '@mui/icons-material/Storage'
import TableChartIcon from '@mui/icons-material/TableChart'
import {
  Box,
  CircularProgress,
  Divider,
  IconButton,
  List,
  ListItem,
  ListItemIcon,
  ListItemText,
  Paper,
  Typography,
  alpha
} from '@mui/material'
import type { TableDetail, TableStats } from '../../types/schema'
import { GameChip, GameTooltip } from '../game'
/**
 * Schema Details Component
 *
 * Sidebar panel showing detailed information about a selected table.
 * Features:
 * - Full column list with types
 * - Index definitions
 * - Relationship visualization
 * - Row count stats
 */

// Category colors
const CATEGORY_COLORS = {
  system: '#ff9800',
  ecosystem: '#4caf50',
};

interface SchemaDetailsProps {
  table: TableDetail | null;
  stats?: TableStats | null;
  isLoading?: boolean;
  onClose?: () => void;
  onTableClick?: (tableName: string) => void;
}

export const SchemaDetails: React.FC<SchemaDetailsProps> = ({
  table,
  stats,
  isLoading,
  onClose,
  onTableClick,
}) => {
  if (isLoading) {
    return (
      <Paper
        elevation={0}
        sx={{
          p: 3,
          bgcolor: 'background.paper',
          border: 1,
          borderColor: 'divider',
          borderRadius: 2,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          minHeight: 200,
        }}
      >
        <CircularProgress size={24} />
      </Paper>
    );
  }

  if (!table) {
    return (
      <Paper
        elevation={0}
        sx={{
          p: 3,
          bgcolor: 'background.paper',
          border: 1,
          borderColor: 'divider',
          borderRadius: 2,
        }}
      >
        <Typography variant="body2" color="text.secondary" align="center">
          Select a table to view details
        </Typography>
      </Paper>
    );
  }

  const color = CATEGORY_COLORS[table.category] || CATEGORY_COLORS.system;

  return (
    <Paper
      elevation={0}
      sx={{
        bgcolor: 'background.paper',
        border: 1,
        borderColor: 'divider',
        borderRadius: 2,
        overflow: 'hidden',
      }}
    >
      {/* Header */}
      <Box
        sx={{
          background: `linear-gradient(135deg, ${alpha(color, 0.15)} 0%, ${alpha(color, 0.05)} 100%)`,
          p: 2,
          borderBottom: 1,
          borderColor: 'divider',
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between' }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            {table.category === 'system' ? (
              <StorageIcon sx={{ color: color }} />
            ) : (
              <PublicIcon sx={{ color: color }} />
            )}
            <Box>
              <Typography
                variant="subtitle1"
                sx={{
                  fontWeight: 700,
                  fontFamily: 'monospace',
                  color: 'text.primary',
                }}
              >
                {table.name}
              </Typography>
              <Box sx={{ display: 'flex', gap: 0.5, alignItems: 'center' }}>
                <GameChip
                  label={table.category}
                  size="small"
                  sx={{
                    height: 18,
                    fontSize: '0.6rem',
                    fontWeight: 700,
                    textTransform: 'uppercase',
                    bgcolor: alpha(color, 0.15),
                    color: color,
                    border: 1,
                    borderColor: alpha(color, 0.3),
                  }}
                />
                <Typography variant="caption" color="text.secondary">
                  {table.column_count} columns
                </Typography>
              </Box>
            </Box>
          </Box>
          {onClose && (
            <IconButton size="small" onClick={onClose}>
              <CloseIcon sx={{ fontSize: '1.2rem' }} />
            </IconButton>
          )}
        </Box>

        {/* Stats */}
        {stats && stats.count >= 0 && (
          <GameChip
            icon={<TableChartIcon sx={{ fontSize: '0.85rem !important' }} />}
            label={`${stats.count.toLocaleString()} rows`}
            size="small"
            sx={{
              mt: 1,
              height: 22,
              fontSize: '0.7rem',
              fontWeight: 600,
              bgcolor: alpha('#2196f3', 0.1),
              color: '#2196f3',
              border: 1,
              borderColor: alpha('#2196f3', 0.3),
            }}
          />
        )}
      </Box>

      {/* Content */}
      <Box sx={{ p: 2, maxHeight: 'calc(100vh - 300px)', overflow: 'auto' }}>
        {/* Primary Key */}
        {table.primary_key.length > 0 && (
          <Box sx={{ mb: 2 }}>
            <Typography
              variant="caption"
              sx={{
                fontWeight: 600,
                textTransform: 'uppercase',
                letterSpacing: 0.5,
                color: 'text.secondary',
                display: 'block',
                mb: 0.5,
              }}
            >
              Primary Key
            </Typography>
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
              {table.primary_key.map((col) => (
                <GameChip
                  key={col}
                  size="small"
                  icon={<KeyIcon sx={{ fontSize: '0.8rem !important' }} />}
                  label={col}
                  sx={{
                    height: 22,
                    fontSize: '0.7rem',
                    fontFamily: 'monospace',
                    bgcolor: alpha('#2196f3', 0.1),
                    color: '#2196f3',
                    border: 1,
                    borderColor: alpha('#2196f3', 0.3),
                  }}
                />
              ))}
            </Box>
          </Box>
        )}

        {/* Columns */}
        <Box sx={{ mb: 2 }}>
          <Typography
            variant="caption"
            sx={{
              fontWeight: 600,
              textTransform: 'uppercase',
              letterSpacing: 0.5,
              color: 'text.secondary',
              display: 'block',
              mb: 0.5,
            }}
          >
            Columns
          </Typography>
          <List dense disablePadding>
            {table.columns.map((col) => (
              <ListItem
                key={col.name}
                disablePadding
                sx={{
                  py: 0.5,
                  px: 1,
                  borderRadius: 1,
                  '&:hover': {
                    bgcolor: alpha(color, 0.05),
                  },
                }}
              >
                <ListItemIcon sx={{ minWidth: 28 }}>
                  {col.primary_key ? (
                    <KeyIcon sx={{ fontSize: '0.9rem', color: '#2196f3' }} />
                  ) : col.foreign_key ? (
                    <LinkIcon sx={{ fontSize: '0.9rem', color: '#9c27b0' }} />
                  ) : (
                    <Box sx={{ width: '0.9rem' }} />
                  )}
                </ListItemIcon>
                <ListItemText
                  primary={
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                      <Typography
                        variant="body2"
                        sx={{
                          fontFamily: 'monospace',
                          fontSize: '0.75rem',
                          fontWeight: col.primary_key || col.foreign_key ? 600 : 400,
                          color: col.primary_key
                            ? '#2196f3'
                            : col.foreign_key
                            ? '#9c27b0'
                            : 'text.primary',
                        }}
                      >
                        {col.name}
                        {col.nullable && (
                          <Typography
                            component="span"
                            sx={{ color: 'text.disabled', ml: 0.25 }}
                          >
                            ?
                          </Typography>
                        )}
                      </Typography>
                      <Typography
                        variant="caption"
                        sx={{
                          fontFamily: 'monospace',
                          fontSize: '0.65rem',
                          color: 'text.secondary',
                          bgcolor: alpha('#000', 0.04),
                          px: 0.5,
                          borderRadius: 0.5,
                        }}
                      >
                        {col.type}
                      </Typography>
                    </Box>
                  }
                />
              </ListItem>
            ))}
          </List>
        </Box>

        <Divider sx={{ my: 2 }} />

        {/* Outgoing Relationships */}
        {table.outgoing_relationships.length > 0 && (
          <Box sx={{ mb: 2 }}>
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
                mb: 0.5,
              }}
            >
              <ArrowForwardIcon sx={{ fontSize: '0.9rem' }} />
              References
            </Typography>
            <List dense disablePadding>
              {table.outgoing_relationships.map((rel, idx) => (
                <ListItem
                  key={idx}
                  disablePadding
                  sx={{
                    py: 0.5,
                    px: 1,
                    borderRadius: 1,
                    cursor: onTableClick ? 'pointer' : 'default',
                    '&:hover': {
                      bgcolor: alpha('#9c27b0', 0.08),
                    },
                  }}
                  onClick={() => onTableClick?.(rel.to_table)}
                >
                  <ListItemIcon sx={{ minWidth: 28 }}>
                    <LinkIcon sx={{ fontSize: '0.9rem', color: '#9c27b0' }} />
                  </ListItemIcon>
                  <ListItemText
                    primary={
                      <Typography
                        variant="body2"
                        sx={{ fontSize: '0.75rem', fontFamily: 'monospace' }}
                      >
                        <Typography
                          component="span"
                          sx={{ color: 'text.secondary' }}
                        >
                          {rel.from_column}
                        </Typography>
                        {' → '}
                        <Typography
                          component="span"
                          sx={{ fontWeight: 600, color: '#9c27b0' }}
                        >
                          {rel.to_table}
                        </Typography>
                        <Typography
                          component="span"
                          sx={{ color: 'text.secondary' }}
                        >
                          .{rel.to_column}
                        </Typography>
                      </Typography>
                    }
                  />
                </ListItem>
              ))}
            </List>
          </Box>
        )}

        {/* Incoming Relationships */}
        {table.incoming_relationships.length > 0 && (
          <Box sx={{ mb: 2 }}>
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
                mb: 0.5,
              }}
            >
              <ArrowBackIcon sx={{ fontSize: '0.9rem' }} />
              Referenced By
            </Typography>
            <List dense disablePadding>
              {table.incoming_relationships.map((rel, idx) => (
                <ListItem
                  key={idx}
                  disablePadding
                  sx={{
                    py: 0.5,
                    px: 1,
                    borderRadius: 1,
                    cursor: onTableClick ? 'pointer' : 'default',
                    '&:hover': {
                      bgcolor: alpha('#9c27b0', 0.08),
                    },
                  }}
                  onClick={() => onTableClick?.(rel.from_table)}
                >
                  <ListItemIcon sx={{ minWidth: 28 }}>
                    <LinkIcon sx={{ fontSize: '0.9rem', color: '#9c27b0' }} />
                  </ListItemIcon>
                  <ListItemText
                    primary={
                      <Typography
                        variant="body2"
                        sx={{ fontSize: '0.75rem', fontFamily: 'monospace' }}
                      >
                        <Typography
                          component="span"
                          sx={{ fontWeight: 600, color: '#9c27b0' }}
                        >
                          {rel.from_table}
                        </Typography>
                        <Typography
                          component="span"
                          sx={{ color: 'text.secondary' }}
                        >
                          .{rel.from_column}
                        </Typography>
                        {' → '}
                        <Typography
                          component="span"
                          sx={{ color: 'text.secondary' }}
                        >
                          {rel.to_column}
                        </Typography>
                      </Typography>
                    }
                  />
                </ListItem>
              ))}
            </List>
          </Box>
        )}

        {/* Indexes */}
        {table.indexes.length > 0 && (
          <Box>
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
                mb: 0.5,
              }}
            >
              <ListAltIcon sx={{ fontSize: '0.9rem' }} />
              Indexes
            </Typography>
            <List dense disablePadding>
              {table.indexes.map((idx) => (
                <ListItem
                  key={idx.name}
                  disablePadding
                  sx={{ py: 0.5, px: 1 }}
                >
                  <ListItemText
                    primary={
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                        <Typography
                          variant="body2"
                          sx={{ fontSize: '0.75rem', fontFamily: 'monospace' }}
                        >
                          {idx.name}
                        </Typography>
                        {idx.unique && (
                          <GameChip
                            label="UNIQUE"
                            size="small"
                            sx={{
                              height: 16,
                              fontSize: '0.55rem',
                              fontWeight: 700,
                              bgcolor: alpha('#2196f3', 0.1),
                              color: '#2196f3',
                            }}
                          />
                        )}
                      </Box>
                    }
                    secondary={
                      <Typography
                        variant="caption"
                        sx={{ color: 'text.secondary', fontSize: '0.65rem' }}
                      >
                        {idx.columns.join(', ')}
                      </Typography>
                    }
                  />
                </ListItem>
              ))}
            </List>
          </Box>
        )}
      </Box>
    </Paper>
  );
};

export default SchemaDetails;
