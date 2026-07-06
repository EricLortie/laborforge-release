import React, { useEffect, useState } from 'react'
import {
  Alert,
  Box,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { Navigate, Route, Routes, useNavigate } from 'react-router-dom'
import {
  api,
  getAgents,
  getDefaultModels,
  getProviders,
  getSettings,
  getToolRegistry
} from '../api'
import { DiscoveryPageHeader } from '../components/common'
import { useEcosystem } from '../components/EcosystemProvider'
import { CategoryManagement } from '../components/file-processing/CategoryManagement'
import { LoadingIndicator } from '../components/loading'
import { OAuth2ClientSettings } from '../components/oauth2'
import { useSession } from '../components/SessionManager'
import CompositionTab from '../components/settings/CompositionTab'
import EcosystemImportTab from '../components/settings/EcosystemImportTab'
import EvalsTab from '../components/settings/EvalsTab'
import EvalRunsView from '../components/settings/EvalRunsView'
import {
  ActivityControlTab,
  CalendarProvidersTab,
  CommsStrategyTab,
  CommunicationProvidersTab,
  DatabaseTab,
  DonatedKeysSettingsTab,
  DonationsSettingsTab,
  EcosystemSettingsTab,
  EmailProvidersTab,
  ExternalAgentsTab,
  FileStorageTab,
  IntegrationsHubTab,
  JobsTaxonomyTab,
  KnowledgeVaultTab,
  MCPServerTab,
  MessagingProvidersTab,
  SocialPublishingTab,
  ModelConfigurationTab,
  OpenClawTab,
  PhoneProvidersTab,
  PrivacyTab,
  ProjectProvidersTab,
  ProviderConfigurationTab,
  SecretsProvidersTab,
  SystemAgentRolesTab,
  SystemConfigurationTab,
  TestsTab,
  UserProfileTab
} from '../components/settings/index'
import NotificationPreferencesTab from '../components/settings/NotificationPreferencesTab'
import PromptsTab from '../components/settings/PromptsTab'
import ResourceManagementTab from '../components/settings/ResourceManagementTab'
import KeyboardShortcutsTab from '../components/settings/KeyboardShortcutsTab'
import SettingsMobileBottomNav from '../components/settings/SettingsMobileBottomNav'
import SettingsSaveBar from '../components/settings/SettingsSaveBar'
import SettingsSidebar from '../components/settings/SettingsSidebar'
import { isAdminEcosystem } from '../constants/ecosystems'
import { SettingsProvider } from '../contexts/SettingsContext'
import type { Agent, Settings } from '../types'
import EcosystemJobsPage from './EcosystemJobsPage'


// Extend Settings type to include model_errors
type SettingsWithErrors = Settings & {
  model_errors: Record<string, string>
}

export default function SettingsPage() {
  const theme = useTheme();
  const navigate = useNavigate();
  const { loading: ecosystemLoading, error: ecosystemError, id: ecosystemId, userRole, slug: ecosystemSlug } = useEcosystem();
  const { user } = useSession();
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));

  // Determine access levels
  // Admin ecosystem (ID 1) users and superusers get system settings access
  const canAccessSystemSettings = userRole === 'superuser' || isAdminEcosystem(ecosystemId);
  // All ecosystems can view provider and tool tabs, but only admin ecosystem/superusers can configure them
  const canAccessEcosystemSettings = true;

  // Fetch settings data
  const { data: settings, isLoading: settingsLoading, error: settingsError } = useQuery({
    queryKey: ['settings'],
    queryFn: () => getSettings(),
      enabled: !ecosystemLoading && !!ecosystemId,
  });

  // Fetch agents data
  const { data: agents, isLoading: agentsLoading, error: agentsError } = useQuery({
    queryKey: ['agents'],
    queryFn: () => getAgents(),
      enabled: !ecosystemLoading && !!ecosystemId,
  });

  // Fetch real provider configurations with API key status from settings API
  const { data: providersResponse, isLoading: providersLoading, error: providersError } = useQuery({
    queryKey: ['ecosystem-providers', ecosystemId],
    queryFn: () => getProviders(),
    enabled: !ecosystemLoading && !!ecosystemId,
  });

  // Extract providers data from the ecosystem API response
  const providers = providersResponse?.data || {};
  
  // Debug logging for providers data
  console.log('SettingsPage - ecosystem providers response:', providersResponse);
  console.log('SettingsPage - extracted ecosystem providers:', providers);
  console.log('SettingsPage - providers type:', typeof providers);

  // Fetch MCP tool registry for this ecosystem (MCP-first)
  const { data: toolsResponse, isLoading: toolsLoading, error: toolsError } = useQuery({
    queryKey: ['tools-registry', ecosystemId],
    queryFn: () => getToolRegistry({ ecosystem_id: ecosystemId }),
    enabled: !ecosystemLoading && !!ecosystemId,
  });

  const tools = toolsResponse?.data || [];

  // Fetch default models data
  const { data: defaultModelsResponse, isLoading: defaultModelsLoading, error: defaultModelsError } = useQuery({
    queryKey: ['default-models', ecosystemId],
    queryFn: () => getDefaultModels(),
    enabled: !ecosystemLoading && !!ecosystemId,
  });

  // Extract default models data from the response
  const defaultModels = defaultModelsResponse?.data || {};
  
  // Debug logging for default models data
  console.log('SettingsPage - defaultModelsResponse:', defaultModelsResponse);
  console.log('SettingsPage - extracted default models:', defaultModels);
  console.log('SettingsPage - default models type:', typeof defaultModels);

  // Show loading state
  if (ecosystemLoading || settingsLoading || agentsLoading || providersLoading || toolsLoading || defaultModelsLoading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '50vh' }}>
        <LoadingIndicator variant="page" message="Loading settings..." />
      </Box>
    );
  }

  // Show error state
  if (ecosystemError || settingsError || agentsError || providersError || toolsError || defaultModelsError) {
    const errorMessage = 
      (typeof ecosystemError === 'string' ? ecosystemError : ecosystemError?.message) || 
      (typeof settingsError === 'string' ? settingsError : settingsError?.message) || 
      (typeof agentsError === 'string' ? agentsError : agentsError?.message) || 
      (typeof providersError === 'string' ? providersError : providersError?.message) || 
      (typeof toolsError === 'string' ? toolsError : toolsError?.message) ||
      (typeof defaultModelsError === 'string' ? defaultModelsError : defaultModelsError?.message) || 
      'Failed to load settings';
    
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error">
          {errorMessage}
        </Alert>
      </Box>
    );
  }

  // Extract data from API responses
  const settingsData = settings?.data;
  const agentsData = agents?.data || [];

  // Prepare initial settings with model_errors and required fields
  const initialSettings: SettingsWithErrors = {
    default_agent: settingsData?.default_agent || '1',
    available_models: settingsData?.available_models || {},
    providers: settingsData?.providers || {},
    ...(settingsData || {}),
    model_errors: {} // Initialize with empty model_errors
  };

  return (
    <SettingsProvider 
      initialSettings={initialSettings}
      initialProviders={providers || {}}
      initialTools={tools || []}
      initialDefaultModels={defaultModels || {}}
    >
      <Box sx={{ display: 'flex', height: '100vh', overflow: 'hidden' }}>
        {/* Left Sidebar Navigation (Desktop) */}
        <SettingsSidebar
          canAccessSystemSettings={canAccessSystemSettings}
          canAccessEcosystemSettings={canAccessEcosystemSettings}
        />

        {/* Main Content Area */}
        <Box 
          sx={{ 
            flex: 1, 
            display: 'flex',
            flexDirection: 'column',
            overflow: 'auto',
            bgcolor: 'background.default',
            p: 3,
            pb: isMobile ? 17 : 3, // Extra padding on mobile for both navs (64px main + 56px settings = 120px ≈ 17 spacing units)
          }}
        >
            <DiscoveryPageHeader
              title="Settings"
              description={
                canAccessSystemSettings
                  ? 'Manage platform, ecosystem, provider, model, and policy configuration using the authenticated settings shell.'
                  : 'Manage ecosystem, provider, model, and policy configuration using the authenticated settings shell.'
              }
              size="sm"
              marginBottom={2}
            />
            {/* Sticky Save Bar - Always visible at top */}
            <SettingsSaveBar />
            
            <Routes>
              {/* Notifications */}
              <Route path="notifications" element={<NotificationPreferencesTab />} />

              {/* System (Admin Only) */}
              {canAccessSystemSettings && (
                <>
                  <Route 
                    path="system" 
                    element={
                      <SystemConfigurationTab
                        form={initialSettings}
                        agents={agentsData}
                        onFieldChange={() => {}}
                        onNestedFieldChange={() => {}}
                      />
                    } 
                  />
                  <Route path="jobs-taxonomy" element={<JobsTaxonomyTab />} />
                  <Route path="oauth2" element={<OAuth2ClientSettings />} />
                  <Route path="tests" element={<TestsTab />} />
                  <Route path="ecosystem-import" element={<EcosystemImportTab />} />
                  <Route path="openclaw" element={<OpenClawTab />} />
                  <Route path="external-agents" element={<ExternalAgentsTab />} />
                </>
              )}

              {/* Ecosystem */}
              <Route path="ecosystem" element={<EcosystemSettingsTab />} />
              <Route path="composition" element={<CompositionTab />} />
              <Route path="evals" element={<EvalsTab />} />
              <Route path="evals/:slug" element={<EvalRunsView />} />
              <Route path="system-agent-roles" element={<SystemAgentRolesTab />} />
              <Route path="privacy" element={<PrivacyTab />} />
              <Route path="categories" element={<CategoryManagement />} />
              <Route path="activity-control" element={<ActivityControlTab />} />
              <Route path="donations" element={<DonationsSettingsTab />} />
              <Route path="donated-keys" element={<DonatedKeysSettingsTab />} />
              <Route path="resource-management" element={<ResourceManagementTab />} />
              <Route path="keyboard-shortcuts" element={<KeyboardShortcutsTab />} />
              <Route path="comms-strategy" element={<CommsStrategyTab />} />
              <Route path="jobs" element={<EcosystemJobsPage />} />

              {/* Providers */}
              {canAccessEcosystemSettings && (
                <>
                  <Route path="integrations" element={<IntegrationsHubTab />} />
                  <Route path="providers" element={<ProviderConfigurationTab />} />
                  <Route path="file-storage" element={<FileStorageTab />} />
                  <Route path="email" element={<EmailProvidersTab />} />
                  <Route path="communication" element={<CommunicationProvidersTab />} />
                  <Route path="messaging" element={<MessagingProvidersTab />} />
                  <Route path="social" element={<SocialPublishingTab />} />
                  <Route path="calendar" element={<CalendarProvidersTab />} />
                  <Route path="projects" element={<ProjectProvidersTab />} />
                  <Route path="knowledge-vault" element={<KnowledgeVaultTab />} />
                  <Route path="phone" element={<PhoneProvidersTab />} />
                  <Route path="mcp" element={<MCPServerTab />} />
                  <Route path="database" element={<DatabaseTab />} />
                  <Route path="secrets" element={<SecretsProvidersTab />} />
                </>
              )}

              {/* AI & ML */}
              <Route path="models" element={<ModelConfigurationTab />} />
              <Route path="prompts" element={<PromptsTab />} />
              {/* MCP-first: legacy /settings/tools -> /settings/mcp */}
              {canAccessEcosystemSettings && (
                <Route
                  path="tools"
                  element={<Navigate to={`/ecosystem/${ecosystemSlug}/settings/mcp`} replace />}
                />
              )}

              {/* Default redirect to first available page */}
              <Route 
                path="*" 
                element={
                  <Navigate 
                    to={
                      canAccessSystemSettings 
                        ? `/ecosystem/${ecosystemSlug}/settings/system` 
                        : `/ecosystem/${ecosystemSlug}/settings/ecosystem`
                    } 
                    replace 
                  />
                } 
              />
            </Routes>
        </Box>

        {/* Mobile Bottom Navigation */}
        {isMobile && (
          <SettingsMobileBottomNav
            canAccessSystemSettings={canAccessSystemSettings}
            canAccessEcosystemSettings={canAccessEcosystemSettings}
          />
        )}
      </Box>
    </SettingsProvider>
  );
} 