
/**
 * Game Components Index
 *
 * Video game-styled UI components for the LaborForge frontend.
 * All components include agent accessibility data attributes for programmatic control.
 *
 * Agent Data Attributes:
 * - data-game-component: Component type (card, button, panel, tab)
 * - data-agent-id: Unique identifier for targeting
 * - data-agent-name/action/section: Human-readable labels
 * - data-variant, data-size, data-state: Current component state
 * - data-interactive, data-selected, data-disabled, etc.: Boolean states
 */

// =============================================================================
// CORE CONTAINERS
// =============================================================================

export { GameCard } from './GameCard'
export type {
  GameCardProps,
  GameCardVariant,
  GameCardSize,
  GlowIntensity,
} from './GameCard'

export { GamePanel } from './GamePanel'
export type {
  GamePanelProps,
  GamePanelVariant,
  GamePanelTab,
} from './GamePanel'

// =============================================================================
// INTERACTIVE ELEMENTS
// =============================================================================

export { GameButton } from './GameButton'
export type {
  GameButtonProps,
  GameButtonVariant,
  GameButtonSize,
} from './GameButton'

export { GameButtonSection } from './GameButtonSection'
export type {
  GameButtonSectionProps,
  ButtonSectionContext,
} from './GameButtonSection'

export { GameElapsedCounter } from './GameElapsedCounter'
export type { GameElapsedCounterProps } from './GameElapsedCounter'

// =============================================================================
// FORM CONTROLS
// =============================================================================

export { GameTextField } from './GameTextField'
export type {
  GameTextFieldProps,
  GameTextFieldVariant,
  GameTextFieldSize,
} from './GameTextField'

export { GameSelect, gameSelectMenuProps } from './GameSelect'
export type {
  GameSelectProps,
  GameSelectOption,
  GameSelectSize,
} from './GameSelect'

export { GameSwitch } from './GameSwitch'
export type {
  GameSwitchProps,
  GameSwitchSize,
} from './GameSwitch'

export { GameTextArea } from './GameTextArea'
export type {
  GameTextAreaProps,
  GameTextAreaSize,
} from './GameTextArea'

export { GameSearchFilterPanel } from './GameSearchFilterPanel'
export type {
  GameSearchFilterPanelProps,
  GameFilterConfig,
  GameToggleConfig,
} from './GameSearchFilterPanel'

export { GameDateRangeFilter } from './GameDateRangeFilter'
export type { GameDateRangeFilterProps } from './GameDateRangeFilter'

export { GamePaginationControls } from './GamePaginationControls'
export type {
  GamePaginationControlsProps,
  PaginationSize,
  PaginationVariant,
} from './GamePaginationControls'

export { GameResultsCount } from './GameResultsCount'
export type { GameResultsCountProps } from './GameResultsCount'

// =============================================================================
// DATA DISPLAY
// =============================================================================

export { GameMetricCard } from './GameMetricCard'
export type {
  GameMetricCardProps,
  GameMetricSize,
  GameMetricTrend,
} from './GameMetricCard'

export { GameAlert } from './GameAlert'
export type {
  GameAlertProps,
  GameAlertSeverity,
  GameAlertVariant,
} from './GameAlert'

export { GameNotice } from './GameNotice'
export type {
  GameNoticeProps,
  GameNoticeSeverity,
  GameNoticeMode,
} from './GameNotice'

export { GameLearnMoreLink } from './GameLearnMoreLink'
export type {
  GameLearnMoreLinkProps,
  GameLearnMoreLinkSize,
} from './GameLearnMoreLink'

export { GamePrimaryActionCard } from './GamePrimaryActionCard'
export type {
  GamePrimaryActionCardProps,
  GamePrimaryActionCardDegraded,
  GamePrimaryActionCardLiveSession,
} from './GamePrimaryActionCard'

export { GamePrimaryAgentCTA } from './GamePrimaryAgentCTA'
export type {
  GamePrimaryAgentCTAProps,
  GamePrimaryAgentCTAAgent,
  GamePrimaryAgentCTAVoiceConfig,
  GamePrimaryAgentCTATextConfig,
} from './GamePrimaryAgentCTA'

export { GameChartCard, getGameChartOptions, getGameChartColors } from './GameChartCard'
export type {
  GameChartCardProps,
  GameChartSize,
} from './GameChartCard'

export { GameSparkline } from './GameSparkline'
export type {
  GameSparklineProps,
  GameSparklineSize,
} from './GameSparkline'

export { GameStatsGrid } from './GameStatsGrid'
export type {
  GameStatsGridProps,
  GameStatsGridDensity,
} from './GameStatsGrid'

export { GameLeaderboardCard } from './GameLeaderboardCard'
export type {
  GameLeaderboardCardProps,
  GameLeaderboardItem,
  GameLeaderboardSize,
} from './GameLeaderboardCard'

export { GameProgressBar } from './GameProgressBar'
export type {
  GameProgressBarProps,
  GameProgressSize,
  GameProgressVariant,
} from './GameProgressBar'

export { GameCheckbox } from './GameCheckbox'
export type {
  GameCheckboxProps,
  GameCheckboxSize,
} from './GameCheckbox'

export { GameBadge } from './GameBadge'
export type {
  GameBadgeProps,
  GameBadgeSize,
  GameBadgeVariant,
  GameBadgeSeverity,
} from './GameBadge'

export { GameTabs, GameTabPanel } from './GameTabs'
export type {
  GameTabsProps,
  GameTabPanelProps,
  GameTabsSize,
  GameTabsVariant,
  GameTab,
} from './GameTabs'

export { GameDiscoverHeader } from './GameDiscoverHeader'
export type {
  GameDiscoverHeaderProps,
  GameDiscoverHeaderTab,
  GameDiscoverHeaderSize,
} from './GameDiscoverHeader'

export { GameEntityAge } from './GameEntityAge'
export type { GameEntityAgeProps } from './GameEntityAge'

export { GameDataTable } from './GameDataTable'
export type {
  GameDataTableProps,
  GameTableColumn,
  GameTableSize,
  SortDirection,
} from './GameDataTable'

export { GameOptimizedImage } from './GameOptimizedImage'
export type { GameOptimizedImageProps } from './GameOptimizedImage'

export { GameChip } from './GameChip'
export type {
  GameChipProps,
  GameChipColor,
  GameChipVariant,
  GameChipSize,
} from './GameChip'

// =============================================================================
// LIFECYCLE / HEALTH PRIMITIVES (Phase 6.6)
// =============================================================================

export { StatusPill } from './StatusPill'
export type {
  StatusPillProps,
  StatusPillSeverity,
  StatusPillSize,
  StatusPillVariant,
} from './StatusPill'

export { GameStatusDot, GameAvatarWithStatusDot } from './GameStatusDot'
export type {
  GameStatusDotProps,
  GameStatusDotTone,
  GameStatusDotSize,
  GameAvatarWithStatusDotProps,
} from './GameStatusDot'

export { StatusTimeline } from './StatusTimeline'
export type {
  StatusTimelineProps,
  StatusTimelineItem,
  StatusTimelineOrientation,
  StatusTimelineSize,
} from './StatusTimeline'

export { RecoveryActionInline } from './RecoveryActionInline'
export type {
  RecoveryActionInlineProps,
  RecoveryActionKey,
  RecoveryActionSize,
} from './RecoveryActionInline'

export { HealthMetricCard, scoreToSeverity } from './HealthMetricCard'
export type {
  HealthMetricCardProps,
  HealthMetricSize,
} from './HealthMetricCard'

export { EntityHealthDetail } from './EntityHealthDetail'
export type {
  EntityHealthDetailProps,
  EntityHealthIssue,
  EntityHealthScope,
} from './EntityHealthDetail'

// =============================================================================
// OVERLAYS
// =============================================================================

export { GameTooltip } from './GameTooltip'
export type { GameTooltipProps, GameTooltipColor } from './GameTooltip'

export { GameRadialMenu } from './GameRadialMenu'
export type {
  RadialMenuOption,
  RadialMenuProps,
  GameRadialMenuLabelMode,
} from './GameRadialMenu'

export {
  GameMenu,
  GameMenuItem,
  GameMenuDivider,
  GameMenuSectionHeader,
  GamePopover,
} from './GameMenu'
export type {
  GameMenuProps,
  GameMenuItemProps,
  GamePopoverProps,
} from './GameMenu'

export { GameDialog } from './GameDialog'
export type {
  GameDialogProps,
  GameDialogVariant,
  GameDialogSize,
} from './GameDialog'

export { GameAccordion } from './GameAccordion'
export type {
  GameAccordionProps,
  GameAccordionVariant,
  GameAccordionSize,
} from './GameAccordion'

// =============================================================================
// FORM COMPOSITES (curator / agent-driven UI)
// =============================================================================

export { GameField, fieldFromArtifact } from './GameField'
export type {
  GameFieldProps,
  GameFieldType,
  GameFieldWidth,
  GameFieldOption,
  GameFieldValidation,
  GameFieldDefinition,
} from './GameField'
export { GameKeyCapture } from './GameKeyCapture'
export type { GameKeyCaptureProps } from './GameKeyCapture'

export { GameForm } from './GameForm'
export type { GameFormProps, GameFormLayout } from './GameForm'

// =============================================================================
// SYNTAX HIGHLIGHTING
// =============================================================================

export { gameSyntaxTheme, useGameSyntaxTheme } from './GameSyntaxTheme'

// =============================================================================
// PROFILE COMPONENTS
// =============================================================================

export { GameProfileContactSelector } from './GameProfileContactSelector'
export type { GameProfileContactSelectorProps } from './GameProfileContactSelector'

// =============================================================================
// ANIMATION UTILITIES
// =============================================================================

export {
  // Keyframes
  gameKeyframes,
  injectGameKeyframes,

  // Transitions
  transitions,

  // Entrance/Exit variants
  fadeVariants,
  scaleVariants,
  slideUpVariants,
  slideDownVariants,
  slideLeftVariants,
  slideRightVariants,
  bounceVariants,

  // Hover/Tap variants
  cardHoverVariants,
  buttonHoverVariants,
  subtleHoverVariants,
  iconHoverVariants,

  // Stagger variants
  staggerContainerVariants,
  fastStaggerContainerVariants,
  staggerItemVariants,
  staggerItemLeftVariants,
  staggerItemRightVariants,

  // Special effects
  glowPulseVariants,
  floatVariants,
  shakeVariants,
  spinVariants,

  // Collapse
  collapseVariants,

  // Utilities
  getStaggerDelay,
  createStaggerTransition,
  createGlowPulseVariants,
  combineVariants,

  // Presets object
  animationPresets,
} from './animations'

// =============================================================================
// RE-EXPORT FRAMER MOTION ESSENTIALS
// =============================================================================

export {
  motion,
  AnimatePresence,
  useAnimation,
  useInView,
  useMotionValue,
  useTransform,
  useSpring,
} from 'framer-motion'

export type {
  Variants,
  Transition,
  MotionProps,
  AnimationControls,
} from 'framer-motion'

// =============================================================================
// THEME PROVIDER & GLOBAL STYLES
// =============================================================================

export { GlobalGameStyles } from './GlobalGameStyles'
export type { GlobalGameStylesProps } from './GlobalGameStyles'

export { GameThemeProvider, useGameTheme, brandPaletteToGameColors } from './GameThemeProvider'
export type {
  GameThemeConfig,
  GameThemeColors,
  GameThemeContextValue,
  GameThemeProviderProps,
} from './GameThemeProvider'
