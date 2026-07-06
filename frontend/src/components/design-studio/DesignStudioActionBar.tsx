/**
 * Design Studio Action Bar
 *
 * Top bar with navigation and save/cancel/reset actions.
 */

import React from 'react'
import BackIcon from '@mui/icons-material/ArrowBack'
import ResetIcon from '@mui/icons-material/Refresh'
import SaveIcon from '@mui/icons-material/Save'
import {
  Box,
  Button,
  CircularProgress,
  IconButton,
  Typography,
  styled
} from '@mui/material'
import { useDesignStudio } from './DesignStudioContext'
import { shouldForwardTransientProp } from '../../utils/styled'
import { GameTooltip } from '../game'

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const ActionBarContainer = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  height: 56,
  padding: '0 16px',
  background: 'var(--game-surface-medium)',
  borderBottom: '1px solid var(--game-border-subtle)',
})

const LeftSection = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: 12,
})

const CenterSection = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: 8,
})

const RightSection = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: 8,
})

const BackButton = styled(IconButton)({
  color: 'var(--game-text-secondary)',
  '&:hover': {
    color: 'var(--game-text-primary)',
    background: 'var(--game-surface-light)',
  },
})

const Title = styled(Typography)({
  fontFamily: 'var(--game-font-heading)',
  fontSize: '1rem',
  fontWeight: 600,
  letterSpacing: '0.02em',
  color: 'var(--game-text-primary)',
})

const DirtyIndicator = styled(Box)({
  width: 8,
  height: 8,
  borderRadius: '50%',
  background: 'var(--game-warning)',
  animation: 'pulse 2s infinite',
  '@keyframes pulse': {
    '0%, 100%': { opacity: 1 },
    '50%': { opacity: 0.5 },
  },
})

const ActionButton = styled(Button, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $variant?: 'primary' | 'secondary' | 'ghost' }>(({ $variant = 'ghost' }) => {
  const styles = {
    primary: {
      background: 'linear-gradient(135deg, var(--game-primary) 0%, var(--game-primary-dim) 100%)',
      color: '#0a0a0f',
      border: '1px solid var(--game-primary)',
      '&:hover': {
        background: 'linear-gradient(135deg, var(--game-primary-light, var(--game-primary)) 0%, var(--game-primary) 100%)',
        boxShadow: '0 0 20px var(--game-primary-glow)',
      },
      '&:disabled': {
        background: 'var(--game-surface-light)',
        color: 'var(--game-text-muted)',
        border: '1px solid var(--game-border-subtle)',
      },
    },
    secondary: {
      background: 'transparent',
      color: 'var(--game-text-secondary)',
      border: '1px solid var(--game-border-medium)',
      '&:hover': {
        background: 'var(--game-surface-light)',
        color: 'var(--game-text-primary)',
        borderColor: 'var(--game-border-bright)',
      },
    },
    ghost: {
      background: 'transparent',
      color: 'var(--game-text-muted)',
      border: 'none',
      '&:hover': {
        background: 'var(--game-surface-light)',
        color: 'var(--game-text-secondary)',
      },
    },
  }

  return {
    minWidth: 'auto',
    padding: '6px 16px',
    fontFamily: 'var(--game-font-heading)',
    fontSize: '0.75rem',
    fontWeight: 600,
    letterSpacing: '0.05em',
    textTransform: 'uppercase',
    borderRadius: 'var(--game-radius-sm)',
    transition: 'all var(--game-transition-fast) ease',
    ...styles[$variant],
  }
})

// =============================================================================
// COMPONENT
// =============================================================================

interface DesignStudioActionBarProps {
  onBack: () => void
}

export function DesignStudioActionBar({ onBack }: DesignStudioActionBarProps) {
  const { isDirty, isSaving, save, reset } = useDesignStudio()

  const handleSave = async () => {
    await save()
  }

  const handleReset = () => {
    if (isDirty && !window.confirm('Discard all unsaved changes?')) {
      return
    }
    reset()
  }

  const handleBack = () => {
    if (isDirty && !window.confirm('You have unsaved changes. Are you sure you want to leave?')) {
      return
    }
    onBack()
  }

  return (
    <ActionBarContainer>
      <LeftSection>
        <GameTooltip title="Back to Settings">
          <BackButton onClick={handleBack} size="small">
            <BackIcon />
          </BackButton>
        </GameTooltip>
        <Title>Design Studio</Title>
      </LeftSection>

      <CenterSection>
        {isDirty && (
          <>
            <DirtyIndicator />
            <Typography
              variant="caption"
              sx={{
                color: 'var(--game-warning)',
                fontFamily: 'var(--game-font-body)',
                fontSize: '0.75rem',
              }}
            >
              Unsaved changes
            </Typography>
          </>
        )}
      </CenterSection>

      <RightSection>
        <GameTooltip title="Reset all changes">
          <span>
            <ActionButton
              $variant="ghost"
              onClick={handleReset}
              disabled={!isDirty || isSaving}
              startIcon={<ResetIcon sx={{ fontSize: 16 }} />}
            >
              Reset
            </ActionButton>
          </span>
        </GameTooltip>

        <ActionButton
          $variant="secondary"
          onClick={handleBack}
          disabled={isSaving}
        >
          Cancel
        </ActionButton>

        <ActionButton
          $variant="primary"
          onClick={handleSave}
          disabled={!isDirty || isSaving}
          startIcon={
            isSaving ? (
              <CircularProgress size={14} color="inherit" />
            ) : (
              <SaveIcon sx={{ fontSize: 16 }} />
            )
          }
        >
          {isSaving ? 'Saving...' : 'Save'}
        </ActionButton>
      </RightSection>
    </ActionBarContainer>
  )
}

export default DesignStudioActionBar
