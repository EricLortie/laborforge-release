import React, { forwardRef } from 'react'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import {
  Accordion,
  AccordionDetails,
  AccordionProps as MuiAccordionProps,
  AccordionSummary,
  Box,
  Typography,
  styled,
} from '@mui/material'
import { shouldForwardTransientProp } from '../../utils/styled'

export type GameAccordionVariant = 'default' | 'transparent' | 'panel'
export type GameAccordionSize = 'sm' | 'md' | 'lg'

export interface GameAccordionProps
  extends Omit<MuiAccordionProps, 'variant' | 'children'> {
  /** Visual variant — `panel` adds a stronger border for grouping */
  variant?: GameAccordionVariant
  size?: GameAccordionSize
  /** Header label (use `headerSlot` for richer content) */
  label?: React.ReactNode
  /** Optional element rendered to the right of the header label */
  headerSlot?: React.ReactNode
  /** Body content */
  children: React.ReactNode
  /** Custom expand/collapse icon */
  expandIcon?: React.ReactNode
  /** Override accent (e.g. brand color) */
  accentColor?: string
  /** Disable the on-hover accent shift */
  disableHoverAccent?: boolean
  /**
   * MUI-compat mode. Render children verbatim instead of wrapping them
   * in StyledSummary/StyledDetails. Use this when migrating raw
   * `<Accordion><AccordionSummary>...</AccordionSummary><AccordionDetails>...</AccordionDetails></Accordion>`
   * to GameAccordion as a drop-in — the surface (border, radius, hover
   * accent) still applies.
   */
  compat?: boolean

  // Agent accessibility props
  agentId?: string
  agentSection?: string
  agentContext?: Record<string, string>
}

const sizeConfig = {
  sm: { headerPadding: '6px 12px', bodyPadding: '8px 12px 12px', fontSize: '0.8rem' },
  md: { headerPadding: '10px 16px', bodyPadding: '12px 16px 16px', fontSize: '0.875rem' },
  lg: { headerPadding: '14px 20px', bodyPadding: '16px 20px 20px', fontSize: '0.95rem' },
}

interface StyledAccordionProps {
  $variant: GameAccordionVariant
  $accent: string
}

const StyledAccordion = styled(Accordion, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledAccordionProps>(({ $variant, $accent }) => {
  const variantStyle = (() => {
    if ($variant === 'transparent') {
      return {
        background: 'transparent',
        border: 'none',
      }
    }
    if ($variant === 'panel') {
      return {
        background: 'var(--game-surface-medium)',
        border: `1px solid ${$accent}`,
      }
    }
    return {
      background: 'var(--game-surface-medium)',
      border: '1px solid var(--game-border-subtle)',
    }
  })()

  return {
    ...variantStyle,
    borderRadius: 'var(--game-radius-md)',
    boxShadow: 'none',
    transition: 'border-color var(--game-transition-fast) ease',
    overflow: 'hidden',

    '&::before': { display: 'none' },

    '&.Mui-expanded': {
      margin: 0,
      borderColor: $accent,
    },

    '&:not(:last-child)': {
      marginBottom: '8px',
    },
  }
})

interface StyledSummaryProps {
  $size: GameAccordionSize
  $accent: string
  $disableHoverAccent: boolean
}

const StyledSummary = styled(AccordionSummary, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledSummaryProps>(({ $size, $accent, $disableHoverAccent }) => {
  const sz = sizeConfig[$size]
  return {
    minHeight: 'auto !important',
    padding: sz.headerPadding,
    fontFamily: 'var(--game-font-heading)',
    fontSize: sz.fontSize,
    fontWeight: 600,
    color: 'var(--game-text-primary)',
    transition: 'color var(--game-transition-fast) ease',

    '& .MuiAccordionSummary-content': {
      margin: 0,
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'space-between',
      gap: '12px',
      '&.Mui-expanded': { margin: 0 },
    },

    '& .MuiAccordionSummary-expandIconWrapper': {
      color: 'var(--game-text-muted)',
      transition:
        'color var(--game-transition-fast) ease, transform var(--game-transition-fast) ease',
      '&.Mui-expanded': {
        color: $accent,
      },
    },

    ...(!$disableHoverAccent && {
      '&:hover': {
        color: $accent,
        '& .MuiAccordionSummary-expandIconWrapper': {
          color: $accent,
        },
      },
    }),

    // Keyboard focus outline. MUI strips its native outline; restore an
    // accent-colored 2px ring + soft glow so keyboard users can see
    // which summary is focused when tabbing through a stack of
    // accordions.
    '&:focus-visible': {
      outline: `2px solid ${$accent}`,
      outlineOffset: '-2px',
      boxShadow: `0 0 12px color-mix(in srgb, ${$accent} 40%, transparent)`,
    },
  }
})

const StyledDetails = styled(AccordionDetails, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameAccordionSize }>(({ $size }) => ({
  padding: sizeConfig[$size].bodyPadding,
  borderTop: '1px solid var(--game-border-subtle)',
  fontFamily: 'var(--game-font-body)',
  fontSize: sizeConfig[$size].fontSize,
  color: 'var(--game-text-secondary)',
}))

/**
 * GameAccordion — themed collapsible section.
 *
 * Wraps MUI Accordion with the GameTheme tokens. The header glows the
 * accent color on hover/expand, and the body is separated by a subtle
 * border. For ungrouped collapsibles use `variant="transparent"`.
 */
export const GameAccordion = forwardRef<HTMLDivElement, GameAccordionProps>(
  function GameAccordion(
    {
      variant = 'default',
      size = 'md',
      label,
      headerSlot,
      children,
      expandIcon = <ExpandMoreIcon />,
      accentColor,
      disableHoverAccent = false,
      compat = false,
      agentId,
      agentSection,
      agentContext,
      ...props
    },
    ref,
  ) {
    const accent = accentColor || 'var(--game-primary, #00f0ff)'

    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'accordion',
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

    return (
      <StyledAccordion
        ref={ref}
        $variant={variant}
        $accent={accent}
        disableGutters
        {...agentDataAttrs}
        {...props}
      >
        {compat ? (
          children
        ) : (
          <>
            <StyledSummary
              $size={size}
              $accent={accent}
              $disableHoverAccent={disableHoverAccent}
              expandIcon={expandIcon}
            >
              {typeof label === 'string' ? (
                <Typography
                  component="span"
                  sx={{
                    fontFamily: 'inherit',
                    fontSize: 'inherit',
                    fontWeight: 'inherit',
                    color: 'inherit',
                  }}
                >
                  {label}
                </Typography>
              ) : (
                <Box sx={{ flex: 1, minWidth: 0 }}>{label}</Box>
              )}
              {headerSlot && (
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  {headerSlot}
                </Box>
              )}
            </StyledSummary>
            <StyledDetails $size={size}>{children}</StyledDetails>
          </>
        )}
      </StyledAccordion>
    )
  },
)

export default GameAccordion
