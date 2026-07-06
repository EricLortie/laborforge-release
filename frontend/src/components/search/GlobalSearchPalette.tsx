import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Box, CircularProgress, Typography } from '@mui/material'

import { GameDialog } from '../game/GameDialog'
import { GameTextField } from '../game/GameTextField'
import { useGlobalSearchStore } from '../../stores/globalSearchStore'
import { useGlobalSearch } from '../../hooks/useGlobalSearch'
import type { SearchItem } from '../../api/search'

/**
 * Global (spotlight) search overlay.
 *
 * Opened from the sidebar/flyup menu or ⌘K. Renders grouped results from
 * `GET /api/search` (Navigation jumps + content/entity matches) with full
 * keyboard navigation and per-type filter pills. Mount once at the
 * authenticated app root.
 */
export function GlobalSearchPalette() {
  const navigate = useNavigate()
  const isOpen = useGlobalSearchStore((s) => s.isOpen)
  const query = useGlobalSearchStore((s) => s.query)
  const setQuery = useGlobalSearchStore((s) => s.setQuery)
  const close = useGlobalSearchStore((s) => s.close)

  const inputRef = useRef<HTMLInputElement>(null)
  const [selectedIndex, setSelectedIndex] = useState(0)
  // Result groups the user has toggled off via the filter pills.
  const [hiddenGroups, setHiddenGroups] = useState<Set<string>>(new Set())

  const { data, isFetching } = useGlobalSearch(query)
  const groups = data?.groups ?? []

  const visibleGroups = useMemo(
    () => groups.filter((g) => !hiddenGroups.has(g.group)),
    [groups, hiddenGroups],
  )

  // Flattened, ordered list of *visible* selectable rows (headers/pills aren't
  // selectable), so keyboard nav respects the active filters.
  const flat = useMemo<SearchItem[]>(() => visibleGroups.flatMap((g) => g.items), [visibleGroups])

  // Reset selection when the result set or the active filters change.
  useEffect(() => {
    setSelectedIndex(0)
  }, [data, hiddenGroups])

  // Focus the input and clear filters each time the palette opens.
  useEffect(() => {
    if (isOpen) {
      setHiddenGroups(new Set())
      const t = setTimeout(() => inputRef.current?.focus(), 0)
      return () => clearTimeout(t)
    }
  }, [isOpen])

  const toggleGroup = useCallback((name: string) => {
    setHiddenGroups((prev) => {
      const next = new Set(prev)
      if (next.has(name)) next.delete(name)
      else next.add(name)
      return next
    })
  }, [])

  const go = useCallback(
    (item: SearchItem) => {
      close()
      navigate(item.url)
    },
    [close, navigate],
  )

  const handleKeyDown = useCallback(
    (event: React.KeyboardEvent) => {
      if (flat.length === 0) {
        if (event.key === 'Escape') close()
        return
      }
      switch (event.key) {
        case 'ArrowDown':
          event.preventDefault()
          setSelectedIndex((i) => (i + 1) % flat.length)
          break
        case 'ArrowUp':
          event.preventDefault()
          setSelectedIndex((i) => (i - 1 + flat.length) % flat.length)
          break
        case 'Enter': {
          event.preventDefault()
          const item = flat[selectedIndex]
          if (item) go(item)
          break
        }
        case 'Escape':
          event.preventDefault()
          close()
          break
        default:
          break
      }
    },
    [flat, selectedIndex, go, close],
  )

  const term = query.trim()
  const anyResults = groups.length > 0
  const showEmpty = term.length >= 1 && !isFetching && !anyResults

  // Running index used to map each rendered row back to its flat position.
  let runningIndex = -1

  return (
    <GameDialog
      open={isOpen}
      onClose={() => close()}
      size="md"
      hideClose
      headerSlot={
        <Box
          sx={{
            p: 1.5,
            display: 'flex',
            alignItems: 'center',
            gap: 1,
            borderBottom: '1px solid var(--game-border-subtle)',
          }}
        >
          <GameTextField
            fullWidth
            autoFocus
            inputRef={inputRef}
            gameVariant="search"
            placeholder="Search agents, content, workflows — or jump to a module…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={handleKeyDown}
          />
          {isFetching && <CircularProgress size={18} sx={{ color: 'var(--game-text-muted)' }} />}
        </Box>
      }
    >
      {/* Filter pills — one per returned type; click to toggle hiding it. Sticky
          so they stay reachable while the results (the dialog Body) scroll. The
          Body is the single scroll container — no nested overflow here. */}
      {anyResults && (
        <Box
          sx={{
            position: 'sticky',
            top: 0,
            zIndex: 1,
            display: 'flex',
            flexWrap: 'wrap',
            gap: 0.75,
            px: 1.5,
            py: 1,
            backgroundColor: 'var(--game-surface-medium)',
            borderBottom: '1px solid var(--game-border-subtle)',
          }}
        >
          {groups.map((g) => {
            const hidden = hiddenGroups.has(g.group)
            return (
              <Box
                key={g.group}
                component="button"
                type="button"
                onClick={() => toggleGroup(g.group)}
                aria-pressed={!hidden}
                sx={{
                  cursor: 'pointer',
                  font: 'inherit',
                  fontSize: '0.7rem',
                  lineHeight: 1.4,
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 0.5,
                  px: 1,
                  py: 0.4,
                  borderRadius: '999px',
                  border: '1px solid',
                  borderColor: hidden ? 'var(--game-border-subtle)' : 'var(--game-primary, #00f0ff)',
                  backgroundColor: hidden ? 'transparent' : 'var(--game-surface-light)',
                  color: hidden ? 'var(--game-text-muted)' : 'var(--game-text-primary)',
                  opacity: hidden ? 0.6 : 1,
                  textDecoration: hidden ? 'line-through' : 'none',
                }}
              >
                {g.group}
                <Box component="span" sx={{ opacity: 0.6 }}>
                  {g.items.length}
                </Box>
              </Box>
            )
          })}
        </Box>
      )}

      <Box sx={{ px: 1, pb: 1 }}>
        {data?.degraded && (
          <Box
            sx={{
              m: 1,
              px: 1.5,
              py: 1,
              borderRadius: 'var(--game-radius-sm)',
              border: '1px solid var(--game-warning, #ffaa00)',
              color: 'var(--game-warning, #ffaa00)',
              fontSize: '0.8rem',
            }}
          >
            Semantic results are temporarily unavailable — showing keyword and navigation matches.
          </Box>
        )}

        {term.length === 0 && (
          <Typography sx={{ p: 2, color: 'var(--game-text-muted)', fontSize: '0.85rem' }}>
            Type to search across agents, content, workflows, ecosystems, and modules.
          </Typography>
        )}

        {showEmpty && (
          <Typography sx={{ p: 2, color: 'var(--game-text-muted)', fontSize: '0.85rem' }}>
            No results for “{term}”.
          </Typography>
        )}

        {anyResults && flat.length === 0 && (
          <Typography sx={{ p: 2, color: 'var(--game-text-muted)', fontSize: '0.85rem' }}>
            All result types are hidden — tap a pill above to show them.
          </Typography>
        )}

        {visibleGroups.map((group) => (
          <Box key={group.group} sx={{ mb: 1 }}>
            <Typography
              sx={{
                px: 1.5,
                py: 0.5,
                textTransform: 'uppercase',
                letterSpacing: '0.06em',
                fontSize: '0.68rem',
                color: 'var(--game-text-muted)',
              }}
            >
              {group.group}
            </Typography>
            {group.items.map((item) => {
              runningIndex += 1
              const selected = runningIndex === selectedIndex
              return (
                <Box
                  key={`${item.type}-${item.id}`}
                  onMouseEnter={() => setSelectedIndex(flat.indexOf(item))}
                  onClick={() => go(item)}
                  sx={{
                    px: 1.5,
                    py: 1,
                    borderRadius: 'var(--game-radius-sm)',
                    cursor: 'pointer',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 0.25,
                    backgroundColor: selected ? 'var(--game-surface-light)' : 'transparent',
                    borderLeft: selected
                      ? '2px solid var(--game-primary, #00f0ff)'
                      : '2px solid transparent',
                  }}
                >
                  <Typography sx={{ fontSize: '0.9rem', color: 'var(--game-text-primary)' }}>
                    {item.title}
                  </Typography>
                  {item.snippet && (
                    <Typography
                      sx={{
                        fontSize: '0.75rem',
                        color: 'var(--game-text-muted)',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {item.snippet}
                    </Typography>
                  )}
                </Box>
              )
            })}
          </Box>
        ))}
      </Box>
    </GameDialog>
  )
}

export default GlobalSearchPalette
