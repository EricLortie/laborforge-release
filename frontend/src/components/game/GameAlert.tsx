import React, { forwardRef, useState } from 'react'
import SuccessIcon from '@mui/icons-material/CheckCircle'
import CloseIcon from '@mui/icons-material/Close'
import ErrorIcon from '@mui/icons-material/Error'
import InfoIcon from '@mui/icons-material/Info'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Box,
  Collapse,
  IconButton,
  Typography,
  styled,
  type SxProps,
  type Theme
} from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * GameAlert Component
 *
 * A video game-styled alert/notification component.
 * Features glow effects, animations, and severity-based coloring.
 */



// =============================================================================
// TYPES
// =============================================================================

export type GameAlertSeverity = 'success' | 'error' | 'warning' | 'info'
export type GameAlertVariant = 'filled' | 'outlined' | 'standard'

export interface GameAlertProps extends React.AriaAttributes {
  /** Alert severity */
  severity?: GameAlertSeverity
  /** Visual variant */
  variant?: GameAlertVariant
  /** Alert title */
  title?: string
  /** Alert message */
  children?: React.ReactNode
  /** Custom icon */
  icon?: React.ReactNode
  /** Hide the icon */
  hideIcon?: boolean
  /** Show close button */
  dismissible?: boolean
  /** Close handler */
  onClose?: () => void
  /** Action buttons */
  action?: React.ReactNode
  /** Additional className */
  className?: string
  /** MUI sx prop for additional styling */
  sx?: SxProps<Theme>
  /**
   * ARIA role for the alert's live region. Defaults to `alert` (assertive —
   * interrupts the screen reader). Pass `status` for a polite live region,
   * e.g. a non-urgent degradation banner that should not interrupt. Any
   * `aria-*` attributes (e.g. `aria-live`) are forwarded to the root.
   */
  role?: React.AriaRole

  // Agent accessibility props
  agentId?: string
}

// =============================================================================
// SEVERITY CONFIG
// =============================================================================

// Severity configuration using CSS variables for theme consistency
const severityConfig = {
  success: {
    colorVar: '--game-success',
    glowVar: '--game-success-glow',
    icon: SuccessIcon,
  },
  error: {
    colorVar: '--game-danger',
    glowVar: '--game-danger-glow',
    icon: ErrorIcon,
  },
  warning: {
    colorVar: '--game-warning',
    glowVar: '--game-warning-glow',
    icon: WarningIcon,
  },
  info: {
    colorVar: '--game-info',
    glowVar: '--game-info-glow',
    icon: InfoIcon,
  },
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

interface StyledAlertProps {
  $severity: GameAlertSeverity
  $variant: GameAlertVariant
}

const StyledAlert = styled(motion.div, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledAlertProps>(({ $severity, $variant }) => {
  const config = severityConfig[$severity]
  const colorVar = `var(${config.colorVar})`
  const glowVar = `var(${config.glowVar})`

  const getBackground = () => {
    switch ($variant) {
      case 'filled':
        return glowVar // Uses the glow (which has alpha) as background
      case 'outlined':
        return 'transparent'
      default:
        return glowVar
    }
  }

  const getBorder = () => {
    switch ($variant) {
      case 'filled':
      case 'standard':
        return `1px solid ${glowVar}`
      case 'outlined':
        return `1px solid ${colorVar}`
      default:
        return `1px solid ${glowVar}`
    }
  }

  return {
    display: 'flex',
    alignItems: 'flex-start',
    gap: 'var(--game-space-md)',
    padding: 'var(--game-space-md) var(--game-space-lg)',
    borderRadius: 'var(--game-radius-md)',
    background: getBackground(),
    border: getBorder(),
    backdropFilter: 'blur(var(--game-blur-subtle))',
    WebkitBackdropFilter: 'blur(var(--game-blur-subtle))',
    boxShadow: '0 4px 12px rgba(0, 0, 0, 0.2)',
    position: 'relative',
    overflow: 'hidden',

    '&::before': {
      content: '""',
      position: 'absolute',
      left: 0,
      top: 0,
      bottom: 0,
      width: '3px',
      background: colorVar,
      boxShadow: `0 0 10px ${colorVar}`,
    },
  }
})

const IconWrapper = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $severity: GameAlertSeverity }>(({ $severity }) => {
  const config = severityConfig[$severity]
  const colorVar = `var(${config.colorVar})`
  return {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    color: colorVar,
    flexShrink: 0,

    '& svg': {
      fontSize: '22px',
      filter: `drop-shadow(0 0 4px ${colorVar})`,
    },
  }
})

const ContentWrapper = styled(Box)({
  flex: 1,
  minWidth: 0,
})

// Force component="div" so callers can safely pass <Typography> (which
// renders as <p>) as children without triggering React's
// "<p> cannot appear as a descendant of <p>" DOM-nesting warning.
// Using a functional wrapper with `component` placed AFTER the spread so
// it can't be accidentally overridden by props passed in via styled().
const TypographyDiv = React.forwardRef<HTMLDivElement, React.ComponentProps<typeof Typography>>(
  ({ component: _ignoredComponent, ...rest }: any, ref) => (
    <Typography ref={ref as any} {...rest} component="div" />
  )
)
TypographyDiv.displayName = 'TypographyDiv'

const TitleText = styled(TypographyDiv, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $severity: GameAlertSeverity }>(({ $severity }) => {
  const config = severityConfig[$severity]
  return {
    fontFamily: 'var(--game-font-heading)',
    fontWeight: 600,
    fontSize: '0.95rem',
    color: `var(${config.colorVar})`,
    marginBottom: 'var(--game-space-xs)',
    letterSpacing: '0.02em',
  }
})

const MessageText = styled(TypographyDiv)({
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.875rem',
  color: 'var(--game-text-secondary)',
  lineHeight: 1.5,
})

const ActionWrapper = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: 'var(--game-space-sm)',
  marginLeft: 'auto',
  flexShrink: 0,
})

const CloseButton = styled(IconButton, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $severity: GameAlertSeverity }>(({ $severity }) => {
  const config = severityConfig[$severity]
  const colorVar = `var(${config.colorVar})`
  const glowVar = `var(${config.glowVar})`
  return {
    padding: 'var(--game-space-xs)',
    color: 'var(--game-text-muted)',
    transition: 'all var(--game-transition-fast) ease',

    '&:hover': {
      color: colorVar,
      backgroundColor: glowVar,
    },

    '& svg': {
      fontSize: '18px',
    },
  }
})

// =============================================================================
// ANIMATION VARIANTS
// =============================================================================

const alertVariants = {
  initial: {
    opacity: 0,
    y: -10,
    scale: 0.98,
  },
  animate: {
    opacity: 1,
    y: 0,
    scale: 1,
    transition: {
      duration: 0.2,
      ease: 'easeOut',
    },
  },
  exit: {
    opacity: 0,
    y: -10,
    scale: 0.98,
    transition: {
      duration: 0.15,
      ease: 'easeIn',
    },
  },
}

// =============================================================================
// COMPONENT
// =============================================================================

export const GameAlert = forwardRef<HTMLDivElement, GameAlertProps>(
  function GameAlert(
    {
      severity = 'info',
      variant = 'standard',
      title,
      children,
      icon,
      hideIcon = false,
      dismissible = false,
      onClose,
      action,
      className,
      sx,
      agentId,
      role = 'alert',
      ...aria
    },
    ref
  ) {
    const [visible, setVisible] = useState(true)

    const handleClose = () => {
      setVisible(false)
      onClose?.()
    }

    const config = severityConfig[severity]
    const IconComponent = config.icon

    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'alert',
      'data-severity': severity,
      'data-variant': variant,
      ...(agentId && { 'data-agent-id': agentId }),
    }

    return (
      <Box sx={sx}>
        <AnimatePresence>
          {visible && (
            <StyledAlert
              ref={ref}
              $severity={severity}
              $variant={variant}
              className={className}
              role={role}
              variants={alertVariants}
              initial="initial"
              animate="animate"
              exit="exit"
              {...aria}
              {...agentDataAttrs}
            >
              {!hideIcon && (
                <IconWrapper $severity={severity}>
                  {icon || <IconComponent />}
                </IconWrapper>
              )}

              <ContentWrapper>
                {title && (
                  <TitleText $severity={severity}>
                    {title}
                  </TitleText>
                )}
                {children && (
                  <MessageText>
                    {children}
                  </MessageText>
                )}
              </ContentWrapper>

              <ActionWrapper>
                {action}
                {dismissible && (
                  <CloseButton
                    $severity={severity}
                    onClick={handleClose}
                    size="small"
                    aria-label="Close alert"
                  >
                    <CloseIcon />
                  </CloseButton>
                )}
              </ActionWrapper>
            </StyledAlert>
          )}
        </AnimatePresence>
      </Box>
    )
  }
)

export default GameAlert
