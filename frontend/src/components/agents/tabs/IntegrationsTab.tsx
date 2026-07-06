import React from 'react'
import { Alert, Box, Button, Grid, Paper, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { api } from '../../../api'
import CalendarBindingsSection from '../CalendarBindingsSection'
import CommunicationBindingsSection from '../CommunicationBindingsSection'
import EmailBindingsSection from '../EmailBindingsSection'
import { useEcosystem } from '../../EcosystemProvider'
import ProjectBindingsSection from '../ProjectBindingsSection'
import { navigateWithIntent } from '../../../utils/navigationLoading'


interface IntegrationsTabProps {
  agentId?: number;
  agentName?: string;
}

interface AgentIntegrationSummary {
  calendar: { bindings_count: number; has_primary: boolean; agent_specific_providers: number };
  projects: { bindings_count: number; has_primary: boolean; agent_specific_providers: number };
  email: { bindings_count: number; has_primary: boolean };
  communication: { bindings_count: number; has_primary: boolean; agent_specific_providers: number };
}

export default function IntegrationsTab({ agentId, agentName }: IntegrationsTabProps) {
  const navigate = useNavigate();
  const { slug } = useEcosystem();

  const { data: summary } = useQuery({
    queryKey: ['agent-integration-summary', agentId],
    queryFn: async () =>
      (await api.get(`/api/agent-integrations/agents/${agentId}/summary`)).data as AgentIntegrationSummary,
    enabled: !!agentId,
  });

  if (!agentId) {
    return (
      <Alert severity="info">
        Save this agent first to configure communication channels.
      </Alert>
    );
  }

  const summaryCards = [
    {
      key: 'calendar',
      label: 'Calendar',
      bindings: summary?.calendar.bindings_count ?? 0,
      hasPrimary: summary?.calendar.has_primary ?? false,
      agentSpecificProviders: summary?.calendar.agent_specific_providers ?? 0,
    },
    {
      key: 'projects',
      label: 'Projects',
      bindings: summary?.projects.bindings_count ?? 0,
      hasPrimary: summary?.projects.has_primary ?? false,
      agentSpecificProviders: summary?.projects.agent_specific_providers ?? 0,
    },
    {
      key: 'email',
      label: 'Email',
      bindings: summary?.email.bindings_count ?? 0,
      hasPrimary: summary?.email.has_primary ?? false,
      agentSpecificProviders: 0,
    },
    {
      key: 'communication',
      label: 'Communication',
      bindings: summary?.communication.bindings_count ?? 0,
      hasPrimary: summary?.communication.has_primary ?? false,
      agentSpecificProviders: summary?.communication.agent_specific_providers ?? 0,
    },
  ];

  return (
    <Box>
      <Paper variant="outlined" sx={{ p: 2.5, mb: 3 }}>
        <Typography variant="h6" sx={{ mb: 1 }}>
          Integration Handoff
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          Configure ecosystem integrations in Settings first, then bind the specific resources that {agentName || 'this agent'} should use here.
        </Typography>
        <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
          <Button
            variant="outlined"
            onClick={() => navigateWithIntent(navigate, `/ecosystem/${slug}/settings/integrations`)}
          >
            Open Integration Hub
          </Button>
          <Button
            variant="outlined"
            onClick={() => navigateWithIntent(navigate, `/ecosystem/${slug}/settings/mcp`)}
          >
            Review MCP Surface
          </Button>
        </Box>
      </Paper>

      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        Bound resources are distinct from configured providers. A connected provider does not become agent-usable until the relevant binding is created here.
      </Typography>

      <Grid container spacing={2} sx={{ mb: 3 }}>
        {summaryCards.map((card) => (
          <Grid item xs={12} sm={6} md={3} key={card.key}>
            <Paper variant="outlined" sx={{ p: 2, height: '100%' }}>
              <Typography variant="subtitle1" sx={{ fontWeight: 600, mb: 1 }}>
                {card.label}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                Bindings: {card.bindings}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                Primary bound: {card.hasPrimary ? 'Yes' : 'No'}
              </Typography>
              {card.agentSpecificProviders > 0 && (
                <Typography variant="body2" color="text.secondary">
                  Agent-specific providers: {card.agentSpecificProviders}
                </Typography>
              )}
            </Paper>
          </Grid>
        ))}
      </Grid>

      <CommunicationBindingsSection agentId={agentId} />
      <EmailBindingsSection agentId={agentId} />
      <CalendarBindingsSection agentId={agentId} />
      <ProjectBindingsSection agentId={agentId} />
    </Box>
  );
}

