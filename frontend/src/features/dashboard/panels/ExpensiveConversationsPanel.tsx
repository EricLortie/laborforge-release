import React from 'react'
import PaymentsIcon from '@mui/icons-material/Payments'
import { GamePanel } from '../../../components/game'
import { LeaderboardList } from '../components/InsightPrimitives'
import { PanelProps } from '../orchestrator/types'
import { formatCurrency } from '../utils/formatters'
/**
 * Expensive Conversations Panel
 *
 * Shows conversations with the highest LLM costs, ranked. Available in both
 * platform and ecosystem scopes. Uses the shared GamePanel shell.
 */
export const ExpensiveConversationsPanel: React.FC<PanelProps> = ({ data, scope }) => {
  const { density, scopeType, timeRange } = scope

  const windowed = (data as any)?.expensiveConversationsByWindow?.[timeRange]

  const expensiveConversations = ((windowed ?? data.expensiveConversations) ?? [])
    .map((conversation: any) => ({
      primary: conversation.title || `Conversation #${conversation.conversation_id}`,
      secondary:
        scopeType === 'platform'
          ? `${conversation.ecosystem_name} • ${conversation.username}`
          : conversation.username,
      metric: formatCurrency(conversation.total_cost)
    }))
    .slice(0, density === 'summary' ? 5 : 10)

  return (
    <GamePanel
      title="Expensive Conversations"
      icon={<PaymentsIcon />}
      variant="default"
      glowColor="var(--game-primary)"
      agentId="expensive-conversations-panel"
      agentSection="analytics"
    >
      <LeaderboardList
        items={expensiveConversations}
        emptyMessage="No conversation cost data available"
        maxHeight={320}
      />
    </GamePanel>
  )
}
