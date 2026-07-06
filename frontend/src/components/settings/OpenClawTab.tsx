import React from 'react'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import ErrorIcon from '@mui/icons-material/Error'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Box,
  Button,
  Link,
  Paper,
  Skeleton,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../api'
import { GameChip } from '../game'

interface OpenClawStatus {
  installed: boolean;
  configured: boolean;
  dashboard_url: string | null;
  gateway_port: number;
  error: string | null;
}

async function getOpenClawStatus(): Promise<OpenClawStatus> {
  const response = await api.get('/external-agents/openclaw/status');
  return response.data;
}

export default function OpenClawTab() {
  const { data: status, isLoading, error, refetch } = useQuery({
    queryKey: ['openclaw-status'],
    queryFn: getOpenClawStatus,
    refetchInterval: 30000, // Refresh every 30 seconds
  });

  const handleOpenDashboard = () => {
    if (status?.dashboard_url) {
      window.open(status.dashboard_url, '_blank', 'noopener,noreferrer');
    }
  };

  if (isLoading) {
    return (
      <Box>
        <Typography variant="h5" gutterBottom sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <SmartToyIcon /> OpenClaw
        </Typography>
        <Paper sx={{ p: 3, mt: 2 }}>
          <Skeleton variant="text" width="60%" height={32} />
          <Skeleton variant="text" width="40%" height={24} sx={{ mt: 1 }} />
          <Skeleton variant="rectangular" width={200} height={40} sx={{ mt: 2 }} />
        </Paper>
      </Box>
    );
  }

  if (error) {
    return (
      <Box>
        <Typography variant="h5" gutterBottom sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <SmartToyIcon /> OpenClaw
        </Typography>
        <Alert severity="error" sx={{ mt: 2 }}>
          Failed to fetch OpenClaw status. The API may not be available.
        </Alert>
      </Box>
    );
  }

  const getStatusChip = () => {
    if (!status?.installed) {
      return <GameChip icon={<ErrorIcon />} label="Not Installed" color="error" size="small" />;
    }
    if (!status?.configured) {
      return <GameChip icon={<WarningIcon />} label="Not Configured" color="warning" size="small" />;
    }
    return <GameChip icon={<CheckCircleIcon />} label="Ready" color="success" size="small" />;
  };

  return (
    <Box>
      <Typography variant="h5" gutterBottom sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
        <SmartToyIcon /> OpenClaw
      </Typography>

      <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
        OpenClaw is an autonomous AI agent runtime that provides browser automation,
        file system access, and code execution capabilities. It integrates with LaborForge
        via the A2A (Agent-to-Agent) protocol.
      </Typography>

      <Paper sx={{ p: 3 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, mb: 2 }}>
          <Typography component="h3" variant="h6">Status</Typography>
          {getStatusChip()}
        </Box>

        {status?.error && (
          <Alert severity="warning" sx={{ mb: 2 }}>
            {status.error}
          </Alert>
        )}

        {!status?.installed ? (
          <Box>
            <Typography variant="body2" color="text.secondary" paragraph>
              OpenClaw is not installed. To install it:
            </Typography>
            <ol style={{ margin: 0, paddingLeft: '1.5rem' }}>
              <li>
                <Typography variant="body2" color="text.secondary">
                  Run the launcher: <code>python installer/launcher.py</code>
                </Typography>
              </li>
              <li>
                <Typography variant="body2" color="text.secondary">
                  Go to Docker Management → OpenClaw
                </Typography>
              </li>
              <li>
                <Typography variant="body2" color="text.secondary">
                  Select "Install OpenClaw"
                </Typography>
              </li>
            </ol>
          </Box>
        ) : (
          <Box>
            <Box sx={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: 1, mb: 3 }}>
              <Typography variant="body2" color="text.secondary">Gateway Port:</Typography>
              <Typography variant="body2">{status?.gateway_port}</Typography>

              <Typography variant="body2" color="text.secondary">Dashboard:</Typography>
              <Typography variant="body2">
                {status?.dashboard_url ? (
                  <Link
                    href={status.dashboard_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.5 }}
                  >
                    localhost:{status.gateway_port}
                    <OpenInNewIcon fontSize="small" />
                  </Link>
                ) : (
                  'Not available'
                )}
              </Typography>
            </Box>

            <Button
              variant="contained"
              startIcon={<OpenInNewIcon />}
              onClick={handleOpenDashboard}
              disabled={!status?.dashboard_url}
            >
              Open OpenClaw Dashboard
            </Button>

            <Typography variant="caption" display="block" sx={{ mt: 2, color: 'text.secondary' }}>
              The dashboard opens in a new tab with authentication token included.
            </Typography>
          </Box>
        )}
      </Paper>

      <Paper sx={{ p: 3, mt: 3 }}>
        <Typography component="h3" variant="h6" gutterBottom>
          LaborForge Integration
        </Typography>
        <Typography variant="body2" color="text.secondary" paragraph>
          OpenClaw agents have access to LaborForge through the <strong>laborforge</strong> skill,
          which provides:
        </Typography>
        <ul style={{ margin: 0, paddingLeft: '1.5rem' }}>
          <li>
            <Typography variant="body2" color="text.secondary">
              RAG search across documents and knowledge bases
            </Typography>
          </li>
          <li>
            <Typography variant="body2" color="text.secondary">
              Memory operations (search, create, manage)
            </Typography>
          </li>
          <li>
            <Typography variant="body2" color="text.secondary">
              Platform information (ecosystems, agents, statistics)
            </Typography>
          </li>
          <li>
            <Typography variant="body2" color="text.secondary">
              Conversation history and diagnostics
            </Typography>
          </li>
        </ul>
      </Paper>

      <Paper sx={{ p: 3, mt: 3 }}>
        <Typography component="h3" variant="h6" gutterBottom>
          Documentation
        </Typography>
        <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap' }}>
          <Button
            variant="outlined"
            size="small"
            href="https://docs.openclaw.ai"
            target="_blank"
            rel="noopener noreferrer"
            endIcon={<OpenInNewIcon />}
          >
            OpenClaw Docs
          </Button>
          <Button
            variant="outlined"
            size="small"
            href="https://docs.openclaw.ai/cli"
            target="_blank"
            rel="noopener noreferrer"
            endIcon={<OpenInNewIcon />}
          >
            CLI Reference
          </Button>
        </Box>
      </Paper>
    </Box>
  );
}
