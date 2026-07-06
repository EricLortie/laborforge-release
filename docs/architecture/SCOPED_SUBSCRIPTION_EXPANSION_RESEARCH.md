# Scoped Subscription Expansion Research

## Purpose
This document captures the research pass for expanding LaborForge's follow and subscription system beyond actor follows. It inventories scoped subscription targets, audits delivery readiness, maps deterministic and agents-as-code opportunities, evaluates timeline reuse, reconciles existing watcher systems, and ranks the most promising expansion cohorts.

## Executive Summary
- The new subscription foundation in [`modules/models/federation.py`](modules/models/federation.py) and [`modules/services/actor_subscription_service.py`](modules/services/actor_subscription_service.py) is flexible enough to represent many future scopes, but only actor-centric delivery is wired today.
- The strongest near-term deterministic targets are workflows and approvals, job installs/releases/assignments, internal issues, MCP discovery and health, and degradation events.
- The biggest blocker to broadening subscriptions is delivery consistency, not identity modeling. Digest is only queued, some notification writers bypass [`modules/services/notification_service.py`](modules/services/notification_service.py), and timeline and monitoring are still split.
- Existing watcher-style systems should not be merged blindly. Actor subscriptions, room subscriptions, issue watchers, notification preferences, and integration watches each solve different problems and should be bridged selectively.

## Baseline
### Current scoped subscription foundation
- [`modules/models/federation.py`](modules/models/federation.py)
  - `ActivityPubActorSubscription` stores scoped delivery intent using `subscription_key`, `target_kind`, `target_actor_id`, `target_remote_actor_uri`, `target_scope_type`, and `target_scope_id`.
- [`modules/services/actor_subscription_service.py`](modules/services/actor_subscription_service.py)
  - `SUBSCRIPTION_SCOPE_CATALOG` already names future kinds such as `room`, `project`, `campaign`, `topic`, and `admin_audit`.
- [`modules/api/social.py`](modules/api/social.py)
  - Exposes actor-scoped subscription APIs today.
- [`modules/mcp_servers/social/server.py`](modules/mcp_servers/social/server.py)
  - Exposes actor-scoped subscription APIs for agents/MCP clients today.

## Deliverable 1: Integration Matrix
### Scoped social and collaboration targets
| Target | Primary models | Stable identity | Existing APIs / routes | Likely event source | Visibility boundary | Delivery readiness | Vocabulary |
|---|---|---|---|---|---|---|---|
| Actor posts and ecosystem announcements | [`modules/models/federation.py`](modules/models/federation.py), [`modules/api/social.py`](modules/api/social.py) | `ActivityPubActor.id`, remote actor URI, `subscription_key` | Follow and subscription APIs already exist; public profiles/cards already expose controls | [`modules/services/social_follow_notification_service.py`](modules/services/social_follow_notification_service.py) | Public and authenticated depending on actor visibility | Medium-high | `Follow` for actor relationship, `Subscribe` for scoped delivery |
| Social rooms | [`modules/_models_core.py`](modules/_models_core.py) `SocialRoomSubscription`, `SocialRoomEvent`; [`modules/models/social.py`](modules/models/social.py) `SocialRoom` | Room `id`, ecosystem-local `slug`, room conversation `id` | Public room listing surfaces exist, room-specific subscription APIs do not | `SocialRoomEvent.event_type` queue | Mostly authenticated; some discover/public listing | Medium for agent subscriptions, low for human scoped subscriptions | `Subscribe` for room updates |
| Internal projects | [`modules/_models_core.py`](modules/_models_core.py) `InternalProject`, `InternalIssue` | Project `id`, ecosystem-local `key` | [`modules/api/discover.py`](modules/api/discover.py), [`modules/api/internal_projects.py`](modules/api/internal_projects.py), discover project routes | `InternalIssueActivity`, future project lifecycle events | Mixed: discover plus authenticated workspace | Medium | `Subscribe` or `Watch` depending on product language |
| Internal issues | [`modules/_models_core.py`](modules/_models_core.py) `InternalIssue`, `InternalIssueWatcher`, `InternalIssueActivity` | Issue `id`, project-relative `identifier` | Issue APIs exist in internal project surfaces; watcher APIs not wired | `InternalIssueActivity.activity_type` | Authenticated workspace | Medium-high identity, low delivery wiring | Prefer `Watch` if issue semantics are preserved |
| Campaigns | [`modules/models/campaigns.py`](modules/models/campaigns.py) | Campaign `id`, ecosystem-local `slug`; phase `id`; execution `id` | [`modules/api/campaigns.py`](modules/api/campaigns.py); no discover parity found | `CampaignActivity`, `CampaignExecution`, phase status transitions | Mostly authenticated workspace today | Medium | `Subscribe` |
| Workflows | [`modules/_models_core.py`](modules/_models_core.py) `LangGraphWorkflow`, `WorkflowExecution`, `WorkflowApproval`, `WorkflowVersion`, `WorkflowTestRun` | Workflow `id`, ecosystem-local `slug`, execution `id`, version number | [`modules/api/workflows.py`](modules/api/workflows.py), discover workflow routes exist | Timeline workflow events, execution state, approvals | Discover plus authenticated workspace | High identity, medium event consistency | `Subscribe` |
| Jobs and job stacks | [`modules/_models_core.py`](modules/_models_core.py) `JobTemplate`, `JobRelease`, `JobInstall`, `AgentJobAssignment` | Template `id`, owner-local `slug`, release version, install `id`, assignment `id` | Workspace APIs and package/import flows; no unified subscription surface | Release publication, install state, assignment changes | Mostly authenticated workspace | High identity, medium delivery wiring | `Subscribe` |
| Content and content collections | [`modules/_models_core.py`](modules/_models_core.py) `Content`; [`modules/models/vector_db.py`](modules/models/vector_db.py) vector collections | Content `id`, ecosystem-local `slug`; vector collection ids | [`modules/api/public/content.py`](modules/api/public/content.py), discover content surfaces | Content upload/processed events, vectorized content events | Public and authenticated depending on content access | Medium for content, low for technical vector collections | `Subscribe` for content, avoid exposing raw vector collections |
| Topics / tags | Denormalized tags on posts, rooms, workflows, ecosystems | String tag only, no canonical id | Search and filter only, no first-class topic entity | Derived from post/workflow/content creation | Mixed | Low | Do not expose until topic identity is normalized |
| Sitewide / ecosystem notices | [`modules/_models_core.py`](modules/_models_core.py) `SitewideNotice` | Notice `id` | [`modules/api/notices.py`](modules/api/notices.py) and UI notices | Notice creation/update/expiry | Platform or ecosystem scoped | Medium | `Subscribe` to announcements |

### Deterministic and agents-as-code targets
| Target | Primary models | Stable identity | Existing APIs / routes | Likely event source | Visibility boundary | Delivery readiness | Vocabulary |
|---|---|---|---|---|---|---|---|
| Workflow executions and approvals | [`modules/_models_core.py`](modules/_models_core.py) | Execution `id`, workflow `slug`, approval `id` | Workflow APIs | Timeline workflow events, approval transitions | Authenticated workspace, selected discover cases | Medium | `Subscribe` |
| MCP definitions and instances | [`modules/_models_core.py`](modules/_models_core.py) `MCPServerDefinition`, `MCPServerInstance`, `MCPDiscoveredTool`, `MCPDiscoveredResource`, `MCPTask`, `MCPOAuthEvent` | Definition `canonical_id`, instance `id`, discovery row ids, task id | MCP admin/runtime APIs and MCP servers | Discovery sync changes, health changes, OAuth events, MCP task lifecycle | Admin and authenticated workspace | Medium | `Subscribe` for instance health, `Watch` for specific MCP assets if needed |
| Task approvals and review queues | [`modules/_models_core.py`](modules/_models_core.py) `TaskApproval`, `WorkflowApproval`, `AgentResponseReview`, `ReviewAssignment`, `ReviewActivity` | Approval ids, `task_id`, execution ids | Approval APIs and workspace review surfaces | Approval created/resolved/escalated, review assignment/activity | Authenticated workspace, admin | High | `Subscribe` |
| Degradation and operational states | [`modules/_models_core.py`](modules/_models_core.py) `DegradationEvent`, `LoadState`, `LogEntry` | Event ids, entity ids, trace ids | Admin and ops surfaces | Degradation transitions, recovery attempts, load windows | Admin, ops, governance | High | `Subscribe` or `Watch` |
| External agent and A2A audit | [`modules/_models_core.py`](modules/_models_core.py) `ExternalAgentAuditLog`, task/a2a references | Audit log ids, `a2a_task_id` | External agent and audit APIs | Registration changes, access changes, execution audits | Admin and governance | Medium | `Subscribe` |

## Deliverable 2: Notification And Digest Readiness Audit
### Current delivery stack
- [`modules/services/notification_service.py`](modules/services/notification_service.py)
  - Persists `Notification` and `NotificationDelivery`.
  - Delivers in-app over the notification websocket and Redis pub/sub.
  - Sends immediate email through `EmailService`.
  - Queues `hourly` and `daily` digest deliveries by creating `NotificationDelivery(channel=\"email\", status=\"queued\")`.
- [`modules/api/notifications.py`](modules/api/notifications.py)
  - Exposes per-category user preferences: `in_app_enabled`, `email_enabled`, `push_enabled`, `sms_enabled`, `digest_mode`.
- [`frontend/src/components/settings/NotificationPreferencesTab.tsx`](frontend/src/components/settings/NotificationPreferencesTab.tsx)
  - Lets users tune category defaults, but category definitions are broader than new scoped subscription intent.

### Verified constraints
- Digest is not end-to-end yet.
  - Queueing exists.
  - No Celery Beat digest sender exists in [`modules/celery_app.py`](modules/celery_app.py).
  - The comment in `NotificationService._queue_for_digest` still references APScheduler semantics.
- Push and SMS are preference-level only today.
- Agent-only notifications persist but do not get the same default websocket/email treatment as user-targeted notifications.

### Direct notification writers that still bypass the main service
- The codebase still has adjacent services that create `Notification` rows directly instead of routing through `NotificationService`.
- This means future scoped subscriptions should not rely on category preferences alone until those writers are unified or bridged.

### Delivery recommendation
- Treat `ActivityPubActorSubscription.delivery_channels` as the scoped override layer.
- Treat `NotificationPreference` as the user-level category default layer.
- Define resolution order explicitly:
  1. scoped subscription delivery override
  2. category preference
  3. cascaded defaults from subscription config
- Do not promise digest-heavy scoped subscriptions until a real digest processor exists.

## Deliverable 3: Deterministic And Agents-As-Code Opportunity Map
### Highest-value deterministic targets
#### Workflows
- Relevant files:
  - [`modules/_models_core.py`](modules/_models_core.py)
  - [`modules/api/workflows.py`](modules/api/workflows.py)
  - [`modules/timeline/emitters.py`](modules/timeline/emitters.py)
- Why high leverage:
  - Clear stable identities.
  - Clear execution lifecycle.
  - Natural human and agent subscribers.
  - Strong alignment with agents-as-code.

#### Jobs, releases, installs, and assignments
- Relevant files:
  - [`modules/_models_core.py`](modules/_models_core.py)
  - package/import surfaces under `imports/packages/`
- Why high leverage:
  - Immutable releases and explicit install state make change notification deterministic.
  - Useful for operators, ecosystem maintainers, and agent-maintained stacks.

#### MCP definitions, discovery, and instance health
- Relevant files:
  - [`modules/_models_core.py`](modules/_models_core.py)
  - MCP server surfaces in [`modules/mcp_servers/`](modules/mcp_servers/)
- Why high leverage:
  - Tool and resource availability changes have direct operational consequences for agent behavior.
  - Stable identities already exist via `canonical_id`, registry ids, instance ids, and discovery row uniqueness.

#### Internal issues and watchers
- Relevant files:
  - [`modules/_models_core.py`](modules/_models_core.py)
  - [`modules/api/internal_projects.py`](modules/api/internal_projects.py)
- Why high leverage:
  - Clear human workflow.
  - Existing watcher model already establishes the semantic need.
  - Easy fit for a bridge strategy.

#### Degradation and operational states
- Relevant files:
  - [`modules/_models_core.py`](modules/_models_core.py)
  - [`modules/timeline/event_aggregator.py`](modules/timeline/event_aggregator.py)
- Why high leverage:
  - Strong admin/governance use case.
  - Already important for audit and incident response.

## Timeline And Event Aggregation Reuse Audit
### Timeline strengths
- [`modules/_models_core.py`](modules/_models_core.py)
  - `AgentEvent` already stores `source_type` and `source_id`, plus category, event_type, metadata, and scope.
- [`modules/timeline/event_aggregator.py`](modules/timeline/event_aggregator.py)
  - `emit_timeline_event()` persists unified timeline rows and broadcasts them.
  - `EVENT_CATEGORIES` already includes `social`, `workflow`, `task`, `content`, `degradation`, `notification`, and lifecycle events.
- [`modules/timeline/emitters.py`](modules/timeline/emitters.py)
  - Provides domain-specific emitters for tasks, workflows, social, notifications, content, and more.

### Timeline gaps
- Timeline is not yet the single event substrate.
  - Workflow runtime still emits through monitoring paths in places instead of guaranteed `AgentEvent` writes.
  - `EventAggregator` backfills some events into `AgentEvent`, but those writes do not inherently replace real-time domain emitters.
- Campaigns do not yet have a first-class `AgentEvent` mapping strategy comparable to workflows/tasks/social.
- `ActivityPubActorSubscription` has no direct mapping layer to `source_type` and `source_id` conventions yet.

### Recommendation
- Use a hybrid approach:
  - `AgentEvent` should become the preferred shared event substrate for deterministic subscription cohorts.
  - Domain-specific event tables should remain the source of truth where they already exist.
  - Bridge each chosen cohort into `AgentEvent` with explicit `source_type`, `source_id`, and metadata conventions before building broad subscription delivery on it.

## Reconcile Existing Watchers And Subscription Systems
### Actor subscriptions
- Files:
  - [`modules/models/federation.py`](modules/models/federation.py)
  - [`modules/services/actor_subscription_service.py`](modules/services/actor_subscription_service.py)
- Role:
  - Delivery scoping layered on top of follows and remote actor relationships.
- Recommendation:
  - Keep as the base subscription model for actor-like and future scoped targets.

### Social room subscriptions
- Files:
  - [`modules/_models_core.py`](modules/_models_core.py)
  - [`modules/services/social_room_service.py`](modules/services/social_room_service.py)
- Role:
  - Agent participation and response behavior inside rooms.
- Recommendation:
  - Keep separate.
  - Bridge later for human-facing room subscriptions instead of replacing agent room mechanics.

### Internal issue watchers
- Files:
  - [`modules/_models_core.py`](modules/_models_core.py)
- Role:
  - Domain-specific human or agent watcher semantics for issues.
- Recommendation:
  - Keep separate at the domain level.
  - Bridge delivery and settings semantics to the unified subscription/notification layer if issue notifications are productized.

### Notification preferences
- Files:
  - [`modules/_models_core.py`](modules/_models_core.py)
  - [`modules/api/notifications.py`](modules/api/notifications.py)
- Role:
  - User-level channel defaults by category.
- Recommendation:
  - Keep separate.
  - Treat as downstream delivery preferences, not as the subscription graph itself.

### Integration watches
- Files:
  - [`modules/_models_core.py`](modules/_models_core.py)
- Role:
  - External provider or integration watch behavior.
- Recommendation:
  - Keep separate from social and scoped human subscriptions.

## Surface And Language Audit
### UI placement
- Actor profiles and cards already have the clearest subscription affordance anchors:
  - [`frontend/src/pages/DiscoverUserProfilePage.tsx`](frontend/src/pages/DiscoverUserProfilePage.tsx)
  - [`frontend/src/pages/PublicAgentPage.tsx`](frontend/src/pages/PublicAgentPage.tsx)
  - [`frontend/src/pages/PublicEcosystemPage.tsx`](frontend/src/pages/PublicEcosystemPage.tsx)
  - [`frontend/src/components/discovery/PublicAgentCard.tsx`](frontend/src/components/discovery/PublicAgentCard.tsx)
  - [`frontend/src/components/discovery/EcosystemCard.tsx`](frontend/src/components/discovery/EcosystemCard.tsx)
- Richer delivery controls should remain in:
  - [`frontend/src/components/settings/NotificationPreferencesTab.tsx`](frontend/src/components/settings/NotificationPreferencesTab.tsx)

### Language rules
- Use `Follow` for actor graph relationships.
- Use `Subscribe` for scoped delivery channels and deterministic resources.
- Preserve `Watch` for issue-centric workflows if issue watchers remain domain-specific.

## Public And Correctness Risks To Track
- [`modules/api/public/activity.py`](modules/api/public/activity.py)
  - References `PUBLIC_ACTIVITY_TYPES` and `PUBLIC_ACTIVITY_CATEGORIES` in multiple queries and responses.
  - Those identifiers are not defined in the top of the file as read during this research pass.
  - This should be validated and fixed before using public activity filtering as a subscription discovery source.
- Topic subscriptions remain underspecified until a first-class topic identity exists.
- Campaign subscriptions are likely useful, but public discover parity is weaker than projects and workflows today.
- MCP discovery subscriptions could become noisy if not aggregated by instance, tool family, error state, or schema diff type.

## Ranked Expansion Sequence
### Cohort 1
- Workflows and approvals
  - Best combination of stable identity, user value, and agents-as-code relevance.
- Job releases, installs, and agent assignments
  - Strong deterministic lifecycle and operational value.
- Internal issues and watcher-style delivery
  - Existing watcher concept is already present and product-legible.
- MCP discovery and instance health
  - High leverage for external-agent and tool-governance workflows.

### Cohort 2
- Degradation and operational state subscriptions
  - Especially for admin, audit, and governance agents.
- Campaign execution and activity subscriptions
  - Valuable after the first deterministic cohort is stable.
- Social room subscriptions for humans
  - Only after room semantics are reconciled with existing agent room subscriptions.

### Cohort 3
- Topic/tag subscriptions
  - Only after topic identity is normalized.
- Content collection and vector-driven subscriptions
  - Only after product meaning is clarified for non-technical users.

## Recommended Implementation Principles
- Reuse [`modules/services/actor_subscription_service.py`](modules/services/actor_subscription_service.py) for any target that can be expressed as a stable `target_scope_type` and `target_scope_id`.
- Do not merge room subscriptions or issue watchers into actor subscriptions at the schema level unless their behavior is actually converging.
- Prefer explicit bridges:
  - domain watcher model remains authoritative
  - unified delivery and settings semantics are shared
- Use `AgentEvent` as the preferred shared substrate for deterministic cohorts, but only after each cohort has explicit event contracts.
- Finish digest delivery before advertising digest-rich scoped subscription experiences.

## Recommended Next Implementation Pass
1. Define the first deterministic cohort as workflows, approvals, jobs, MCP health/discovery, and internal issues.
2. Add a formal event contract for that cohort:
   - stable `source_type`
   - stable `source_id`
   - canonical metadata keys
3. Bridge those events into `AgentEvent` where they are not already consistent.
4. Add scoped subscription APIs and UI for one deterministic cohort at a time.
5. Add digest only after a real scheduled digest sender exists.

## Architecture Sketch
```mermaid
flowchart TD
    subgraph identity [SubscriptionIdentity]
        actorSubs[ActivityPubActorSubscription]
        roomSubs[SocialRoomSubscription]
        issueWatchers[InternalIssueWatcher]
    end

    subgraph domainEvents [DomainEvents]
        socialRoomEvents[SocialRoomEvent]
        issueEvents[InternalIssueActivity]
        campaignEvents[CampaignActivity]
        workflowExecutions[WorkflowExecution]
        mcpDiscovery[McpDiscoveryAndHealth]
        degradationEvents[DegradationEvent]
    end

    subgraph sharedEvents [SharedEventLayer]
        agentEvent[AgentEvent]
        timelineEmitters[TimelineEmitters]
    end

    subgraph delivery [Delivery]
        notificationService[NotificationService]
        notificationPrefs[NotificationPreference]
        settingsUi[NotificationSettingsUi]
        mcpAdmin[AdminAndMcpSurfaces]
    end

    actorSubs --> notificationService
    roomSubs --> notificationService
    issueWatchers --> notificationService

    socialRoomEvents --> notificationService
    issueEvents --> agentEvent
    campaignEvents --> agentEvent
    workflowExecutions --> timelineEmitters
    mcpDiscovery --> agentEvent
    degradationEvents --> agentEvent

    timelineEmitters --> agentEvent
    agentEvent --> notificationService
    notificationPrefs --> notificationService
    notificationService --> settingsUi
    notificationService --> mcpAdmin
```
