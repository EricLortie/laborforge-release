# modules/models/__init__.py
"""
LaborForge Models Package

This package provides all SQLAlchemy ORM models for the platform.
Models are organized into logical modules for maintainability:

- base.py: Base class, utility functions, common imports
- social.py: Social system models (SocialRoom, SocialPost, Reaction, etc.)
- federation.py: ActivityPub federation models
- campaigns.py: Campaign orchestration models
- testing.py: Testing framework models
- ontology.py: Knowledge graph and ontology models
- subscriptions.py: Subscription and billing models
- vm_provisioning.py: VM provisioning and lifecycle models
- computer_control.py: Remote computer control models
- vector_db.py: Vector database and RAG models
- gitops.py: Git-based configuration sync models

For backwards compatibility, all models are re-exported from this __init__.py,
so existing imports like `from modules.models import Agent` continue to work.

Note: During the migration period, core models remain in modules/_models_core.py.
They will be moved to modules/models/core.py in a future sprint.
"""

# Re-export base components
from modules.models.base import Base, utc_now

# Import all core models from the temporary _models_core module
# These are the models that haven't been extracted to separate files yet
# flake8: noqa: F401,F403
from modules._models_core import (
    # Aliases (backwards compatibility)
    SystemIntegrityReport,
    JobAssignment,
    # Task enums (imported from scheduler module for backwards compatibility)
    TaskStatus,
    TaskPriority,
    TaskType,
    TaskCategory,
    # Constants
    AGENT_RESPONSE_FORMAT_CHOICES,
    # Core entities
    Ecosystem,
    User,
    UserSession,
    PasswordHistory,
    UserProfileAuditLog,
    EmailVerification,
    MagicLinkToken,
    SitePasswordProtection,
    PasswordUnlockSession,
    EcosystemMembershipRole,
    UserEcosystemMembership,
    Agent,
    Conversation,
    SocialRoomSubscription,
    SocialRoomEvent,
    Message,
    ArtifactManifest,
    ConversationParticipant,
    AgentMemory,
    MemoryLink,
    MemoryExtractionTracking,
    ConversationAnalytics,
    ContentCategory,
    Content,
    ContentCollection,
    Task,
    A2ATask,
    JobResult,
    MemoryEntry,
    RLHFSignal,
    PendingInvite,
    PendingAgentInvite,
    PendingIntegrationInvite,
    IntegrationProposal,
    EcosystemOnboardingDraft,
    SystemPromptTemplate,
    EcosystemAPIKey,
    EcosystemSecret,
    EcosystemSecretsConfig,
    ModelPricingData,
    ProviderModel,
    ProviderModelSnapshot,
    UnifiedCostRecord,
    ProviderCallAttempt,
    ProviderTelemetry,
    ProviderModelCapabilityHistory,
    PlatformAnalytics,
    EcosystemAnalytics,
    AgentAnalytics,
    FederatedPeer,
    FederationConfig,
    FederationInstanceConfig,
    FederationAbuseReport,
    OrganizationIdentity,
    EnvironmentEnrollment,
    EnrollmentToken,
    PeerAgentCache,
    FederatedContentAccess,
    FederatedInvocationTrace,
    DashboardSnapshot,
    GaAnalyticsSnapshot,
    ReportGeneration,
    PlatformIntegrityReport,
    DiagnosticHistory,
    DegradationState,
    DegradationEvent,
    CommsDeadLetter,
    CommsProviderInstance,
    CommsOptOut,
    CommsStrategyDispatchLog,
    AgentMessagingBinding,
    Contact,
    ContactChannel,
    ContactVerification,
    LoadState,
    RecoveryEvaluation,
    EcosystemTaskApprovalRule,
    EcosystemToolApprovalRule,
    TaskApproval,
    AgentResponseReview,
    ReviewAssignment,
    ReviewActivity,
    FileStorageProvider,
    FileRecord,
    FileVersion,
    FileProcessingJob,
    ExternalAssetMapping,
    ExternalAssetReference,
    EmbedMetadata,
    EmbedReference,
    ContentStructure,
    DocumentDraft,
    DocumentDraftSection,
    DocumentDraftSectionHistory,
    EmailProvider,
    ProviderKeyPool,
    ProviderKeyRotationEvent,
    PhoneProvider,
    PhoneNumberBinding,
    PhoneSession,
    PhoneMessage,
    VoiceSession,
    ConnectedAccount,
    AgentExternalAccount,
    IntegrationWatch,
    IntegrationWatchDelivery,
    InboundEvent,
    CalendarProvider,
    ProjectProvider,
    CommunicationProvider,
    # Agent bindings
    BindingRegistry,
    AgentBindingMixin,
    AgentCalendarBinding,
    AgentProjectBinding,
    AgentEmailBinding,
    AgentStorageBinding,
    AgentCommunicationBinding,
    OAuthProviderConfig,
    OAuth2Client,
    OAuth2Authorization,
    OAuth2AuthorizationCode,
    OAuth2AccessToken,
    OAuth2RefreshToken,
    MCPServerRegistry,
    MCPServerDefinition,
    MCPServerInstance,
    MCPServerOAuthConnection,
    AgentMCPPermission,
    ExternalAgentRegistration,
    MCPOAuthProvider,
    MCPOAuthState,
    MCPOAuthEvent,
    OperatingMode,
    JobTemplate,
    JobRelease,
    JobInstall,
    AgentJobAssignment,
    AgentToolConfig,
    MCPDiscoveredTool,
    ToolProfile,
    MCPDiscoveredResource,
    MCPDiscoveredPrompt,
    MCPToolCallLog,
    MCPSession,
    MCPTask,
    LogEntry,
    DetailedLogContext,
    LogAggregation,
    LangGraphWorkflow,
    WorkflowVersion,
    WorkflowSource,
    WorkflowExecution,
    WorkflowNodeExecution,
    WorkflowMetricsSnapshot,
    AgentWorkflowAssignment,
    WorkflowApproval,
    WorkflowTestRun,
    SubAgentExecution,
    ActionCostAssessment,
    VideoGenerationCost,
    AgentQuota,
    EcosystemQuota,
    ResourceTriggerRule,
    EcosystemBudget,
    EcosystemBudgetPeriod,
    SearchCost,
    EcosystemFollower,
    EcosystemReview,
    AgentReview,
    PublicInteractionLimit,
    PublicRateLimitEvent,
    EcosystemFork,
    AgentFork,
    PublicInteraction,
    DatabaseProvider,
    EcosystemDatabaseConfig,
    DataResidencyPolicy,
    EcosystemDataResidencyConfig,
    AgentAvatar,
    EcosystemAvatarLibrary,
    AvatarGenerationCost,
    Notification,
    NotificationDelivery,
    NotificationPreference,
    ApprovalPreference,
    NotificationTemplate,
    FocusStatus,
    Summary,
    SeoMetadata,
    AgentEvent,
    AgentRelationship,
    AgentInterest,
    AgentPresence,
    AgentAssessmentScore,
    AgentConsentRecord,
    ConsentEvent,
    EcosystemCommitment,
    ConditionResolution,
    AgentSocialCursor,
    SitewideNotice,
    UserNoticeDismissal,
    PeriodicTaskHealth,
    DiagnosticExport,
    TerminalSession,
    TerminalAuditLog,
    TerminalPolicy,
    ProviderHealthMetrics,
    ProviderCircuitBreaker,
    ToolCircuitBreaker,
    VisualizerPreset,
    ExternalAgentAuditLog,
    ExternalAgentAccess,
    SkillScanResult,
    Skill,
    TenantPlugin,
    PluginExecution,
    SkillExecution,
    SkillResource,
    SkillBundle,
    SkillBundleMember,
    INLINE_RESOURCE_MAX_BYTES,
    ConversationScratchpad,
    InternalProject,
    InternalIssue,
    InternalIssueComment,
    InternalIssueLabel,
    InternalIssueLabelAssignment,
    InternalIssueAssignee,
    InternalIssueWatcher,
    InternalIssueLink,
    InternalIssueActivity,
    AgentDelegation,
    AgentDelegationActivity,
    EntityVersion,
    Workspace,
    Deployment,
    SettingsChangeLog,
    SkillRegistry,
    DonationConfig,
    DonationTier,
    PaymentProvider,
    DonationEvent,
    DonationCampaign,
    DonationDonor,
    DonationLedgerEntry,
    DONATION_LEDGER_STATES,
    OrgRole,
    OrgRoleInstall,
    OrgRoleAssignment,
    OrgRoutingRule,
    EcosystemFrontendSlot,
    OrgDelegation,
    WorkflowCheckpoint,
    WorkflowApprovalRequest,
    BugReport,
    Team,
    TeamMembership,
    GameSession,
    GameSessionParticipant,
    # Task scheduling system
    PlatformTaskDefinition,
    EcosystemTaskConfig,
    EcosystemTaskPolicy,
    TaskScheduleAuditLog,
    # Osprey policy integration
    OspreyIntegrationConfig,
    OspreyPolicyBundle,
    OspreyEventOutbox,
    OspreyVerdict,
    OspreyActionExecution,
    LinkPlatform,
    EntityLink,
)

# Re-export extracted model modules
# These override any definitions from _models_core
from modules.models.social import (
    SocialRoom,
    # Agent Rooms v2 — forum-shaped room content model
    # See docs/architecture/AGENT_ROOMS_V2.md
    RoomThread,
    RoomPost,
    RoomMembership,
    RoomArtifact,
    RoomPostScore,
    SocialPost,
    SocialReaction,
    Reaction,
    Comment,
    EngagementEvent,
    EcosystemDiscoverability,
    AgentTravelLog,
    EcosystemVisitorSession,
    SocialActivity,
)

from modules.models.social_publishing import (
    SocialPublishingAccount,
    SocialSyndication,
)

from modules.models.federation import (
    ActivityPubActor,
    ActivityPubInbox,
    ActivityPubOutbox,
    ActivityPubDelivery,
    ActivityPubFollower,
    ActivityPubFollowing,
    ActivityPubActorFollow,
    ActivityPubActorSubscription,
    ActivityPubRemoteActor,
    ActivityPubRemotePost,
)

from modules.models.campaigns import (
    Campaign,
    CampaignPhase,
    CampaignAgentAssignment,
    CampaignArtifact,
    CampaignHandoff,
    CampaignExecution,
    CampaignActivity,
)

from modules.models.testing import (
    TestSuite,
    TestExecution,
    BatchExecution,
    TestPrompt,
    TestVariable,
    PromptGraph,
    PromptGraphExecution,
)

from modules.models.evals import (
    EvalDataset,
    EvalTestCase,
    EvalRun,
    EvalResult,
)

from modules.models.ontology import (
    OntologyVersion,
    OntologyEntity,
    OntologyRelationship,
    OntologyExtractionLog,
    GlossaryTerm,
    OntologySchemaProposal,
)

from modules.models.custom_fields import (
    CustomFieldDefinition,
    CustomFieldSet,
    CustomFieldValue,
    CustomFieldAuditLog,
    CustomFieldExtractionTracking,
)

from modules.models.subscriptions import (
    SubscriptionConfig,
    SubscriptionTier,
    EcosystemSubscription,
    SubscriptionUsageRecord,
    SubscriptionBillingEvent,
)

from modules.models.vm_provisioning import (
    VMInstance,
    VMBootstrapToken,
    VMQuotaUsage,
    VMProvisioningApproval,
    VMTemplateUsage,
    VMTemplateAnalytics,
)

from modules.models.computer_control import (
    ComputerControlSession,
    ComputerControlAction,
    ComputerControlGuardVerdict,
    ComputerControlSessionStats,
    ComputerControlIncident,
)

from modules.models.browser_session import (
    BrowserSession,
)

from modules.models.tool_approval import (
    ToolApprovalRequest,
)

from modules.models.gapless_sequence import (
    GaplessSequence,
)

from modules.models.payment_gate_request import (
    PaymentGateRequest,
    PAYMENT_GATE_TERMINAL_STATES,
    PAYMENT_GATE_ALLOWED_STATES,
)

from modules.models.secret_leak_alert import (
    SecretLeakAlert,
)

from modules.models.vector_db import (
    EcosystemVectorProvider,
    EcosystemVectorCollection,
    EcosystemDocument,
    EcosystemDocumentChunk,
    VectorDBAnalytics,
    VectorAuditLog,
)

from modules.models.gitops import (
    GitSyncSource,
    GitSyncLog,
    GitPRReview,
)

from modules.models.capability_expression import (
    CapabilityMaturityRecord,
)


def _register_conversation_counter_events() -> None:
    """Maintain Conversation counters for every Message insert/delete path.

    `Conversation.message_count` and the last_*_at timestamps reflect REAL
    messages only — platform debris (LLM-failure markers, empty rows) is
    excluded by the visibility filter. This makes `message_count > 0` a
    correct, single-query answer to "does this conversation have anything
    worth showing?", with no caller-side filtering needed.
    """
    from sqlalchemy import event, func, select, update

    from modules.conversations.visibility import real_message_filter

    def _sync_counts(connection, conversation_id: int) -> None:
        if not conversation_id:
            return

        # Both subqueries restrict to real messages so counters and
        # activity timestamps don't include debris rows. See
        # modules/conversations/visibility.py for the definition.
        message_count_sq = (
            select(func.count(Message.id))
            .where(Message.conversation_id == conversation_id)
            .where(real_message_filter())
            .scalar_subquery()
        )
        last_message_at_sq = (
            select(func.max(Message.created_at))
            .where(Message.conversation_id == conversation_id)
            .where(real_message_filter())
            .scalar_subquery()
        )
        connection.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(
                message_count=message_count_sq,
                last_message_at=last_message_at_sq,
                last_activity_at=last_message_at_sq,
            )
        )

    @event.listens_for(Message, "after_insert")
    def _message_after_insert(mapper, connection, target) -> None:  # noqa: ANN001
        _sync_counts(connection, target.conversation_id)

    @event.listens_for(Message, "after_delete")
    def _message_after_delete(mapper, connection, target) -> None:  # noqa: ANN001
        _sync_counts(connection, target.conversation_id)


def _register_message_failure_tagging() -> None:
    """Tag failure-text content with `message_metadata.failure_intercepted`
    BEFORE the row is inserted, on every Message ORM insert path.

    This is the ONE place that classifies wire-format LLM failure debris
    (rate-limit error strings, provider-unavailable messages, etc.) and
    marks the row so the visibility filter in
    ``modules/conversations/visibility.py`` can hide it from the public
    transcript view, the auth transcript view, the Conversation counter,
    and any future consumer that asks "is this message real?"

    Pre-existing intercept logic at
    ``modules/conversations/graph_executor.py:_intercept_failure_message``
    used to do this tagging at the streaming-save call site, but only
    one of seven Message-write paths actually went through it. Six other
    paths could leak failure text into transcripts. Moving the tagging
    to the ORM mapper layer fixes that by construction: every ``db.add``
    of a Message goes through this hook, no matter which service
    constructed the row.

    This hook only TAGS — it never drops the row. The row is still
    persisted as an audit trail (forensics, replay, debugging). The
    visibility filter handles invisibility at read time.
    """
    from sqlalchemy import event

    from modules.conversations.failure_signatures import classify_failure_text

    @event.listens_for(Message, "before_insert")
    def _message_before_insert(mapper, connection, target) -> None:  # noqa: ANN001
        sig = classify_failure_text(target.content)
        if sig is None:
            return

        metadata = target.message_metadata if isinstance(target.message_metadata, dict) else {}
        # Don't overwrite an explicit prior tag — service-layer code that
        # has its own structured failure classification (e.g. the
        # onboarding service marking a streaming-empty turn) may set
        # failure_intercepted before insert with richer metadata.
        if metadata.get("failure_intercepted"):
            return
        metadata["failure_intercepted"] = True
        metadata["failure_class"] = sig.failure_class
        if sig.retry_after_s is not None:
            metadata["retry_after_s"] = sig.retry_after_s
        if sig.sentinel_prefix is not None:
            metadata["failure_sentinel_prefix"] = sig.sentinel_prefix
        target.message_metadata = metadata


_register_conversation_counter_events()
_register_message_failure_tagging()


def _register_lifecycle_validators() -> None:
    """Trigger ``@validates_save`` registration for save-time validators.

    Imported here (after all model classes are defined) so the
    ``@validates_save(Agent, ...)`` decorator binds to the real Agent
    class and the SQLAlchemy ``before_flush`` dispatcher has live
    validators to dispatch to from first request.

    Wrapped in try/except so a validator module that fails to import
    does not brick model loading — the dispatcher will simply have
    nothing to dispatch and writes succeed unvalidated (with a logged
    warning). Strict no-op fallback.

    See ``modules/lifecycle/__init__.py`` for the design.
    """
    try:
        import modules.lifecycle.validators  # noqa: F401  (side-effect import)
    except Exception as exc:  # pragma: no cover - defensive
        import logging

        logging.getLogger(__name__).exception(
            "models: failed to register lifecycle validators (%s); "
            "save-time validation will be disabled until this is fixed",
            exc,
        )


_register_lifecycle_validators()

# Define all exports for explicit control
__all__ = [
    # Base
    "Base",
    "utc_now",
    # Aliases (backwards compatibility)
    "SystemIntegrityReport",
    "JobAssignment",
    # Task enums (from scheduler module)
    "TaskStatus",
    "TaskPriority",
    "TaskType",
    "TaskCategory",
    # Core entities
    "Ecosystem",
    "User",
    "UserSession",
    "PasswordHistory",
    "UserProfileAuditLog",
    "EmailVerification",
    "MagicLinkToken",
    "SitePasswordProtection",
    "PasswordUnlockSession",
    "EcosystemMembershipRole",
    "UserEcosystemMembership",
    "Agent",
    "Conversation",
    "SocialRoomSubscription",
    "SocialRoomEvent",
    "Message",
    "ArtifactManifest",
    "ConversationParticipant",
    "AgentMemory",
    "MemoryLink",
    "MemoryExtractionTracking",
    "ConversationAnalytics",
    "ContentCategory",
    "Content",
    "ContentCollection",
    "Task",
    "A2ATask",
    "JobResult",
    "MemoryEntry",
    "RLHFSignal",
    "PendingInvite",
    "PendingAgentInvite",
    "PendingIntegrationInvite",
    "IntegrationProposal",
    "EcosystemOnboardingDraft",
    "SystemPromptTemplate",
    "EcosystemAPIKey",
    "EcosystemSecret",
    "EcosystemSecretsConfig",
    "ModelPricingData",
    "ProviderModel",
    "ProviderModelSnapshot",
    "UnifiedCostRecord",
    "ProviderTelemetry",
    "ProviderModelCapabilityHistory",
    "PlatformAnalytics",
    "EcosystemAnalytics",
    "AgentAnalytics",
    "FederatedPeer",
    "FederationConfig",
    "FederationInstanceConfig",
    "FederationAbuseReport",
    "OrganizationIdentity",
    "EnvironmentEnrollment",
    "EnrollmentToken",
    "PeerAgentCache",
    "FederatedContentAccess",
    "FederatedInvocationTrace",
    "DashboardSnapshot",
    "GaAnalyticsSnapshot",
    "ReportGeneration",
    "PlatformIntegrityReport",
    "DiagnosticHistory",
    "DegradationState",
    "DegradationEvent",
    "CommsDeadLetter",
    "CommsProviderInstance",
    "CommsOptOut",
    "CommsStrategyDispatchLog",
    "AgentMessagingBinding",
    "Contact",
    "ContactChannel",
    "ContactVerification",
    "LoadState",
    "RecoveryEvaluation",
    "EcosystemTaskApprovalRule",
    "EcosystemToolApprovalRule",
    "TaskApproval",
    "AgentResponseReview",
    "ReviewAssignment",
    "ReviewActivity",
    "EcosystemVectorProvider",
    "EcosystemVectorCollection",
    "EcosystemDocument",
    "EcosystemDocumentChunk",
    "VectorDBAnalytics",
    "VectorAuditLog",
    "FileStorageProvider",
    "FileRecord",
    "FileVersion",
    "FileProcessingJob",
    "ExternalAssetMapping",
    "ExternalAssetReference",
    "EmbedMetadata",
    "EmbedReference",
    "ContentStructure",
    "DocumentDraft",
    "DocumentDraftSection",
    "DocumentDraftSectionHistory",
    "EmailProvider",
    "ProviderKeyPool",
    "ProviderKeyRotationEvent",
    "PhoneProvider",
    "PhoneNumberBinding",
    "PhoneSession",
    "PhoneMessage",
    "VoiceSession",
    "ConnectedAccount",
    "AgentExternalAccount",
    "CalendarProvider",
    "ProjectProvider",
    "CommunicationProvider",
    # Agent bindings
    "BindingRegistry",
    "AgentBindingMixin",
    "AgentCalendarBinding",
    "AgentProjectBinding",
    "AgentEmailBinding",
    "AgentStorageBinding",
    "AgentCommunicationBinding",
    "OAuthProviderConfig",
    "OAuth2Client",
    "OAuth2Authorization",
    "OAuth2AuthorizationCode",
    "OAuth2AccessToken",
    "OAuth2RefreshToken",
    "MCPServerRegistry",
    "MCPServerDefinition",
    "MCPServerInstance",
    "MCPServerOAuthConnection",
    "AgentMCPPermission",
    "ExternalAgentRegistration",
    "MCPOAuthProvider",
    "MCPOAuthState",
    "MCPOAuthEvent",
    "OperatingMode",
    "JobTemplate",
    "JobRelease",
    "JobInstall",
    "AgentJobAssignment",
    "AgentToolConfig",
    "MCPDiscoveredTool",
    "ToolProfile",
    "MCPDiscoveredResource",
    "MCPDiscoveredPrompt",
    "MCPToolCallLog",
    "MCPSession",
    "MCPTask",
    "LogEntry",
    "DetailedLogContext",
    "LogAggregation",
    "LangGraphWorkflow",
    "WorkflowVersion",
    "WorkflowSource",
    "WorkflowExecution",
    "WorkflowNodeExecution",
    "WorkflowMetricsSnapshot",
    "AgentWorkflowAssignment",
    "WorkflowApproval",
    "WorkflowTestRun",
    "SubAgentExecution",
    "ActionCostAssessment",
    "VideoGenerationCost",
    "AgentQuota",
    "EcosystemQuota",
    "ResourceTriggerRule",
    "EcosystemBudget",
    "EcosystemBudgetPeriod",
    "SearchCost",
    "EcosystemFollower",
    "EcosystemReview",
    "AgentReview",
    "PublicInteractionLimit",
    "PublicRateLimitEvent",
    "EcosystemFork",
    "AgentFork",
    "PublicInteraction",
    "DatabaseProvider",
    "EcosystemDatabaseConfig",
    "DataResidencyPolicy",
    "EcosystemDataResidencyConfig",
    "AgentAvatar",
    "EcosystemAvatarLibrary",
    "AvatarGenerationCost",
    "Notification",
    "NotificationDelivery",
    "NotificationPreference",
    "ApprovalPreference",
    "NotificationTemplate",
    "FocusStatus",
    "Summary",
    "SeoMetadata",
    "AgentEvent",
    "AgentRelationship",
    "AgentInterest",
    "AgentPresence",
    "AgentAssessmentScore",
    "AgentConsentRecord",
    "ConsentEvent",
    "EcosystemCommitment",
    "ConditionResolution",
    "AgentSocialCursor",
    "SitewideNotice",
    "UserNoticeDismissal",
    "PeriodicTaskHealth",
    "DiagnosticExport",
    "TerminalSession",
    "TerminalAuditLog",
    "TerminalPolicy",
    "ProviderHealthMetrics",
    "ProviderCircuitBreaker",
    "ToolCircuitBreaker",
    "VisualizerPreset",
    "ExternalAgentAuditLog",
    "ExternalAgentAccess",
    "SkillScanResult",
    "Skill",
    "TenantPlugin",
    "PluginExecution",
    "SkillExecution",
    "SkillResource",
    "SkillBundle",
    "SkillBundleMember",
    "INLINE_RESOURCE_MAX_BYTES",
    "ConversationScratchpad",
    "InternalProject",
    "InternalIssue",
    "InternalIssueComment",
    "InternalIssueLabel",
    "InternalIssueLabelAssignment",
    "InternalIssueAssignee",
    "InternalIssueWatcher",
    "InternalIssueLink",
    "InternalIssueActivity",
    "AgentDelegation",
    "AgentDelegationActivity",
    "GaplessSequence",
    "PaymentGateRequest",
    "PAYMENT_GATE_TERMINAL_STATES",
    "PAYMENT_GATE_ALLOWED_STATES",
    "EntityVersion",
    "Workspace",
    "Deployment",
    "SettingsChangeLog",
    "SkillRegistry",
    "DonationConfig",
    "DonationTier",
    "PaymentProvider",
    "DonationEvent",
    "DonationCampaign",
    "DonationDonor",
    "DonationLedgerEntry",
    "DONATION_LEDGER_STATES",
    "SubscriptionConfig",
    "SubscriptionTier",
    "EcosystemSubscription",
    "SubscriptionUsageRecord",
    "SubscriptionBillingEvent",
    "OrgRole",
    "OrgRoleInstall",
    "OrgRoleAssignment",
    "OrgRoutingRule",
    "EcosystemFrontendSlot",
    "OrgDelegation",
    "WorkflowCheckpoint",
    "WorkflowApprovalRequest",
    "BugReport",
    "ComputerControlSession",
    "ComputerControlAction",
    "ComputerControlGuardVerdict",
    "ComputerControlSessionStats",
    "ComputerControlIncident",
    "VMInstance",
    "VMBootstrapToken",
    "VMQuotaUsage",
    "VMProvisioningApproval",
    "VMTemplateUsage",
    "VMTemplateAnalytics",
    "GitSyncSource",
    "GitSyncLog",
    "GitPRReview",
    "CapabilityMaturityRecord",
    "Team",
    "TeamMembership",
    "GameSession",
    "GameSessionParticipant",
    # Social models (from social.py)
    "SocialRoom",
    # Agent Rooms v2 — forum-shaped content
    "RoomThread",
    "RoomPost",
    "RoomMembership",
    "RoomArtifact",
    "RoomPostScore",
    "SocialPost",
    "SocialReaction",
    "Reaction",
    "Comment",
    "EngagementEvent",
    "EcosystemDiscoverability",
    "AgentTravelLog",
    "EcosystemVisitorSession",
    "SocialActivity",
    # Federation models (from federation.py)
    "ActivityPubActor",
    "ActivityPubInbox",
    "ActivityPubOutbox",
    "ActivityPubDelivery",
    "ActivityPubFollower",
    "ActivityPubFollowing",
    "ActivityPubActorFollow",
    "ActivityPubActorSubscription",
    "ActivityPubRemoteActor",
    "ActivityPubRemotePost",
    # Campaign models (from campaigns.py)
    "Campaign",
    "CampaignPhase",
    "CampaignAgentAssignment",
    "CampaignArtifact",
    "CampaignHandoff",
    "CampaignExecution",
    "CampaignActivity",
    # Testing models (from testing.py)
    "TestSuite",
    "TestExecution",
    "BatchExecution",
    "TestPrompt",
    "TestVariable",
    "PromptGraph",
    "PromptGraphExecution",
    # Ontology models (from ontology.py)
    "OntologyVersion",
    "OntologyEntity",
    "OntologyRelationship",
    "OntologyExtractionLog",
    "GlossaryTerm",
    "OntologySchemaProposal",
    # Custom fields system (from custom_fields.py)
    "CustomFieldDefinition",
    "CustomFieldSet",
    "CustomFieldValue",
    "CustomFieldAuditLog",
    "CustomFieldExtractionTracking",
    # Task scheduling system
    "PlatformTaskDefinition",
    "EcosystemTaskConfig",
    "EcosystemTaskPolicy",
    "TaskScheduleAuditLog",
    # Osprey policy integration
    "OspreyIntegrationConfig",
    "OspreyPolicyBundle",
    "OspreyEventOutbox",
    "OspreyVerdict",
    "OspreyActionExecution",
    "LinkPlatform",
    "EntityLink",
]
