import React from 'react'
import AnalyticsIcon from '@mui/icons-material/Analytics'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import CreateIcon from '@mui/icons-material/Create'
import InfoIcon from '@mui/icons-material/Info'
import ScienceIcon from '@mui/icons-material/Science'
import { Box, Divider } from '@mui/material'
import { GameChip } from '../game'

export interface ConversationPhaseIndicatorProps {
  phase: string
  phaseNumber?: number
  icon?: React.ReactNode
}

// Get icon for common phase types
const getPhaseIcon = (phase: string): React.ReactNode => {
  const phaseLower = phase.toLowerCase()

  if (phaseLower.includes('research')) return <ScienceIcon fontSize="small" />
  if (phaseLower.includes('analysis') || phaseLower.includes('analyze')) return <AnalyticsIcon fontSize="small" />
  if (phaseLower.includes('writing') || phaseLower.includes('create')) return <CreateIcon fontSize="small" />
  if (phaseLower.includes('complete') || phaseLower.includes('done')) return <CheckCircleIcon fontSize="small" />

  return <InfoIcon fontSize="small" />
}

const ConversationPhaseIndicator: React.FC<ConversationPhaseIndicatorProps> = ({
  phase,
  phaseNumber,
  icon
}) => {
  const phaseIcon = icon || getPhaseIcon(phase)

  return (
    <Box sx={{ my: 3 }}>
      <Divider>
        <GameChip
          label={phaseNumber !== undefined ? `Phase ${phaseNumber}: ${phase}` : phase}
          icon={phaseIcon}
          color="primary"
          variant="outlined"
          sx={{
            fontWeight: 'bold',
            px: 2,
            py: 0.5,
            borderWidth: 2
          }}
        />
      </Divider>
    </Box>
  )
}

export default ConversationPhaseIndicator

