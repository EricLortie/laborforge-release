import React, { forwardRef } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import {
  Box,
  Dialog,
  DialogProps as MuiDialogProps,
  IconButton,
  Typography,
  styled,
} from '@mui/material'
import { motion, AnimatePresence } from 'framer-motion'
import { shouldForwardTransientProp } from '../../utils/styled'

export type GameDialogVariant = 'default' | 'primary' | 'success' | 'danger' | 'warning' | 'info'
export type GameDialogSize = 'sm' | 'md' | 'lg' | 'xl' | 'fullscreen'

export interface GameDialogProps
  extends Omit<MuiDialogProps, 'children' | 'title'> {
  /** Header title */
  title?: React.ReactNode
  /** Description shown under the title */
  description?: React.ReactNode
  /** Footer node — typically a row of GameButtons */
  actions?: React.ReactNode
  /** Body content */
  children?: React.ReactNode
  /** Visual variant — colors the top accent border */
  variant?: GameDialogVariant
  /**
   * Size preset — the canonical control for the rendered frame width /
   * fullscreen. MUI's `maxWidth` and `fullScreen` are still accepted
   * (inherited) so `compat` drop-ins migrated verbatim from `<Dialog>`
   * typecheck, but `size`'s styled `.MuiDialog-paper` rule outranks them —
   * prefer `size` for new code.
   */
  size?: GameDialogSize
  /** Hide the close (X) button */
  hideClose?: boolean
  /** Override accent color (e.g. brand) */
  accentColor?: string
  /** Disable framer-motion enter/exit (e.g. for tests) */
  disableAnimations?: boolean
  /** Replace the default header completely */
  headerSlot?: React.ReactNode
  /** Suppress the backdrop blur (e.g. on low-power devices) */
  disableBackdropBlur?: boolean
  /**
   * MUI-compat mode. Render children verbatim (skip the built-in
   * header / Body / actions wrappers) so existing `<Dialog>` consumers
   * with `<DialogTitle>` / `<DialogContent>` / `<DialogActions>` children
   * can swap to `<GameDialog compat>` as a literal drop-in. Visual frame
   * (border, accent strip, blurred backdrop) still applies.
   */
  compat?: boolean

  // Agent accessibility props
  agentId?: string
  agentSection?: string
  agentContext?: Record<string, string>
}

const variantAccents: Record<GameDialogVariant, string> = {
  default: 'var(--game-primary, #00f0ff)',
  primary: 'var(--game-primary, #00f0ff)',
  success: 'var(--game-success, #00ff88)',
  danger: 'var(--game-danger, #ff3366)',
  warning: 'var(--game-warning, #ffaa00)',
  info: 'var(--game-info, #00aaff)',
}

const sizeMaxWidths: Record<Exclude<GameDialogSize, 'fullscreen'>, string> = {
  sm: '420px',
  md: '600px',
  lg: '840px',
  xl: '1080px',
}

interface StyledDialogProps {
  $accent: string
  $size: GameDialogSize
  $disableBackdropBlur: boolean
}

const StyledDialog = styled(Dialog, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledDialogProps>(({ $accent, $size, $disableBackdropBlur }) => ({
  '& .MuiBackdrop-root': {
    background: 'rgba(0, 0, 0, 0.6)',
    ...(!$disableBackdropBlur && {
      backdropFilter: 'blur(var(--game-blur-strong, 20px))',
      WebkitBackdropFilter: 'blur(var(--game-blur-strong, 20px))',
    }),
  },

  '& .MuiDialog-paper': {
    background: 'var(--game-surface-medium)',
    backgroundImage: 'none',
    color: 'var(--game-text-primary)',
    border: `1px solid ${$accent}`,
    borderRadius: 'var(--game-radius-lg)',
    boxShadow: `0 24px 64px rgba(0, 0, 0, 0.5), 0 0 32px ${$accent}30`,
    overflow: 'hidden',

    ...($size === 'fullscreen'
      ? {
          width: '100vw',
          height: '100vh',
          maxWidth: '100vw',
          maxHeight: '100vh',
          margin: 0,
          borderRadius: 0,
        }
      : {
          maxWidth: sizeMaxWidths[$size],
          width: '100%',
          margin: 16,
        }),

    // Accent strip across the top
    '&::before': {
      content: '""',
      position: 'absolute',
      top: 0,
      left: 0,
      right: 0,
      height: '2px',
      background: `linear-gradient(90deg, transparent 0%, ${$accent} 50%, transparent 100%)`,
      pointerEvents: 'none',
      zIndex: 1,
    },
  },
}))

const HeaderRoot = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})({
  display: 'flex',
  alignItems: 'flex-start',
  gap: '16px',
  padding: '20px 24px 12px',
  borderBottom: '1px solid var(--game-border-subtle)',
})

const HeaderText = styled(Box)({
  flex: 1,
  minWidth: 0,
})

const TitleText = styled(Typography)({
  fontFamily: 'var(--game-font-heading)',
  fontSize: '1.05rem',
  fontWeight: 700,
  color: 'var(--game-text-primary)',
  letterSpacing: '0.02em',
  margin: 0,
})

const DescriptionText = styled(Typography)({
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.85rem',
  color: 'var(--game-text-secondary)',
  marginTop: '4px',
  lineHeight: 1.5,
})

const CloseButton = styled(IconButton, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $accent: string }>(({ $accent }) => ({
  color: 'var(--game-text-muted)',
  padding: '4px',
  borderRadius: 'var(--game-radius-sm)',
  transition: 'color var(--game-transition-fast) ease, background var(--game-transition-fast) ease',
  '&:hover': {
    color: $accent,
    background: 'var(--game-surface-light)',
  },
}))

const Body = styled(Box)({
  padding: '20px 24px',
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.9rem',
  color: 'var(--game-text-secondary)',
  overflowY: 'auto',
  maxHeight: 'calc(85vh - 200px)',
})

const ActionsRow = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'flex-end',
  gap: '12px',
  padding: '12px 24px 16px',
  borderTop: '1px solid var(--game-border-subtle)',
  background: 'var(--game-surface-dark)',
})

const dialogMotionVariants = {
  initial: { opacity: 0, scale: 0.94, y: 12 },
  animate: { opacity: 1, scale: 1, y: 0 },
  exit: { opacity: 0, scale: 0.94, y: 12 },
}

/**
 * GameDialog — themed modal dialog.
 *
 * The platform's standard surface for prompts, confirmations, custom-field
 * forms, and any flow that should pause the underlying view. Pass `actions`
 * for a footer row of buttons; pass `headerSlot` to replace the default
 * title/description block entirely.
 *
 * For agent-driven UI: emit `agentId` + `agentSection` to make the dialog
 * targetable by automation, and prefer `variant` over custom colors so that
 * ecosystem brand overrides flow through.
 */
export const GameDialog = forwardRef<HTMLDivElement, GameDialogProps>(
  function GameDialog(
    {
      title,
      description,
      actions,
      children,
      variant = 'default',
      size = 'md',
      hideClose = false,
      accentColor,
      disableAnimations = false,
      disableBackdropBlur = false,
      headerSlot,
      compat = false,
      onClose,
      open,
      agentId,
      agentSection,
      agentContext,
      ...props
    },
    ref,
  ) {
    const accent = accentColor || variantAccents[variant]

    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'dialog',
      'data-variant': variant,
      'data-size': size,
      ...(agentId && { 'data-agent-id': agentId }),
      ...(agentSection && { 'data-agent-section': agentSection }),
      ...Object.fromEntries(
        Object.entries(agentContext || {}).map(([k, v]) => [
          `data-agent-${k}`,
          v,
        ]),
      ),
    }

    const handleClose: MuiDialogProps['onClose'] = (event, reason) => {
      onClose?.(event, reason)
    }

    const renderHeader = () => {
      if (headerSlot) return headerSlot
      if (!title && !description && hideClose) return null
      return (
        <HeaderRoot>
          <HeaderText>
            {title && (
              <TitleText component="h2" id={agentId ? `${agentId}-title` : undefined}>
                {title}
              </TitleText>
            )}
            {description && <DescriptionText>{description}</DescriptionText>}
          </HeaderText>
          {!hideClose && (
            <CloseButton
              aria-label="Close"
              size="small"
              $accent={accent}
              onClick={(e) => handleClose?.(e, 'escapeKeyDown')}
              data-game-component="dialog-close"
            >
              <CloseIcon fontSize="small" />
            </CloseButton>
          )}
        </HeaderRoot>
      )
    }

    const motionProps = disableAnimations
      ? {}
      : {
          component: motion.div,
          variants: dialogMotionVariants,
          initial: 'initial',
          animate: 'animate',
          exit: 'exit',
          transition: { duration: 0.18, ease: [0.4, 0, 0.2, 1] },
        }

    return (
      <AnimatePresence mode="wait">
        {open && (
          <StyledDialog
            ref={ref}
            $accent={accent}
            $size={size}
            $disableBackdropBlur={disableBackdropBlur}
            open={open}
            onClose={handleClose}
            fullScreen={size === 'fullscreen'}
            aria-labelledby={agentId ? `${agentId}-title` : undefined}
            PaperProps={{
              ...motionProps,
              ...agentDataAttrs,
            }}
            {...props}
          >
            {compat ? (
              children
            ) : (
              <>
                {renderHeader()}
                <Body>{children}</Body>
                {actions && <ActionsRow>{actions}</ActionsRow>}
              </>
            )}
          </StyledDialog>
        )}
      </AnimatePresence>
    )
  },
)

export default GameDialog
