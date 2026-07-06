import React from 'react'
import { Stack, styled, type StackProps } from '@mui/material'

/**
 * GameButtonSection Component
 *
 * A standardized wrapper for button groups that ensures consistent spacing
 * and layout across the application. Use this component to wrap GameButton
 * groups for proper section spacing.
 *
 * Features:
 * - Consistent top and bottom margins using theme spacing tokens
 * - Responsive layout: stacks vertically on mobile, horizontal on tablet+
 * - Configurable spacing between buttons
 * - Support for different section contexts (hero, form, card, inline)
 */

// =============================================================================
// TYPES
// =============================================================================

export type ButtonSectionContext = 'hero' | 'form' | 'card' | 'inline'

export interface GameButtonSectionProps extends Omit<StackProps, 'direction'> {
  /** The context determines spacing behavior */
  context?: ButtonSectionContext
  /** Override the default responsive direction */
  direction?: StackProps['direction']
  /** Center the buttons horizontally */
  centered?: boolean
  /** Allow buttons to wrap to next line */
  wrap?: boolean
  /** Children (typically GameButton components) */
  children: React.ReactNode
}

// =============================================================================
// SPACING CONFIG
// =============================================================================

/**
 * Spacing configuration for different contexts
 * All values use MUI's spacing scale (1 unit = 8px)
 */
const contextSpacing = {
  /** Hero sections - larger spacing for prominent CTAs */
  hero: {
    mt: 3,  // 24px top margin
    mb: 5,  // 40px bottom margin
    gap: 2, // 16px between buttons
  },
  /** Form sections - moderate spacing for form actions */
  form: {
    mt: 3,  // 24px top margin
    mb: 4,  // 32px bottom margin
    gap: 2, // 16px between buttons
  },
  /** Card sections - compact spacing for card actions */
  card: {
    mt: 2,  // 16px top margin
    mb: 0,  // No bottom margin (card handles this)
    gap: 1.5, // 12px between buttons
  },
  /** Inline sections - minimal spacing for inline button groups */
  inline: {
    mt: 0,  // No top margin
    mb: 0,  // No bottom margin
    gap: 1, // 8px between buttons
  },
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const StyledStack = styled(Stack, {
  shouldForwardProp: (prop) => !['$centered', '$wrap'].includes(prop as string),
})<{
  $centered?: boolean
  $wrap?: boolean
}>(({ $centered, $wrap }) => ({
  ...($centered && {
    justifyContent: 'center',
  }),
  ...($wrap && {
    flexWrap: 'wrap',
  }),
}))

// =============================================================================
// COMPONENT
// =============================================================================

export function GameButtonSection({
  context = 'form',
  direction,
  centered = false,
  wrap = false,
  children,
  sx,
  ...props
}: GameButtonSectionProps) {
  const spacing = contextSpacing[context]

  // Default responsive direction: column on mobile, row on tablet+
  const defaultDirection = { xs: 'column', sm: 'row' } as const
  const finalDirection = direction ?? defaultDirection

  return (
    <StyledStack
      direction={finalDirection}
      spacing={spacing.gap}
      $centered={centered}
      $wrap={wrap}
      useFlexGap={wrap}
      sx={{
        mt: spacing.mt,
        mb: spacing.mb,
        ...sx,
      }}
      {...props}
    >
      {children}
    </StyledStack>
  )
}

export default GameButtonSection
