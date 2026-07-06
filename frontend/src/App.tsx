import React, { Suspense, useEffect, useMemo, useState } from 'react'
import { Box, CssBaseline, LinearProgress, ThemeProvider } from '@mui/material'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Navigate,
  Outlet,
  Route,
  Routes,
  useLocation,
  useParams
} from 'react-router-dom'
import { api } from './api'
import { getEcosystemFromHost } from './utils/ecosystemFromHost'
import { DebugOverlayInterceptor } from './components/debug/DebugOverlayInterceptor'
import { GlobalDebugOverlay } from './components/debug/GlobalDebugOverlay'
import { EcosystemProvider, useEcosystem, useOptionalEcosystem } from './components/EcosystemProvider'
import { LoadingIndicator, RouteTransitionIndicator, LoadingRecipeRegistrar } from './components/loading'
import ErrorBoundary from './components/ErrorBoundary'
import { GameThemeProvider } from './components/game'
import { resolveEcosystemTheme, useAdminTheme, type EcosystemThemeConfig } from './components/game/theme'
import { GoogleAnalyticsProvider } from './components/GoogleAnalyticsProvider'
import { MobileBottomNav, MobileChatLauncher } from './components/layout/MobileBottomNav'
import { MobileTopBar } from './components/layout/MobileTopBar'
// LoggingDashboard is lazy-loaded below with the page components
import { MCPUIProvider } from './components/mcp'
import { AdminEcosystemStatusBanner, SitewideNoticeBanner } from './components/notices'
import { PasswordGate } from './components/PasswordGate'
import { DiscoverEcosystemContentPathRedirect } from './components/discovery/DiscoverEcosystemContentPathRedirect'
import ProtectedRoute from './components/ProtectedRoute'
import { PublicLayout } from './components/public/PublicLayout'
import { PublicNotFoundPage } from './components/public/PublicNotFoundPage'
import { SessionProvider, useSession } from './components/SessionManager'
import { UserProfileTab } from './components/settings/index'
import Sidebar from './components/Sidebar'
import { GlobalSearchPalette } from './components/search/GlobalSearchPalette'
import { useHotkeys, useGlobalHotkeyActions, useVoiceHotkeyActions, useGamepad, useSpatialNav } from './hotkeys'
import { useAuthenticatedNav } from './hooks/useAuthenticatedNav'
import { ToastProvider, useToast } from './components/ToastContext'
import { PersistentVoiceBar } from './components/voice/PersistentVoiceBar'
import { ApprovalToastProvider } from './components/ApprovalToastContext'
import { ConversationsProvider } from './contexts/ConversationsContext'
import { DebugOverlayProvider } from './contexts/DebugOverlayContext'
import { NotificationsProvider } from './contexts/NotificationsContext'
import { SidebarChatProvider } from './contexts/SidebarChatContext'
import { SidebarOffsetProvider } from './contexts/SidebarOffsetContext'
import { ChatFocusProvider } from './contexts/ChatFocusContext'
import { VoiceSessionProvider, useVoiceSession } from './contexts/VoiceSessionContext'
import { PublicSidebarChatProvider } from './contexts/PublicSidebarChatContext'
import './styles/button-contrast-fix.css'
import './styles/print.css'
import { getTheme } from './theme'
import type { BrandPalette } from './theme'
import {
  inferUIControlPageType,
  useUIControl,
  useUIControlCallbacks
} from './webmcp/useUIControl'
import { recordStartupTelemetry, startStartupSpan } from './utils/startupTelemetry'
import { useLoadingLifecycleStore } from './stores/loadingLifecycleStore'
import { useDocumentTitle, inferWorkspaceTitle } from './hooks/useDocumentTitle'

type IdleWindow = Window & typeof globalThis & {
  requestIdleCallback?: (callback: () => void, options?: { timeout: number }) => number
  cancelIdleCallback?: (handle: number) => void
}

// ---------------------------------------------------------------------------
// Code-split pages via React.lazy -- only the matched route's chunk is loaded
// on first paint, eliminating the Vite cold-start cascade that causes white
// screens when 50+ modules must be transformed before React can mount.
// ---------------------------------------------------------------------------
async function withImportTimeout<T>(promise: Promise<T>, ms: number): Promise<T> {
  let timeoutId: number | undefined
  try {
    return await Promise.race([
      promise,
      new Promise<T>((_, reject) => {
        timeoutId = window.setTimeout(
          () => reject(new Error(`Route chunk import timed out after ${ms}ms`)),
          ms,
        )
      }),
    ])
  } finally {
    if (timeoutId !== undefined) {
      window.clearTimeout(timeoutId)
    }
  }
}

const LAZY_IMPORT_TIMEOUT_MS = 20_000

async function lazyRetry<T>(loader: () => Promise<T>, retries = 2, delayMs = 250): Promise<T> {
  let lastError: unknown
  const { setRowStatus, completePlatformStep } = useLoadingLifecycleStore.getState()
  setRowStatus('route', 'active', { activate: true })

  for (let attempt = 0; attempt <= retries; attempt += 1) {
    try {
      const result = await withImportTimeout(loader(), LAZY_IMPORT_TIMEOUT_MS)
      completePlatformStep('route')
      return result
    } catch (error) {
      lastError = error
      if (attempt === retries) {
        setRowStatus('route', 'failed')
        throw error
      }
      await new Promise((resolve) => window.setTimeout(resolve, delayMs * (attempt + 1)))
    }
  }

  throw lastError instanceof Error ? lastError : new Error('Lazy import failed')
}

const lazyPage = <T extends { default: React.ComponentType<any> }>(
  loader: () => Promise<T>
) => React.lazy(() => lazyRetry(loader))

const named = <T,>(loader: () => Promise<Record<string, T>>, name: string) =>
  React.lazy(() =>
    lazyRetry(loader).then(m => ({ default: (m as any)[name] as React.ComponentType }))
  )

function warmCriticalPublicRoutes() {
  const finishSpan = startStartupSpan('public-route-warmup')
  void Promise.allSettled([
    import('./pages/LandingPage'),
    import('./pages/DiscoverPage'),
    import('./pages/DiscoverAgentsPage'),
    import('./pages/DiscoverJobsPage'),
    import('./pages/DiscoverWorkflowsPage'),
    import('./pages/PublicDashboardPage'),
    import('./pages/PublicEcosystemPage'),
    import('./pages/PublicAgentPage'),
    import('./pages/PublicSocialFeedPage'),
    import('./pages/PublicConversationsPage'),
    import('./pages/PublicStatusPage'),
    import('./pages/discover'),
  ]).then((results) => {
    const rejected = results.filter((result) => result.status === 'rejected').length
    finishSpan({
      result: rejected === 0 ? 'ok' : 'partial',
      rejected,
      loaded: results.length - rejected,
    })
  })
}

const AcceptInvitePage = React.lazy(() => import('./pages/AcceptInvitePage'))
const AdminConsentConditionsPage = React.lazy(() => import('./pages/AdminConsentConditionsPage'))
const AdminIntegrityPage = React.lazy(() => import('./pages/AdminIntegrityPage'))
const EcosystemConsentConditionsPage = React.lazy(() => import('./pages/EcosystemConsentConditionsPage'))
const MemoryMetricsPage = React.lazy(() => import('./pages/MemoryMetricsPage'))
const AgentEditPage = React.lazy(() => import('./pages/AgentEditPage'))
const AgentialWorkflowsDashboard = React.lazy(() => import('./pages/AgentialWorkflowsDashboard'))
const AgentsPage = React.lazy(() => import('./pages/AgentsPage'))
const OperatingModesPage = React.lazy(() => import('./pages/OperatingModesPage'))
const AgentStatsPage = React.lazy(() => import('./pages/AgentStatsPage'))
const AgentViewPage = React.lazy(() => import('./pages/AgentViewPage'))
const EcosystemScoreboardPage = React.lazy(() => import('./pages/EcosystemScoreboardPage'))
const ChatPage = React.lazy(() => import('./pages/ChatPage'))
const ContentPage = React.lazy(() => import('./pages/ContentPage'))
const ConversationChatPage = React.lazy(() => import('./pages/ConversationChatPage'))
const ConversationsPage = React.lazy(() => import('./pages/ConversationsPage'))
const ConversationViewerPage = React.lazy(() => import('./pages/ConversationViewerPage'))
const CostAnalyticsPage = React.lazy(() => import('./pages/CostAnalyticsPage'))
const DashboardPage = React.lazy(() => import('./pages/DashboardPage'))
const DesignStudioPage = React.lazy(() => import('./pages/DesignStudioPage'))
const DiagnosticsPage = React.lazy(() => import('./pages/DiagnosticsPage'))
const DiscoverAudioPage = named(() => import('./pages/discover'), 'DiscoverAudioPage')
const DiscoverImagesPage = named(() => import('./pages/discover'), 'DiscoverImagesPage')
const DiscoverProjectsPage = named(() => import('./pages/discover'), 'DiscoverProjectsPage')
const DiscoverVideosPage = named(() => import('./pages/discover'), 'DiscoverVideosPage')
const PublicProjectDetailPage = named(() => import('./pages/discover'), 'PublicProjectDetailPage')
const PublicChatPage = lazyPage(() => import('./pages/PublicChatPage'))
const DiscoverAgentsPage = named(() => import('./pages/DiscoverAgentsPage'), 'DiscoverAgentsPage')
const DiscoverJobsPage = named(() => import('./pages/DiscoverJobsPage'), 'DiscoverJobsPage')
const DiscoverPage = named(() => import('./pages/DiscoverPage'), 'DiscoverPage')
const DiscoverSkillsPage = named(() => import('./pages/DiscoverSkillsPage'), 'DiscoverSkillsPage')
const DiscoverUserProfilePage = named(() => import('./pages/DiscoverUserProfilePage'), 'DiscoverUserProfilePage')
const DiscoverWorkflowsPage = named(() => import('./pages/DiscoverWorkflowsPage'), 'DiscoverWorkflowsPage')
const WorkflowDetailPage = named(() => import('./pages/WorkflowDetailPage'), 'WorkflowDetailPage')
const EcosystemAdminInvitesPage = React.lazy(() => import('./pages/EcosystemAdminInvitesPage'))
const EcosystemAdminUsersPage = React.lazy(() => import('./pages/EcosystemAdminUsersPage'))
const GutcheckPanel = React.lazy(() => import('./pages/GutcheckPanel'))
const ForgotPasswordPage = React.lazy(() => import('./pages/ForgotPasswordPage'))
const LogoutPage = React.lazy(() => import('./pages/LogoutPage'))
const InsertTokensPage = React.lazy(() => import('./pages/InsertTokensPage'))
const PricingPage = React.lazy(() => import('./pages/PricingPage'))
const IntegrationOAuthCallbackPage = React.lazy(() => import('./pages/IntegrationOAuthCallbackPage'))
const JobDetailPage = named(() => import('./pages/JobDetailPage'), 'JobDetailPage')
const LandingPage = lazyPage(() => import('./pages/LandingPage'))
const LegacyEcosystemsRedirect = React.lazy(() => import('./pages/LegacyEcosystemsRedirect'))
const LoginPage = React.lazy(() => import('./pages/LoginPage'))
const MagicLinkVerifyPage = React.lazy(() => import('./pages/MagicLinkVerifyPage'))
const ConsoleLaunchPage = React.lazy(() => import('./pages/ConsoleLaunchPage'))
const MCPRegistryPage = React.lazy(() => import('./pages/MCPRegistryPage'))
const MCPServersPage = React.lazy(() => import('./pages/MCPServersPage'))
const GlossaryPage = React.lazy(() => import('./pages/GlossaryPage'))
const OntologyPage = React.lazy(() => import('./pages/OntologyPage'))
const MemoriesPage = React.lazy(() => import('./pages/MemoriesPage'))
const MonitoringPage = React.lazy(() => import('./pages/MonitoringPage'))
const MyEcosystemsPage = React.lazy(() => import('./pages/MyEcosystemsPage'))
const NotificationsPage = React.lazy(() => import('./pages/NotificationsPage'))
const OnboardingErrorPage = React.lazy(() => import('./pages/OnboardingErrorPage'))
const OnboardingSuccessPage = React.lazy(() => import('./pages/OnboardingSuccessPage'))
const PlatformLoginPage = React.lazy(() => import('./pages/PlatformLoginPage'))
const PostDetailPage = React.lazy(() => import('./pages/PostDetailPage'))
const PromptDebuggerPage = React.lazy(() => import('./pages/PromptDebuggerPage'))
const PublicAgentPage = named(() => import('./pages/PublicAgentPage'), 'PublicAgentPage')
const PublicContentDirectoryPage = React.lazy(() => import('./pages/PublicContentDirectoryPage'))
const PublicContentPage = named(() => import('./pages/PublicContentPage'), 'PublicContentPage')
const PublicCollectionsPage = React.lazy(() => import('./pages/PublicCollectionsPage'))
const PublicCollectionDetailPage = React.lazy(() => import('./pages/PublicCollectionDetailPage'))
const PublicContentViewPage = named(() => import('./pages/PublicContentViewPage'), 'PublicContentViewPage')
const PublicConversationPage = React.lazy(() => import('./pages/PublicConversationPage'))
const PublicConversationsPage = lazyPage(() => import('./pages/PublicConversationsPage'))
const PublicDashboardPage = lazyPage(() => import('./pages/PublicDashboardPage'))
const PublicDiagnosticsPage = named(() => import('./pages/PublicDiagnosticsPage'), 'PublicDiagnosticsPage')
const PublicEcosystemPage = named(() => import('./pages/PublicEcosystemPage'), 'PublicEcosystemPage')
const PublicMCPServersPage = lazyPage(() => import('./pages/PublicMCPServersPage'))
const FollowingFeedPage = lazyPage(() => import('./pages/FollowingFeedPage'))
const PublicSocialFeedPage = lazyPage(() => import('./pages/PublicSocialFeedPage'))
const PublicSocialPostPage = React.lazy(() => import('./pages/PublicSocialPostPage'))
const PublicSocialRoomsPage = React.lazy(() => import('./pages/PublicSocialRoomsPage'))
const PublicStatusPage = lazyPage(() => import('./pages/PublicStatusPage'))
const PublicStatsPage = lazyPage(() => import('./pages/PublicStatsPage'))
const RegistrationPage = React.lazy(() => import('./pages/RegistrationPage'))
const ResetPasswordPage = React.lazy(() => import('./pages/ResetPasswordPage'))
const SchemaVisualizerPage = React.lazy(() => import('./pages/SchemaVisualizerPage'))
const SettingsPage = React.lazy(() => import('./pages/SettingsPage'))
const SkillDetailPage = named(() => import('./pages/SkillDetailPage'), 'SkillDetailPage')
const SocialFeedPage = React.lazy(() => import('./pages/SocialFeedPage'))
const SocialRoomsPage = React.lazy(() => import('./pages/SocialRoomsPage'))
const SSOCallbackPage = React.lazy(() => import('./pages/SSOCallbackPage'))
const SuperadminEcosystemOnboardingPage = React.lazy(() => import('./pages/SuperadminEcosystemOnboardingPage'))
const SuperadminUsersPage = React.lazy(() => import('./pages/SuperadminUsersPage'))
const ThemeQAPage = React.lazy(() => import('./pages/ThemeQAPage'))
const AvatarWorkbenchPage = React.lazy(() => import('./pages/dev/AvatarWorkbenchPage'))
const TaskDetailPage = React.lazy(() => import('./pages/TaskDetailPage'))
const TasksDashboardPage = React.lazy(() => import('./pages/TasksDashboardPage'))
const TasksPageEnhanced = React.lazy(() => import('./pages/TasksPageEnhanced'))
const TimelinePage = React.lazy(() => import('./pages/TimelinePage'))
const ActivityPage = React.lazy(() => import('./pages/ActivityPage'))
const TracePage = React.lazy(() => import('./pages/TracePage'))
const VectorDBPage = React.lazy(() => import('./pages/VectorDBPage'))
const WorkflowBuilderPage = React.lazy(() => import('./pages/WorkflowBuilderPage'))
const WorkflowsListPage = React.lazy(() => import('./pages/WorkflowsListPage'))
const LoggingDashboardLazy = React.lazy(() => import('./components/LoggingDashboard'))

/**
 * Admin Theme Provider
 *
 * Fetches the admin ecosystem's theme and uses it as the site-wide default.
 * This enables the admin ecosystem to control the platform's default look.
 */
function AdminThemeProvider({
  mode,
  children,
}: {
  mode: 'light' | 'dark'
  children: React.ReactNode
}) {
  const { adminPreset, isLoading } = useAdminTheme()

  // Use admin preset as the site-wide default
  // This will be overridden by ecosystem-specific wrappers when appropriate
  return (
    <GameThemeProvider
      preset={adminPreset}
      enableGameMode={mode === 'dark'}
    >
      {children}
    </GameThemeProvider>
  )
}



export default function App() {
  // 1) Load saved theme or default to dark (platform default)
  const [mode, setMode] = useState<'light' | 'dark'>(() =>
    (localStorage.getItem('theme') as 'light' | 'dark') || 'dark'
  )

  // 2) Persist theme choice
  useEffect(() => {
    localStorage.setItem('theme', mode)
  }, [mode])

  // 3) Toggle function for Sidebar
  const toggleTheme = () =>
    setMode(prev => (prev === 'light' ? 'dark' : 'light'))

  // 4) Base MUI theme (may be overridden within scoped route wrappers)
  const theme = useMemo(() => getTheme(mode), [mode])

  // 5) Check if we're on a subdomain for subdomain-based routing
  const hostInfo = useMemo(() => getEcosystemFromHost(), [])
  const isSubdomainRouting = !hostInfo.usePathRouting && hostInfo.slug !== null

  useEffect(() => {
    useLoadingLifecycleStore.getState().markShellReady()

    recordStartupTelemetry('app-mounted', {
      subdomainRouting: isSubdomainRouting,
      hostSlug: hostInfo.slug ?? null,
      mode,
    })

    const idleWindow = window as IdleWindow
    const warm = () => {
      const finishWarmStatus = startStartupSpan('public-status-wakeup')
      warmCriticalPublicRoutes()
      void api.get('/api/public/status', { timeout: 4000, skipDebugCapture: true } as any)
        .then((response) => {
          finishWarmStatus({
            result: 'ok',
            status: response.status,
          })
        })
        .catch((error) => {
          finishWarmStatus({
            result: 'error',
            error: error?.code || error?.message || 'unknown',
            status: error?.response?.status ?? null,
          })
        })
    }

    if (typeof idleWindow.requestIdleCallback === 'function') {
      recordStartupTelemetry('public-warmup-scheduled', { strategy: 'idle-callback' })
      const handle = idleWindow.requestIdleCallback(warm, { timeout: 1200 })
      return () => idleWindow.cancelIdleCallback?.(handle)
    }

    recordStartupTelemetry('public-warmup-scheduled', { strategy: 'timeout' })
    const timeoutId = window.setTimeout(warm, 300)
    return () => window.clearTimeout(timeoutId)
  }, [hostInfo.slug, isSubdomainRouting, mode])

  return (
    <ErrorBoundary>
      <ThemeProvider theme={theme}>
        <CssBaseline />
        <AdminThemeProvider mode={mode}>
        <DebugOverlayProvider>
          <SessionProvider>
            <ToastProvider>
            <MCPUIProvider>
            <DebugOverlayInterceptor />
            <GlobalDebugOverlay />
              <GoogleAnalyticsProvider>
              <SidebarOffsetProvider>
                <ChatFocusProvider>
                <PasswordGate>
                <DiscoverEcosystemContentPathRedirect />
                <VoiceSessionProvider>
                <PublicSidebarChatProvider>
                <RouteTransitionIndicator />
                <LoadingRecipeRegistrar />
                <Suspense fallback={<LoadingIndicator variant="route" message="Opening page..." />}>
                <Routes>
                {/* =========================================================
                    SUBDOMAIN ROUTING - Root-level ecosystem routes
                    When on a subdomain (e.g., admin.laborforge.localhost), these
                    routes match at the root level instead of /ecosystem/:slug/*
                    ========================================================= */}
                {isSubdomainRouting && (
                  <>
                    {/* Subdomain auth routes (no auth required) */}
                    <Route path="/login" element={
                      <EcosystemProvider>
                        <LoginPage />
                      </EcosystemProvider>
                    } />
                    <Route path="/register" element={
                      <EcosystemProvider>
                        <RegistrationPage />
                      </EcosystemProvider>
                    } />
                    <Route path="/forgot-password" element={
                      <EcosystemProvider>
                        <ForgotPasswordPage />
                      </EcosystemProvider>
                    } />
                    <Route path="/reset-password" element={
                      <EcosystemProvider>
                        <ResetPasswordPage />
                      </EcosystemProvider>
                    } />
                    <Route path="/accept-invite" element={
                      <EcosystemProvider>
                        <AcceptInvitePage />
                      </EcosystemProvider>
                    } />
                    <Route path="/onboarding-success" element={
                      <EcosystemProvider>
                        <OnboardingSuccessPage />
                      </EcosystemProvider>
                    } />
                    <Route path="/onboarding-error" element={
                      <EcosystemProvider>
                        <OnboardingErrorPage />
                      </EcosystemProvider>
                    } />
                    <Route path="/sso/callback" element={
                      <EcosystemProvider>
                        <SSOCallbackPage />
                      </EcosystemProvider>
                    } />
                    <Route path="/logout" element={<LogoutPage />} />

                    {/* Subdomain PUBLIC routes (no auth required) - ecosystem scoped */}
                    <Route element={<SubdomainPublicWrapper mode={mode} toggleTheme={toggleTheme} />}>
                      {/* Public ecosystem homepage */}
                      <Route index element={<SubdomainPublicHomePage />} />
                      {/* Public agent directory and chat */}
                      <Route path="agents" element={<DiscoverAgentsPage />} />
                      <Route path="agents/:agentSlug" element={<PublicChatPage />} />
                      {/* Back-compat redirects */}
                      <Route path="chat" element={<Navigate to="/agents" replace />} />
                      <Route path="chat/:agentSlug" element={<SubdomainLegacyPublicChatRedirect />} />
                      {/* Public content browsing */}
                      <Route path="content/:category" element={<PublicContentPage />} />
                      <Route path="content/:category/view/:contentId" element={<PublicContentViewPage />} />
                      <Route path="content/:category/:contentSlug" element={<PublicContentViewPage />} />
                      {/* Public social feed */}
                      <Route path="feed" element={<PublicSocialFeedPage />} />
                      <Route path="following" element={<FollowingFeedPage />} />
                      <Route path="feed/:postSlug" element={<PublicSocialPostPage />} />
                      {/* Public rooms */}
                      <Route path="rooms" element={<PublicSocialRoomsPage />} />
                      <Route path="mcp-servers" element={<PublicMCPServersPage />} />
                      <Route path="mcp-servers/:instanceId" element={<PublicMCPServersPage />} />
                      {/* Public conversations (shared links) */}
                      <Route path="conversations" element={<PublicConversationsPage />} />
                    </Route>

                    {/* Subdomain PROTECTED routes (require auth) */}
                    <Route path="/*" element={
                      <EcosystemProvider>
                        <EcosystemBrandThemeWrapper mode={mode}>
                          <ProtectedRoute requireAuth={true}>
                            <NotificationsProvider>
                              <ApprovalToastProvider>
                                <ConversationsProvider>
                                  <Layout toggleTheme={toggleTheme} />
                                </ConversationsProvider>
                              </ApprovalToastProvider>
                            </NotificationsProvider>
                          </ProtectedRoute>
                        </EcosystemBrandThemeWrapper>
                      </EcosystemProvider>
                    }>
                      {/* Protected dashboard routes */}
                      <Route path="dashboard" element={<DashboardPage />} />
                      <Route path="agents" element={<AgentsPage />} />
                      <Route path="consent/conditions" element={<EcosystemConsentConditionsPage />} />
                      <Route path="chat" element={<ChatPage />} />
                      <Route path="manage/content/*" element={<ContentPage />} />
                      <Route path="gallery" element={<Navigate to="manage/content/images" replace />} />
                      <Route path="vector-db" element={<VectorDBPage />} />

                      <Route path="tasks" element={<TasksPageEnhanced />} />
                      <Route path="tasks/dashboard" element={<TasksDashboardPage />} />
                      <Route path="tasks/:taskId" element={<TaskDetailPage />} />
                      <Route path="notifications" element={<NotificationsPage />} />
                      <Route path="monitoring" element={<MonitoringPage />} />
                      <Route path="costs" element={<CostAnalyticsPage />} />

                      <Route path="memory" element={<MemoriesPage />} />
                      <Route path="memories" element={<Navigate to="../memory" replace />} />
                      <Route path="glossary" element={<GlossaryPage />} />
                      <Route path="ontology" element={<OntologyPage />} />
                      <Route path="profile" element={<UserProfileTab />} />
                      <Route path="settings/*" element={<SettingsPage />} />
                      <Route path="design-studio" element={<DesignStudioPage />} />
                      <Route path="database-providers" element={<Navigate to="settings/database" replace />} />
                      <Route path="logging" element={<LoggingDashboardLazy />} />
                      <Route path="logging/trace/:traceId" element={<TracePage />} />
                      <Route path="my-conversations" element={<ConversationsPage />} />
                      <Route path="conversation/:conversationSlug" element={<ConversationChatPage />} />
                      <Route path="summaries" element={<Navigate to="manage/content/summaries" replace />} />
                      <Route path="conversation/:conversationSlug/view" element={<ConversationViewerPage />} />
                      <Route path="agent/new" element={<Navigate to="../../agents/new" replace />} />
                      <Route path="agent/:agentSlug" element={<AgentViewPage />} />
                      <Route path="agent/:agentSlug/stats" element={<AgentStatsPage />} />
                      <Route path="agent/:agentSlug/edit" element={<AgentEditPage />} />
                      <Route path="scoreboard" element={<EcosystemScoreboardPage />} />
                      <Route path="agents/new" element={<AgentEditPage />} />
                      <Route path="timeline" element={<TimelinePage />} />
                      <Route path="activity" element={<ActivityPage />} />
                      <Route path="social" element={<SocialFeedPage />} />
                      <Route path="social/following" element={<FollowingFeedPage />} />
                      <Route path="social/:postSlug" element={<PostDetailPage />} />
                      <Route path="manage/rooms" element={<SocialRoomsPage />} />
                      <Route path="workflows" element={<WorkflowsListPage />} />
                      <Route path="workflows/new" element={<WorkflowBuilderPage />} />
                      <Route path="workflows/:workflowSlug" element={<WorkflowBuilderPage />} />
                      <Route
                        path="workflows/prompt-debugger"
                        element={
                          <ProtectedRoute requireSuperuser={true}>
                            <PromptDebuggerPage />
                          </ProtectedRoute>
                        }
                      />
                      <Route path="system-monitor" element={<AgentialWorkflowsDashboard />} />
                      <Route path="mcp-servers" element={<MCPServersPage />} />
                      <Route path="mcp-servers/:instanceId" element={<MCPServersPage />} />
                      <Route path="mcp-registry" element={<MCPRegistryPage />} />
                      <Route path="integrity" element={
                        <ProtectedRoute requireAdmin={true}>
                          <AdminIntegrityPage />
                        </ProtectedRoute>
                      } />
                      <Route path="admin/consent/conditions" element={
                        <ProtectedRoute requireSuperuser={true}>
                          <AdminConsentConditionsPage />
                        </ProtectedRoute>
                      } />
                      <Route path="memory-metrics" element={
                        <ProtectedRoute requireAdmin={true}>
                          <MemoryMetricsPage />
                        </ProtectedRoute>
                      } />
                      <Route path="conversation-health" element={
                        <ProtectedRoute requireAdmin={true}>
                          <DiagnosticsPage />
                        </ProtectedRoute>
                      } />

                      {/* Ecosystem admin routes - require admin role */}
                      <Route path="admin/users" element={
                        <ProtectedRoute requireAdmin={true}>
                          <EcosystemAdminUsersPage />
                        </ProtectedRoute>
                      } />
                      <Route path="admin/invites" element={
                        <ProtectedRoute requireAdmin={true}>
                          <EcosystemAdminInvitesPage />
                        </ProtectedRoute>
                      } />

                      {/* Gutcheck panel - any authenticated member (API enforces membership) */}
                      <Route path="tools/gutcheck" element={
                        <ProtectedRoute>
                          <GutcheckPanel />
                        </ProtectedRoute>
                      } />

                      {/* Schema Visualizer - superuser only */}
                      <Route path="schema" element={
                        <ProtectedRoute requireSuperuser={true}>
                          <SchemaVisualizerPage mode="admin" />
                        </ProtectedRoute>
                      } />
                      <Route path="theme-qa" element={
                        <ProtectedRoute requireSuperuser={true}>
                          <ThemeQAPage />
                        </ProtectedRoute>
                      } />

                      {/* Ecosystem donation page (/donate canonical; support = alias) */}
                      <Route path="donate" element={<InsertTokensPage />} />
                      <Route path="support" element={<InsertTokensPage />} />

                      {/* Import routes - require admin role */}
                      <Route path="ecosystems" element={
                        <ProtectedRoute requireAdmin={true}>
                          <Navigate to="settings/ecosystem-import" replace />
                        </ProtectedRoute>
                      } />
                    </Route>
                  </>
                )}

                {/* =========================================================
                    PATH-BASED ROUTING - Standard routes (localhost, apex domain)
                    ========================================================= */}
                {/* Root landing page - no auth required */}
                <Route path="/" element={<LandingPage />} />

                {/* Dev tooling — declared at the top level so it's reachable on
                    every host config (path-based AND subdomain routing). The
                    workbench is self-contained: no auth, no LLM, no ecosystem
                    context required. Add other `/dev/*` routes here. */}
                <Route path="/dev/avatar-workbench" element={<AvatarWorkbenchPage />} />

                {/* Convenience redirect: /ecosystem -> public discovery */}
                <Route path="/ecosystem" element={<Navigate to="/discover" replace />} />

                {/* Legacy short-link /e/:slug -> canonical public ecosystem page. */}
                <Route path="/e/:slug" element={<LegacyEcosystemShortLinkRedirect />} />

                {/* Path-based hosts only: timeline is /ecosystem/:slug/timeline (subdomains use /timeline on root) */}
                {!isSubdomainRouting && (
                  <Route
                    path="/timeline"
                    element={<Navigate to="/my/ecosystems" replace />}
                  />
                )}

                {/* Legacy path redirect (plural -> singular) */}
                <Route path="/ecosystems/*" element={<LegacyEcosystemsRedirect />} />

                {/* Desktop Console one-click launch (e.g. ?as=superadmin). Standalone
                    (no PublicLayout chrome) — it verifies the Console then forwards.
                    Inert in a plain browser / on prod: it just falls back to /login. */}
                <Route path="/console/launch" element={<ConsoleLaunchPage />} />

                {/* Public discovery frontend shell (no auth required) */}
                <Route element={<PublicLayout toggleTheme={toggleTheme} />}>
                  <Route path="/login" element={<PlatformLoginPage />} />
                  {/* Magic-link sign-in landing (linked from email) */}
                  <Route path="/login/magic" element={<MagicLinkVerifyPage />} />
                  {/* Register/forgot-password live under `/ecosystem/:slug/...`.
                      On the base domain there's no ecosystem context, so send
                      visitors to the ecosystem picker (which is the `/login`
                      surface) rather than leaving them on an unmatched route. */}
                  <Route path="/register" element={<Navigate to="/login" replace />} />
                  <Route path="/forgot-password" element={<Navigate to="/login" replace />} />
                  {/* Apex account paths have no global surface — send to ecosystem picker. */}
                  <Route path="/profile" element={<Navigate to="/login" replace />} />
                  <Route path="/settings" element={<Navigate to="/login" replace />} />
                  <Route path="/account" element={<Navigate to="/login" replace />} />
                  <Route path="/me" element={<Navigate to="/login" replace />} />
                  <Route path="/preferences" element={<Navigate to="/login" replace />} />
                  <Route path="/notifications" element={<Navigate to="/login" replace />} />
                  <Route path="/status" element={<PublicStatusPage />} />
                  <Route path="/stats" element={<PublicStatsPage />} />
                  <Route path="/dashboard" element={<PublicDashboardPage />} />
                  <Route path="/status/diagnostics" element={<PublicDiagnosticsPage />} />
                  {/* Bookmark / external link alias for diagnostics triage page. */}
                  <Route path="/diagnostics" element={<Navigate to="/status/diagnostics" replace />} />
                  <Route path="/donate" element={<InsertTokensPage />} />
                  {/* Subscription tiers + Stripe checkout/billing-portal entry point */}
                  <Route path="/pricing" element={<PricingPage />} />
                  {/* Legacy path → canonical /donate (keeps old links + the arcade name working) */}
                  <Route path="/insert-tokens-to-continue" element={<Navigate to="/donate" replace />} />
                  {/* Dead link: /talk-to-an-agent was a footer/nav label but never a page.
                      Redirect to the agents directory so bookmarks/external links resolve. */}
                  <Route path="/talk-to-an-agent" element={<Navigate to="/discover/agents" replace />} />
                  {/* Per-tenant public donation pages — resolves ecosystem from URL slug.
                      All forms map to the same arcade UI; the slug is just a route param.
                      /donate is canonical; support + insert-tokens are kept as aliases. */}
                  <Route path="/discover/:ecosystemSlug/donate" element={<InsertTokensPage />} />
                  <Route path="/discover/:ecosystemSlug/support" element={<InsertTokensPage />} />
                  <Route path="/discover/:ecosystemSlug/insert-tokens" element={<InsertTokensPage />} />
                  <Route
                    path="/my/ecosystems"
                    element={
                      <ProtectedRoute requireAuth={true}>
                        <MyEcosystemsPage />
                      </ProtectedRoute>
                    }
                  />
                  <Route path="/discover" element={<DiscoverPage />} />
                  <Route path="/discover/feed" element={<PublicSocialFeedPage />} />
                  <Route path="/discover/following" element={<FollowingFeedPage />} />
                  <Route path="/discover/feed/:postSlug" element={<PublicSocialPostPage />} />
                  <Route path="/discover/rooms" element={<PublicSocialRoomsPage />} />
                  <Route path="/discover/mcp-servers" element={<PublicMCPServersPage />} />
                  <Route path="/discover/mcp-servers/:instanceId" element={<PublicMCPServersPage />} />
                  <Route path="/discover/conversations" element={<PublicConversationsPage />} />
                  <Route path="/discover/content" element={<PublicContentDirectoryPage />} />
                  <Route path="/discover/content/:categorySlug" element={<PublicContentDirectoryPage />} />
                  <Route path="/discover/ecosystem/:slug/collections" element={<LegacyEcosystemCollectionsRedirect />} />
                  <Route path="/discover/ecosystem/:slug/collections/:collectionSlug" element={<LegacyEcosystemCollectionDetailRedirect />} />
                  <Route path="/discover/:ecosystemSlug/collections" element={<PublicCollectionsPage />} />
                  <Route path="/discover/:ecosystemSlug/collections/:collectionSlug" element={<PublicCollectionDetailPage />} />
                  <Route path="/discover/jobs" element={<DiscoverJobsPage />} />
                  <Route path="/discover/jobs/:jobSlug" element={<JobDetailPage />} />
                  <Route path="/discover/workflows" element={<DiscoverWorkflowsPage />} />
                  <Route path="/discover/workflows/:workflowSlug" element={<WorkflowDetailPage />} />
                  <Route path="/discover/skills" element={<DiscoverSkillsPage />} />
                  <Route path="/discover/skills/:skillSlug" element={<SkillDetailPage />} />
                  {/* "media" is an umbrella, not a real gallery — alias it to the
                      canonical images gallery (whose header switches to videos/audio)
                      so the orphan path resolves to content instead of a blank shell. */}
                  <Route path="/discover/media" element={<Navigate to="/discover/images" replace />} />
                  <Route path="/discover/images" element={<DiscoverImagesPage />} />
                  <Route path="/discover/videos" element={<DiscoverVideosPage />} />
                  <Route path="/discover/audio" element={<DiscoverAudioPage />} />
                  <Route path="/discover/projects" element={<DiscoverProjectsPage />} />
                  <Route path="/discover/projects/:projectKey" element={<PublicProjectDetailPage />} />
                  <Route path="/discover/projects/:projectKey/issues/:issueIdentifier" element={<PublicProjectDetailPage />} />
                  {/* Schema visualizer is superuser-only at /ecosystem/:slug/schema */}

                  {/* Public ecosystem routes (scoped brand theme) */}
                  <Route element={<PublicEcosystemBrandThemeWrapper mode={mode} />}>
                    <Route path="/discover/ecosystem/:slug" element={<PublicEcosystemPage />} />
                    <Route path="/discover/ecosystem/:slug/content/:category" element={<PublicContentPage />} />
                    <Route path="/discover/ecosystem/:slug/content/:category/view/:contentId" element={<PublicContentViewPage />} />
                    <Route path="/discover/ecosystem/:slug/content/:category/:contentSlug" element={<PublicContentViewPage />} />
                  </Route>

                  {/* Public agent detail page (scoped brand theme by agent's ecosystem) */}
                  <Route element={<PublicAgentBrandThemeWrapper mode={mode} />}>
                    <Route path="/discover/agent/:slug" element={<PublicAgentPage />} />
                  </Route>
                  {/* Public agent directory */}
                  <Route path="/discover/agents" element={<DiscoverAgentsPage />} />
                  {/* Direct agent chat (legacy/direct link) */}
                  <Route path="/discover/agents/:agentSlug" element={<PublicChatPage />} />
                  {/* Back-compat redirects */}
                  <Route path="/discover/chat" element={<Navigate to="/discover/agents" replace />} />
                  <Route path="/discover/chat/:agentSlug" element={<LegacyPublicChatRedirect />} />
                  <Route path="/share/conversation/:token" element={<PublicConversationPage />} />
                  {/* Public user profiles */}
                  <Route path="/discover/user/:username" element={<DiscoverUserProfilePage />} />
                  {/* Legacy user profile redirect */}
                  <Route path="/users/:username" element={<LegacyUserProfileRedirect />} />
                  {/* Legacy apex-domain agent paths. Subdomain routing serves
                      /agents/:slug at the tenant root; path routing uses
                      /discover/agents/:slug (chat) and /discover/agent/:slug
                      (profile). Without these, laborforge.io/agents/:slug renders
                      only the global bug-report bar. */}
                  {!isSubdomainRouting && (
                    <>
                      <Route path="/agents" element={<Navigate to="/discover/agents" replace />} />
                      <Route path="/agents/:agentSlug" element={<LegacyApexPublicAgentChatRedirect />} />
                      <Route path="/agent/:slug" element={<LegacyApexPublicAgentProfileRedirect />} />
                    </>
                  )}
                  {/* Catch-all for unmatched /discover/* paths. Without this, an
                      orphan public path renders an empty layout outlet — a blank
                      page showing only the global bug-report bar. A real 404 (with
                      the public nav shell) is far more sensible. Ranks below every
                      specific /discover/* route above, so it only catches orphans.
                      Scoped to /discover/* on purpose: a global path="*" would
                      compete with the subdomain-mode protected "/*" catch-all. */}
                  <Route path="/discover/*" element={<PublicNotFoundPage />} />
                </Route>

                {/* Root-level redirects for common routes (redirect to admin ecosystem) */}
                <Route path="/memory" element={<Navigate to="/ecosystem/admin/memory" replace />} />
                <Route path="/memories" element={<Navigate to="/ecosystem/admin/memory" replace />} />

                {/* Superadmin routes - require superuser */}
                <Route path="/superadmin/users" element={
                  <ProtectedRoute requireSuperuser={true}>
                    <SuperadminUsersPage />
                  </ProtectedRoute>
                } />
                <Route path="/superadmin/onboarding/new-ecosystem" element={
                  <ProtectedRoute requireSuperuser={true}>
                    <SuperadminEcosystemOnboardingPage />
                  </ProtectedRoute>
                } />
{/* Schema visualizer moved to ecosystem routes - /ecosystem/admin/schema */}

                {/* Public auth routes - no auth required */}
                <Route path="/ecosystem/:slug/login" element={
                  <EcosystemProvider>
                    <LoginPage />
                  </EcosystemProvider>
                } />
                <Route path="/ecosystem/:slug/register" element={
                  <EcosystemProvider>
                    <RegistrationPage />
                  </EcosystemProvider>
                } />
                <Route path="/ecosystem/:slug/forgot-password" element={
                  <EcosystemProvider>
                    <ForgotPasswordPage />
                  </EcosystemProvider>
                } />
                <Route path="/ecosystem/:slug/reset-password" element={
                  <EcosystemProvider>
                    <ResetPasswordPage />
                  </EcosystemProvider>
                } />
                <Route path="/ecosystem/:slug/accept-invite" element={
                  <EcosystemProvider>
                    <AcceptInvitePage />
                  </EcosystemProvider>
                } />
                <Route path="/ecosystem/:slug/onboarding-success" element={
                  <EcosystemProvider>
                    <OnboardingSuccessPage />
                  </EcosystemProvider>
                } />
                <Route path="/ecosystem/:slug/onboarding-error" element={
                  <EcosystemProvider>
                    <OnboardingErrorPage />
                  </EcosystemProvider>
                } />
                <Route path="/ecosystem/:slug/sso/callback" element={
                  <EcosystemProvider>
                    <SSOCallbackPage />
                  </EcosystemProvider>
                } />


                <Route
                  path="/oauth/integration/callback"
                  element={
                    <ProtectedRoute requireAuth={true}>
                      <IntegrationOAuthCallbackPage />
                    </ProtectedRoute>
                  }
                />

                {/* Protected ecosystem routes - require auth */}
                <Route path="/ecosystem/:slug/*" element={
                  <EcosystemProvider>
                    <EcosystemBrandThemeWrapper mode={mode}>
                      <ProtectedRoute requireAuth={true}>
                        <NotificationsProvider>
                          <ApprovalToastProvider>
                            <ConversationsProvider>
                              <Layout toggleTheme={toggleTheme} />
                            </ConversationsProvider>
                          </ApprovalToastProvider>
                        </NotificationsProvider>
                      </ProtectedRoute>
                    </EcosystemBrandThemeWrapper>
                  </EcosystemProvider>
                }>
                  {/* Protected dashboard routes */}
                  <Route index element={<DashboardPage />} />
                  <Route path="dashboard" element={<DashboardPage />} />
                  <Route path="agents" element={<AgentsPage />} />
                  <Route path="operating-modes" element={<OperatingModesPage />} />
                  <Route path="chat" element={<ChatPage />} />
                  <Route path="content/*" element={<ContentPage />} />
                  <Route path="gallery" element={<Navigate to="content/images" replace />} />
                  <Route path="vector-db" element={<VectorDBPage />} />

                  <Route path="tasks" element={<TasksPageEnhanced />} />
                  <Route path="tasks/dashboard" element={<TasksDashboardPage />} />
                  <Route path="tasks/:taskId" element={<TaskDetailPage />} />
                  <Route path="notifications" element={<NotificationsPage />} />
                  <Route path="monitoring" element={<MonitoringPage />} />
                  <Route path="costs" element={<CostAnalyticsPage />} />

                  <Route path="memory" element={<MemoriesPage />} />
                  <Route path="memories" element={<Navigate to="../memory" replace />} />
                  <Route path="glossary" element={<GlossaryPage />} />
                  <Route path="ontology" element={<OntologyPage />} />
                  <Route path="profile" element={<UserProfileTab />} />
                  <Route path="settings/*" element={<SettingsPage />} />
                  <Route path="design-studio" element={<DesignStudioPage />} />
                  <Route path="database-providers" element={<Navigate to="settings/database" replace />} />
                  <Route path="logging" element={<LoggingDashboardLazy />} />
                  <Route path="logging/trace/:traceId" element={<TracePage />} />
                  <Route path="conversations" element={<ConversationsPage />} />
                  <Route path="conversation/:conversationSlug" element={<ConversationChatPage />} />
                  <Route path="summaries" element={<Navigate to="content/summaries" replace />} />
                  <Route path="conversation/:conversationSlug/view" element={<ConversationViewerPage />} />
                  <Route path="agent/new" element={<Navigate to="../../agents/new" replace />} />
                  <Route path="agent/:agentSlug" element={<AgentViewPage />} />
                  <Route path="agent/:agentSlug/stats" element={<AgentStatsPage />} />
                  <Route path="agent/:agentSlug/edit" element={<AgentEditPage />} />
                  <Route path="scoreboard" element={<EcosystemScoreboardPage />} />
                  <Route path="agents/new" element={<AgentEditPage />} />
                  <Route path="timeline" element={<TimelinePage />} />
                  <Route path="activity" element={<ActivityPage />} />
                  <Route path="social" element={<SocialFeedPage />} />
                  <Route path="social/following" element={<FollowingFeedPage />} />
                  <Route path="social/:postSlug" element={<PostDetailPage />} />
                  <Route path="rooms" element={<SocialRoomsPage />} />
                  <Route path="workflows" element={<WorkflowsListPage />} />
                  <Route path="workflows/new" element={<WorkflowBuilderPage />} />
                  <Route path="workflows/:workflowSlug" element={<WorkflowBuilderPage />} />
                  <Route
                    path="workflows/prompt-debugger"
                    element={
                      <ProtectedRoute requireSuperuser={true}>
                        <PromptDebuggerPage />
                      </ProtectedRoute>
                    }
                  />
                  <Route path="system-monitor" element={<AgentialWorkflowsDashboard />} />
                  <Route path="mcp-servers" element={<MCPServersPage />} />
                  <Route path="mcp-servers/:instanceId" element={<MCPServersPage />} />
                  <Route path="mcp-registry" element={<MCPRegistryPage />} />
                  <Route path="integrity" element={
                    <ProtectedRoute requireAdmin={true}>
                      <AdminIntegrityPage />
                    </ProtectedRoute>
                  } />
                  <Route path="memory-metrics" element={
                    <ProtectedRoute requireAdmin={true}>
                      <MemoryMetricsPage />
                    </ProtectedRoute>
                  } />
                  <Route path="conversation-health" element={
                    <ProtectedRoute requireAdmin={true}>
                      <DiagnosticsPage />
                    </ProtectedRoute>
                  } />

                  {/* Ecosystem admin routes - require admin role */}
                  <Route path="admin/users" element={
                    <ProtectedRoute requireAdmin={true}>
                      <EcosystemAdminUsersPage />
                    </ProtectedRoute>
                  } />
                  <Route path="admin/invites" element={
                    <ProtectedRoute requireAdmin={true}>
                      <EcosystemAdminInvitesPage />
                    </ProtectedRoute>
                  } />

                  {/* Gutcheck panel - any authenticated member (API enforces membership) */}
                  <Route path="tools/gutcheck" element={
                    <ProtectedRoute>
                      <GutcheckPanel />
                    </ProtectedRoute>
                  } />

                  {/* Schema Visualizer - superuser only, primarily for ecosystem 1 (admin) */}
                  <Route path="schema" element={
                    <ProtectedRoute requireSuperuser={true}>
                      <SchemaVisualizerPage mode="admin" />
                    </ProtectedRoute>
                  } />
                  <Route path="theme-qa" element={
                    <ProtectedRoute requireSuperuser={true}>
                      <ThemeQAPage />
                    </ProtectedRoute>
                  } />

                  {/* Ecosystem donation page - uses ecosystem's config (/donate canonical; support = alias) */}
                  <Route path="donate" element={<InsertTokensPage />} />
                  <Route path="support" element={<InsertTokensPage />} />

                  {/* Import routes - require admin role */}
                  <Route path="ecosystems" element={
                    <ProtectedRoute requireAdmin={true}>
                      <Navigate to="settings/ecosystem-import" replace />
                    </ProtectedRoute>
                  } />
                  <Route path="ecosystem/:ecosystemSlug" element={
                    <ProtectedRoute requireAdmin={true}>
                      <Navigate to="../settings/ecosystem-import" replace />
                    </ProtectedRoute>
                  } />
                </Route>

                {/* Apex fallback: any unmatched URL gets PublicNotFoundPage inside
                    PublicLayout (nav + 404 copy) instead of a blank shell with only
                    the global bug-report bar. Subdomain mode keeps its own /* tenant
                    catch-all, so this is path-routing only. */}
                {!isSubdomainRouting && (
                  <Route element={<PublicLayout toggleTheme={toggleTheme} />}>
                    <Route path="*" element={<PublicNotFoundPage />} />
                  </Route>
                )}
                </Routes>
                </Suspense>
                </PublicSidebarChatProvider>
                </VoiceSessionProvider>
                </PasswordGate>
                </ChatFocusProvider>
              </SidebarOffsetProvider>
              </GoogleAnalyticsProvider>
            </MCPUIProvider>
            </ToastProvider>
          </SessionProvider>
        </DebugOverlayProvider>
        </AdminThemeProvider>
      </ThemeProvider>
    </ErrorBoundary>
  )
}

function LegacyPublicChatRedirect() {
  const { agentSlug } = useParams<{ agentSlug: string }>()
  return <Navigate to={agentSlug ? `/discover/agents/${agentSlug}` : '/discover/agents'} replace />
}

function LegacyApexPublicAgentChatRedirect() {
  const { agentSlug } = useParams<{ agentSlug: string }>()
  return <Navigate to={agentSlug ? `/discover/agents/${agentSlug}` : '/discover/agents'} replace />
}

function LegacyApexPublicAgentProfileRedirect() {
  const { slug } = useParams<{ slug: string }>()
  return <Navigate to={slug ? `/discover/agent/${slug}` : '/discover/agents'} replace />
}

function SubdomainLegacyPublicChatRedirect() {
  const { agentSlug } = useParams<{ agentSlug: string }>()
  return <Navigate to={agentSlug ? `/agents/${agentSlug}` : '/agents'} replace />
}

function LegacyUserProfileRedirect() {
  const { username } = useParams<{ username: string }>()
  return <Navigate to={username ? `/discover/user/${username}` : '/discover'} replace />
}

function LegacyEcosystemShortLinkRedirect() {
  const { slug } = useParams<{ slug: string }>()
  return <Navigate to={slug ? `/discover/ecosystem/${slug}` : '/discover'} replace />
}

function LegacyEcosystemCollectionsRedirect() {
  const { slug } = useParams<{ slug: string }>()
  return <Navigate to={slug ? `/discover/${encodeURIComponent(slug)}/collections` : '/discover'} replace />
}

function LegacyEcosystemCollectionDetailRedirect() {
  const { slug, collectionSlug } = useParams<{ slug: string; collectionSlug: string }>()
  return (
    <Navigate
      to={slug && collectionSlug
        ? `/discover/${encodeURIComponent(slug)}/collections/${encodeURIComponent(collectionSlug)}`
        : slug
          ? `/discover/${encodeURIComponent(slug)}/collections`
          : '/discover'}
      replace
    />
  )
}

function isEcosystemThemingEnabled(ecosystem: any): boolean {
  const theming = ecosystem?.theming ?? ecosystem?.settings?.theming
  if (theming && typeof theming === 'object' && 'enabled' in theming) {
    return Boolean((theming as { enabled?: unknown }).enabled)
  }
  // Stable default: ecosystem-specific theming is off unless explicitly enabled.
  return false
}

function hasConfiguredTheme(ecosystem: any): boolean {
  const themeConfig = ecosystem?.settings?.theme
  const brandPalette = ecosystem?.brand_palette ?? ecosystem?.settings?.brand_palette
  const paletteHasValues = brandPalette && typeof brandPalette === 'object'
    ? Object.values(brandPalette).some(Boolean)
    : false
  return Boolean(themeConfig) || paletteHasValues
}

function shouldApplyPublicEcosystemTheme(ecosystem: any): boolean {
  if (!ecosystem) return false

  if ('theme_preview_enabled' in (ecosystem || {})) {
    return Boolean((ecosystem as { theme_preview_enabled?: unknown }).theme_preview_enabled)
  }

  return isEcosystemThemingEnabled(ecosystem) || hasConfiguredTheme(ecosystem)
}

function PublicEcosystemBrandThemeWrapper({ mode }: { mode: 'light' | 'dark' }) {
  const { slug } = useParams<{ slug: string }>()
  const { adminPreset } = useAdminTheme()

  const { data: ecosystem } = useQuery<any>({
    queryKey: ['public-ecosystem', slug],
    queryFn: async () => {
      if (!slug) return null
      const resp = await api.get(`/api/public/ecosystems/${slug}`)
      return resp.data
    },
    enabled: !!slug,
    // If the ecosystem is private or access is restricted, keep the base theme.
    retry: false,
  })

  const themingEnabled = shouldApplyPublicEcosystemTheme(ecosystem)
  const brandPalette = (ecosystem?.brand_palette || null) as BrandPalette | null
  const effectiveBrandPalette = themingEnabled ? brandPalette : null
  const scopedTheme = useMemo(() => getTheme(mode, effectiveBrandPalette), [mode, effectiveBrandPalette])

  // Resolve ecosystem theme: preset + brand palette + overrides
  // Falls back to admin theme if ecosystem has no custom theme
  const themeConfig = (ecosystem?.settings?.theme || null) as EcosystemThemeConfig | null
  const effectiveThemeConfig = themingEnabled ? themeConfig : null
  const resolvedPreset = useMemo(
    () => resolveEcosystemTheme(effectiveThemeConfig, effectiveBrandPalette, adminPreset),
    [effectiveThemeConfig, effectiveBrandPalette, adminPreset]
  )

  return (
    <ThemeProvider theme={scopedTheme}>
      <GameThemeProvider
        preset={resolvedPreset}
        brandPalette={effectiveBrandPalette}
        enableGameMode={mode === 'dark'}
      >
        <Outlet />
      </GameThemeProvider>
    </ThemeProvider>
  )
}

function PublicAgentBrandThemeWrapper({ mode }: { mode: 'light' | 'dark' }) {
  const { slug } = useParams<{ slug: string }>()
  const { adminPreset } = useAdminTheme()

  const { data: agent } = useQuery<any>({
    queryKey: ['public-agent', slug],
    queryFn: async () => {
      if (!slug) return null
      const resp = await api.get(`/api/public/agents/${slug}`)
      return resp.data
    },
    enabled: !!slug,
    retry: false,
  })

  const ecosystemSlug = (agent?.ecosystem?.slug || '').trim()
  const { data: ecosystem } = useQuery<any>({
    queryKey: ['public-ecosystem', ecosystemSlug],
    queryFn: async () => {
      if (!ecosystemSlug) return null
      const resp = await api.get(`/api/public/ecosystems/${ecosystemSlug}`)
      return resp.data
    },
    enabled: !!ecosystemSlug,
    retry: false,
  })

  const themingEnabled = shouldApplyPublicEcosystemTheme(ecosystem)
  const brandPalette = (ecosystem?.brand_palette || null) as BrandPalette | null
  const effectiveBrandPalette = themingEnabled ? brandPalette : null
  const scopedTheme = useMemo(() => getTheme(mode, effectiveBrandPalette), [mode, effectiveBrandPalette])

  // Resolve ecosystem theme: preset + brand palette + overrides
  // Cascades: Agent's ecosystem theme → Admin theme → Hardcoded default
  const themeConfig = (ecosystem?.settings?.theme || null) as EcosystemThemeConfig | null
  const effectiveThemeConfig = themingEnabled ? themeConfig : null
  const resolvedPreset = useMemo(
    () => resolveEcosystemTheme(effectiveThemeConfig, effectiveBrandPalette, adminPreset),
    [effectiveThemeConfig, effectiveBrandPalette, adminPreset]
  )

  return (
    <ThemeProvider theme={scopedTheme}>
      <GameThemeProvider
        preset={resolvedPreset}
        brandPalette={effectiveBrandPalette}
        enableGameMode={mode === 'dark'}
      >
        <Outlet />
      </GameThemeProvider>
    </ThemeProvider>
  )
}

function EcosystemBrandThemeWrapper({ mode, children }: { mode: 'light' | 'dark'; children: React.ReactNode }) {
  const { brand_palette, settings, theming } = useEcosystem()
  const { adminPreset } = useAdminTheme()
  // Match the public-side semantics: if a tenant has explicitly opted in OR
  // has a configured theme/brand palette, apply it. Without this fallback the
  // platform-default `theming.enabled = false` (admin/ecosystem.yaml) silently
  // strips every tenant's preset + brand colors on authenticated routes — so
  // /discover/<slug> shows the brand and /ecosystem/<slug> doesn't, which is
  // not the intent.
  const themingEnabled =
    isEcosystemThemingEnabled({ settings, theming }) ||
    hasConfiguredTheme({ settings, brand_palette })
  const brandPalette = (brand_palette || null) as BrandPalette | null
  const effectiveBrandPalette = themingEnabled ? brandPalette : null
  const scopedTheme = useMemo(() => getTheme(mode, effectiveBrandPalette), [mode, effectiveBrandPalette])

  // Resolve ecosystem theme: preset + brand palette + overrides
  // Cascades: Ecosystem theme → Admin theme → Hardcoded default
  const themeConfig = (settings?.theme || null) as EcosystemThemeConfig | null
  const effectiveThemeConfig = themingEnabled ? themeConfig : null
  const resolvedPreset = useMemo(
    () => resolveEcosystemTheme(effectiveThemeConfig, effectiveBrandPalette, adminPreset),
    [effectiveThemeConfig, effectiveBrandPalette, adminPreset]
  )

  return (
    <ThemeProvider theme={scopedTheme}>
      <GameThemeProvider
        preset={resolvedPreset}
        brandPalette={effectiveBrandPalette}
        enableGameMode={mode === 'dark'}
      >
        {children}
      </GameThemeProvider>
    </ThemeProvider>
  )
}

/**
 * Subdomain Public Wrapper
 *
 * Wraps public routes on subdomain with ecosystem context and theme.
 * Used for unauthenticated access to ecosystem content.
 */
function SubdomainPublicWrapper({ mode, toggleTheme }: { mode: 'light' | 'dark'; toggleTheme: () => void }) {
  return (
    <EcosystemProvider>
      <SubdomainPublicThemeWrapper mode={mode}>
        <PublicLayout toggleTheme={toggleTheme} />
      </SubdomainPublicThemeWrapper>
    </EcosystemProvider>
  )
}

/**
 * Theme wrapper for subdomain public pages.
 * Similar to EcosystemBrandThemeWrapper but uses useOptionalEcosystem for public context.
 */
function SubdomainPublicThemeWrapper({ mode, children }: { mode: 'light' | 'dark'; children: React.ReactNode }) {
  const ecosystem = useOptionalEcosystem()
  const { adminPreset } = useAdminTheme()
  const themingEnabled = shouldApplyPublicEcosystemTheme(ecosystem)

  const brandPalette = (ecosystem?.brand_palette || null) as BrandPalette | null
  const effectiveBrandPalette = themingEnabled ? brandPalette : null
  const scopedTheme = useMemo(() => getTheme(mode, effectiveBrandPalette), [mode, effectiveBrandPalette])

  const themeConfig = (ecosystem?.settings?.theme || null) as EcosystemThemeConfig | null
  const effectiveThemeConfig = themingEnabled ? themeConfig : null
  const resolvedPreset = useMemo(
    () => resolveEcosystemTheme(effectiveThemeConfig, effectiveBrandPalette, adminPreset),
    [effectiveThemeConfig, effectiveBrandPalette, adminPreset]
  )

  return (
    <ThemeProvider theme={scopedTheme}>
      <GameThemeProvider
        preset={resolvedPreset}
        brandPalette={effectiveBrandPalette}
        enableGameMode={mode === 'dark'}
      >
        {children}
      </GameThemeProvider>
    </ThemeProvider>
  )
}

/**
 * Subdomain Public Homepage
 *
 * Public landing page for an ecosystem accessed via subdomain.
 * Renders the ecosystem's public profile similar to /discover/ecosystem/:slug
 * but without needing the slug param (extracted from subdomain).
 */
function SubdomainPublicHomePage() {
  const ecosystem = useOptionalEcosystem()

  if (!ecosystem) {
    return <LoadingIndicator variant="page" message="Loading ecosystem..." />
  }

  // Reuse the PublicEcosystemPage component
  // It will get the ecosystem from context instead of URL params
  return <PublicEcosystemPage />
}

function Layout({ toggleTheme }: { toggleTheme: () => void }) {
  const { userRole, slug, name: ecosystemName } = useEcosystem();
  const location = useLocation();
  const { showToast } = useToast()
  const voiceSession = useVoiceSession()
  // Configurable hotkey dispatcher (cascading bindings -> ActionRegistry).
  // Page-scoped actions register from their own components; app-global actions
  // (search, sidebar) are registered here.
  useHotkeys()
  useGlobalHotkeyActions()
  useVoiceHotkeyActions()
  // Phase 2 input sources: gamepad (buttons -> actions, d-pad/stick -> nav) and
  // arrow-key spatial navigation. Both resolve to the same ActionRegistry / focus model.
  useGamepad()
  useSpatialNav()

  // Per-route browser-tab title. Falls back to a humanised pathname segment when
  // the page component hasn't called useDocumentTitle itself. Without this the
  // entire authenticated workspace shows the static "LaborForge UI" from
  // index.html on every route.
  useDocumentTitle(inferWorkspaceTitle(location.pathname, slug), {
    scope: ecosystemName,
  })
  const isInlinePublicNoticeRoute =
    /^\/status(\/|$)/.test(location.pathname) ||
    /^\/dashboard(\/|$)/.test(location.pathname) ||
    location.pathname.startsWith('/discover/ecosystem/')
  const useInlinePublicNotices =
    isInlinePublicNoticeRoute

  useUIControl({
    pageType: inferUIControlPageType(location.pathname),
    ecosystemSlug: slug,
    voiceSession: voiceSession.pageStateSummary,
  })

  useUIControlCallbacks({
    onToast: (message, severity) => {
      const normalizedSeverity =
        severity === 'success' || severity === 'error' || severity === 'warning'
          ? severity
          : 'info'
      showToast(message, normalizedSeverity)
    },
    onToggleSidebar: (open) => {
      window.dispatchEvent(new CustomEvent('agent-toggle-sidebar', { detail: { open } }))
    },
    onOpenModal: (type, entityId, entitySlug) => {
      window.dispatchEvent(new CustomEvent('agent-open-modal', {
        detail: { modal_type: type, entity_id: entityId, entity_slug: entitySlug }
      }))
    },
    onCloseModal: () => {
      window.dispatchEvent(new CustomEvent('agent-close-modal'))
    },
  })

  // NOTE: Avoid route-specific scroll behavior here.
  // Pages (including conversation/chat) can opt into internal scroll panes, but the shell should
  // always remain scrollable to prevent "no scroll at all" failures on some devices/browsers.

  // Mobile dock items from the unified nav seam — the same config the desktop
  // sidebar consumes (useAuthenticatedNav). Replaces the old getMenuGroups →
  // manual slice/splice and fixes the prior role='member' divergence that hid
  // admin/superadmin items on mobile.
  const { mobileItems } = useAuthenticatedNav();

  return (
    <Box sx={{ display: 'flex', height: '100vh', flexDirection: 'column' }}>
      {/* Main content area with sidebar */}
      <Box sx={{ display: 'flex', flexGrow: 1, overflow: 'hidden', minHeight: 0 }}>
        <SidebarChatProvider>
          <Sidebar toggleTheme={toggleTheme} />
          <Box
            component="main"
            sx={{
              // The <main> element is the workspace's actual scroll
              // container. Before this, `main` had overflow:hidden and an
              // inner unnamed <Box> with overflow:auto handled the scroll —
              // which meant hash anchors, programmatic scrolls
              // (`window.scrollTo`, `Element#scrollIntoView` against a
              // descendant), and any tooling expecting "scroll the page"
              // semantics couldn't find the scrollable element. The audit
              // observed this directly (FRONTEND_AUDIT_2026_06_04.md
              // finding #7) — `main` returned scrollHeight === clientHeight,
              // and the real scroll lived on a `div.MuiBox-root.css-v9n2s2`
              // with no name to grab onto.
              //
              // Merging the two surfaces makes `main` itself the scroll
              // container. `document.querySelector('main')` is the
              // canonical handle; `Element#scrollIntoView` works as
              // expected; hash anchors land on the right element; the
              // accessibility tree reads correctly.
              flexGrow: 1,
              minHeight: 0,
              overflow: 'auto',
              backgroundColor: 'background.default',
              display: 'flex',
              flexDirection: 'column',
              // Match PublicLayout: keep bottom controls clear of the fixed
              // superuser debug bar.
              pb: 'var(--superuser-debug-bar-offset, 0px)',
            }}
          >
            {/* Mobile-only top bar: Search + Updates (desktop surfaces these in
                the sidebar). Self-gates above the md breakpoint. */}
            <MobileTopBar />
            {/* Admin ecosystem status banner (superusers only) */}
            <AdminEcosystemStatusBanner />
            {/* Sitewide notices at content level (desktop only — on mobile,
                notices live in the Updates sheet, reclaiming vertical space).
                defaultCollapsed: workspace pages start the sticky-notice strip
                collapsed to a single-line summary instead of stacking full
                banners. The strip persists per-session and re-expands on
                first severity/title change so a fresh notice is never
                silently hidden. See docs/reports/FRONTEND_AUDIT_2026_06_04.md
                finding #7. */}
            {!useInlinePublicNotices && (
              <Box sx={{ display: { xs: 'none', md: 'block' } }}>
                <SitewideNoticeBanner maxVisible={2} defaultCollapsed />
              </Box>
            )}
            <Suspense fallback={<LinearProgress />}>
              <Outlet />
            </Suspense>
          </Box>
        </SidebarChatProvider>
      </Box>
      <GlobalSearchPalette />
      <MobileBottomNav
        items={mobileItems}
        userRole={userRole}
        primaryActionContent={<MobileChatLauncher onClose={() => {}} />}
      />
      <PersistentVoiceShell />
    </Box>
  )
}

function PersistentVoiceShell() {
  const location = useLocation()
  const showBottomNav = location.pathname.startsWith('/ecosystem/')

  return (
    <PersistentVoiceBar
      bottomOffset={
        showBottomNav
          ? 'calc(64px + max(0px, var(--safe-area-inset-bottom)) + 16px)'
          : 24
      }
    />
  )
}
