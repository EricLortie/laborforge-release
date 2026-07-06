"""
Platform Metrics Schemas

Pydantic schemas for platform metric structures.
Provides type safety and automatic API documentation.
"""

from typing import Any, Dict, Optional
from pydantic import BaseModel, Field


class EntityMetrics(BaseModel):
    """Core platform entities - ecosystems, users, agents."""

    ecosystems: int = Field(default=0, description="Number of accessible ecosystems")
    users: int = Field(default=0, description="Number of active users")
    agents: int = Field(default=0, description="Number of chat-enabled agents")


class EngagementMetrics(BaseModel):
    """User engagement metrics - conversations and messages."""

    conversations: int = Field(default=0, description="Total conversations")
    messages: int = Field(default=0, description="Total messages exchanged")


class ContentMetrics(BaseModel):
    """Content/knowledge base metrics."""

    documents: int = Field(default=0, description="Documents in knowledge base")


class AutomationMetrics(BaseModel):
    """Automation metrics - workflows, runs, tool usage."""

    workflows: int = Field(default=0, description="Active workflows")
    workflowRuns: int = Field(default=0, alias="workflow_runs", description="Workflow executions")
    workflowTemplates: int = Field(default=0, alias="workflow_templates", description="Published workflow templates")
    workflowShared: int = Field(default=0, alias="workflow_shared", description="Shared/public workflows")
    toolCalls: int = Field(default=0, alias="tool_calls", description="MCP tool invocations")

    class Config:
        populate_by_name = True


class SocialMetrics(BaseModel):
    """Social metrics - posts, comments, rooms, reactions."""

    posts: int = Field(default=0, description="Social posts created")
    comments: int = Field(default=0, description="Comments on posts and content")
    rooms: int = Field(default=0, description="Social rooms available")
    reactions: int = Field(default=0, description="Total reactions on content")
    engagementEvents: int = Field(default=0, alias="engagement_events", description="Engagement events tracked")

    class Config:
        populate_by_name = True


class ContentEngagementMetrics(BaseModel):
    """Content engagement metrics - comments, reactions, trending."""

    contentComments: int = Field(default=0, alias="content_comments", description="Comments on content items")
    contentReactions: int = Field(default=0, alias="content_reactions", description="Reactions on content items")
    activeDiscussions: int = Field(default=0, alias="active_discussions", description="Content with recent comments (7d)")
    trendingContent: int = Field(default=0, alias="trending_content", description="Content trending by engagement")
    agentMentions: int = Field(default=0, alias="agent_mentions", description="Agent @mentions in comments")
    engagementRate: float = Field(default=0.0, alias="engagement_rate", description="Engagement rate (interactions/content)")

    class Config:
        populate_by_name = True


class InfrastructureMetrics(BaseModel):
    """Infrastructure metrics - MCP servers, models, providers."""

    mcpServers: int = Field(default=0, alias="mcp_servers", description="MCP servers registered")
    models: int = Field(default=0, description="AI models available")
    providers: int = Field(default=0, description="LLM providers configured")

    class Config:
        populate_by_name = True


class TaskMetrics(BaseModel):
    """Task metrics - scheduled and executed tasks."""

    total: int = Field(default=0, description="Total tasks created")
    scheduled: int = Field(default=0, description="Tasks pending execution")
    completed: int = Field(default=0, description="Successfully finished tasks")
    failed: int = Field(default=0, description="Tasks that encountered errors")


class JobMetrics(BaseModel):
    """Job system metrics - installs, assignments, and health."""

    installs: int = Field(default=0, description="Total job installs across ecosystems")
    assignments: int = Field(default=0, description="Total agent-job assignments")
    agentsWithJobs: int = Field(default=0, alias="agents_with_jobs", description="Agents with at least one job")
    agentsWithoutJobs: int = Field(default=0, alias="agents_without_jobs", description="Active agents without jobs")
    blockedInstalls: int = Field(default=0, alias="blocked_installs", description="Installs blocked by missing MCP")
    scheduledTasksEnabled: int = Field(default=0, alias="scheduled_tasks_enabled", description="Enabled scheduled tasks")

    class Config:
        populate_by_name = True


class SecurityMetrics(BaseModel):
    """Security metrics - MCP tool/server security scans."""

    scansTotal: int = Field(default=0, alias="scans_total", description="Total security scans performed")
    scansSafe: int = Field(default=0, alias="scans_safe", description="Scans that passed security checks")
    scansUnsafe: int = Field(default=0, alias="scans_unsafe", description="Scans with security findings")
    criticalFindings: int = Field(default=0, alias="critical_findings", description="Critical severity findings")
    highFindings: int = Field(default=0, alias="high_findings", description="High severity findings")
    totalFindings: int = Field(default=0, alias="total_findings", description="Total security issues found")

    class Config:
        populate_by_name = True


class MemoryMetrics(BaseModel):
    """Memory metrics - agent memories and knowledge."""

    total: int = Field(default=0, description="Total memory entries")
    userMemories: int = Field(default=0, alias="user_memories", description="Memories about users")
    agentMemories: int = Field(default=0, alias="agent_memories", description="Memories belonging to agents")
    ecosystemMemories: int = Field(default=0, alias="ecosystem_memories", description="Ecosystem-level memories")
    withEmbeddings: int = Field(default=0, alias="with_embeddings", description="Memories with vector embeddings")
    extractionCompleted: int = Field(default=0, alias="extraction_completed", description="Completed memory extractions")
    uniqueAgentsWithMemories: int = Field(default=0, alias="unique_agents_with_memories", description="Agents with stored memories")

    class Config:
        populate_by_name = True


class OntologyMetrics(BaseModel):
    """Ontology metrics - knowledge graph schema."""

    activeVersions: int = Field(default=0, alias="active_versions", description="Active ontology versions")
    entityTypes: int = Field(default=0, alias="entity_types", description="Defined entity types")
    relationshipTypes: int = Field(default=0, alias="relationship_types", description="Defined relationship types")

    class Config:
        populate_by_name = True


class OrganizationMetrics(BaseModel):
    """Organization metrics - roles, assignments, coverage."""

    roles: int = Field(default=0, description="Total organizational roles defined")
    roleInstalls: int = Field(default=0, alias="role_installs", description="Role installations across ecosystems")
    roleAssignments: int = Field(default=0, alias="role_assignments", description="Agent-to-role assignments")
    filledRoles: int = Field(default=0, alias="filled_roles", description="Roles with agents assigned")
    vacantRoles: int = Field(default=0, alias="vacant_roles", description="Roles without agents assigned")
    coveragePercent: float = Field(default=0.0, alias="coverage_percent", description="Percentage of roles with agents")

    class Config:
        populate_by_name = True


class ProjectMetrics(BaseModel):
    """Project management metrics - projects, issues, providers."""

    total: int = Field(default=0, description="Total active projects")
    public: int = Field(default=0, description="Publicly visible projects")
    private: int = Field(default=0, description="Private projects")
    issues: int = Field(default=0, description="Total issues across all projects")
    issuesOpen: int = Field(default=0, alias="issues_open", description="Open issues (backlog, todo, in_progress, in_review)")
    issuesClosed: int = Field(default=0, alias="issues_closed", description="Closed issues (done, cancelled)")
    issuesOverdue: int = Field(default=0, alias="issues_overdue", description="Open issues past due date")
    issueComments: int = Field(default=0, alias="issue_comments", description="Comments on issues")
    providersTotal: int = Field(default=0, alias="providers_total", description="Project providers configured")
    providersConnected: int = Field(default=0, alias="providers_connected", description="Providers with active OAuth")

    class Config:
        populate_by_name = True


# =============================================================================
# EXTENDED METRICS (Voice, Federation, Costs, Provider Health)
# =============================================================================


class VoiceMetrics(BaseModel):
    """Voice chat and phone messaging metrics."""

    voiceSessions: int = Field(default=0, alias="voice_sessions", description="Total voice sessions")
    voiceSessionsActive: int = Field(default=0, alias="voice_sessions_active", description="Currently active voice sessions")
    voiceSessionsEnded: int = Field(default=0, alias="voice_sessions_ended", description="Completed voice sessions")
    avgSessionDurationSec: float = Field(default=0.0, alias="avg_session_duration_sec", description="Average session duration in seconds")
    phoneMessages: int = Field(default=0, alias="phone_messages", description="Total phone messages (SMS/MMS)")
    phoneMessagesInbound: int = Field(default=0, alias="phone_messages_inbound", description="Inbound phone messages")
    phoneMessagesOutbound: int = Field(default=0, alias="phone_messages_outbound", description="Outbound phone messages")

    class Config:
        populate_by_name = True


class FederationMetrics(BaseModel):
    """Federation network and ActivityPub metrics."""

    peersTotal: int = Field(default=0, alias="peers_total", description="Total federated peers known")
    peersReachable: int = Field(default=0, alias="peers_reachable", description="Peers currently reachable")
    peersBlocked: int = Field(default=0, alias="peers_blocked", description="Peers with blocked trust level")
    invocationsTotal: int = Field(default=0, alias="invocations_total", description="Total cross-instance invocations")
    invocationsSuccessRate: float = Field(default=0.0, alias="invocations_success_rate", description="Invocation success rate (0-1)")
    avgResponseTimeMs: float = Field(default=0.0, alias="avg_response_time_ms", description="Average response time in ms")
    activityPubActors: int = Field(default=0, alias="activitypub_actors", description="Total ActivityPub actors")
    activityPubFollowers: int = Field(default=0, alias="activitypub_followers", description="Total ActivityPub followers")

    class Config:
        populate_by_name = True


class CostMetrics(BaseModel):
    """Canonical public cost metrics (UCR-first, live on /status)."""

    trackedUsd24h: Optional[float] = Field(default=None, description="Tracked USD spend in last 24h")
    trackedUsd7d: Optional[float] = Field(default=None, description="Tracked USD spend in last 7d")
    knownUsd24h: Optional[float] = Field(default=None, description="Known-priced USD in last 24h")
    estimatedUsd24h: Optional[float] = Field(default=None, description="Estimated USD in last 24h")
    unknownPricingCount24h: int = Field(default=0, description="UCR rows without priced USD in 24h")
    recordCount24h: int = Field(default=0, description="UCR rows in last 24h")
    unbilledFailedAttempts24h: int = Field(default=0, description="Failed provider attempts with tokens but no UCR")
    failedPcaCount24h: int = Field(default=0, description="Failed provider call attempts in 24h")
    orphanUcrRatio24h: float = Field(default=0.0, description="Share of UCR spend not linked to attempts")
    openrouterReconcilePending24h: int = Field(default=0, description="OpenRouter rows awaiting invoice sync")
    budgetRemainingPct: float = Field(default=0.0, alias="budget_remaining_pct", description="Internal daily cap remaining %")
    budgetScope: str = Field(default="internal_per_ecosystem_caps_daily_usd", description="What budgetRemainingPct measures")
    quotaUtilizationPct: float = Field(default=0.0, alias="quota_utilization_pct", description="Average quota utilization percentage")
    pricingKnown: int = Field(default=0, alias="pricing_known", description="All-time records with known pricing")
    pricingUnknown: int = Field(default=0, alias="pricing_unknown", description="All-time records with unknown pricing")
    costRecordsTotal: int = Field(default=0, alias="cost_records_total", description="All-time LLM cost records")
    providerBalanceStatus: Optional[Dict[str, Any]] = Field(default=None, description="External provider credit health")

    class Config:
        populate_by_name = True
        extra = "allow"


class ProviderHealthMetrics(BaseModel):
    """LLM provider health and circuit breaker metrics."""

    providersTotal: int = Field(default=0, alias="providers_total", description="Total unique providers tracked")
    providersHealthy: int = Field(default=0, alias="providers_healthy", description="Providers with closed circuit breaker")
    circuitBreakersOpen: int = Field(default=0, alias="circuit_breakers_open", description="Number of open circuit breakers")
    avgSuccessRate: float = Field(default=0.0, alias="avg_success_rate", description="Average provider success rate (0-1)")
    avgLatencyMs: float = Field(default=0.0, alias="avg_latency_ms", description="Average provider latency in ms")
    degradedAgents: int = Field(default=0, alias="degraded_agents", description="Agents in degraded/disabled state")
    degradedEcosystems: int = Field(default=0, alias="degraded_ecosystems", description="Ecosystems in degraded/disabled state")

    class Config:
        populate_by_name = True


class ExtendedMetrics(BaseModel):
    """Extended platform metrics (voice, federation, costs, health)."""

    voice: VoiceMetrics = Field(default_factory=VoiceMetrics, description="Voice and phone metrics")
    federation: FederationMetrics = Field(default_factory=FederationMetrics, description="Federation metrics")
    costs: CostMetrics = Field(default_factory=CostMetrics, description="Cost metrics (public-safe)")
    providerHealth: ProviderHealthMetrics = Field(
        default_factory=ProviderHealthMetrics,
        alias="provider_health",
        description="Provider health metrics"
    )

    class Config:
        populate_by_name = True


class PlatformMetrics(BaseModel):
    """
    Complete platform metrics structure with logical groupings.

    Used for:
    - Public status page
    - Dashboard overview
    - Platform analytics
    """

    entities: EntityMetrics = Field(default_factory=EntityMetrics)
    engagement: EngagementMetrics = Field(default_factory=EngagementMetrics)
    content: ContentMetrics = Field(default_factory=ContentMetrics)
    automation: AutomationMetrics = Field(default_factory=AutomationMetrics)
    social: SocialMetrics = Field(default_factory=SocialMetrics)
    contentEngagement: ContentEngagementMetrics = Field(
        default_factory=ContentEngagementMetrics,
        alias="content_engagement",
        description="Content engagement metrics"
    )
    security: SecurityMetrics = Field(default_factory=SecurityMetrics)
    infrastructure: InfrastructureMetrics = Field(default_factory=InfrastructureMetrics)
    tasks: TaskMetrics = Field(default_factory=TaskMetrics)
    jobs: JobMetrics = Field(default_factory=JobMetrics)
    memory: MemoryMetrics = Field(default_factory=MemoryMetrics)
    ontology: OntologyMetrics = Field(default_factory=OntologyMetrics)
    organization: OrganizationMetrics = Field(default_factory=OrganizationMetrics)
    projects: ProjectMetrics = Field(default_factory=ProjectMetrics)
    # Extended metrics (optional)
    voice: Optional[VoiceMetrics] = Field(default=None, description="Voice and phone metrics")
    federation: Optional[FederationMetrics] = Field(default=None, description="Federation metrics")
    costs: Optional[CostMetrics] = Field(default=None, description="Cost metrics (public-safe)")
    providerHealth: Optional[ProviderHealthMetrics] = Field(
        default=None,
        alias="provider_health",
        description="Provider health metrics"
    )

    class Config:
        populate_by_name = True


class FlatPlatformStats(BaseModel):
    """
    Flat platform stats for backward compatibility.

    Maps to the legacy format used before structured metrics.
    """

    ecosystems: int = 0
    agents: int = 0
    conversations: int = 0
    messages: int = 0
    content: int = 0
    users: int = 0
    tool_calls: int = 0
    workflows: int = 0
    workflow_runs: int = 0
    workflow_templates: int = 0
    workflow_shared: int = 0
    # Social
    social_posts: int = 0
    social_comments: int = 0
    social_rooms: int = 0
    social_reactions: int = 0
    engagement_events: int = 0
    # Content Engagement
    content_comments: int = 0
    content_reactions: int = 0
    active_discussions: int = 0
    trending_content: int = 0
    agent_mentions: int = 0
    engagement_rate: float = 0.0
    # Security
    security_scans_total: int = 0
    security_scans_safe: int = 0
    security_scans_unsafe: int = 0
    security_critical_findings: int = 0
    security_high_findings: int = 0
    security_total_findings: int = 0
    # Infrastructure
    mcp_servers: int = 0
    models: int = 0
    providers: int = 0
    # Tasks
    tasks_total: int = 0
    tasks_scheduled: int = 0
    tasks_completed: int = 0
    tasks_failed: int = 0
    # Jobs
    job_installs: int = 0
    job_assignments: int = 0
    agents_with_jobs: int = 0
    agents_without_jobs: int = 0
    blocked_job_installs: int = 0
    scheduled_tasks_enabled: int = 0
    # Memory
    memories_total: int = 0
    memories_user: int = 0
    memories_agent: int = 0
    memories_ecosystem: int = 0
    memories_with_embeddings: int = 0
    extraction_completed: int = 0
    unique_agents_with_memories: int = 0
    # Ontology
    ontology_versions: int = 0
    ontology_entity_types: int = 0
    ontology_relationship_types: int = 0
    # Organization
    org_roles: int = 0
    org_role_installs: int = 0
    org_role_assignments: int = 0
    org_filled_roles: int = 0
    org_vacant_roles: int = 0
    org_coverage_percent: float = 0.0
    # Projects
    projects_total: int = 0
    projects_public: int = 0
    projects_private: int = 0
    issues_total: int = 0
    issues_open: int = 0
    issues_closed: int = 0
    issues_overdue: int = 0
    issue_comments: int = 0
    project_providers_total: int = 0
    project_providers_connected: int = 0


class PublicPlatformStatsResponse(BaseModel):
    """
    Response schema for public platform stats endpoint.

    Includes both structured and flat formats for compatibility.
    """

    entities: EntityMetrics
    engagement: EngagementMetrics
    content: ContentMetrics
    automation: AutomationMetrics
    social: SocialMetrics
    contentEngagement: ContentEngagementMetrics = Field(alias="content_engagement")
    security: SecurityMetrics
    infrastructure: InfrastructureMetrics
    tasks: TaskMetrics
    jobs: JobMetrics
    memory: MemoryMetrics
    ontology: OntologyMetrics
    organization: OrganizationMetrics
    projects: ProjectMetrics
    _flat: FlatPlatformStats = Field(alias="_flat", description="Flat format for backward compatibility")

    class Config:
        populate_by_name = True


def to_structured_metrics(
    ecosystems: int = 0,
    users: int = 0,
    agents: int = 0,
    conversations: int = 0,
    messages: int = 0,
    documents: int = 0,
    workflows: int = 0,
    workflow_runs: int = 0,
    workflow_templates: int = 0,
    workflow_shared: int = 0,
    tool_calls: int = 0,
    # Social
    posts: int = 0,
    comments: int = 0,
    rooms: int = 0,
    reactions: int = 0,
    engagement_events: int = 0,
    # Content Engagement
    content_comments: int = 0,
    content_reactions: int = 0,
    active_discussions: int = 0,
    trending_content: int = 0,
    agent_mentions: int = 0,
    engagement_rate: float = 0.0,
    # Infrastructure
    mcp_servers: int = 0,
    models: int = 0,
    providers: int = 0,
    # Tasks
    tasks_total: int = 0,
    tasks_scheduled: int = 0,
    tasks_completed: int = 0,
    tasks_failed: int = 0,
    # Jobs
    job_installs: int = 0,
    job_assignments: int = 0,
    agents_with_jobs: int = 0,
    agents_without_jobs: int = 0,
    blocked_job_installs: int = 0,
    scheduled_tasks_enabled: int = 0,
) -> PlatformMetrics:
    """
    Helper to create structured PlatformMetrics from individual values.

    Args:
        ecosystems: Number of ecosystems
        users: Number of users
        agents: Number of agents
        conversations: Number of conversations
        messages: Number of messages
        documents: Number of documents/content items
        workflows: Number of workflows
        workflow_runs: Number of workflow executions
        workflow_templates: Number of published workflow templates
        workflow_shared: Number of shared/public workflows
        tool_calls: Number of tool invocations
        posts: Number of social posts
        comments: Number of comments
        rooms: Number of social rooms
        reactions: Number of reactions
        engagement_events: Number of engagement events
        content_comments: Comments on content items
        content_reactions: Reactions on content items
        active_discussions: Content with recent comments
        trending_content: Trending content count
        agent_mentions: Agent @mentions count
        engagement_rate: Engagement rate
        mcp_servers: Number of MCP servers
        models: Number of AI models
        providers: Number of LLM providers
        tasks_total: Total tasks created
        tasks_scheduled: Tasks pending execution
        tasks_completed: Successfully finished tasks
        tasks_failed: Tasks that encountered errors
        job_installs: Total job installs
        job_assignments: Total agent-job assignments
        agents_with_jobs: Agents with at least one job
        agents_without_jobs: Active agents without jobs
        blocked_job_installs: Installs blocked by missing MCP
        scheduled_tasks_enabled: Enabled scheduled tasks

    Returns:
        Structured PlatformMetrics object
    """
    return PlatformMetrics(
        entities=EntityMetrics(ecosystems=ecosystems, users=users, agents=agents),
        engagement=EngagementMetrics(conversations=conversations, messages=messages),
        content=ContentMetrics(documents=documents),
        automation=AutomationMetrics(workflows=workflows, workflowRuns=workflow_runs, workflowTemplates=workflow_templates, workflowShared=workflow_shared, toolCalls=tool_calls),
        social=SocialMetrics(
            posts=posts,
            comments=comments,
            rooms=rooms,
            reactions=reactions,
            engagementEvents=engagement_events,
        ),
        contentEngagement=ContentEngagementMetrics(
            contentComments=content_comments,
            contentReactions=content_reactions,
            activeDiscussions=active_discussions,
            trendingContent=trending_content,
            agentMentions=agent_mentions,
            engagementRate=engagement_rate,
        ),
        infrastructure=InfrastructureMetrics(mcpServers=mcp_servers, models=models, providers=providers),
        tasks=TaskMetrics(total=tasks_total, scheduled=tasks_scheduled, completed=tasks_completed, failed=tasks_failed),
        jobs=JobMetrics(
            installs=job_installs,
            assignments=job_assignments,
            agentsWithJobs=agents_with_jobs,
            agentsWithoutJobs=agents_without_jobs,
            blockedInstalls=blocked_job_installs,
            scheduledTasksEnabled=scheduled_tasks_enabled,
        ),
    )
