
// Settings Tab Components
export { default as SettingsSidebar } from './SettingsSidebar';
export { default as SettingsMobileBottomNav } from './SettingsMobileBottomNav';

// Individual Tab Components
export { default as UserProfileTab } from './UserProfileTab';
export { default as SystemConfigurationTab } from './SystemConfigurationTab';
export { default as EcosystemSettingsTab } from './EcosystemSettingsTab';
export { default as ActivityControlTab } from './ActivityControlTab';
export { default as ModelConfigurationTab } from './ModelConfigurationTab';
export { default as ProviderConfigurationTab } from './ProviderConfigurationTab';
export { default as FileStorageTab } from './FileStorageTab';
export { default as MCPServerTab } from './MCPServerTab';

// TestsTab is already imported from the existing component
export { default as TestsTab } from './TestsTab';

// Privacy & Visibility Tab (Phase 1: Community of Communities)
export { PrivacyTab } from './PrivacyTab';

// Access Policy Editor (reusable for ecosystems and agents)
export { AccessPolicyEditor } from './AccessPolicyEditor';
export type { AccessPolicyEditorProps } from './AccessPolicyEditor';

// Email Providers Tab (Phase 1.5: Agential Workflows)
export { default as EmailProvidersTab } from './EmailProvidersTab';

// Communication Providers Tab (Chat/Channel integrations)
export { default as CommunicationProvidersTab } from './CommunicationProvidersTab';

// Messaging Providers Tab (Telegram/Twilio outbound channels — agent→human)
export { default as MessagingProvidersTab } from './MessagingProvidersTab';

// Social Publishing Tab (Mastodon/... outbound syndication accounts)
export { default as SocialPublishingTab } from './SocialPublishingTab';

// Calendar & Project Providers Tabs
export { default as CalendarProvidersTab } from './CalendarProvidersTab';
export { default as ProjectProvidersTab } from './ProjectProvidersTab';
export { default as IntegrationsHubTab } from './IntegrationsHubTab';
export { default as KnowledgeVaultTab } from './KnowledgeVaultTab';
export { default as CommsStrategyTab } from './CommsStrategyTab';

// Phone Providers Tab (Voice + SMS transport)
export { default as PhoneProvidersTab } from './PhoneProvidersTab';

// Database Configuration Tab (Multi-Database Architecture)
export { DatabaseTab } from './DatabaseTab'; 

// Secrets Providers Tab (MCP Server Discovery System)
export { default as SecretsProvidersTab } from './SecretsProvidersTab';

// Jobs Taxonomy (Jobs App Store)
export { default as JobsTaxonomyTab } from './JobsTaxonomyTab';

// Platform Agent Roles
export { default as SystemAgentRolesTab } from './SystemAgentRolesTab';

// External Agent Integrations
export { default as OpenClawTab } from './OpenClawTab';
export { default as ExternalAgentsTab } from './ExternalAgentsTab';

// Donations Settings
export { default as DonationsSettingsTab } from './DonationsSettingsTab';
export { default as DonatedKeysSettingsTab } from './DonatedKeysSettingsTab';