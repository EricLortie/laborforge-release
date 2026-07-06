import React from 'react'
import GroupsIcon from '@mui/icons-material/Groups'
import PeopleIcon from '@mui/icons-material/People'
import { Box, Grid, Stack, Typography } from '@mui/material'
import { motion } from 'framer-motion'
import { useNavigate } from 'react-router-dom'
import type { MembershipRoleInfo } from '../../../api'
import { SafeAvatar } from '../../common/SafeAvatar'
import { GameButton, GameCard, GameTooltip, staggerContainerVariants, staggerItemVariants } from '../../game'
import { MembershipBadge } from '../MembershipBadge'
import { PublicAgentCard } from '../PublicAgentCard'
import { EcosystemQuickStats } from './components/EcosystemQuickStats'
import { navigateWithIntent } from '../../../utils/navigationLoading'
import {
  ecosystemDetailSectionInlineTitleSx,
  ecosystemDetailSectionTitleSx,
} from './detailSectionStyles'

// Shape of each entry in ecosystem.members, populated by
// modules/api/discover_helpers.py::list_public_ecosystem_members
// (served on both the discover and public ecosystem-detail endpoints).
interface EcosystemMember {
  user_id: number
  username: string
  display_name: string
  avatar_url?: string | null
  role: string
  role_info?: MembershipRoleInfo | null
}

// Agent type for preview section
interface PreviewAgent {
  id: number
  slug: string
  name: string
  public_description?: string
  tags?: string[]
  avatar_url?: string
  conversation_count?: number
  is_platform_agent?: boolean
  is_primary_agent?: boolean
  focus_status?: string
  access_level?: string
  listed?: boolean
  featured?: boolean
  chat_policy?: string
  chat_enabled: boolean
  can_chat?: boolean
  job_stack?: Array<{
    job_install_id: number
    stack_order: number
    job_slug: string
    job_display_name: string
    job_version?: string | null
  }>
}

export interface EcosystemSummaryData {
  has_summary?: boolean
  summary_id?: number
  title?: string | null
  summary?: string | null
  key_points?: string[]
  tags?: string[]
  category?: string | null
  sentiment?: string | null
  visitor_highlights?: string[]
  best_for?: string[]
  confidence?: number | null
  version?: number | null
  created_at?: string | null
  updated_at?: string | null
}

export interface EcosystemDetailsProps {
  ecosystem: {
    id: number
    slug: string
    name: string
    description: string
    logo_url?: string
    tags: string[]
    categories: string[]
    verified: boolean
    featured: boolean
    is_system?: boolean
    focus_status?: string
    capabilities?: string[]
    agent_count?: number
    content_count?: number
    conversation_count?: number
    member_count?: number
    workflow_count?: number
    tool_count?: number
    fork_count?: number
    last_activity?: string | null
    created_at?: string | null
    can_interact?: boolean
    public_details?: {
      cost_metrics?: {
        trackedUsd24h?: number | null
        trackedUsd7d?: number | null
        recordCount24h?: number | null
      }
    }
    primary_agent?: {
      id: number
      name: string
      slug: string
      avatar_url?: string
      public_description?: string | null
      chat_enabled?: boolean
      chat_policy?: string
    }
    /** Top-N members with role metadata, populated by the discover
     *  endpoint. Length is capped server-side (currently 12). */
    members?: EcosystemMember[]
  }
  agents?: PreviewAgent[]
  isAuthenticated?: boolean
  onNavigateToTab: (tab: string) => void
  onChatWithAgent: (agentSlug: string) => void
}

/**
 * Overview tab for ecosystem discovery page.
 *
 * Layout (desktop) after the 2026-06 redesign:
 * - Row 1: Quick Stats (full width)
 * - Row 2: About (full width)
 * - Row 3: Meet the Team - agent preview cards (full width)
 *
 * What used to live here and where it went:
 * - "Primary Agent" compact card → folded into the hero `GamePrimaryAgentCTA`.
 *   The Overview tab no longer duplicates the agent face that's now in the
 *   page header.
 * - "Composition" / SBOM card → operator concern, moved to the authenticated
 *   `/ecosystem/:slug/dashboard`. Visitors don't need supply-chain telemetry
 *   to decide whether to chat.
 * - "Capabilities" chips → moved into the hero metadata row above the CTA so
 *   the visitor reads "what kind of place is this" before scrolling.
 * - "Explore" card grid → its four destinations (Agents / Content / Rooms /
 *   Activity) duplicate four tabs. Reach them via the tab strip directly.
 *
 * Refs: docs/reports/ECOSYSTEM_VIEW_REDESIGN_2026_06_04.md
 */
export function EcosystemDetails({
  ecosystem,
  agents = [],
  isAuthenticated = false,
  onNavigateToTab,
  onChatWithAgent,
}: EcosystemDetailsProps) {
  const navigate = useNavigate()
  const hasDescription = Boolean(ecosystem.description?.trim())
  const members = ecosystem.members
  const hasMembers = Array.isArray(members) && members.length > 0

  // Get preview agents: featured first, then primary, then others (max 3)
  const previewAgents = React.useMemo(() => {
    if (!agents || agents.length === 0) return []

    // Sort: featured first, then primary agent, then by conversation count
    const sorted = [...agents].sort((a, b) => {
      if (a.featured && !b.featured) return -1
      if (!a.featured && b.featured) return 1
      if (a.is_primary_agent && !b.is_primary_agent) return -1
      if (!a.is_primary_agent && b.is_primary_agent) return 1
      return (b.conversation_count || 0) - (a.conversation_count || 0)
    })

    return sorted.slice(0, 3)
  }, [agents])

  const hasPreviewAgents = previewAgents.length > 0
  const totalAgentCount = agents?.length || ecosystem.agent_count || 0
  const primaryAgentId = ecosystem.primary_agent?.id
  const showMeetTheTeam =
    hasPreviewAgents &&
    totalAgentCount > 1 &&
    !(
      previewAgents.length === 1 &&
      primaryAgentId != null &&
      previewAgents[0].id === primaryAgentId
    )

  // Composition / SBOM data was previously fetched here for the public
  // CompositionCard. That card is now operator-only and lives on
  // /ecosystem/:slug/dashboard, so this Overview tab no longer needs the
  // call. Removed in the 2026-06 redesign.

  return (
    <Box
      component={motion.div}
      initial="hidden"
      animate="visible"
      variants={staggerContainerVariants}
      data-agent-section="details-tab"
    >
      <Grid container spacing={2}>
        {/* Row 1: Quick Stats */}
        <Grid item xs={12} component={motion.div} variants={staggerItemVariants}>
          <EcosystemQuickStats
            agentCount={ecosystem.agent_count}
            contentCount={ecosystem.content_count}
            conversationCount={ecosystem.conversation_count}
            trackedSpend24h={ecosystem.public_details?.cost_metrics?.trackedUsd24h}
            trackedSpend7d={ecosystem.public_details?.cost_metrics?.trackedUsd7d}
            ledgerRows24h={ecosystem.public_details?.cost_metrics?.recordCount24h}
            lastActivity={ecosystem.last_activity}
            createdAt={ecosystem.created_at}
            onNavigateToTab={onNavigateToTab}
          />
        </Grid>

        {/* Row 2: About — now full-width.
            The "Primary agent" compact card that used to share this row is
            redundant with the GamePrimaryAgentCTA in the page hero, which
            shows the same agent face / name / persona quote alongside the
            actual Chat / Voice CTAs. Moving it out gives the description
            the breathing room it deserves. */}
        <Grid item xs={12} component={motion.div} variants={staggerItemVariants}>
          <GameCard variant="default" size="md" sx={{ p: 2 }}>
            <Typography component="h2" sx={ecosystemDetailSectionTitleSx}>
              About
            </Typography>

            {hasDescription ? (
              <Typography
                variant="body2"
                sx={{
                  color: 'var(--game-text-secondary)',
                  fontFamily: 'var(--game-font-body)',
                  lineHeight: 1.7,
                  whiteSpace: 'pre-wrap',
                }}
              >
                {ecosystem.description}
              </Typography>
            ) : (
              <Typography
                variant="body2"
                sx={{
                  color: 'var(--game-text-muted)',
                  fontStyle: 'italic',
                }}
              >
                Explore this ecosystem to discover what it offers.
              </Typography>
            )}
          </GameCard>
        </Grid>

        {/* Row 3: Meet the Team - agent preview cards (skip when the hero CTA
            already covers the sole agent). */}
        {showMeetTheTeam && (
          <Grid item xs={12} component={motion.div} variants={staggerItemVariants}>
            <GameCard variant="default" size="md" sx={{ p: 2 }}>
              <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 2 }}>
                <Typography component="h2" sx={ecosystemDetailSectionInlineTitleSx}>
                  <GroupsIcon sx={{ fontSize: 18, color: 'var(--game-primary)', opacity: 0.85 }} />
                  Meet the team
                </Typography>
                {totalAgentCount > 3 && (
                  <GameButton
                    variant="ghost"
                    size="sm"
                    onClick={() => onNavigateToTab('agents')}
                  >
                    View all {totalAgentCount} agents
                  </GameButton>
                )}
              </Box>

              <Grid container spacing={2}>
                {previewAgents.map((agent) => (
                  <Grid item xs={12} sm={6} md={4} key={agent.id}>
                    <PublicAgentCard
                      agent={agent}
                      ecosystemSlug={ecosystem.slug}
                      ecosystemCanInteract={ecosystem.can_interact}
                      isAuthenticated={isAuthenticated}
                      onChatClick={onChatWithAgent}
                      showEcosystem={false}
                    />
                  </Grid>
                ))}
              </Grid>
            </GameCard>
          </Grid>
        )}

        {/* Row 3b: Community - human members with roles + badges */}
        {hasMembers && (
          <Grid item xs={12} component={motion.div} variants={staggerItemVariants}>
            <GameCard variant="default" size="md" sx={{ p: 2 }}>
              <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 2 }}>
                <Typography component="h2" sx={ecosystemDetailSectionInlineTitleSx}>
                  <PeopleIcon sx={{ fontSize: 18, color: 'var(--game-primary)', opacity: 0.85 }} />
                  Community
                </Typography>
                {(ecosystem.member_count ?? 0) > (members?.length ?? 0) && (
                  <Typography
                    variant="caption"
                    sx={{ color: 'var(--game-text-muted)', fontStyle: 'italic' }}
                  >
                    {ecosystem.member_count} total members
                  </Typography>
                )}
              </Box>

              <Grid container spacing={1.5}>
                {members!.map((member) => (
                  <Grid item xs={12} sm={6} md={4} lg={3} key={member.user_id}>
                    <GameCard
                      variant="flat"
                      size="sm"
                      interactive
                      aria-label={`View @${member.username}'s profile`}
                      onClick={() => navigateWithIntent(navigate, `/discover/user/${member.username}`)}
                      sx={{
                        p: 1.25,
                        cursor: 'pointer',
                        transition: 'background-color 120ms ease-in-out',
                        '&:hover': { bgcolor: 'rgba(var(--game-accent-rgb), 0.05)' },
                      }}
                    >
                      <Stack direction="row" spacing={1.25} alignItems="center">
                        <SafeAvatar
                          src={member.avatar_url ?? undefined}
                          alt={member.display_name}
                          sx={{ width: 36, height: 36 }}
                        />
                        <Stack spacing={0.25} sx={{ flex: 1, minWidth: 0 }}>
                          <GameTooltip title={`@${member.username}`}>
                            <Typography
                              sx={{
                                fontFamily: 'var(--game-font-heading)',
                                color: 'var(--game-text-primary)',
                                fontWeight: 600,
                                fontSize: '0.85rem',
                                overflow: 'hidden',
                                textOverflow: 'ellipsis',
                                whiteSpace: 'nowrap',
                              }}
                            >
                              {member.display_name}
                            </Typography>
                          </GameTooltip>
                          <MembershipBadge
                            roleInfo={member.role_info ?? undefined}
                            role={member.role_info ? undefined : member.role}
                            size="small"
                            showLabel
                            perspective="third-person"
                          />
                        </Stack>
                      </Stack>
                    </GameCard>
                  </Grid>
                ))}
              </Grid>
            </GameCard>
          </Grid>
        )}

        {/* Removed in the 2026-06 redesign — see the component-level docblock
            above for what moved where:
              - Composition / SBOM card → operator dashboard
              - Capabilities chips      → hero metadata row above the CTA
              - Explore card grid       → its destinations are the tab strip */}
      </Grid>
    </Box>
  )
}
