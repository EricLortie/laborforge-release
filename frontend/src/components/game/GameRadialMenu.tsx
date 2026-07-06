import React, {
  useCallback,
  useEffect,
  useRef,
  useState
} from 'react'
import {
  Backdrop,
  Box,
  IconButton,
  Paper,
  Portal,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { GameTooltip } from './GameTooltip'

/**
 * GameRadialMenu
 *
 * A scalable, GameTheme-native radial/wheel menu: a controlled flyout that
 * spins its options out in a circular arc around an anchor element. Colors are
 * driven entirely by `--game-*` tokens (with hex fallbacks) so it inherits the
 * active preset and any per-ecosystem brand override automatically.
 *
 * Promoted from the original `components/layout/RadialMenu` (which now re-exports
 * this) so it can serve as a first-class primitive — e.g. the chat composer's
 * "spin-out" command surface.
 *
 * Features:
 * - Staggered spin-out animation, responsive arc (fans up-and-right on mobile)
 * - Nested sub-menus via `subOptions`
 * - `labelMode="always"` renders persistent labels for touch (no hover needed)
 * - Escape / backdrop dismissal, viewport clamping
 */

export type GameRadialMenuLabelMode = 'tooltip' | 'always'

export interface RadialMenuOption {
  id: string
  icon: React.ReactNode
  label: string
  description?: string
  /** Per-bubble background. Pass a `--game-*` var; defaults to the primary token. */
  color?: string
  /** When true, option is visible but not clickable (feature gating / coming soon). */
  disabled?: boolean
  /** Optional badge label (e.g., "Coming Soon"). Displayed in the tooltip. */
  badge?: string
  onClick: () => void
  /** Optional nested options. If present, clicking opens a second-level wheel. */
  subOptions?: RadialMenuOption[]
}

export interface RadialMenuProps {
  /** Options to display in the radial menu */
  options: RadialMenuOption[]
  /** Whether the menu is open */
  open: boolean
  /** Callback when the menu should close */
  onClose: () => void
  /** Anchor element the wheel positions itself around */
  anchorEl: HTMLElement | null
  /** Radius of the menu circle in pixels */
  radius?: number
  /** Size of each option bubble in pixels */
  optionSize?: number
  /** Animation duration in ms */
  animationDuration?: number
  /**
   * How option labels are shown. `tooltip` (default) reveals them on hover;
   * `always` renders a persistent label beneath each bubble for touch surfaces.
   */
  labelMode?: GameRadialMenuLabelMode
}

type MenuAnchor = { top: number; left: number }
type MenuLevel = { options: RadialMenuOption[]; anchor: MenuAnchor }

const ON_PRIMARY = 'var(--game-surface-dark, #0a1929)'
const PRIMARY = 'var(--game-primary, #00f0ff)'

/**
 * GameRadialMenu - displays options in a circular flyout pattern.
 */
export const GameRadialMenu: React.FC<RadialMenuProps> = ({
  options,
  open,
  onClose,
  anchorEl,
  radius = 120,
  optionSize = 56,
  animationDuration = 300,
  labelMode = 'tooltip',
}) => {
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('md'))
  const [rootAnchor, setRootAnchor] = useState<MenuAnchor>({ top: 0, left: 0 })
  const [levelStack, setLevelStack] = useState<MenuLevel[]>([])
  const menuRef = useRef<HTMLDivElement>(null)
  const activeLevel = levelStack.length > 0 ? levelStack[levelStack.length - 1] : { options, anchor: rootAnchor }
  const activeOptions = activeLevel.options

  const tooltipZIndex = theme.zIndex.tooltip + 300

  const clampAnchor = useCallback((pos: MenuAnchor): MenuAnchor => {
    // Keep the wheel away from edges so options and tooltips stay visible.
    const margin = 16
    const reach = radius + optionSize / 2 + 24
    const minLeft = reach + margin
    const maxLeft = window.innerWidth - reach - margin
    const minTop = reach + margin
    const maxTop = window.innerHeight - reach - margin

    return {
      left: Math.min(maxLeft, Math.max(minLeft, pos.left)),
      top: Math.min(maxTop, Math.max(minTop, pos.top)),
    }
  }, [radius, optionSize])

  // Calculate anchor position when opened
  useEffect(() => {
    if (anchorEl && open) {
      const rect = anchorEl.getBoundingClientRect()
      const base = { top: rect.top + rect.height / 2, left: rect.left + rect.width / 2 }
      const clamped = clampAnchor(base)
      setRootAnchor(clamped)
      setLevelStack([{ options, anchor: clamped }])
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [anchorEl, open, clampAnchor])

  // Keep root-level options fresh if the caller updates them while open.
  useEffect(() => {
    if (!open) return
    setLevelStack(prev => {
      if (prev.length === 0) return prev
      if (prev.length === 1) return [{ ...prev[0], options }]
      return prev
    })
  }, [options, open])

  // Reset stack on close
  useEffect(() => {
    if (!open) {
      setLevelStack([])
    }
  }, [open])

  // Close on escape (pop a sub-level first)
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && open) {
        if (levelStack.length > 1) {
          setLevelStack(prev => prev.slice(0, -1))
          return
        }
        onClose()
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [open, onClose, levelStack.length])

  // Position each option along an arc (supports any count).
  const getOptionPosition = (index: number) => {
    const count = Math.max(1, activeOptions.length)
    // Mobile: fan up-and-right. Desktop: fan right. Biased away from the left
    // edge because the anchor often sits in a bottom-left corner.
    const startDeg = isMobile ? -90 : -20
    const endDeg = isMobile ? -10 : 65
    const t = count === 1 ? 0.5 : index / (count - 1)
    const deg = startDeg + (endDeg - startDeg) * t
    const angle = deg * (Math.PI / 180)
    return {
      x: Math.cos(angle) * radius,
      y: Math.sin(angle) * radius,
    }
  }

  const handleOptionClick = (option: RadialMenuOption, position: { x: number; y: number }) => {
    if (option.disabled) return
    if (option.subOptions && option.subOptions.length > 0) {
      const nextAnchor = clampAnchor({
        top: activeLevel.anchor.top + position.y,
        left: activeLevel.anchor.left + position.x,
      })
      setLevelStack(prev => [...prev, { options: option.subOptions!, anchor: nextAnchor }])
      return
    }
    option.onClick()
    setLevelStack([])
    onClose()
  }

  if (!open || !anchorEl) return null

  return (
    <Portal>
      <Backdrop
        open={open}
        onClick={() => {
          setLevelStack([])
          onClose()
        }}
        sx={{
          zIndex: theme.zIndex.tooltip + 100,
          bgcolor: 'rgba(0, 0, 0, 0.5)',
        }}
      />

      <Box
        ref={menuRef}
        data-game-component="radial-menu"
        sx={{
          position: 'fixed',
          top: activeLevel.anchor.top,
          left: activeLevel.anchor.left,
          zIndex: theme.zIndex.tooltip + 101,
          pointerEvents: 'none',
          transform: 'translate(-50%, -50%)',
        }}
      >
        {/* Center hub / back affordance */}
        <Box
          sx={{
            position: 'absolute',
            top: '50%',
            left: '50%',
            transform: 'translate(-50%, -50%)',
            width: levelStack.length > 1 ? 44 : 8,
            height: levelStack.length > 1 ? 44 : 8,
            borderRadius: '50%',
            bgcolor: levelStack.length > 1
              ? 'var(--game-surface-dark, rgba(10, 25, 41, 0.95))'
              : PRIMARY,
            border: levelStack.length > 1 ? '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.15))' : 'none',
            opacity: open ? 0.85 : 0,
            transition: `opacity ${animationDuration}ms`,
            display: levelStack.length > 1 ? 'flex' : 'block',
            alignItems: levelStack.length > 1 ? 'center' : undefined,
            justifyContent: levelStack.length > 1 ? 'center' : undefined,
            pointerEvents: levelStack.length > 1 ? 'auto' : 'none',
            cursor: levelStack.length > 1 ? 'pointer' : 'default',
          }}
          onClick={() => {
            if (levelStack.length > 1) {
              setLevelStack(prev => prev.slice(0, -1))
            }
          }}
        />
        {levelStack.length > 1 && (
          <Typography
            variant="caption"
            sx={{
              position: 'absolute',
              top: '50%',
              left: '50%',
              transform: 'translate(-50%, -50%)',
              pointerEvents: 'none',
              color: 'var(--game-text-primary, #ffffff)',
              fontFamily: 'var(--game-font-body)',
              opacity: open ? 0.9 : 0,
              transition: `opacity ${animationDuration}ms`,
              userSelect: 'none',
            }}
          >
            Back
          </Typography>
        )}

        {activeOptions.map((option, index) => {
          const position = getOptionPosition(index)
          const delay = index * 30
          const labelKey = (option.label || '')
            .toLowerCase()
            .replace(/[^a-z0-9]+/g, '-')
            .replace(/(^-|-$)/g, '')

          return (
            <React.Fragment key={option.id}>
              <GameTooltip
                PopperProps={{ sx: { zIndex: tooltipZIndex } as any }}
                title={
                  <Box>
                    <Typography variant="body2" fontWeight={600}>
                      {option.label}
                    </Typography>
                    {option.badge && (
                      <Typography variant="caption" color="inherit" sx={{ display: 'block', opacity: 0.9 }}>
                        {option.badge}
                      </Typography>
                    )}
                    {option.description && (
                      <Typography variant="caption" color="inherit">
                        {option.description}
                      </Typography>
                    )}
                  </Box>
                }
                placement="top"
                arrow
              >
                <Paper
                  elevation={4}
                  sx={{
                    position: 'absolute',
                    top: '50%',
                    left: '50%',
                    width: optionSize,
                    height: optionSize,
                    borderRadius: '50%',
                    pointerEvents: 'auto',
                    background: 'transparent',
                    zIndex: theme.zIndex.tooltip + 102,
                    transform: open
                      ? `translate(calc(-50% + ${position.x}px), calc(-50% + ${position.y}px)) scale(1)`
                      : 'translate(-50%, -50%) scale(0)',
                    opacity: open ? 1 : 0,
                    transition: theme.transitions.create(['transform', 'opacity'], {
                      duration: animationDuration,
                      delay: open ? delay : 0,
                      easing: theme.transitions.easing.easeOut,
                    }),
                  }}
                >
                  <IconButton
                    onClick={() => handleOptionClick(option, position)}
                    aria-label={option.label}
                    data-testid={`radial-option-${option.id}`}
                    data-testid-label={labelKey}
                    sx={{
                      width: '100%',
                      height: '100%',
                      borderRadius: '50%',
                      bgcolor: option.color || PRIMARY,
                      color: ON_PRIMARY,
                      border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.15))',
                      boxShadow: '0 0 16px var(--game-primary-glow, rgba(0, 240, 255, 0.25))',
                      ...(option.disabled && {
                        opacity: 0.55,
                        cursor: 'not-allowed',
                        pointerEvents: 'none',
                      }),
                      '&:hover': {
                        bgcolor: option.color || PRIMARY,
                        filter: 'brightness(1.12)',
                        transform: 'scale(1.1)',
                      },
                      transition: theme.transitions.create(['transform', 'filter'], {
                        duration: 200,
                      }),
                    }}
                  >
                    {option.icon}
                  </IconButton>
                </Paper>
              </GameTooltip>

              {labelMode === 'always' && (
                <Box
                  aria-hidden
                  sx={{
                    position: 'absolute',
                    top: '50%',
                    left: '50%',
                    pointerEvents: 'none',
                    zIndex: theme.zIndex.tooltip + 102,
                    transform: open
                      ? `translate(calc(-50% + ${position.x}px), calc(-50% + ${position.y + optionSize / 2 + 12}px))`
                      : 'translate(-50%, -50%) scale(0)',
                    opacity: open ? (option.disabled ? 0.6 : 1) : 0,
                    transition: theme.transitions.create(['transform', 'opacity'], {
                      duration: animationDuration,
                      delay: open ? delay : 0,
                    }),
                    whiteSpace: 'nowrap',
                    fontFamily: 'var(--game-font-body)',
                    fontSize: '0.7rem',
                    color: 'var(--game-text-primary, #ffffff)',
                    background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.95))',
                    border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.15))',
                    borderRadius: '8px',
                    padding: '2px 8px',
                  }}
                >
                  {option.label}
                </Box>
              )}
            </React.Fragment>
          )
        })}
      </Box>
    </Portal>
  )
}

export default GameRadialMenu
