import React, { useState } from 'react'
import CurrentIcon from '@mui/icons-material/CheckCircle'
import CompareIcon from '@mui/icons-material/Compare'
import HistoryIcon from '@mui/icons-material/History'
import MoreIcon from '@mui/icons-material/MoreVert'
import DeployIcon from '@mui/icons-material/Publish'
import RestoreIcon from '@mui/icons-material/Restore'
import ScheduleIcon from '@mui/icons-material/Schedule'
import {
  Alert,
  Box,
  Divider,
  IconButton,
  List,
  ListItem,
  ListItemIcon,
  ListItemSecondaryAction,
  ListItemText,
  MenuItem,
  Skeleton,
  Typography,
  alpha
} from '@mui/material'
import { formatDistanceToNow } from 'date-fns'
import { useWorkflowVersions } from '../../../hooks/useWorkflowsAPI'
import type { WorkflowVersion } from '../../../types/workflows'
import { RollbackDialog } from './RollbackDialog'
import { GameChip, GameMenu, GameTooltip } from '../../game'
/**
 * Version History Panel Component
 *
 * Displays workflow version history with deploy and rollback actions.
 */

interface VersionHistoryPanelProps {
  workflowId: number;
  currentVersion?: number;
  onVersionSelect?: (version: WorkflowVersion) => void;
  onCompare?: (versionA: number, versionB: number) => void;
}

export function VersionHistoryPanel({
  workflowId,
  currentVersion,
  onVersionSelect,
  onCompare,
}: VersionHistoryPanelProps) {
  const { data, isLoading, error } = useWorkflowVersions(workflowId);
  const [rollbackDialogOpen, setRollbackDialogOpen] = useState(false);
  const [selectedVersion, setSelectedVersion] = useState<WorkflowVersion | null>(null);
  const [menuAnchor, setMenuAnchor] = useState<HTMLElement | null>(null);
  const [menuVersion, setMenuVersion] = useState<WorkflowVersion | null>(null);
  const [compareMode, setCompareMode] = useState(false);
  const [compareVersions, setCompareVersions] = useState<number[]>([]);

  const handleMenuOpen = (event: React.MouseEvent<HTMLElement>, version: WorkflowVersion) => {
    setMenuAnchor(event.currentTarget);
    setMenuVersion(version);
  };

  const handleMenuClose = () => {
    setMenuAnchor(null);
    setMenuVersion(null);
  };

  const handleRollback = (version: WorkflowVersion) => {
    setSelectedVersion(version);
    setRollbackDialogOpen(true);
    handleMenuClose();
  };

  const handleCompareSelect = (versionNumber: number) => {
    if (!compareMode) {
      setCompareMode(true);
      setCompareVersions([versionNumber]);
    } else {
      const newVersions = [...compareVersions, versionNumber].slice(-2);
      setCompareVersions(newVersions);
      if (newVersions.length === 2) {
        onCompare?.(newVersions[0], newVersions[1]);
        setCompareMode(false);
        setCompareVersions([]);
      }
    }
  };

  if (isLoading) {
    return (
      <Box sx={{ p: 2 }}>
        <Skeleton variant="text" width="60%" height={32} />
        {[...Array(5)].map((_, i) => (
          <Skeleton key={i} variant="rectangular" height={60} sx={{ mt: 1, borderRadius: 1 }} />
        ))}
      </Box>
    );
  }

  if (error) {
    return (
      <Alert severity="error" sx={{ m: 2 }}>
        Failed to load version history: {(error as Error).message}
      </Alert>
    );
  }

  const versions = data?.versions || [];

  return (
    <Box sx={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
      {/* Header */}
      <Box sx={{ p: 2, borderBottom: 1, borderColor: 'divider' }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
          <HistoryIcon color="primary" />
          <Typography variant="h6">Version History</Typography>
        </Box>
        <Typography variant="body2" color="text.secondary">
          {data?.total_versions || 0} versions · Current: v{data?.current_version || 1}
        </Typography>
        {compareMode && (
          <GameChip
            label={`Select ${2 - compareVersions.length} more to compare`}
            size="small"
            color="info"
            onDelete={() => {
              setCompareMode(false);
              setCompareVersions([]);
            }}
            sx={{ mt: 1 }}
          />
        )}
      </Box>

      {/* Version List */}
      <List sx={{ flex: 1, overflow: 'auto', py: 0 }}>
        {versions.length === 0 ? (
          <Box sx={{ p: 4, textAlign: 'center', color: 'text.secondary' }}>
            <HistoryIcon sx={{ fontSize: 48, opacity: 0.5, mb: 1 }} />
            <Typography>No version history available</Typography>
          </Box>
        ) : (
          versions.map((version, index) => {
            const isCurrent = version.version_number === currentVersion;
            const isSelected = compareVersions.includes(version.version_number);

            return (
              <React.Fragment key={version.id}>
                <ListItem
                  sx={{
                    bgcolor: isSelected
                      ? (theme) => alpha(theme.palette.info.main, 0.1)
                      : isCurrent
                      ? (theme) => alpha(theme.palette.success.main, 0.05)
                      : 'transparent',
                    cursor: compareMode ? 'pointer' : 'default',
                    '&:hover': {
                      bgcolor: (theme) =>
                        compareMode
                          ? alpha(theme.palette.info.main, 0.15)
                          : alpha(theme.palette.action.hover, 0.5),
                    },
                  }}
                  onClick={() => compareMode && handleCompareSelect(version.version_number)}
                >
                  <ListItemIcon sx={{ minWidth: 40 }}>
                    {isCurrent ? (
                      <CurrentIcon color="success" />
                    ) : version.is_deployed ? (
                      <DeployIcon color="primary" />
                    ) : (
                      <ScheduleIcon color="action" />
                    )}
                  </ListItemIcon>

                  <ListItemText
                    primary={
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                        <Typography variant="subtitle2">Version {version.version_number}</Typography>
                        {isCurrent && (
                          <GameChip label="Current" size="small" color="success" variant="outlined" />
                        )}
                        {version.is_deployed && version.deployed_workspace && (
                          <GameChip
                            label={version.deployed_workspace}
                            size="small"
                            color="primary"
                            variant="outlined"
                          />
                        )}
                      </Box>
                    }
                    secondary={
                      <Box>
                        <Typography variant="body2" color="text.secondary" noWrap>
                          {version.change_summary || 'No description'}
                        </Typography>
                        <Typography variant="caption" color="text.disabled">
                          {formatDistanceToNow(new Date(version.created_at), { addSuffix: true })}
                        </Typography>
                      </Box>
                    }
                  />

                  {!compareMode && (
                    <ListItemSecondaryAction>
                      <IconButton size="small" onClick={(e) => handleMenuOpen(e, version)}>
                        <MoreIcon fontSize="small" />
                      </IconButton>
                    </ListItemSecondaryAction>
                  )}
                </ListItem>
                {index < versions.length - 1 && <Divider component="li" />}
              </React.Fragment>
            );
          })
        )}
      </List>

      {/* Compare button */}
      {onCompare && !compareMode && versions.length >= 2 && (
        <Box sx={{ p: 2, borderTop: 1, borderColor: 'divider' }}>
          <GameTooltip title="Select two versions to compare">
            <GameChip
              icon={<CompareIcon />}
              label="Compare Versions"
              onClick={() => setCompareMode(true)}
              clickable
              variant="outlined"
            />
          </GameTooltip>
        </Box>
      )}

      {/* Context Menu */}
      <GameMenu anchorEl={menuAnchor} open={Boolean(menuAnchor)} onClose={handleMenuClose}>
        <MenuItem
          onClick={() => {
            menuVersion && onVersionSelect?.(menuVersion);
            handleMenuClose();
          }}
        >
          <ListItemIcon>
            <HistoryIcon fontSize="small" />
          </ListItemIcon>
          View Details
        </MenuItem>
        {menuVersion && menuVersion.version_number !== currentVersion && (
          <MenuItem onClick={() => menuVersion && handleRollback(menuVersion)}>
            <ListItemIcon>
              <RestoreIcon fontSize="small" />
            </ListItemIcon>
            Rollback to This Version
          </MenuItem>
        )}
        {onCompare && (
          <MenuItem
            onClick={() => {
              if (menuVersion) {
                handleCompareSelect(menuVersion.version_number);
              }
              handleMenuClose();
            }}
          >
            <ListItemIcon>
              <CompareIcon fontSize="small" />
            </ListItemIcon>
            Compare With...
          </MenuItem>
        )}
      </GameMenu>

      {/* Rollback Dialog */}
      <RollbackDialog
        open={rollbackDialogOpen}
        workflowId={workflowId}
        version={selectedVersion}
        onClose={() => setRollbackDialogOpen(false)}
        onSuccess={() => setRollbackDialogOpen(false)}
      />
    </Box>
  );
}

export default VersionHistoryPanel;
