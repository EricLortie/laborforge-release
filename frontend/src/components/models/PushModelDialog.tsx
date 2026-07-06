import React, { useState } from 'react'
import SuccessIcon from '@mui/icons-material/CheckCircle'
import PushIcon from '@mui/icons-material/CloudSync'
import CollapseIcon from '@mui/icons-material/ExpandLess'
import ExpandIcon from '@mui/icons-material/ExpandMore'
import EcosystemIcon from '@mui/icons-material/Public'
import SkipIcon from '@mui/icons-material/SkipNext'
import AgentIcon from '@mui/icons-material/SmartToy'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Box,
  Button,
  Checkbox,
  CircularProgress,
  Collapse,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  FormControlLabel,
  List,
  ListItem,
  ListItemIcon,
  ListItemText,
  Typography
} from '@mui/material'
import { api } from '../../api'
import { ModelNameParser } from '../../utils/modelNameParser'
import { GameChip, GameDialog } from '../game'

interface PushModelDialogProps {
  open: boolean;
  onClose: () => void;
  provider: string;
  model: string;
  capability?: string;
  onSuccess?: () => void;
  mode?: 'agents' | 'ecosystems' | 'all_agents' | 'platform_ecosystems' | 'platform_agents';
  isSuperuser?: boolean;
  currentEcosystemId?: number;
}

interface PushAgentsResult {
  success: boolean;
  updated_count: number;
  skipped_count: number;
  platform_agents_count: number;
  agents_updated: string[];
  agents_skipped: string[];
  message: string;
}

interface PushEcosystemsResult {
  success: boolean;
  updated_count: number;
  ecosystems_updated: string[];
  message: string;
}

export default function PushModelDialog({
  open,
  onClose,
  provider,
  model,
  capability = 'text_generation',
  onSuccess,
  mode = 'agents',
  isSuperuser = false,
  currentEcosystemId,
}: PushModelDialogProps) {
  const [overwriteExisting, setOverwriteExisting] = useState(false);
  const [includePlatformAgents, setIncludePlatformAgents] = useState(false);
  const [confirmPlatformWide, setConfirmPlatformWide] = useState(false);
  const [pushing, setPushing] = useState(false);
  const [agentsResult, setAgentsResult] = useState<PushAgentsResult | null>(null);
  const [ecosystemsResult, setEcosystemsResult] = useState<PushEcosystemsResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showUpdated, setShowUpdated] = useState(false);
  const [showSkipped, setShowSkipped] = useState(false);

  const isAgentsMode = mode === 'agents';
  const isAllAgentsMode = mode === 'all_agents';
  const isEcosystemsMode = mode === 'ecosystems';
  const isPlatformEcosystemsMode = mode === 'platform_ecosystems';
  const isPlatformAgentsMode = mode === 'platform_agents';
  const isPlatformWide = isAllAgentsMode || isEcosystemsMode || isPlatformEcosystemsMode || isPlatformAgentsMode;

  const handlePush = async () => {
    setPushing(true);
    setError(null);
    setAgentsResult(null);
    setEcosystemsResult(null);

    try {
      if (mode === 'agents') {
        const response = await api.post('/api/settings/push-model-to-agents', {
          capability,
          provider,
          model,
          overwrite_existing: overwriteExisting,
          include_platform_agents: includePlatformAgents,
        });
        setAgentsResult(response.data);
        if (response.data.success && onSuccess) {
          onSuccess();
        }
      } else if (mode === 'all_agents') {
        const response = await api.post('/api/settings/push-model-to-all-agents', {
          capability,
          provider,
          model,
          overwrite_existing: overwriteExisting,
          include_platform_agents: includePlatformAgents,
        });
        setAgentsResult(response.data);
        if (response.data.success && onSuccess) {
          onSuccess();
        }
      } else if (mode === 'platform_agents') {
        const response = await api.post('/api/settings/push-model-to-platform-agents', {
          capability,
          provider,
          model,
          overwrite_existing: overwriteExisting,
          include_platform_agents: true, // redundant but explicit; endpoint targets only system agents anyway
        });
        setAgentsResult(response.data);
        if (response.data.success && onSuccess) {
          onSuccess();
        }
      } else if (mode === 'platform_ecosystems') {
        const response = await api.post('/api/settings/push-model-to-platform-ecosystems', {
          capability,
          provider,
          model,
        });
        setEcosystemsResult(response.data);
        if (response.data.success && onSuccess) {
          onSuccess();
        }
      } else {
        const response = await api.post('/api/settings/push-model-to-all-ecosystems', {
          capability,
          provider,
          model,
        });
        setEcosystemsResult(response.data);
        if (response.data.success && onSuccess) {
          onSuccess();
        }
      }
    } catch (err: any) {
      setError(err.response?.data?.detail || err.message || 'Failed to push model');
    } finally {
      setPushing(false);
    }
  };

  const handleClose = () => {
    setAgentsResult(null);
    setEcosystemsResult(null);
    setError(null);
    setOverwriteExisting(false);
    setIncludePlatformAgents(false);
    setConfirmPlatformWide(false);
    setShowUpdated(false);
    setShowSkipped(false);
    onClose();
  };

  const result = agentsResult || ecosystemsResult;

  return (
    <GameDialog compat open={open} onClose={handleClose} maxWidth="sm" fullWidth>
      <DialogTitle sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
        {isEcosystemsMode || isPlatformEcosystemsMode ? <EcosystemIcon color="primary" /> : <AgentIcon color="primary" />}
        {isEcosystemsMode
          ? 'Push Model to All Ecosystems'
          : isPlatformEcosystemsMode
            ? 'Push Model to System Ecosystems'
            : isAllAgentsMode
              ? 'Push Model to All Agents (Platform-wide)'
              : isPlatformAgentsMode
                ? 'Push Model to Platform Agents (Platform-wide)'
                : 'Push Model to All Agents'}
      </DialogTitle>

      <DialogContent>
        {!result ? (
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
            <Alert severity={isPlatformWide ? 'warning' : 'info'}>
              {isAgentsMode
                ? 'This will update the language model for agents in this ecosystem.'
                : isAllAgentsMode
                  ? 'This will update the language model for ALL agents on the platform. This is a platform-wide change.'
                  : isPlatformAgentsMode
                    ? 'This will update the language model for system agents across ALL ecosystems. This is a platform-wide change.'
                    : isPlatformEcosystemsMode
                      ? 'This will update the default model for system ecosystems only. This is a platform-wide change.'
                      : 'This will update the default model for ALL ecosystems on the platform. This is a platform-wide change.'}
            </Alert>

            <Box sx={{ p: 2, bgcolor: 'background.default', borderRadius: 1 }}>
              <Typography variant="subtitle2" color="text.secondary" gutterBottom>
                Model to push:
              </Typography>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                <GameChip label={provider} size="small" color="primary" />
                <Typography variant="body1">{model}</Typography>
              </Box>
              <Typography variant="caption" color="text.secondary" sx={{ mt: 1, display: 'block' }}>
                Capability: {capability.replace(/_/g, ' ')}
              </Typography>
            </Box>

            {(isAgentsMode || isAllAgentsMode || isPlatformAgentsMode) && (
              <>
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={overwriteExisting}
                      onChange={(e) => setOverwriteExisting(e.target.checked)}
                    />
                  }
                  label={
                    <Box>
                      <Typography variant="body2">
                        Overwrite existing custom models
                      </Typography>
                      <Typography variant="caption" color="text.secondary">
                        By default, agents with custom models are skipped. Check this to update all agents.
                      </Typography>
                    </Box>
                  }
                />

                {isSuperuser && !isPlatformAgentsMode && (
                  <FormControlLabel
                    control={
                      <Checkbox
                        checked={includePlatformAgents}
                        onChange={(e) => setIncludePlatformAgents(e.target.checked)}
                      />
                    }
                    label={
                      <Box>
                        <Typography variant="body2" sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                          Include system agents
                          <WarningIcon fontSize="small" color="warning" />
                        </Typography>
                        <Typography variant="caption" color="text.secondary">
                          System agents (Admin, Summarizer, etc.) are normally excluded. Only superusers can update them.
                        </Typography>
                      </Box>
                    }
                  />
                )}
              </>
            )}

            {isPlatformWide && (
              <>
                <Divider />
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={confirmPlatformWide}
                      onChange={(e) => setConfirmPlatformWide(e.target.checked)}
                    />
                  }
                  label={
                    <Box>
                      <Typography variant="body2" sx={{ fontWeight: 700 }}>
                        I understand this is a platform-wide change
                      </Typography>
                      <Typography variant="caption" color="text.secondary">
                        {isEcosystemsMode
                          ? 'This updates default models across all ecosystems.'
                          : 'This updates provider/model for agents across all ecosystems.'}
                      </Typography>
                    </Box>
                  }
                />
              </>
            )}

            {error && (
              <Alert severity="error">
                {error}
              </Alert>
            )}
          </Box>
        ) : (
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
            <Alert severity={result.success ? 'success' : 'warning'}>
              {result.message}
            </Alert>

            <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap' }}>
              <GameChip
                icon={<SuccessIcon />}
                label={`${result.updated_count} Updated`}
                color="success"
                variant="outlined"
              />
              {isAgentsMode && agentsResult && agentsResult.skipped_count > 0 && (
                <GameChip
                  icon={<SkipIcon />}
                  label={`${agentsResult.skipped_count} Skipped`}
                  color="default"
                  variant="outlined"
                />
              )}
              {isAgentsMode && agentsResult && !includePlatformAgents && agentsResult.platform_agents_count > 0 && (
                <GameChip
                  icon={<AgentIcon />}
                  label={`${agentsResult.platform_agents_count} Platform Agents`}
                  color="info"
                  variant="outlined"
                />
              )}
            </Box>

            {/* Updated List */}
            {isAgentsMode && agentsResult && agentsResult.agents_updated.length > 0 && (
              <Box>
                <Button
                  size="small"
                  onClick={() => setShowUpdated(!showUpdated)}
                  endIcon={showUpdated ? <CollapseIcon /> : <ExpandIcon />}
                >
                  Updated Agents ({agentsResult.agents_updated.length})
                </Button>
                <Collapse in={showUpdated}>
                  <List dense sx={{ maxHeight: 150, overflow: 'auto' }}>
                    {agentsResult.agents_updated.map((name) => (
                      <ListItem key={name}>
                        <ListItemIcon sx={{ minWidth: 32 }}>
                          <SuccessIcon color="success" fontSize="small" />
                        </ListItemIcon>
                        <ListItemText primary={name} />
                      </ListItem>
                    ))}
                  </List>
                </Collapse>
              </Box>
            )}

            {/* Ecosystems Updated List */}
            {!isAgentsMode && ecosystemsResult && ecosystemsResult.ecosystems_updated.length > 0 && (
              <Box>
                <Button
                  size="small"
                  onClick={() => setShowUpdated(!showUpdated)}
                  endIcon={showUpdated ? <CollapseIcon /> : <ExpandIcon />}
                >
                  Updated Ecosystems ({ecosystemsResult.ecosystems_updated.length})
                </Button>
                <Collapse in={showUpdated}>
                  <List dense sx={{ maxHeight: 150, overflow: 'auto' }}>
                    {ecosystemsResult.ecosystems_updated.map((name) => (
                      <ListItem key={name}>
                        <ListItemIcon sx={{ minWidth: 32 }}>
                          <SuccessIcon color="success" fontSize="small" />
                        </ListItemIcon>
                        <ListItemText primary={name} />
                      </ListItem>
                    ))}
                  </List>
                </Collapse>
              </Box>
            )}

            {/* Skipped Agents List */}
            {isAgentsMode && agentsResult && agentsResult.agents_skipped.length > 0 && (
              <Box>
                <Button
                  size="small"
                  onClick={() => setShowSkipped(!showSkipped)}
                  endIcon={showSkipped ? <CollapseIcon /> : <ExpandIcon />}
                >
                  Skipped Agents ({agentsResult.agents_skipped.length})
                </Button>
                <Collapse in={showSkipped}>
                  <List dense sx={{ maxHeight: 150, overflow: 'auto' }}>
                    {agentsResult.agents_skipped.map((name) => (
                      <ListItem key={name}>
                        <ListItemIcon sx={{ minWidth: 32 }}>
                          <SkipIcon color="disabled" fontSize="small" />
                        </ListItemIcon>
                        <ListItemText
                          primary={name}
                          secondary="Has custom model"
                        />
                      </ListItem>
                    ))}
                  </List>
                </Collapse>
              </Box>
            )}
          </Box>
        )}
      </DialogContent>

      <DialogActions>
        {!result ? (
          <>
            <Button onClick={handleClose} disabled={pushing}>
              Cancel
            </Button>
            <Button
              onClick={handlePush}
              variant="contained"
              disabled={pushing || !provider || !model || (isPlatformWide && !confirmPlatformWide)}
              startIcon={pushing ? <CircularProgress size={16} /> : <PushIcon />}
              color={isPlatformWide ? 'warning' : 'primary'}
            >
              {pushing
                ? 'Pushing...'
                : isEcosystemsMode
                  ? 'Push to All Ecosystems'
                  : isPlatformEcosystemsMode
                    ? 'Push to System Ecosystems'
                  : isAllAgentsMode
                    ? 'Push to All Agents (Platform)'
                    : isPlatformAgentsMode
                      ? 'Push to Platform Agents (Platform)'
                    : 'Push to Agents'}
            </Button>
          </>
        ) : (
          <Button onClick={handleClose} variant="contained">
            Done
          </Button>
        )}
      </DialogActions>
    </GameDialog>
  );
}
