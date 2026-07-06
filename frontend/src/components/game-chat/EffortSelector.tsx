import React, { useState } from 'react'
import CheckIcon from '@mui/icons-material/Check'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import { GameButton, GameMenu, GameMenuItem } from '../game'
import { EFFORT_LEVELS, EFFORT_META, type EffortLevel } from '../../utils/effort'

interface EffortSelectorProps {
  value: EffortLevel
  onChange: (level: EffortLevel) => void
  disabled?: boolean
}

/**
 * The "brain ladder" effort chip for the GameChat composer controls row — how
 * hard the agent thinks for this reply (🫠 smooth / 🙂 mid / 🤯 big / 🧠 galaxy).
 *
 * Purely client-side: the parent owns the (sticky-per-conversation) value and
 * threads the chosen level out in `message_metadata.effort`. Mirrors
 * OperatingModeSelector's GameButton + GameMenu so it sits naturally beside it.
 * Design: docs/plans/EFFORT_TOGGLE_BRAIN_LADDER.md
 */
export default function EffortSelector({ value, onChange, disabled }: EffortSelectorProps) {
  const [anchorEl, setAnchorEl] = useState<null | HTMLElement>(null)
  const active = EFFORT_META[value] ?? EFFORT_META.mid

  return (
    <>
      <GameButton
        variant={value !== 'mid' ? 'secondary' : 'ghost'}
        size="sm"
        disabled={disabled}
        endIcon={<ExpandMoreIcon fontSize="small" />}
        onClick={(e) => setAnchorEl(e.currentTarget)}
        sx={{ whiteSpace: 'nowrap' }}
        agentId="effort-selector"
        agentAction="select-effort"
        title="Effort — how hard the agent thinks for this reply"
        aria-label={`Effort: ${active.label}`}
      >
        <span style={{ marginRight: 6 }} aria-hidden="true">{active.emoji}</span>
        {active.label}
      </GameButton>
      <GameMenu
        anchorEl={anchorEl}
        open={Boolean(anchorEl)}
        onClose={() => setAnchorEl(null)}
        accentColor="var(--game-primary)"
      >
        {EFFORT_LEVELS.map((lvl) => {
          const meta = EFFORT_META[lvl]
          return (
            <GameMenuItem
              key={lvl}
              selected={lvl === value}
              startIcon={lvl === value ? <CheckIcon fontSize="small" /> : undefined}
              secondary={meta.blurb}
              onClick={() => {
                setAnchorEl(null)
                onChange(lvl)
              }}
            >
              <span style={{ marginRight: 6 }} aria-hidden="true">{meta.emoji}</span>
              {meta.label}
            </GameMenuItem>
          )
        })}
      </GameMenu>
    </>
  )
}
