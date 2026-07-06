import React from 'react'
import AccountTreeIcon from '@mui/icons-material/AccountTree'
import AlternateEmailIcon from '@mui/icons-material/AlternateEmail'
import BuildIcon from '@mui/icons-material/Build'
import BusinessIcon from '@mui/icons-material/Business'
import ChatIcon from '@mui/icons-material/Chat'
import CloudIcon from '@mui/icons-material/Cloud'
import CommentIcon from '@mui/icons-material/Comment'
import DataObjectIcon from '@mui/icons-material/DataObject'
import DescriptionIcon from '@mui/icons-material/Description'
import DnsIcon from '@mui/icons-material/Dns'
import ForumIcon from '@mui/icons-material/Forum'
import HealthAndSafetyIcon from '@mui/icons-material/HealthAndSafety'
import HubIcon from '@mui/icons-material/Hub'
import InsightsIcon from '@mui/icons-material/Insights'
import LinkIcon from '@mui/icons-material/Link'
import LoginIcon from '@mui/icons-material/Login'
import MessageIcon from '@mui/icons-material/Message'
import MonetizationOnIcon from '@mui/icons-material/MonetizationOn'
import PeopleIcon from '@mui/icons-material/People'
import PsychologyIcon from '@mui/icons-material/Psychology'
import QuestionAnswerIcon from '@mui/icons-material/QuestionAnswer'
import RssFeedIcon from '@mui/icons-material/RssFeed'
import ShowChartIcon from '@mui/icons-material/ShowChart'
import SpeedIcon from '@mui/icons-material/Speed'
import StorageIcon from '@mui/icons-material/Storage'
import SummarizeIcon from '@mui/icons-material/Summarize'
import TaskIcon from '@mui/icons-material/Task'
import ThumbUpIcon from '@mui/icons-material/ThumbUp'
import TrendingUpIcon from '@mui/icons-material/TrendingUp'
import WorkIcon from '@mui/icons-material/Work'
import { MetricDefinition, MetricsBand } from '../components/InsightPrimitives'
import { PanelProps } from '../orchestrator/types'
import { formatCurrency, formatMetricCount, formatNumber, formatPercentage } from '../utils/formatters'
/**
 * Metrics Panel
 * 
 * Displays the top-level metrics band at the top of the dashboard.
 * Adapts metrics based on scope (platform vs ecosystem).
 */



const TIME_RANGE_SHORT: Record<string, string> = {
  '1d': '24h',
  '7d': '7d',
  '30d': '30d',
  '90d': '90d'
}

/**
 * MetricsPanel
 *
 * Shows key performance indicators:
 * - Platform: 24-card band (6x4 grid) including social, jobs, MCP, memories, ontology, and system health
 * - Ecosystem: 12-card summary band (4x3 grid) with core metrics, memories, and knowledge graph
 */
export const MetricsPanel: React.FC<PanelProps> = ({ data, scope }) => {
  const { scopeType, timeRange } = scope
  
  // Platform metrics (superuser view)
  if (scopeType === 'platform') {
    // Use real metrics from SystemMonitor
    const realMetrics = data.comprehensiveMetrics?.data
    const costsForWindow = ((data as any)?.costsByWindow?.[timeRange] as any) || data.costs
    const counts = (data as any)?.counts as any
    const socialPostsTotal = Number(counts?.social_posts_total ?? 0)
    const socialCommentsTotal = Number(counts?.social_comments_total ?? 0)
    const socialRoomsTotal = Number(counts?.social_rooms_total ?? 0)
    const socialReactionsTotal = Number(counts?.social_reactions_total ?? 0)
    const memoriesTotal = Number(counts?.memories_total ?? 0)
    const memoryExtractionsPending = Number(counts?.memory_extractions_pending ?? 0)
    const memoryExtractionsCompleted = Number(counts?.memory_extractions_completed ?? 0)
    const sessionsActive = Number(counts?.sessions_active ?? 0)
    const integrity = (data as any)?.integrity as any
    // Ontology metrics
    const ontologyEntitiesTotal = Number(counts?.ontology_entities_total ?? 0)
    const ontologyRelationshipsTotal = Number(counts?.ontology_relationships_total ?? 0)
    // Summaries
    const summariesTotal = Number(counts?.summaries_total ?? 0)
    // Unique tools count (vs inflated duplicates)
    const toolsUniqueTotal = Number(counts?.tools_unique_total ?? 0)
    const toolsRegisteredTotal = Number(counts?.tools_registered_total ?? 0)
    // Content engagement metrics
    const contentCommentsTotal = Number(counts?.content_comments_total ?? 0)
    const activeDiscussions = Number(counts?.active_discussions ?? 0)
    const trendingContent = Number(counts?.trending_content ?? 0)
    const agentMentionsTotal = Number(counts?.agent_mentions_total ?? 0)
    const engagementRate = Number(counts?.engagement_rate ?? 0)
    const autonomyVerifiedOutcomes = Number(counts?.autonomy_verified_outcomes_total ?? 0)
    const autonomyJournalOnly = Number(counts?.autonomy_journal_only_total ?? 0)
    const autonomyNonproductive = Number(counts?.autonomy_nonproductive_total ?? 0)
    const autonomySlopRatio = Number(counts?.agent_slop_ratio ?? 0)

    const metrics: MetricDefinition[] = [
      {
        id: 'ecosystems',
        label: 'Ecosystems',
        primary: formatNumber(realMetrics?.application?.ecosystem_counts?.total ?? data.stats?.total_ecosystems ?? 0),
        secondary: `${formatNumber(realMetrics?.application?.ecosystem_counts?.active ?? data.stats?.active_ecosystems ?? 0)} active`,
        icon: <BusinessIcon />
      },
      {
        id: 'users',
        label: 'Platform Users',
        primary: formatNumber(counts?.users_total ?? realMetrics?.application?.user_counts?.total ?? data.stats?.total_users ?? 0),
        secondary: counts?.users_active !== undefined
          ? `${formatNumber(counts.users_active)} active, ${formatNumber(sessionsActive)} sessions`
          : realMetrics?.application?.user_counts?.active_24h
          ? `${formatNumber(realMetrics.application.user_counts.active_24h)} active 24h`
          : (counts?.users_total ?? data.stats?.total_users ?? 0) > 0
          ? 'all active'
          : undefined,
        icon: <PeopleIcon />
      },
      {
        id: 'agents',
        label: 'Agents',
        primary: formatNumber(counts?.agents_total ?? realMetrics?.application?.agent_counts?.total ?? data.stats?.total_agents ?? 0),
        secondary: counts?.agents_enabled !== undefined
          ? `${formatNumber(counts.agents_enabled)} enabled, ${formatNumber(counts.agents_disabled ?? 0)} disabled`
          : realMetrics?.application?.agent_counts?.enabled
          ? `${formatNumber(realMetrics.application.agent_counts.enabled)} enabled`
          : undefined,
        icon: <InsightsIcon />
      },
      {
        id: 'conversations',
        label: 'Conversations',
        primary: formatNumber(realMetrics?.application?.conversation_counts?.total ?? data.stats?.total_conversations ?? 0),
        secondary: realMetrics?.application?.conversation_counts?.recent_24h
          ? `${formatNumber(realMetrics.application.conversation_counts.recent_24h)} active 24h`
          : realMetrics?.application?.conversation_counts?.recent_7d
          ? `${formatNumber(realMetrics.application.conversation_counts.recent_7d)} active 7d`
          : data.overview?.recent_activity?.conversations_last_30_days
          ? `${formatNumber(data.overview.recent_activity.conversations_last_30_days)} last 30d`
          : (realMetrics?.application?.conversation_counts?.total ?? data.stats?.total_conversations ?? 0) > 0
          ? 'all time'
          : undefined,
        icon: <ChatIcon />
      },
      {
        id: 'messages',
        label: 'Messages',
        primary: formatNumber(realMetrics?.application?.message_counts?.total ?? data.stats?.total_messages ?? 0),
        secondary: realMetrics?.application?.message_counts?.total && realMetrics?.application?.conversation_counts?.total
          ? `${Math.round(realMetrics.application.message_counts.total / (realMetrics.application.conversation_counts.total || 1))} avg/conv`
          : undefined,
        icon: <MessageIcon />
      },
      {
        id: 'tasks',
        label: 'Tasks',
        primary: formatNumber(counts?.tasks_total ?? data.stats?.total_tasks ?? 0),
        secondary: counts?.tasks_completed !== undefined
          ? `${formatNumber(counts.tasks_completed)} done, ${formatNumber(counts.tasks_failed ?? 0)} failed, ${formatNumber(counts.tasks_running ?? 0)} running`
          : data.stats?.completed_tasks !== undefined && data.stats?.failed_tasks !== undefined
          ? `${formatNumber(data.stats.completed_tasks)} completed, ${formatNumber(data.stats.failed_tasks)} failed`
          : data.stats?.completed_tasks !== undefined
          ? `${formatNumber(data.stats.completed_tasks)} completed`
          : undefined,
        icon: <TaskIcon />
      },
      {
        id: 'verifiedOutcomes',
        label: 'Verified Outcomes',
        primary: formatNumber(autonomyVerifiedOutcomes),
        secondary: `${formatNumber(autonomyJournalOnly)} journal-only, ${formatNumber(autonomyNonproductive)} nonproductive`,
        icon: <SpeedIcon />
      },
      {
        id: 'slopRatio',
        label: 'Slop Ratio',
        primary: `${(autonomySlopRatio * 100).toFixed(1)}%`,
        secondary: 'Journal-only + nonproductive + blocked',
        icon: <ShowChartIcon />
      },
      {
        id: 'workflows',
        label: 'Workflow definitions',
        primary: formatNumber(counts?.workflows_total ?? data.workflowStats?.overview?.total_workflows ?? 0),
        secondary: counts?.workflows_active !== undefined
          ? `${formatNumber(counts.workflows_active)} active, ${formatNumber((counts.workflows_total ?? 0) - (counts.workflows_active ?? 0))} inactive`
          : data.workflowStats?.overview?.active_workflows
          ? `${formatNumber(data.workflowStats?.overview?.active_workflows ?? 0)} active`
          : undefined,
        icon: <AccountTreeIcon />
      },
      {
        id: 'tools',
        label: 'Tools',
        primary: formatNumber(toolsUniqueTotal || (data.toolStats?.overview?.total_tools_registered ?? 0)),
        secondary: toolsUniqueTotal > 0 && toolsRegisteredTotal > toolsUniqueTotal
          ? `${formatNumber(toolsUniqueTotal)} unique (${formatNumber(toolsRegisteredTotal)} registered)`
          : data.toolStats?.overview?.enabled_tools_registered !== undefined
          ? `${formatNumber(data.toolStats.overview.enabled_tools_registered)} enabled`
          : undefined,
        icon: <BuildIcon />
      },
      {
        id: 'documents',
        label: 'Documents',
        primary: formatNumber(counts?.content_uploads_total ?? data.ragStats?.document_statistics?.total_documents ?? 0),
        secondary: counts?.content_completed !== undefined
          ? `${formatNumber(counts.content_completed)} indexed, ${formatNumber(counts.content_processing ?? 0)} processing, ${formatNumber(counts.content_failed ?? 0)} failed`
          : data.ragStats?.document_statistics?.completed_documents !== undefined
          ? `${formatNumber(data.ragStats.document_statistics.completed_documents)} completed`
          : data.ragStats?.document_statistics?.processing_documents !== undefined && data.ragStats.document_statistics.processing_documents > 0
          ? `${formatNumber(data.ragStats.document_statistics.processing_documents)} processing`
          : undefined,
        icon: <DescriptionIcon />
      },
      {
        id: 'storage',
        label: 'Storage Usage',
        primary: realMetrics?.system?.disk?.used_gb
          ? `${realMetrics.system.disk.used_gb.toFixed(2)} GB`
          : counts?.managed_storage_bytes_total
          ? counts.managed_storage_bytes_total < 1024 * 1024 * 100
            ? `${(counts.managed_storage_bytes_total / (1024 * 1024)).toFixed(2)} MB`
            : `${(counts.managed_storage_bytes_total / (1024 * 1024 * 1024)).toFixed(2)} GB`
          : data.storageStats?.file_statistics?.total_size_mb
          ? data.storageStats.file_statistics.total_size_mb < 100
            ? `${data.storageStats.file_statistics.total_size_mb.toFixed(2)} MB`
            : `${(data.storageStats.file_statistics.total_size_mb / 1024).toFixed(2)} GB`
          : '0 MB',
        secondary: counts?.files_total !== undefined
          ? `${formatNumber(counts.files_total)} files, ${formatNumber(counts.vector_documents_total ?? 0)} vector docs`
          : realMetrics?.system?.disk?.usage_percent !== undefined
          ? `${formatPercentage(realMetrics.system.disk.usage_percent)} used`
          : data.storageStats?.file_statistics?.total_files
          ? `${formatNumber(data.storageStats.file_statistics.total_files)} files`
          : undefined,
        icon: <StorageIcon />
      },
      {
        id: 'vectorCollections',
        label: 'Vector Collections',
        primary: formatNumber(counts?.vector_collections_total ?? data.ragStats?.vector_overview?.total_collections ?? 0),
        secondary: counts?.vector_chunks_total !== undefined
          ? `${formatNumber(counts.vector_chunks_total)} chunks, ${formatNumber(counts.vector_tokens_total ?? 0)} tokens`
          : data.ragStats?.vector_overview?.total_vectors
          ? `${formatNumber(data.ragStats.vector_overview.total_vectors)} vectors`
          : '0 vectors',
        icon: <DataObjectIcon />
      },
      {
        id: 'cost',
        label: 'Cost (Known)',
        primary: formatCurrency(costsForWindow?.known_cost_usd ?? costsForWindow?.total_cost ?? 0),
        secondary: (costsForWindow?.unknown_cost_count ?? 0) > 0
          ? `Unknown: ${formatNumber(costsForWindow?.unknown_cost_count ?? 0)}`
          : costsForWindow?.time_range
          ? `Range: ${costsForWindow.time_range}`
          : undefined,
        icon: <MonetizationOnIcon />
      },
      {
        id: 'jobs',
        label: 'Jobs',
        primary: formatNumber(counts?.job_installs_total ?? 0),
        secondary: counts?.agents_with_jobs !== undefined
          ? `${formatNumber(counts.agents_with_jobs)} agents assigned, ${formatNumber(counts.blocked_job_installs ?? 0)} blocked`
          : undefined,
        icon: <WorkIcon />
      },
      {
        id: 'mcpServers',
        label: 'MCP Servers',
        primary: formatNumber(counts?.mcp_servers_total ?? 0),
        secondary: counts?.mcp_instances_healthy !== undefined
          ? `${formatNumber(counts.mcp_instances_healthy)}/${formatNumber(counts.mcp_instances_total ?? 0)} instances healthy`
          : undefined,
        icon: <DnsIcon />
      },
      {
        id: 'socialPosts',
        label: 'Social Posts',
        primary: formatNumber(socialPostsTotal),
        secondary: socialPostsTotal > 0
          ? `${formatNumber(socialReactionsTotal)} reactions`
          : undefined,
        icon: <RssFeedIcon />
      },
      {
        id: 'socialComments',
        label: 'Comments',
        primary: formatNumber(socialCommentsTotal),
        secondary: socialCommentsTotal > 0 ? 'Thread replies' : undefined,
        icon: <CommentIcon />
      },
      {
        id: 'socialRooms',
        label: 'Social Rooms',
        primary: formatNumber(socialRoomsTotal),
        secondary: socialRoomsTotal > 0 ? 'Active conversation spaces' : undefined,
        icon: <ForumIcon />
      },
      {
        id: 'socialReactions',
        label: 'Reactions',
        primary: formatNumber(socialReactionsTotal),
        secondary: socialReactionsTotal > 0 ? 'Post interactions' : undefined,
        icon: <ThumbUpIcon />
      },
      {
        id: 'contentComments',
        label: 'Content Comments',
        primary: formatNumber(contentCommentsTotal),
        secondary: contentCommentsTotal > 0
          ? `${formatNumber(activeDiscussions)} active discussions`
          : undefined,
        icon: <QuestionAnswerIcon />
      },
      {
        id: 'trendingContent',
        label: 'Trending Content',
        primary: formatNumber(trendingContent),
        secondary: trendingContent > 0
          ? 'High engagement velocity'
          : undefined,
        icon: <TrendingUpIcon />
      },
      {
        id: 'agentMentions',
        label: 'Agent Mentions',
        // formatMetricCount renders "—" for the empty state so a brand-new
        // platform doesn't read as "@mentions feature broken" when it just
        // hasn't accumulated any yet. See FRONTEND_AUDIT_2026_06_04.md #18.
        primary: formatMetricCount(agentMentionsTotal),
        secondary: agentMentionsTotal > 0
          ? '@mentions in comments'
          : undefined,
        icon: <AlternateEmailIcon />
      },
      {
        id: 'engagementRate',
        label: 'Engagement Rate',
        primary: engagementRate > 0 ? `${engagementRate.toFixed(2)}` : '0',
        secondary: engagementRate > 0
          ? 'Interactions per content'
          : undefined,
        icon: <ShowChartIcon />
      },
      {
        id: 'memories',
        label: 'Memories',
        // Em-dash when zero so an empty platform reads as "nothing extracted
        // yet" rather than "memory system disabled". See FRONTEND_AUDIT_2026_06_04.md #18.
        primary: formatMetricCount(memoriesTotal),
        secondary: memoryExtractionsPending > 0
          ? `${formatNumber(memoryExtractionsPending)} pending extraction`
          : memoriesTotal > 0
          ? `${formatNumber(memoryExtractionsCompleted)} conversations processed`
          : undefined,
        icon: <PsychologyIcon />
      },
      {
        id: 'ontologyEntities',
        label: 'Ontology Entities',
        primary: formatNumber(ontologyEntitiesTotal),
        secondary: ontologyEntitiesTotal > 0 ? 'Knowledge graph nodes' : undefined,
        icon: <HubIcon />
      },
      {
        id: 'ontologyRelationships',
        label: 'Entity Relations',
        primary: formatNumber(ontologyRelationshipsTotal),
        secondary: ontologyRelationshipsTotal > 0 ? 'Knowledge graph edges' : undefined,
        icon: <LinkIcon />
      },
      {
        id: 'summaries',
        label: 'Summaries',
        primary: formatNumber(summariesTotal),
        secondary: summariesTotal > 0 ? 'Conversation summaries' : undefined,
        icon: <SummarizeIcon />
      },
      {
        id: 'systemHealth',
        label: 'System Health',
        primary: integrity?.status === 'pass' ? 'Healthy'
          : integrity?.status === 'warn' ? 'Warning'
          : integrity?.status === 'fail' ? 'Issues'
          : 'Unknown',
        secondary: integrity?.passCount !== undefined
          ? `${formatNumber(integrity.passCount)} pass, ${formatNumber(integrity.warnCount ?? 0)} warn, ${formatNumber(integrity.failCount ?? 0)} fail`
          : undefined,
        icon: <HealthAndSafetyIcon />
      },
      {
        id: 'activeSessions',
        label: 'Active Sessions',
        primary: formatNumber(sessionsActive),
        secondary: sessionsActive > 0 ? 'Current user sessions' : undefined,
        icon: <LoginIcon />
      }
    ]

    return <MetricsBand metrics={metrics} columns={6} />
  }
  
  // Ecosystem metrics (admin/member view) - 3 rows x 4 columns (12 cards)
  // Use snapshot-v2 fields when present for time-range aware secondaries.
  const counts = (data as any)?.counts as any
  const activity = (data as any)?.activityByWindow?.[timeRange] as any
  const costsForWindow = ((data as any)?.costsByWindow?.[timeRange] as any) || data.costs
  const rangeLabel = TIME_RANGE_SHORT[timeRange] || timeRange

  const usersTotal = Number(counts?.users_total ?? data.stats?.total_members ?? data.stats?.total_users ?? 0)
  const agentsTotal = Number(counts?.agents_total ?? data.stats?.total_agents ?? 0)
  const conversationsTotal = Number(counts?.conversations_total ?? data.stats?.total_conversations ?? 0)
  const tasksTotal = Number(counts?.tasks_total ?? data.stats?.task_count ?? 0)

  const activeUsers = Number(activity?.active_users ?? 0)
  const conversationsCreated = Number(activity?.conversations_created ?? 0)
  const tasksCompleted = Number(activity?.tasks_completed ?? 0)
  const tasksFailed = Number(activity?.tasks_failed ?? 0)
  const workflowExecutions = Number(activity?.workflow_executions ?? 0)
  const toolCalls = Number(activity?.tool_calls ?? 0)
  const uploadsInWindow = Number(activity?.uploads_count ?? 0)

  const totalTools = Number(data.toolStats?.data?.tool_overview?.total_tools ?? 0)
  const totalWorkflows = Number(counts?.workflows_total ?? data.workflowStats?.data?.workflow_overview?.total_workflows ?? 0)

  // Prefer snapshot v2 content counts; fall back to RAG stats if v2 counts are absent
  const documentsTotal = Number(
    counts?.content_uploads_total
      ?? data.ragStats?.document_statistics?.total_documents
      ?? 0
  )

  // Agent breakdown
  const agentsEnabled = Number(counts?.agents_enabled ?? 0)
  const agentsDisabled = Number(counts?.agents_disabled ?? 0)

  // Content processing breakdown
  const contentCompleted = Number(counts?.content_completed ?? 0)
  const contentProcessing = Number(counts?.content_processing ?? 0)
  const contentFailed = Number(counts?.content_failed ?? 0)

  // Message count
  const messagesTotal = Number(counts?.messages_total ?? 0)

  // Memory metrics
  const memoriesTotal = Number(counts?.memories_total ?? 0)
  const memoryExtractionsPending = Number(counts?.memory_extractions_pending ?? 0)
  const memoryExtractionsCompleted = Number(counts?.memory_extractions_completed ?? 0)

  // Ontology metrics
  const ontologyEntitiesTotal = Number(counts?.ontology_entities_total ?? 0)
  const ontologyRelationshipsTotal = Number(counts?.ontology_relationships_total ?? 0)

  // Summaries
  const summariesTotal = Number(counts?.summaries_total ?? 0)

  // Content engagement metrics (ecosystem)
  const ecoContentCommentsTotal = Number(counts?.content_comments_total ?? 0)
  const ecoActiveDiscussions = Number(counts?.active_discussions ?? 0)
  const ecoTrendingContent = Number(counts?.trending_content ?? 0)
  const ecoAgentMentionsTotal = Number(counts?.agent_mentions_total ?? 0)
  const ecoEngagementRate = Number(counts?.engagement_rate ?? 0)
  const ecoVerifiedOutcomes = Number(counts?.autonomy_verified_outcomes_total ?? 0)
  const ecoJournalOnly = Number(counts?.autonomy_journal_only_total ?? 0)
  const ecoNonproductive = Number(counts?.autonomy_nonproductive_total ?? 0)
  const ecoSlopRatio = Number(counts?.agent_slop_ratio ?? 0)

  const metrics: MetricDefinition[] = [
    {
      id: 'agents',
      label: 'Agents',
      primary: formatNumber(agentsTotal),
      secondary: counts?.agents_enabled !== undefined
        ? `${formatNumber(agentsEnabled)} enabled, ${formatNumber(agentsDisabled)} disabled`
        : agentsTotal > 0 ? 'configured' : 'none configured',
      icon: <InsightsIcon />
    },
    {
      id: 'members',
      label: 'Members',
      primary: formatNumber(usersTotal),
      secondary: `Active (${rangeLabel}): ${formatNumber(activeUsers)}`,
      icon: <PeopleIcon />
    },
    {
      id: 'conversations',
      label: 'Conversations',
      primary: formatNumber(conversationsTotal),
      secondary: `Created (${rangeLabel}): ${formatNumber(conversationsCreated)}`,
      icon: <ChatIcon />
    },
    {
      id: 'cost',
      label: 'Cost (Known)',
      primary: formatCurrency(costsForWindow?.known_cost_usd ?? costsForWindow?.total_cost ?? 0),
      secondary: (costsForWindow?.unknown_cost_count ?? 0) > 0
        ? `Unknown: ${formatNumber(costsForWindow?.unknown_cost_count ?? 0)}`
        : costsForWindow?.time_range
        ? `Range: ${costsForWindow.time_range}`
        : undefined,
      icon: <MonetizationOnIcon />
    },
    {
      id: 'tasks',
      label: 'Tasks',
      primary: formatNumber(tasksTotal),
      secondary: counts?.tasks_completed !== undefined
        ? `${formatNumber(counts.tasks_completed)} done, ${formatNumber(counts.tasks_failed ?? 0)} failed, ${formatNumber(counts.tasks_running ?? 0)} running`
        : `Done (${rangeLabel}): ${formatNumber(tasksCompleted)} • Failed: ${formatNumber(tasksFailed)}`,
      icon: <TaskIcon />
    },
    {
      id: 'verifiedOutcomes',
      label: 'Verified Outcomes',
      primary: formatNumber(ecoVerifiedOutcomes),
      secondary: `${formatNumber(ecoJournalOnly)} journal-only, ${formatNumber(ecoNonproductive)} nonproductive`,
      icon: <SpeedIcon />
    },
    {
      id: 'slopRatio',
      label: 'Slop Ratio',
      primary: `${(ecoSlopRatio * 100).toFixed(1)}%`,
      secondary: 'Journal-only + nonproductive + blocked',
      icon: <ShowChartIcon />
    },
    {
      id: 'workflowExecutions',
      label: 'Workflow Runs',
      primary: formatNumber(workflowExecutions),
      secondary: counts?.workflows_active !== undefined
        ? `${formatNumber(counts.workflows_active)} active, ${formatNumber(totalWorkflows - (counts.workflows_active ?? 0))} inactive`
        : totalWorkflows > 0 ? `${formatNumber(totalWorkflows)} workflows` : 'none configured',
      icon: <AccountTreeIcon />
    },
    {
      id: 'toolCalls',
      label: 'Tool Calls',
      primary: formatNumber(toolCalls),
      // `toolCalls` is the lifetime invocation count; `totalTools` is the count of
      // *currently registered* tools. When totalTools is 0 we previously rendered
      // "none available", which read as a contradiction next to a non-zero headline
      // ("21 tool calls — none available"). "No tools registered" disambiguates:
      // historical calls are real, but no tools are currently wired up to invoke.
      secondary: totalTools > 0
        ? `${formatNumber(totalTools)} tools registered`
        : 'No tools registered',
      icon: <BuildIcon />
    },
    {
      id: 'documents',
      label: 'Documents',
      primary: formatNumber(documentsTotal),
      secondary: counts?.content_completed !== undefined
        ? `${formatNumber(contentCompleted)} indexed, ${formatNumber(contentProcessing)} processing, ${formatNumber(contentFailed)} failed`
        : `Uploaded (${rangeLabel}): ${formatNumber(uploadsInWindow)}`,
      icon: <DescriptionIcon />
    },
    {
      id: 'messages',
      label: 'Messages',
      primary: formatNumber(messagesTotal),
      secondary: conversationsTotal > 0
        ? `${Math.round(messagesTotal / conversationsTotal)} avg/conv`
        : undefined,
      icon: <MessageIcon />
    },
    {
      id: 'memories',
      label: 'Memories',
      // See FRONTEND_AUDIT_2026_06_04.md #18 — em-dash when zero.
      primary: formatMetricCount(memoriesTotal),
      secondary: memoryExtractionsPending > 0
        ? `${formatNumber(memoryExtractionsPending)} pending extraction`
        : memoriesTotal > 0
        ? `${formatNumber(memoryExtractionsCompleted)} conversations processed`
        : undefined,
      icon: <PsychologyIcon />
    },
    {
      id: 'summaries',
      label: 'Summaries',
      primary: formatNumber(summariesTotal),
      secondary: summariesTotal > 0 ? 'Conversation summaries' : undefined,
      icon: <SummarizeIcon />
    },
    {
      id: 'ontologyEntities',
      label: 'Knowledge Graph',
      primary: formatNumber(ontologyEntitiesTotal),
      secondary: ontologyEntitiesTotal > 0 || ontologyRelationshipsTotal > 0
        ? `${formatNumber(ontologyEntitiesTotal)} entities, ${formatNumber(ontologyRelationshipsTotal)} relations`
        : undefined,
      icon: <HubIcon />
    },
    {
      id: 'contentEngagement',
      label: 'Content Engagement',
      // See FRONTEND_AUDIT_2026_06_04.md #18 — em-dash when zero so an empty
      // ecosystem doesn't read as "engagement feature broken".
      primary: formatMetricCount(ecoContentCommentsTotal),
      secondary: ecoContentCommentsTotal > 0 || ecoTrendingContent > 0
        ? `${formatNumber(ecoActiveDiscussions)} active, ${formatNumber(ecoTrendingContent)} trending`
        : ecoEngagementRate > 0
        ? `${ecoEngagementRate.toFixed(2)} rate`
        : undefined,
      icon: <TrendingUpIcon />
    },
    {
      id: 'agentMentions',
      label: 'Agent Mentions',
      primary: formatMetricCount(ecoAgentMentionsTotal),
      secondary: ecoAgentMentionsTotal > 0
        ? '@mentions in content'
        : undefined,
      icon: <AlternateEmailIcon />
    }
  ]

  return <MetricsBand metrics={metrics} columns={4} />
}

