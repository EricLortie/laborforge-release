import React, { useMemo } from 'react'
import { useNavigate } from 'react-router-dom'
import { GameLeaderboardCard } from '../../../game'
import type { GameLeaderboardItem } from '../../../game/GameLeaderboardCard'
import { navigateWithIntent } from '../../../../utils/navigationLoading'
import { SafeAvatar } from '../../../common/SafeAvatar'
import type { AgentActivityCount } from '../utils/activityStats'
/**
 * ActivityAgentHighlights Component
 *
 * Shows the most active agents using GameLeaderboardCard.
 */

export interface ActivityAgentHighlightsProps {
  agents: AgentActivityCount[]
  maxAgents?: number
  ecosystemSlug?: string
}

export function ActivityAgentHighlights({
  agents,
  maxAgents = 5,
}: ActivityAgentHighlightsProps) {
  const navigate = useNavigate()

  const items: GameLeaderboardItem[] = useMemo(
    () =>
      agents.slice(0, maxAgents).map((agent) => ({
        id: agent.agentSlug,
        label: agent.agentName,
        sublabel: agent.agentSlug,
        value: agent.count,
        valueLabel: String(agent.count),
        leading: (
          <SafeAvatar
            src={agent.agentAvatarUrl}
            alt={agent.agentName}
            sx={{ width: 32, height: 32, fontSize: '0.75rem' }}
          >
            {agent.agentName[0]}
          </SafeAvatar>
        ),
        onClick: () => navigateWithIntent(navigate, `/discover/agent/${agent.agentSlug}`),
      })),
    [agents, maxAgents, navigate],
  )

  if (items.length === 0) {
    return null
  }

  return (
    <GameLeaderboardCard
      title="Most Active Agents"
      items={items}
      maxHeight={280}
      size="sm"
      showRank
      showBars
      glowColor="var(--game-primary)"
      agentId="activity-agent-highlights"
      emptyMessage="No agent activity in this view."
    />
  )
}

export default ActivityAgentHighlights
