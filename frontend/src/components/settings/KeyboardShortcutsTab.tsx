import React, { useMemo, useState } from 'react'
import { Box, Stack, Typography } from '@mui/material'
import { useMutation, useQueryClient } from '@tanstack/react-query'

import { GamePanel } from '../game/GamePanel'
import { GameButton } from '../game/GameButton'
import { GameChip } from '../game/GameChip'
import { GameKeyCapture } from '../game/GameKeyCapture'
import { useHotkeyConfigQuery, comboLabel, actionRegistry, gamepadLabel } from '../../hotkeys'
import { updateUserProfile } from '../../api'
import { updateHotkeysConfig, type HotkeyBinding } from '../../api/hotkeys'
import { useSession } from '../SessionManager'
import { useEcosystem } from '../EcosystemProvider'

/**
 * Keyboard Shortcuts settings.
 *
 * Everyone can rebind shortcuts for themselves (the user layer of the cascade,
 * persisted to User.hotkey_overrides). Ecosystem admins can additionally edit
 * the ecosystem-default bindings (the tenant layer). Bindings are keyed by
 * action id; the action vocabulary comes from the live ActionRegistry — the
 * same actions WebMCP agents invoke. See docs/architecture/HOTKEY_BINDINGS.md.
 */

type EditMode = 'user' | 'ecosystem'

interface RowModel {
  action: string
  label: string
  scope: string
  inheritedKeys: string // the cascaded ecosystem binding (defaults->admin->tenant)
  gamepad?: string // gamepad trigger token, if any (read-only for now)
}

const KeyboardShortcutsTab: React.FC = () => {
  const queryClient = useQueryClient()
  const { user } = useSession()
  const { id: ecosystemId, userRole } = useEcosystem()
  const { data, isLoading } = useHotkeyConfigQuery()

  const isAdmin = Boolean(user?.is_superuser || userRole === 'admin' || userRole === 'owner')
  const [mode, setMode] = useState<EditMode>('user')

  // Cascaded ecosystem bindings (layers 1-3), keyed by action.
  const inherited = useMemo(() => {
    const m = new Map<string, HotkeyBinding>()
    for (const b of data?.config.bindings ?? []) m.set(b.action, b)
    return m
  }, [data])

  // The user's current personal overrides, keyed by action.
  const userOverrides = useMemo(() => {
    const m = new Map<string, string>()
    for (const b of data?.user_overrides ?? []) m.set(b.action, b.keys ?? '')
    return m
  }, [data])

  // Rows: union of registered actions + everything the config/overrides mention.
  const rows = useMemo<RowModel[]>(() => {
    const ids = new Set<string>()
    actionRegistry.list().forEach((a) => ids.add(a.id))
    inherited.forEach((_, id) => ids.add(id))
    userOverrides.forEach((_, id) => ids.add(id))
    return Array.from(ids)
      .map((action) => {
        const reg = actionRegistry.get(action)
        const inh = inherited.get(action)
        return {
          action,
          label: reg?.label ?? action,
          scope: reg?.scope ?? inh?.scope ?? 'global',
          inheritedKeys: inh?.keys ?? reg?.defaultKeys ?? '',
          gamepad: inh?.gamepad ?? undefined,
        }
      })
      .sort((a, b) => a.label.localeCompare(b.label))
  }, [inherited, userOverrides])

  // Draft edit state for the active mode: action -> keys ('' means "no override"
  // in user mode / "unset" in ecosystem mode).
  const [draft, setDraft] = useState<Record<string, string> | null>(null)
  const effectiveDraft: Record<string, string> = useMemo(() => {
    if (draft) return draft
    const base: Record<string, string> = {}
    if (mode === 'user') {
      userOverrides.forEach((keys, action) => {
        base[action] = keys
      })
    } else {
      inherited.forEach((b, action) => {
        base[action] = b.keys ?? ''
      })
    }
    return base
  }, [draft, mode, userOverrides, inherited])

  const setKeys = (action: string, keys: string) => {
    setDraft({ ...effectiveDraft, [action]: keys })
  }

  const switchMode = (next: EditMode) => {
    setMode(next)
    setDraft(null) // reset unsaved edits when switching layers
  }

  const saveMutation = useMutation({
    mutationFn: async () => {
      if (mode === 'user') {
        if (!user?.id) throw new Error('No authenticated user')
        const bindings = rows
          .filter((r) => (effectiveDraft[r.action] ?? '').length > 0)
          .map((r) => ({
            action: r.action,
            keys: effectiveDraft[r.action],
            scope: r.scope,
            enabled: true,
          }))
        await updateUserProfile(user.id, { hotkey_overrides: { bindings } })
      } else {
        const bindings = rows
          .filter((r) => (effectiveDraft[r.action] ?? '').length > 0)
          .map((r) => ({
            action: r.action,
            keys: effectiveDraft[r.action],
            scope: r.scope,
            enabled: true,
          }))
        await updateHotkeysConfig({ enabled: data?.config.enabled ?? true, bindings })
      }
    },
    onSuccess: () => {
      setDraft(null)
      queryClient.invalidateQueries({ queryKey: ['hotkeys-config', ecosystemId] })
    },
  })

  if (isLoading) {
    return (
      <Typography sx={{ fontFamily: 'var(--game-font-body)', color: 'var(--game-text-muted)' }}>
        Loading shortcuts…
      </Typography>
    )
  }

  return (
    <Stack gap={2}>
      <Box>
        <Typography
          sx={{ fontFamily: 'var(--game-font-display)', fontSize: '1.25rem', color: 'var(--game-text-primary)' }}
        >
          Keyboard Shortcuts
        </Typography>
        <Typography
          sx={{ fontFamily: 'var(--game-font-body)', fontSize: '0.9rem', color: 'var(--game-text-muted)', mt: 0.5 }}
        >
          {mode === 'user'
            ? 'Rebind shortcuts for yourself. These follow you across ecosystems and override the defaults below.'
            : 'Edit the default shortcuts for everyone in this ecosystem. Members can still override them personally.'}
          {data?.is_inherited && mode === 'ecosystem' && ' Currently inherited from the platform defaults.'}
        </Typography>
      </Box>

      {isAdmin && (
        <Stack direction="row" gap={1}>
          <GameButton variant={mode === 'user' ? 'primary' : 'ghost'} size="sm" onClick={() => switchMode('user')}>
            My shortcuts
          </GameButton>
          <GameButton
            variant={mode === 'ecosystem' ? 'primary' : 'ghost'}
            size="sm"
            onClick={() => switchMode('ecosystem')}
          >
            Ecosystem defaults
          </GameButton>
        </Stack>
      )}

      <GamePanel>
        <Stack gap={1.5}>
          {rows.map((row) => {
            const current = effectiveDraft[row.action] ?? ''
            const usingInherited = mode === 'user' && !current
            return (
              <Stack
                key={row.action}
                direction={{ xs: 'column', sm: 'row' }}
                gap={1.5}
                alignItems={{ sm: 'center' }}
                sx={{ py: 1, borderBottom: '1px solid var(--game-border-subtle)' }}
              >
                <Box sx={{ flex: 1, minWidth: 0 }}>
                  <Typography
                    sx={{ fontFamily: 'var(--game-font-body)', fontSize: '0.95rem', color: 'var(--game-text-primary)' }}
                  >
                    {row.label}
                  </Typography>
                  <Stack direction="row" gap={0.75} alignItems="center" sx={{ mt: 0.25 }}>
                    <GameChip
                      label={row.scope === 'global' ? 'Global' : row.scope}
                      color="default"
                      variant="outlined"
                      size="sm"
                    />
                    {row.gamepad && (
                      <GameChip label={`🎮 ${gamepadLabel(row.gamepad)}`} color="info" variant="soft" size="sm" />
                    )}
                    {row.inheritedKeys && (
                      <Typography
                        sx={{ fontFamily: 'var(--game-font-body)', fontSize: '0.75rem', color: 'var(--game-text-muted)' }}
                      >
                        {usingInherited ? `Inherited: ${comboLabel(row.inheritedKeys)}` : `Default: ${comboLabel(row.inheritedKeys)}`}
                      </Typography>
                    )}
                  </Stack>
                </Box>
                <Box sx={{ minWidth: 220 }}>
                  <GameKeyCapture
                    value={current}
                    onChange={(keys) => setKeys(row.action, keys)}
                    placeholder={
                      mode === 'user'
                        ? row.inheritedKeys
                          ? `Inheriting ${comboLabel(row.inheritedKeys)}`
                          : 'Set a shortcut…'
                        : 'Set a shortcut…'
                    }
                  />
                </Box>
              </Stack>
            )
          })}
          {rows.length === 0 && (
            <Typography sx={{ fontFamily: 'var(--game-font-body)', color: 'var(--game-text-muted)' }}>
              No actions are currently available to bind.
            </Typography>
          )}
        </Stack>
      </GamePanel>

      <Stack direction="row" gap={1} alignItems="center">
        <GameButton
          variant="primary"
          size="md"
          disabled={!draft || saveMutation.isPending}
          onClick={() => saveMutation.mutate()}
        >
          {saveMutation.isPending ? 'Saving…' : mode === 'user' ? 'Save my shortcuts' : 'Save ecosystem defaults'}
        </GameButton>
        {draft && (
          <GameButton variant="ghost" size="md" disabled={saveMutation.isPending} onClick={() => setDraft(null)}>
            Discard changes
          </GameButton>
        )}
        {saveMutation.isError && (
          <Typography sx={{ fontFamily: 'var(--game-font-body)', fontSize: '0.85rem', color: 'var(--game-danger, #ff5470)' }}>
            Save failed. Please try again.
          </Typography>
        )}
        {saveMutation.isSuccess && !draft && (
          <Typography sx={{ fontFamily: 'var(--game-font-body)', fontSize: '0.85rem', color: 'var(--game-success, #00e08a)' }}>
            Saved.
          </Typography>
        )}
      </Stack>
    </Stack>
  )
}

export default KeyboardShortcutsTab
