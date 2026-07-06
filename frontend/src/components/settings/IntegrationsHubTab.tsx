import React, { useMemo } from 'react';
import {
  Alert,
  Box,
  Button,
  Grid,
  Typography,
} from '@mui/material';
import KnowledgeVaultIcon from '@mui/icons-material/AutoStories'
import CalendarIcon from '@mui/icons-material/CalendarToday'
import CloudIcon from '@mui/icons-material/Cloud'
import EmailIcon from '@mui/icons-material/Email'
import MCPIcon from '@mui/icons-material/Extension'
import CommunicationIcon from '@mui/icons-material/Forum'
import IntegrationsIcon from '@mui/icons-material/Hub'
import KeyIcon from '@mui/icons-material/Key'
import ProjectIcon from '@mui/icons-material/Work';
import { useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { api, getCommsStrategySummary } from '../../api';
import type {
  CalendarProvider,
  CommunicationProvider,
  EmailProvider,
  IntegrationWatchSummary,
  KnowledgeVaultConfig,
  ProjectProvider,
} from '../../types';
import { ProviderCard } from '../card/ProviderCard';
import { useEcosystem } from '../EcosystemProvider';
import {
  coerceAvailableProviderTypes,
  getIntegrationReadiness,
  getIntegrationReadinessColor,
  getIntegrationReadinessLabel,
  IntegrationLifecycleLegend,
  type IntegrationLifecycleSummary,
  type IntegrationProviderType,
} from './IntegrationContract';

interface AvailableProviderTypesResponse {
  providers: IntegrationProviderType[];
}

interface SSOProvider {
  provider_name: string;
  is_active: boolean;
  scopes: string[];
  ecosystem_id?: number | null;
}

interface MCPServerDefinition {
  id: number;
  name: string;
  display_name: string;
  auth_type?: string;
}

interface MCPServerInstance {
  id: number;
  instance_name: string;
  enabled: boolean;
  oauth_status?: string;
  discovered_tool_count: number;
  status?: string;
}

interface KnowledgeVaultConfigResponse {
  config: KnowledgeVaultConfig;
  source: string;
  is_inherited: boolean;
  health?: { status?: string };
}

interface IntegrationStreamCard {
  key: string;
  title: string;
  description: string;
  section: 'first-class' | 'advanced';
  icon: React.ReactNode;
  managePath?: string;
  lifecycle: IntegrationLifecycleSummary;
  connectionModel: string;
  verificationModel: string;
  handoff: string;
  supportNote?: string;
  infoFields: Array<{ label: string; value: string | number; monospace?: boolean }>;
}

const MCP_NOT_REQUIRED_STATUSES = new Set(['authenticated', 'not_required', 'connected']);
const CONNECTED_OAUTH_STATUSES = new Set(['authenticated', 'connected']);

export default function IntegrationsHubTab() {
  const navigate = useNavigate();
  const { id: ecosystemId, slug } = useEcosystem();

  const { data: emailProviders = [] } = useQuery({
    queryKey: ['integration-hub-email-providers'],
    queryFn: async () => (await api.get('/api/email-providers')).data as EmailProvider[],
  });

  const { data: emailTypesResponse } = useQuery({
    queryKey: ['integration-hub-email-provider-types'],
    queryFn: async () =>
      (await api.get('/api/email-providers/available/types')).data as AvailableProviderTypesResponse,
  });

  const { data: calendarProviders = [] } = useQuery({
    queryKey: ['integration-hub-calendar-providers'],
    queryFn: async () => (await api.get('/api/calendar-providers')).data as CalendarProvider[],
  });

  const { data: calendarTypesResponse } = useQuery({
    queryKey: ['integration-hub-calendar-provider-types'],
    queryFn: async () =>
      (await api.get('/api/calendar-providers/available/types')).data as AvailableProviderTypesResponse,
  });

  const { data: projectProviders = [] } = useQuery({
    queryKey: ['integration-hub-project-providers'],
    queryFn: async () => (await api.get('/api/project-providers')).data as ProjectProvider[],
  });

  const { data: projectTypesResponse } = useQuery({
    queryKey: ['integration-hub-project-provider-types'],
    queryFn: async () =>
      (await api.get('/api/project-providers/available/types')).data as AvailableProviderTypesResponse,
  });

  const { data: communicationProviders = [] } = useQuery({
    queryKey: ['integration-hub-communication-providers'],
    queryFn: async () => (await api.get('/api/communication-providers')).data as CommunicationProvider[],
  });

  const { data: mcpDefinitions = [] } = useQuery({
    queryKey: ['integration-hub-mcp-definitions'],
    queryFn: async () => (await api.get('/api/mcp-servers/definitions')).data as MCPServerDefinition[],
  });

  const { data: mcpServers = [] } = useQuery({
    queryKey: ['integration-hub-mcp-servers', ecosystemId],
    queryFn: async () =>
      (await api.get('/api/mcp-servers/', { params: { scope: 'ecosystem' } })).data as MCPServerInstance[],
    enabled: !!ecosystemId,
  });

  const { data: ssoProviders = [] } = useQuery({
    queryKey: ['integration-hub-sso-providers', ecosystemId],
    queryFn: async () =>
      (
        await api.get('/api/sso/providers', {
          params: ecosystemId ? { ecosystem_id: ecosystemId } : undefined,
        })
      ).data as SSOProvider[],
  });

  const { data: watchSummaries = [] } = useQuery({
    queryKey: ['integration-hub-watch-summaries'],
    queryFn: async () => (await api.get('/api/integration-watches/summary')).data as IntegrationWatchSummary[],
  });

  const { data: knowledgeVaultConfig } = useQuery({
    queryKey: ['integration-hub-knowledge-vault'],
    queryFn: async () => (await api.get('/api/vault-providers/config')).data as KnowledgeVaultConfigResponse,
  });

  const { data: commsStrategySummary } = useQuery({
    queryKey: ['integration-hub-comms-strategy', ecosystemId],
    queryFn: () => getCommsStrategySummary(),
    enabled: !!ecosystemId,
  });

  const emailTypes = coerceAvailableProviderTypes(emailTypesResponse);
  const calendarTypes = coerceAvailableProviderTypes(calendarTypesResponse);
  const projectTypes = coerceAvailableProviderTypes(projectTypesResponse);
  const watchSummaryByProviderType = useMemo(
    () => new Map(watchSummaries.map((summary) => [summary.provider_type, summary.counts])),
    [watchSummaries],
  );

  const streamCards = useMemo<IntegrationStreamCard[]>(() => {
    const emailConfigured = emailProviders.length;
    const emailConnected = emailProviders.filter((provider) => provider.is_active).length;
    const emailWatchSummary = watchSummaryByProviderType.get('email') || {};

    const calendarConfigured = calendarProviders.length;
    const calendarConnected = calendarProviders.filter((provider) =>
      CONNECTED_OAUTH_STATUSES.has(provider.oauth_status ?? ''),
    ).length;
    const calendarWatchSummary = watchSummaryByProviderType.get('calendar') || {};
    const hasRuntimeOutlook = calendarTypes.some((provider) => provider.type === 'microsoft_outlook');

    const projectConfigured = projectProviders.length;
    const projectConnected = projectProviders.filter((provider) => {
      const status = provider.oauth_status ?? '';
      return CONNECTED_OAUTH_STATUSES.has(status) || status === 'not_required';
    }).length;

    const communicationConfigured = communicationProviders.length;
    const communicationConnected = communicationProviders.filter((provider) => provider.is_active).length;

    const mcpConfigured = mcpServers.length;
    const mcpConnected = mcpServers.filter((server) =>
      server.enabled && MCP_NOT_REQUIRED_STATUSES.has(server.oauth_status ?? 'not_required'),
    ).length;
    const mcpDegraded = mcpServers.filter((server) => (server.status ?? '').toLowerCase() === 'error').length;

    const ssoConfigured = ssoProviders.length;
    const vaultConfigured = knowledgeVaultConfig?.config?.enabled ? 1 : 0;
    const vaultConnected = knowledgeVaultConfig?.health?.status === 'ok' ? 1 : 0;

    return [
      {
        key: 'email',
        title: 'Email',
        description: 'Outbound email providers and inbound mailbox compatibility for agents.',
        section: 'first-class',
        icon: <EmailIcon />,
        managePath: `/ecosystem/${slug}/settings/email`,
        lifecycle: {
          catalogCount: emailTypes.length,
          configuredCount: emailConfigured,
          connectedCount: emailConnected,
          degradedCount: emailWatchSummary.degraded || 0,
        },
        connectionModel: 'Manual or OAuth-backed providers connect at the ecosystem layer, then durable watches track inbound mailbox state and polling/push health.',
        verificationModel: 'Use test send for outbound, then confirm the mailbox watch is healthy before treating inbound automation as operational.',
        handoff: 'After provider setup, bind specific mailboxes and permissions in each agent editor.',
        supportNote: emailWatchSummary.degraded
          ? 'Some email watches are degraded. Review mailbox watch health before relying on autonomous processing.'
          : undefined,
        infoFields: [
          { label: 'Cataloged provider types', value: emailTypes.length || 'Manual catalog' },
          { label: 'Configured providers', value: emailConfigured },
          { label: 'Active providers', value: emailConnected },
          { label: 'Watching mailboxes', value: emailWatchSummary.watching || 0 },
        ],
      },
      {
        key: 'calendar',
        title: 'Calendar',
        description: 'OAuth calendar providers for agent scheduling, events, and availability checks.',
        section: 'first-class',
        icon: <CalendarIcon />,
        managePath: `/ecosystem/${slug}/settings/calendar`,
        lifecycle: {
          catalogCount: calendarTypes.length,
          configuredCount: calendarConfigured,
          connectedCount: calendarConnected,
          degradedCount: calendarWatchSummary.degraded || 0,
        },
        connectionModel: 'OAuth connection per provider, followed by a list-calendars test and periodic watch-backed account health checks.',
        verificationModel: 'A provider is only verified after calendar listing succeeds and the connected account remains watch-healthy.',
        handoff: 'Bind the specific calendars or provider overrides per agent after connection succeeds.',
        supportNote: hasRuntimeOutlook
          ? undefined
          : 'Only Google Calendar is runtime-available in this environment. Outlook remains provisioned in broader platform intent but is not fully runtime-backed here.',
        infoFields: [
          { label: 'Runtime-available types', value: calendarTypes.length },
          { label: 'Configured providers', value: calendarConfigured },
          { label: 'Authenticated providers', value: calendarConnected },
          { label: 'Watching accounts', value: calendarWatchSummary.watching || 0 },
        ],
      },
      {
        key: 'projects',
        title: 'Projects',
        description: 'Internal and external project systems for issues, workflows, and task coordination.',
        section: 'first-class',
        icon: <ProjectIcon />,
        managePath: `/ecosystem/${slug}/settings/projects`,
        lifecycle: {
          catalogCount: projectTypes.length,
          configuredCount: projectConfigured,
          connectedCount: projectConnected,
        },
        connectionModel: 'Internal projects work immediately. External providers use OAuth and then a list-projects validation step.',
        verificationModel: 'Use the provider test flow to confirm project listing before binding resources to agents.',
        handoff: 'Bind teams or projects to the relevant agents so jobs and tools can act against the correct scope.',
        supportNote: 'The internal provider is the strongest baseline. External provider readiness should still be treated as stream-specific until verified.',
        infoFields: [
          { label: 'Cataloged provider types', value: projectTypes.length },
          { label: 'Configured providers', value: projectConfigured },
          { label: 'Connected providers', value: projectConnected },
        ],
      },
      {
        key: 'communication',
        title: 'Communication',
        description: 'Messaging channels, workspace routing, and chat delivery surfaces.',
        section: 'first-class',
        icon: <CommunicationIcon />,
        managePath: `/ecosystem/${slug}/settings/communication`,
        lifecycle: {
          catalogCount: 2,
          configuredCount: communicationConfigured,
          connectedCount: communicationConnected,
        },
        connectionModel: 'Provider records plus manual config, webhook setup, and stream-specific test messaging.',
        verificationModel: 'Do not treat a provider as verified until the test action succeeds against the intended channel or webhook route.',
        handoff: 'Bind channels and permissions on each agent after the ecosystem-level provider is configured.',
        supportNote: 'Communication integrations are structurally present, but their connect UX is not yet as first-class as calendar or project OAuth.',
        infoFields: [
          { label: 'Cataloged paths', value: 2 },
          { label: 'Configured providers', value: communicationConfigured },
          { label: 'Active providers', value: communicationConnected },
        ],
      },
      {
        key: 'knowledge-vault',
        title: 'Knowledge Vault',
        description: 'Optional Obsidian-style note sync into the existing document, ontology, and memory pipelines.',
        section: 'advanced',
        icon: <KnowledgeVaultIcon />,
        managePath: `/ecosystem/${slug}/settings/knowledge-vault`,
        lifecycle: {
          catalogCount: 1,
          configuredCount: vaultConfigured,
          connectedCount: vaultConnected,
        },
        connectionModel: 'Choose a vault provider, point it at a local path, git checkout, or bridge endpoint, then run a dry-run before importing.',
        verificationModel: 'Treat the stream as verified after health check succeeds and the dry-run shows the intended notes and attachments.',
        handoff: 'Vault content lands inside the standard content, vector, ontology, and optional native memory paths.',
        supportNote: knowledgeVaultConfig?.is_inherited
          ? `Inherited from ${knowledgeVaultConfig.source}.`
          : undefined,
        infoFields: [
          { label: 'Configured', value: vaultConfigured },
          { label: 'Healthy', value: vaultConnected },
          { label: 'Sync mode', value: knowledgeVaultConfig?.config?.sync_mode || 'sync_only' },
          { label: 'Connection mode', value: knowledgeVaultConfig?.config?.connection_mode || 'local' },
        ],
      },
      {
        key: 'mcp',
        title: 'MCP Servers',
        description: 'Advanced tool and resource plane for external systems, remote capabilities, and discovered tool surfaces.',
        section: 'advanced',
        icon: <MCPIcon />,
        managePath: `/ecosystem/${slug}/settings/mcp`,
        lifecycle: {
          catalogCount: mcpDefinitions.length,
          configuredCount: mcpConfigured,
          connectedCount: mcpConnected,
          degradedCount: mcpDegraded,
        },
        connectionModel: 'Register or install server instances, authorize if needed, then sync tools, resources, and prompts.',
        verificationModel: 'Treat MCP as verified only when the instance is healthy and the expected tools are actually discovered.',
        handoff: 'MCP exposure happens through tool surfaces, jobs, and runtime policy rather than simple mailbox-style bindings.',
        supportNote: 'MCP is the broadest integration plane in LaborForge, but it is still an advanced/admin-facing surface rather than a simple consumer-grade connection flow.',
        infoFields: [
          { label: 'Cataloged definitions', value: mcpDefinitions.length },
          { label: 'Configured instances', value: mcpConfigured },
          { label: 'Connected instances', value: mcpConnected },
        ],
      },
      {
        key: 'sso',
        title: 'SSO',
        description: 'Identity providers used for signing users into LaborForge rather than giving agents direct resource access.',
        section: 'advanced',
        icon: <KeyIcon />,
        lifecycle: {
          catalogCount: ssoProviders.length,
          configuredCount: ssoConfigured,
        },
        connectionModel: 'Seeded OAuth/OIDC provider config and auth-page buttons rather than ecosystem provider CRUD.',
        verificationModel: 'Verification requires staging or public-domain callback tests because local domains are not sufficient for some providers.',
        handoff: 'SSO is an identity stream, not an agent binding stream.',
        supportNote: 'SSO is implemented separately from ecosystem provider connections. It belongs in the integration inventory but not in the agent-resource workflow.',
        infoFields: [
          { label: 'Active providers', value: ssoConfigured },
          { label: 'Surface', value: 'Login and registration' },
          { label: 'Management model', value: 'Seeded/system-managed' },
        ],
      },
    ];
  }, [
    calendarProviders,
    calendarTypes,
    communicationProviders,
    emailProviders,
    emailTypes,
    mcpDefinitions,
    mcpServers,
    projectProviders,
    projectTypes,
    slug,
    ssoProviders,
    watchSummaryByProviderType,
  ]);

  const firstClassCards = streamCards.filter((card) => card.section === 'first-class');
  const advancedCards = streamCards.filter((card) => card.section === 'advanced');

  return (
    <Box>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', mb: 3, gap: 2, flexWrap: 'wrap' }}>
        <Box>
          <Typography variant="h5" gutterBottom>
            Integrations
          </Typography>
          <Typography variant="body2" color="text.secondary">
            One inventory for what is cataloged, configured, connected, and ready to hand off to agents.
          </Typography>
        </Box>
        <Button
          variant="contained"
          startIcon={<IntegrationsIcon />}
          onClick={() => navigate(`/ecosystem/${slug}/agents`)}
        >
          Review Agents
        </Button>
      </Box>

      <IntegrationLifecycleLegend />

      <Alert severity="info" sx={{ mb: 3 }}>
        This hub reuses the current provider and MCP systems. It does not replace the detail tabs.
        Use it to understand readiness and move into the right workflow.
      </Alert>

      {commsStrategySummary && (
        <Alert
          severity={commsStrategySummary.degradation?.active ? 'warning' : 'success'}
          sx={{ mb: 3 }}
          action={
            <Button color="inherit" size="small" onClick={() => navigate(`/ecosystem/${slug}/settings/comms-strategy`)}>
              Open Comms Strategy
            </Button>
          }
        >
          Comms strategy is {commsStrategySummary.config?.enabled ? 'enabled' : 'disabled'} with{' '}
          {commsStrategySummary.preview?.due_count || 0} due lane(s) and{' '}
          {commsStrategySummary.recent_executions?.length || 0} recent execution record(s).
        </Alert>
      )}

      <Typography component="h3" variant="h6" sx={{ mb: 2 }}>
        First-Class Integration Streams
      </Typography>
      <Grid container spacing={2} sx={{ mb: 4 }}>
        {firstClassCards.map((card) => {
          const readiness = getIntegrationReadiness(card.lifecycle);

          return (
            <Grid item xs={12} md={6} xl={3} key={card.key}>
              <ProviderCard
                name={card.title}
                description={card.description}
                icon={card.icon}
                leftBadges={[
                  {
                    label: getIntegrationReadinessLabel(readiness),
                    color: getIntegrationReadinessColor(readiness),
                  },
                ]}
                infoFields={card.infoFields}
                actions={
                  card.managePath
                    ? [
                        {
                          label: 'Manage',
                          icon: <CloudIcon />,
                          onClick: () => navigate(card.managePath!),
                        },
                        {
                          label: 'Agents',
                          icon: <IntegrationsIcon />,
                          onClick: () => navigate(`/ecosystem/${slug}/agents`),
                        },
                      ]
                    : []
                }
              >
                <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
                  <strong>Connection:</strong> {card.connectionModel}
                </Typography>
                <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
                  <strong>Verify:</strong> {card.verificationModel}
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  <strong>Agent handoff:</strong> {card.handoff}
                </Typography>
                {card.supportNote && (
                  <Alert severity="info" sx={{ mt: 2 }}>
                    {card.supportNote}
                  </Alert>
                )}
              </ProviderCard>
            </Grid>
          );
        })}
      </Grid>

      <Typography component="h3" variant="h6" sx={{ mb: 2 }}>
        Advanced and Platform Integration Streams
      </Typography>
      <Grid container spacing={2}>
        {advancedCards.map((card) => {
          const readiness = getIntegrationReadiness(card.lifecycle);

          return (
            <Grid item xs={12} md={6} xl={3} key={card.key}>
              <ProviderCard
                name={card.title}
                description={card.description}
                icon={card.icon}
                leftBadges={[
                  {
                    label: getIntegrationReadinessLabel(readiness),
                    color: getIntegrationReadinessColor(readiness),
                  },
                ]}
                infoFields={card.infoFields}
                actions={
                  card.managePath
                    ? [
                        {
                          label: 'Manage',
                          icon: <CloudIcon />,
                          onClick: () => navigate(card.managePath!),
                        },
                      ]
                    : []
                }
              >
                <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
                  <strong>Connection:</strong> {card.connectionModel}
                </Typography>
                <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
                  <strong>Verify:</strong> {card.verificationModel}
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  <strong>Operator note:</strong> {card.handoff}
                </Typography>
                {card.supportNote && (
                  <Alert severity="info" sx={{ mt: 2 }}>
                    {card.supportNote}
                  </Alert>
                )}
              </ProviderCard>
            </Grid>
          );
        })}
      </Grid>
    </Box>
  );
}
