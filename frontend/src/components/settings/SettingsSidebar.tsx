import React, { useMemo } from 'react'
import AdminPanelSettingsIcon from '@mui/icons-material/AdminPanelSettings'
import KeyboardIcon from '@mui/icons-material/Keyboard'
import PromptsIcon from '@mui/icons-material/Article'
import ProjectIcon from '@mui/icons-material/Assignment'
import KnowledgeVaultIcon from '@mui/icons-material/AutoStories'
import DesignIcon from '@mui/icons-material/Brush'
import BugReportIcon from '@mui/icons-material/BugReport'
import BusinessIcon from '@mui/icons-material/Business'
import AddBusinessIcon from '@mui/icons-material/AddBusiness'
import CalendarIcon from '@mui/icons-material/CalendarToday'
import CloudIcon from '@mui/icons-material/Cloud'
import EmailIcon from '@mui/icons-material/Email'
import MCPIcon from '@mui/icons-material/Extension'
import FactCheckIcon from '@mui/icons-material/FactCheck'
import FolderIcon from '@mui/icons-material/Folder'
import ForumIcon from '@mui/icons-material/Forum'
import HealthAndSafetyIcon from '@mui/icons-material/HealthAndSafety'
import ModelIcon from '@mui/icons-material/ModelTraining'
import MonetizationOnIcon from '@mui/icons-material/MonetizationOn'
import MonitorIcon from '@mui/icons-material/Monitor'
import NotificationsIcon from '@mui/icons-material/Notifications'
import PeopleIcon from '@mui/icons-material/People'
import PersonIcon from '@mui/icons-material/Person'
import PersonAddIcon from '@mui/icons-material/PersonAdd'
import PhoneIcon from '@mui/icons-material/Phone'
import PsychologyIcon from '@mui/icons-material/Psychology'
import PublicIcon from '@mui/icons-material/Public'
import TestingIcon from '@mui/icons-material/Science'
import SecurityIcon from '@mui/icons-material/Security'
import SettingsIcon from '@mui/icons-material/Settings'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import SmsIcon from '@mui/icons-material/Sms'
import SpeedIcon from '@mui/icons-material/Speed'
import StorageIcon from '@mui/icons-material/Storage'
import SupervisorAccountIcon from '@mui/icons-material/SupervisorAccount'
import TuneIcon from '@mui/icons-material/Tune'
import UploadIcon from '@mui/icons-material/Upload'
import VisibilityIcon from '@mui/icons-material/Visibility'
import VpnKeyIcon from '@mui/icons-material/VpnKey'
import WidgetsIcon from '@mui/icons-material/Widgets'
import WorkIcon from '@mui/icons-material/Work'
import { Box, useMediaQuery, useTheme } from '@mui/material'
import { useBlockMenuState } from '../../hooks/useBlockMenuState'
import { useEcosystem } from '../EcosystemProvider'
import { BlockMenu } from '../layout/BlockMenu'
import type { BlockMenuSectionConfig } from '../layout/BlockMenu'
import { CollapsibleSidebar, useSidebarContext } from '../layout/CollapsibleSidebar'
import { useSession } from '../SessionManager'


interface SettingsSidebarProps {
  canAccessSystemSettings: boolean;
  canAccessEcosystemSettings: boolean;
}

type SettingsMenuItemConfig = {
  itemKey: string;
  label: string;
  description: string;
  icon: React.ReactNode;
  path: string;
  adminOnly?: boolean;
  superadminOnly?: boolean;
};

/**
 * Get settings menu sections for BlockMenu
 * Organized into 4 top-level sections for mobile bottom nav compatibility
 */
export const getSettingsBlockMenuSections = (
  slug: string, 
  canAccessSystemSettings: boolean,
  canAccessEcosystemSettings: boolean,
  userRole: string,
  isSuperuser: boolean
): BlockMenuSectionConfig[] => {
  const sections: BlockMenuSectionConfig[] = [];
  const normalizedRole = userRole || 'member';

  const filterByRole = (items: SettingsMenuItemConfig[]) => {
    return items
      .filter((item) => {
        if (item.adminOnly && normalizedRole !== 'admin' && !isSuperuser) return false;
        if (item.superadminOnly && !isSuperuser) return false;
        return true;
      })
      .map(({ adminOnly, superadminOnly, ...item }) => item);
  };

  // 0. ACCOUNT (Always visible - user's own settings)
  sections.push({
    id: 'account',
    title: 'Account',
    icon: <PersonIcon />,
    color: '#9C27B0', // Purple
    items: [
      {
        itemKey: 'my-profile',
        label: 'My Profile',
        description: 'Your personal information and settings',
        icon: <PersonIcon />,
        path: `/ecosystem/${slug}/profile`
      },
      {
        itemKey: 'notifications',
        label: 'Notifications',
        description: 'Manage your notification preferences',
        icon: <NotificationsIcon />,
        path: `/ecosystem/${slug}/notifications`
      },
    ]
  });

  // 1. SYSTEM (Superuser/Ecosystem 1 only)
  if (canAccessSystemSettings) {
    sections.push({
      id: 'system',
      title: 'System',
      icon: <SettingsIcon />,
      color: '#FF9800', // Orange
      items: filterByRole([
        { 
          itemKey: 'configuration',
          label: 'Configuration',
          description: 'Platform-wide system settings',
          icon: <TuneIcon />, 
          path: `/ecosystem/${slug}/settings/system` 
        },
        {
          itemKey: 'all-ecosystems',
          label: 'All Ecosystems',
          description: 'Platform-wide workspace overview',
          icon: <BusinessIcon />,
          path: '/my/ecosystems',
          superadminOnly: true
        },
        {
          itemKey: 'create-ecosystem',
          label: 'Create Ecosystem',
          description: 'Superadmin onboarding wizard for a new workspace',
          icon: <AddBusinessIcon />,
          path: '/superadmin/onboarding/new-ecosystem',
          superadminOnly: true
        },
        {
          itemKey: 'all-users',
          label: 'All Users',
          description: 'Platform-wide user administration',
          icon: <AdminPanelSettingsIcon />,
          path: '/superadmin/users',
          superadminOnly: true
        },
        {
          itemKey: 'schema-visualizer',
          label: 'Schema Visualizer',
          description: 'Database schema and relationships',
          icon: <StorageIcon />,
          path: `/ecosystem/${slug}/schema`,
          superadminOnly: true
        },
        { 
          itemKey: 'oauth2-clients',
          label: 'OAuth2 Clients',
          description: 'Third-party authentication integrations',
          icon: <SecurityIcon />, 
          path: `/ecosystem/${slug}/settings/oauth2` 
        },
        {
          itemKey: 'jobs-taxonomy',
          label: 'Jobs Taxonomy',
          description: 'Controlled vocabulary for job configuration',
          icon: <WorkIcon />,
          path: `/ecosystem/${slug}/settings/jobs-taxonomy`
        },
        {
          itemKey: 'ecosystem-import',
          label: 'Import Ecosystem',
          description: 'Create new ecosystems from ZIP archives',
          icon: <UploadIcon />,
          path: `/ecosystem/${slug}/settings/ecosystem-import`
        },
        {
          itemKey: 'tests',
          label: 'Tests',
          description: 'System testing and diagnostics',
          icon: <BugReportIcon />,
          path: `/ecosystem/${slug}/settings/tests`
        },
        {
          itemKey: 'evals',
          label: 'Evals',
          description: 'Eval datasets + regression detection',
          icon: <TestingIcon />,
          path: `/ecosystem/${slug}/settings/evals`
        },
        {
          itemKey: 'composition',
          label: 'Composition',
          description: 'CycloneDX SBOM — ecosystem bill of materials',
          icon: <WidgetsIcon />,
          path: `/ecosystem/${slug}/settings/composition`
        },
        {
          itemKey: 'openclaw',
          label: 'OpenClaw',
          description: 'Autonomous AI agent runtime',
          icon: <SmartToyIcon />,
          path: `/ecosystem/${slug}/settings/openclaw`
        },
        {
          itemKey: 'external-agents',
          label: 'External Agents',
          description: 'Manage A2A agent integrations',
          icon: <SmartToyIcon />,
          path: `/ecosystem/${slug}/settings/external-agents`
        },
      ])
    });
  }

  // 2. ECOSYSTEM (Always visible)
  sections.push({
    id: 'ecosystem',
    title: 'Ecosystem',
    icon: <PublicIcon />,
    color: '#607D8B', // Blue Grey - Configuration (ecosystem settings/admin)
    items: filterByRole([
      {
        itemKey: 'ecosystem-settings',
        label: 'Settings',
        description: 'Workspace name, description, and defaults',
        icon: <TuneIcon />,
        path: `/ecosystem/${slug}/settings/ecosystem`
      },
      {
        itemKey: 'design-studio',
        label: 'Design Studio',
        description: 'Visual identity, branding, and theme customization',
        icon: <DesignIcon />,
        path: `/ecosystem/${slug}/design-studio`,
        adminOnly: true
      },
      {
        itemKey: 'privacy',
        label: 'Privacy & Visibility',
        description: 'Control workspace access and discovery',
        icon: <VisibilityIcon />,
        path: `/ecosystem/${slug}/settings/privacy`
      },
      { 
        itemKey: 'user-management',
        label: 'User Management',
        description: 'User roles and access control',
        icon: <PeopleIcon />, 
        path: `/ecosystem/${slug}/admin/users`,
        adminOnly: true
      },
      { 
        itemKey: 'invites',
        label: 'Invites',
        description: 'Workspace invitation management',
        icon: <PersonAddIcon />, 
        path: `/ecosystem/${slug}/admin/invites`,
        adminOnly: true
      },
      { 
        itemKey: 'content-categories',
        label: 'Content Categories',
        description: 'Organize documents with custom taxonomy',
        icon: <FolderIcon />, 
        path: `/ecosystem/${slug}/settings/categories` 
      },
      {
        itemKey: 'jobs',
        label: 'Jobs',
        description: 'Reusable capability stacks and tool policy',
        icon: <WorkIcon />,
        path: `/ecosystem/${slug}/settings/jobs`
      },
      {
        itemKey: 'comms-strategy',
        label: 'Comms Strategy',
        description: 'Launch cadence, fanout policy, and operator comms controls',
        icon: <ForumIcon />,
        path: `/ecosystem/${slug}/settings/comms-strategy`
      },
      {
        itemKey: 'resource-management',
        label: 'Resource Management',
        description: 'Action points, quotas, and rate limits',
        icon: <SpeedIcon />,
        path: `/ecosystem/${slug}/settings/resource-management`
      },
      {
        itemKey: 'keyboard-shortcuts',
        label: 'Keyboard Shortcuts',
        description: 'Customize keyboard bindings and hotkeys',
        icon: <KeyboardIcon />,
        path: `/ecosystem/${slug}/settings/keyboard-shortcuts`
      },
      {
        itemKey: 'activity-control',
        label: 'Activity Control',
        description: 'Pause automated actions and tool calls',
        icon: <MonetizationOnIcon />,
        path: `/ecosystem/${slug}/settings/activity-control`
      },
      {
        itemKey: 'donations',
        label: 'Donations',
        description: 'Configure donation page and payment options',
        icon: <MonetizationOnIcon />,
        path: `/ecosystem/${slug}/settings/donations`,
        adminOnly: true
      },
      {
        itemKey: 'donated-keys',
        label: 'Donated Keys',
        description: 'Accept and use donated LLM keys as fallback',
        icon: <VpnKeyIcon />,
        path: `/ecosystem/${slug}/settings/donated-keys`,
        adminOnly: true
      },
      {
        itemKey: 'integrity',
        label: 'Integrity',
        description: 'System readiness and configuration checks',
        icon: <FactCheckIcon />,
        path: `/ecosystem/${slug}/integrity`,
        adminOnly: true
      },
      {
        itemKey: 'conversation-health',
        label: 'Conversation Health',
        description: 'Analyze conversations for tool loops and errors',
        icon: <HealthAndSafetyIcon />,
        path: `/ecosystem/${slug}/conversation-health`,
        adminOnly: true
      },
      {
        itemKey: 'system-monitor',
        label: 'System Monitor',
        description: 'Agential workflow execution dashboard',
        icon: <MonitorIcon />,
        path: `/ecosystem/${slug}/system-monitor`,
        adminOnly: true
      },
      { 
        itemKey: 'system-agent-roles',
        label: 'Platform Agent Roles',
        description: 'Role assignments for platform system agents',
        icon: <SupervisorAccountIcon />, 
        path: `/ecosystem/${slug}/settings/system-agent-roles` 
      },
    ])
  });

  // 3. INTEGRATIONS
  if (canAccessEcosystemSettings) {
    sections.push({
      id: 'providers',
      title: 'Integrations',
      icon: <CloudIcon />,
      color: '#4CAF50', // Green
      items: filterByRole([
        {
          itemKey: 'integration-overview',
          label: 'Integration Overview',
          description: 'Catalog, readiness, and next actions across all integration streams',
          icon: <MCPIcon />,
          path: `/ecosystem/${slug}/settings/integrations`
        },
        { 
          itemKey: 'llm-providers',
          label: 'LLM Providers',
          description: 'AI model connections and API keys',
          icon: <CloudIcon />, 
          path: `/ecosystem/${slug}/settings/providers` 
        },
        { 
          itemKey: 'file-storage',
          label: 'File Storage',
          description: 'Where documents and files are stored',
          icon: <CloudIcon />, 
          path: `/ecosystem/${slug}/settings/file-storage` 
        },
        { 
          itemKey: 'mcp-servers',
          label: 'MCP Servers',
          description: 'External tool and service integrations',
          icon: <MCPIcon />, 
          path: `/ecosystem/${slug}/settings/mcp` 
        },
        { 
          itemKey: 'mcp-registry',
          label: 'MCP Registry',
          description: 'Connected MCP servers and tool surfaces',
          icon: <MCPIcon />, 
          path: `/ecosystem/${slug}/mcp-registry`,
          adminOnly: true
        },
        { 
          itemKey: 'email-providers',
          label: 'Email Providers',
          description: 'Email sending and receiving services',
          icon: <EmailIcon />, 
          path: `/ecosystem/${slug}/settings/email` 
        },
        {
          itemKey: 'messaging-providers',
          label: 'Messaging',
          description: 'Telegram, WhatsApp & chat apps agents message people on',
          icon: <SmsIcon />,
          path: `/ecosystem/${slug}/settings/messaging`
        },
        {
          itemKey: 'social-publishing',
          label: 'Social Publishing',
          description: 'Mastodon & connected accounts your agents post publicly to',
          icon: <PublicIcon />,
          path: `/ecosystem/${slug}/settings/social`
        },
        {
          itemKey: 'communication-providers',
          label: 'Slack & Discord',
          description: 'Slack and Discord workspace connections',
          icon: <ForumIcon />,
          path: `/ecosystem/${slug}/settings/communication`
        },
        {
          itemKey: 'calendar-providers',
          label: 'Calendar',
          description: 'Calendar connections for schedules and events',
          icon: <CalendarIcon />, 
          path: `/ecosystem/${slug}/settings/calendar` 
        },
        { 
          itemKey: 'project-providers',
          label: 'Projects',
          description: 'Issue tracking and project integrations',
          icon: <ProjectIcon />, 
          path: `/ecosystem/${slug}/settings/projects` 
        },
        {
          itemKey: 'knowledge-vault',
          label: 'Knowledge Vault',
          description: 'Obsidian-style vault sync into documents, ontology, and memory',
          icon: <KnowledgeVaultIcon />,
          path: `/ecosystem/${slug}/settings/knowledge-vault`
        },
        { 
          itemKey: 'phone-providers',
          label: 'Phone & Voice',
          description: 'Voice calls and SMS routing',
          icon: <PhoneIcon />,
          path: `/ecosystem/${slug}/settings/phone`
        },
        {
          itemKey: 'database',
          label: 'Database',
          description: 'Database connections and configurations',
          icon: <StorageIcon />,
          path: `/ecosystem/${slug}/settings/database`
        },
        {
          itemKey: 'database-providers-page',
          label: 'Database Providers',
          description: 'Database provider configuration',
          icon: <StorageIcon />,
          path: `/ecosystem/${slug}/database-providers`,
          adminOnly: true
        },
        {
          itemKey: 'secrets-providers',
          label: 'Secrets Storage',
          description: 'Encrypted credential and API key storage',
          icon: <SecurityIcon />,
          path: `/ecosystem/${slug}/settings/secrets`
        },
      ])
    });
  }

  // 4. MODELS & TOOLS (Always visible)
  sections.push({
    id: 'models-tools',
    title: 'Models & Tools',
    icon: <PsychologyIcon />,
    color: '#E91E63', // Pink - AI Services (models and tools configuration)
    items: filterByRole([
      { 
        itemKey: 'model-configuration',
        label: 'Model Configuration',
        description: 'Default models for each capability',
        icon: <ModelIcon />, 
        path: `/ecosystem/${slug}/settings/models` 
      },
      { 
        itemKey: 'prompts',
        label: 'Prompt Templates',
        description: 'Configure system prompts and agent instructions',
        icon: <PromptsIcon />, 
        path: `/ecosystem/${slug}/settings/prompts` 
      },
    ])
  });

  return sections.filter(section => section.items.length > 0);
};

/**
 * Settings menu content that adapts to collapsed state
 */
const SettingsMenuContent: React.FC<{
  menuSections: BlockMenuSectionConfig[];
  menuState: ReturnType<typeof useBlockMenuState>;
}> = ({ menuSections, menuState }) => {
  const { collapsed } = useSidebarContext();

  return (
    <BlockMenu
      sections={menuSections}
      state={menuState}
      width={320}
      elevated={false}
      collapsed={collapsed}
    />
  );
};

/**
 * Sidebar navigation for settings page
 * Uses BlockMenu with collapsible sections
 */
export default function SettingsSidebar({ 
  canAccessSystemSettings, 
  canAccessEcosystemSettings 
}: SettingsSidebarProps) {
  const theme = useTheme();
  const { slug, userRole } = useEcosystem();
  const { user } = useSession();
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));
  const isNarrowDesktop = useMediaQuery(theme.breakpoints.down('lg'));
  const isSuperuser = user?.is_superuser ?? false;

  // Get menu sections configuration
  const menuSections = useMemo(
    () => getSettingsBlockMenuSections(
      slug,
      canAccessSystemSettings,
      canAccessEcosystemSettings,
      userRole || 'member',
      isSuperuser
    ),
    [slug, canAccessSystemSettings, canAccessEcosystemSettings, userRole, isSuperuser]
  );

  // Initialize menu state
  const menuState = useBlockMenuState({
    syncWithUrl: false, // Don't pollute settings URLs
    autoOpenActive: true, // Auto-expand section containing current page
    persist: true, // Save user's preference
    storageKey: 'settings-menu-state',
  });

  // Don't render sidebar on mobile (bottom nav will be shown instead)
  if (isMobile) {
    return null;
  }

  return (
    <CollapsibleSidebar
      width={320}
      collapsedWidth={72}
      defaultCollapsed={true}
      persistState={true}
      storageKey="settings-sidebar-collapsed"
      // Render as a flex sibling of the settings content (not a viewport-fixed
      // Drawer). A fixed-position paper would span the full viewport and slide
      // underneath the page-level banners (admin paused / sitewide notice /
      // dev banner) that sit ABOVE the SettingsPage flex zone, clipping their
      // left edge. Keeping the sidebar in normal flow confines it to the
      // SettingsPage area.
      positioning="relative"
      // When the main sidebar is also visible, laptop widths get cramped.
      // Keep the settings sidebar icon-only by default and allow hover-peek for quick navigation.
      forceCollapsed={isNarrowDesktop}
      collapsible={!isNarrowDesktop}
      autoExpandOnInteraction={!isNarrowDesktop}
      hoverPeek={true}
    >
      <SettingsMenuContent menuSections={menuSections} menuState={menuState} />
    </CollapsibleSidebar>
  );
}

