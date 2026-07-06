import React from 'react'
import SkillIcon from '@mui/icons-material/AutoFixHigh'
import ToolIcon from '@mui/icons-material/Build'
import CloseIcon from '@mui/icons-material/Close'
import MemoryIcon from '@mui/icons-material/Memory'
import WorkflowIcon from '@mui/icons-material/Schema'
import ControlIcon from '@mui/icons-material/TerminalRounded'
import { Box, IconButton, Tooltip, Typography } from '@mui/material'
import { CommandKind, MessageCommandRef } from '../../api/chatCommands'

/**
 * SlashCommandChip
 *
 * Compact pill rendered above the chat textarea (next to attachments) for each
 * selected slash command. Click ✕ to remove. The full MessageCommandRef rides
 * on the wire in message_metadata.commands[].
 */

const KIND_ICON: Record<CommandKind, React.ComponentType<any>> = {
  skill: SkillIcon,
  workflow: WorkflowIcon,
  tool: ToolIcon,
  memory: MemoryIcon,
  control: ControlIcon,
}

const KIND_TINT: Record<CommandKind, string> = {
  skill: 'var(--game-accent-cyan, #4ec9b0)',
  workflow: 'var(--game-accent-purple, #c586c0)',
  tool: 'var(--game-accent-amber, #dcdcaa)',
  memory: 'var(--game-accent-pink, #f48fb1)',
  control: 'var(--game-text-muted, #888)',
}

export interface SlashCommandChipProps {
  command: MessageCommandRef
  onRemove: () => void
}

export const SlashCommandChip: React.FC<SlashCommandChipProps> = ({ command, onRemove }) => {
  const Icon = KIND_ICON[command.kind] ?? ControlIcon
  const tint = KIND_TINT[command.kind]
  const label = command.label || command.ref
  return (
    <Tooltip
      title={
        <Box>
          <Typography variant="caption" component="div" fontWeight={600}>
            /{command.ref} <span style={{ opacity: 0.7 }}>({command.kind})</span>
          </Typography>
          {command.source && (
            <Typography variant="caption" component="div" color="text.secondary">
              {command.source}
            </Typography>
          )}
        </Box>
      }
      placement="top"
      arrow
    >
      <Box
        sx={{
          display: 'inline-flex',
          alignItems: 'center',
          gap: 0.75,
          px: 1,
          py: 0.5,
          borderRadius: 'var(--game-radius-sm, 4px)',
          background: 'var(--game-surface-dark)',
          border: `1px solid ${tint}`,
          maxWidth: 240,
        }}
      >
        <Icon fontSize="inherit" sx={{ color: tint, fontSize: 14 }} />
        <Typography
          variant="caption"
          fontWeight={600}
          sx={{
            color: 'var(--game-text-primary)',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          /{label}
        </Typography>
        <IconButton
          size="small"
          onClick={onRemove}
          aria-label={`Remove ${label} command`}
          sx={{ p: 0.25, ml: 0.25, color: 'var(--game-text-muted)' }}
        >
          <CloseIcon sx={{ fontSize: 12 }} />
        </IconButton>
      </Box>
    </Tooltip>
  )
}

export default SlashCommandChip
