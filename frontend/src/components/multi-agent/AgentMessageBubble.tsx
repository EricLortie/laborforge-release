import React, { useState } from 'react'
import ArrowForwardIcon from '@mui/icons-material/ArrowForward'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import InfoIcon from '@mui/icons-material/Info'
import PersonIcon from '@mui/icons-material/Person'
import {
  AccordionDetails,
  AccordionSummary,
  Alert,
  Avatar,
  Box,
  Card,
  CardContent,
  Divider,
  Typography
} from '@mui/material'
import { Message } from '../../api'
import { CardMetricRow } from '../card'
import MarkdownRenderer from '../chat/MarkdownRenderer'
import { formatMessageTime } from '../../utils/dateTime'
import { useEcosystem } from '../EcosystemProvider'
import { InlineErrorInvestigationCard } from '../logging/InlineErrorInvestigationCard'
import { GameAccordion, GameChip } from '../game'

export interface AgentInfo {
  id: number
  name: string
  role?: string
  expertise?: string
  color?: string
  icon?: string
}

export interface AgentMessageBubbleProps {
  message: Message
  senderAgent?: AgentInfo
  targetAgent?: AgentInfo
  showSwimLane?: boolean
  showMetadata?: boolean
}

// Color palette for agents (consistent across the app)
const AGENT_COLORS = [
  '#1976d2', // Blue
  '#2e7d32', // Green
  '#ed6c02', // Orange
  '#9c27b0', // Purple
  '#d32f2f', // Red
  '#0288d1', // Cyan
  '#f57c00', // Amber
  '#5e35b1', // Deep Purple
  '#00897b', // Teal
  '#c62828'  // Deep Red
]

const getAgentColor = (agentId: number): string => {
  return AGENT_COLORS[agentId % AGENT_COLORS.length]
}

const AgentMessageBubble: React.FC<AgentMessageBubbleProps> = ({
  message,
  senderAgent,
  targetAgent,
  showSwimLane = true,
  showMetadata = true
}) => {
  const [metadataExpanded, setMetadataExpanded] = useState(false)
  const { slug: ecosystemSlug } = useEcosystem()

  // Extract agent metadata from message.metadata
  const agentMetadata = message.metadata?.agent_metadata || message.metadata || {}
  const hasMetadata = Object.keys(agentMetadata).length > 0

  // Determine agent color
  const agentColor = senderAgent?.color || (message.sender_id ? getAgentColor(message.sender_id) : '#757575')

  // Multi-agent viewer renders timestamps in dense relative form.
  // Delegate to the canonical formatter so the shape stays in sync
  // with the sidebar list and other chat surfaces.
  const formatTime = (timestamp: string) =>
    formatMessageTime(timestamp, 'relative')

  return (
    <Box sx={{ position: 'relative', mb: 2 }}>
      <Card
        elevation={1}
        sx={{
          border: 1,
          borderColor: 'divider',
          borderLeft: showSwimLane ? `3px solid ${agentColor}` : undefined,
          transition: 'box-shadow 0.2s',
          '&:hover': {
            boxShadow: 3
          }
        }}
      >
        <CardContent>
          {/* Header: Avatar, Name, Role, Target, Timestamp */}
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1.5, flexWrap: 'wrap' }}>
            {/* Sender Avatar & Info */}
            <Avatar
              sx={{
                bgcolor: agentColor,
                width: 36,
                height: 36,
                fontSize: '1rem',
                fontWeight: 'bold'
              }}
            >
              {senderAgent?.icon || message.source_agent?.name?.[0]?.toUpperCase() || message.sender?.[0]?.toUpperCase() || 'A'}
            </Avatar>

            <Box>
              <Typography variant="subtitle2" fontWeight="bold" sx={{ lineHeight: 1.2 }}>
                {senderAgent?.name || message.source_agent?.name || message.sender || 'Agent'}
              </Typography>
              {senderAgent?.role && (
                <Typography variant="caption" color="text.secondary" sx={{ lineHeight: 1.2 }}>
                  {senderAgent.role}
                </Typography>
              )}
            </Box>

            {/* Role Badge */}
            {senderAgent?.expertise && (
              <GameChip
                label={senderAgent.expertise}
                size="small"
                variant="outlined"
                sx={{ height: 20, fontSize: '0.7rem' }}
              />
            )}

            {/* Target Agent Indicator */}
            {targetAgent && (
              <>
                <ArrowForwardIcon fontSize="small" color="action" sx={{ mx: 0.5 }} />
                <Avatar
                  sx={{
                    bgcolor: targetAgent.color || getAgentColor(targetAgent.id),
                    width: 28,
                    height: 28,
                    fontSize: '0.875rem'
                  }}
                >
                  {targetAgent.icon || targetAgent.name[0]}
                </Avatar>
                <Typography variant="caption" color="text.secondary">
                  {targetAgent.name}
                </Typography>
              </>
            )}

            {/* Spacer */}
            <Box sx={{ flexGrow: 1 }} />

            {/* Timestamp */}
            <Typography variant="caption" color="text.secondary">
              {formatTime(message.created_at)}
            </Typography>
          </Box>

          {/* Message Content - Render as Markdown */}
          <Box sx={{ '& p:first-of-type': { mt: 0 }, '& p:last-of-type': { mb: 0 } }}>
            {(() => {
              const trimmed = (message.content || '').trim()
              const isEmptyLike = trimmed.length === 0 || trimmed === '.' || trimmed === '...' || trimmed === '…'
              if (!isEmptyLike) return <MarkdownRenderer content={message.content || ''} />
              return (
                <Alert severity="error" icon={false}>
                  <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap' }}>
                    [ERROR] Agent returned empty output. Please retry. This should have a corresponding log entry.
                  </Typography>
                </Alert>
              )
            })()}
          </Box>

          {/* If an error message includes correlation IDs, render inline drilldown (no "go look at logs"). */}
          <InlineErrorInvestigationCard
            text={message.content || ''}
            ecosystemSlug={ecosystemSlug}
            conversationId={(message as any)?.conversation_id}
          />

          {/* Agent Metadata (Collapsible) */}
          {showMetadata && hasMetadata && (
            <GameAccordion compat
              expanded={metadataExpanded}
              onChange={() => setMetadataExpanded(!metadataExpanded)}
              sx={{
                mt: 2,
                bgcolor: 'action.hover',
                '&:before': { display: 'none' },
                boxShadow: 'none',
                border: 1,
                borderColor: 'divider',
                borderRadius: 1
              }}
              disableGutters
            >
              <AccordionSummary
                expandIcon={<ExpandMoreIcon />}
                sx={{ minHeight: 40, '& .MuiAccordionSummary-content': { my: 0.5 } }}
              >
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <InfoIcon fontSize="small" color="action" />
                  <Typography variant="caption" fontWeight="medium">
                    Agent Metadata
                  </Typography>
                </Box>
              </AccordionSummary>
              <AccordionDetails sx={{ pt: 0 }}>
                <Divider sx={{ mb: 1 }} />

                {/* Display key metrics */}
                {(agentMetadata.confidence !== undefined ||
                  agentMetadata.trigger_type ||
                  agentMetadata.phase) && (
                  <CardMetricRow
                    metrics={[
                      ...(agentMetadata.confidence !== undefined
                        ? [{
                            label: 'Confidence',
                            value: typeof agentMetadata.confidence === 'number'
                              ? `${Math.round(agentMetadata.confidence * 100)}%`
                              : agentMetadata.confidence
                          }]
                        : []),
                      ...(agentMetadata.trigger_type
                        ? [{ label: 'Trigger', value: agentMetadata.trigger_type }]
                        : []),
                      ...(agentMetadata.phase
                        ? [{ label: 'Phase', value: agentMetadata.phase }]
                        : [])
                    ]}
                  />
                )}

                {/* Display other metadata */}
                {Object.keys(agentMetadata).length > 0 && (
                  <Box sx={{ mt: 1 }}>
                    {Object.entries(agentMetadata).map(([key, value]) => {
                      // Skip already displayed fields
                      if (['confidence', 'trigger_type', 'phase'].includes(key)) return null

                      return (
                        <Box key={key} sx={{ mb: 0.5 }}>
                          <Typography variant="caption" color="text.secondary" fontWeight="bold">
                            {key.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase())}:
                          </Typography>
                          <Typography variant="caption" sx={{ ml: 1 }}>
                            {typeof value === 'object'
                              ? JSON.stringify(value, null, 2)
                              : String(value)}
                          </Typography>
                        </Box>
                      )
                    })}
                  </Box>
                )}
              </AccordionDetails>
            </GameAccordion>
          )}
        </CardContent>
      </Card>
    </Box>
  )
}

export default AgentMessageBubble

