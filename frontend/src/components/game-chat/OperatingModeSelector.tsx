import React, { useEffect, useState } from 'react'
import TuneIcon from '@mui/icons-material/Tune'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import CheckIcon from '@mui/icons-material/Check'
import { GameButton, GameMenu, GameMenuItem, GameMenuDivider } from '../game'
import {
  getOperatingModes,
  setConversationOperatingMode,
  getConversationDetails,
  type OperatingModeRead,
} from '../../api'

interface OperatingModeSelectorProps {
  conversationSlug: string
  disabled?: boolean
}

/**
 * Compact operating-mode picker for the GameChat composer controls row — the
 * "select a mode" control (like the model picker under Codex / ChatGPT inputs).
 * GameTheme-native (GameButton trigger + GameMenu). The trigger shows the active
 * mode, so it doubles as the in-composer active-mode indicator. Selecting a mode
 * PUTs it onto the conversation; it applies from the agent's NEXT turn.
 */
export default function OperatingModeSelector({
  conversationSlug,
  disabled,
}: OperatingModeSelectorProps) {
  const [modes, setModes] = useState<OperatingModeRead[]>([])
  const [activeMode, setActiveMode] = useState<string | null>(null)
  const [anchorEl, setAnchorEl] = useState<null | HTMLElement>(null)
  const [busy, setBusy] = useState(false)
  const [loaded, setLoaded] = useState(false)

  useEffect(() => {
    let active = true
    getOperatingModes()
      .then((res) => {
        if (active) setModes(res.data?.operating_modes ?? [])
      })
      .catch(() => {
        /* non-fatal — selector just won't offer modes */
      })
      .finally(() => {
        if (active) setLoaded(true)
      })
    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    if (!conversationSlug) return
    let active = true
    getConversationDetails(conversationSlug)
      .then((res) => {
        const mode = (res.data as any)?.conversation_metadata?.operating_mode ?? null
        if (active) setActiveMode(typeof mode === 'string' && mode ? mode : null)
      })
      .catch(() => {
        /* non-fatal */
      })
    return () => {
      active = false
    }
  }, [conversationSlug])

  // Nothing to offer and nothing active → stay out of the way.
  if (loaded && modes.length === 0 && !activeMode) return null

  const activeRecord = modes.find((m) => m.slug === activeMode) || null
  const label = activeRecord?.display_name || (activeMode ?? 'Mode')

  const apply = async (slug: string | null) => {
    setAnchorEl(null)
    if (slug === activeMode) return
    setBusy(true)
    try {
      await setConversationOperatingMode(conversationSlug, slug)
      setActiveMode(slug)
    } catch {
      /* PUT is idempotent + retryable; leave prior state on failure */
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <GameButton
        variant={activeMode ? 'secondary' : 'ghost'}
        size="sm"
        disabled={disabled || busy}
        startIcon={<TuneIcon fontSize="small" />}
        endIcon={<ExpandMoreIcon fontSize="small" />}
        onClick={(e) => setAnchorEl(e.currentTarget)}
        sx={{ whiteSpace: 'nowrap' }}
        agentId="operating-mode-selector"
        agentAction="select-operating-mode"
        title="Operating mode — scopes the agent's tools + posture from its next turn"
      >
        {label}
      </GameButton>
      <GameMenu
        anchorEl={anchorEl}
        open={Boolean(anchorEl)}
        onClose={() => setAnchorEl(null)}
        accentColor="var(--game-primary)"
      >
        {modes.map((m) => (
          <GameMenuItem
            key={`${m.owner_ecosystem_id ?? 'system'}:${m.slug}`}
            selected={m.slug === activeMode}
            startIcon={m.slug === activeMode ? <CheckIcon fontSize="small" /> : undefined}
            secondary={m.enforcement === 'advisory' ? 'advisory · guidance only' : 'strict · scoped tools'}
            onClick={() => apply(m.slug)}
          >
            {m.display_name}
          </GameMenuItem>
        ))}
        <GameMenuDivider />
        <GameMenuItem selected={!activeMode} onClick={() => apply(null)}>
          No mode
        </GameMenuItem>
      </GameMenu>
    </>
  )
}
