import React from 'react'
import CheckCircle from '@mui/icons-material/CheckCircle'
import Error from '@mui/icons-material/Error'
import Help from '@mui/icons-material/Help'
import Pending from '@mui/icons-material/Pending'
import Storage from '@mui/icons-material/Storage'
import Sync from '@mui/icons-material/Sync'
import { Box } from '@mui/material'
import { GameChip, GameTooltip } from './game'


export interface VectorStatusBadgeProps {
  status: 'not_started' | 'pending' | 'queued' | 'processing' | 'completed' | 'failed'
  size?: 'small' | 'medium'
  showIcon?: boolean
  showTooltip?: boolean
}

const getStatusConfig = (status: string) => {
  switch (status) {
    case 'not_started':
      return {
        label: 'Basic Storage',
        color: 'default' as const,
        icon: Storage,
        tooltip: 'File stored in basic content storage. Not yet processed for vector search.'
      }
    case 'pending':
      return {
        label: 'Pending',
        color: 'warning' as const,
        icon: Pending,
        tooltip: 'File queued for vector processing.'
      }
    case 'queued':
      return {
        label: 'Queued',
        color: 'warning' as const,
        icon: Pending,
        tooltip: 'File queued for background vector processing.'
      }
    case 'processing':
      return {
        label: 'Processing',
        color: 'info' as const,
        icon: Sync,
        tooltip: 'File is currently being processed for vector search.',
        className: 'processing-spin'
      }
    case 'completed':
      return {
        label: 'Available for RAG',
        color: 'success' as const,
        icon: CheckCircle,
        tooltip: 'File processed and available for vector search and RAG operations.'
      }
    case 'failed':
      return {
        label: 'Processing Failed',
        color: 'error' as const,
        icon: Error,
        tooltip: 'Vector processing failed. Check error details for more information.'
      }
    default:
      return {
        label: 'Unknown',
        color: 'default' as const,
        icon: Help,
        tooltip: 'Unknown processing status.'
      }
  }
}

export const VectorStatusBadge: React.FC<VectorStatusBadgeProps> = ({
  status,
  size = 'small',
  showIcon = true,
  showTooltip = true
}) => {
  const config = getStatusConfig(status)
  const IconComponent = config.icon

  const chip = (
    <GameChip
      label={config.label}
      color={config.color}
      size={size}
      variant="outlined"
      icon={showIcon ? <IconComponent /> : undefined}
      className={config.className}
      sx={{
        fontSize: size === 'small' ? '0.7rem' : '0.8rem',
        '&.processing-spin .MuiChip-icon': {
          animation: 'spin 2s linear infinite'
        },
        '@keyframes spin': {
          '0%': { transform: 'rotate(0deg)' },
          '100%': { transform: 'rotate(360deg)' }
        }
      }}
    />
  )

  if (showTooltip) {
    return (
      <GameTooltip title={config.tooltip} arrow>
        <Box component="span">
          {chip}
        </Box>
      </GameTooltip>
    )
  }

  return chip
}

export default VectorStatusBadge 