import React, { useMemo, useState } from 'react'
import AnalyticsIcon from '@mui/icons-material/Analytics'
import ContentIcon from '@mui/icons-material/Article'
import CuratorIcon from '@mui/icons-material/AutoAwesome'
import EcosystemIcon from '@mui/icons-material/Business'
import CloseIcon from '@mui/icons-material/Close'
import CollapseIcon from '@mui/icons-material/ExpandLess'
import ExpandIcon from '@mui/icons-material/ExpandMore'
import FilterIcon from '@mui/icons-material/FilterList'
import SocialIcon from '@mui/icons-material/Forum'
import MemoryIcon from '@mui/icons-material/Memory'
import DefinitionIcon from '@mui/icons-material/MenuBook'
import AgentIcon from '@mui/icons-material/Person'
import RefreshIcon from '@mui/icons-material/Refresh'
import SearchIcon from '@mui/icons-material/Search'
import TaskIcon from '@mui/icons-material/Task'
import ActionIcon from '@mui/icons-material/TouchApp'
import {
  Badge,
  Box,
  Chip,
  Collapse,
  IconButton,
  InputAdornment,
  Tab,
  Tabs,
  TextField,
  Typography,
  alpha,
  styled
} from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import type { ContextualArtifact, ContextualDisplayType } from '../../types/artifacts'
import type { CuratorArtifact } from '../../types/mcp'
import { GameArtifactCard } from './GameArtifactCard'
import { shouldForwardTransientProp } from '../../utils/styled'
import { GameChip, GameTooltip } from '../game'

/**
 * GameCuratorPanel Component
 *
 * Game-themed contextual artifacts panel for the Curator system.
 * Displays definitions, references, agent cards, tasks, and quick actions
 * with cyberpunk/neon styling consistent with the game chat theme.
 */

// =============================================================================
// TYPES
// =============================================================================

export type ArtifactCategory = 'all' | 'definitions' | 'entities' | 'tasks' | 'content' | 'actions'

export interface GameCuratorPanelProps {
  /** Artifacts to display */
  artifacts: (ContextualArtifact | CuratorArtifact)[]
  /** Keywords extracted from conversation */
  keywords?: string[]
  /** Whether artifacts are loading */
  isLoading?: boolean
  /** Panel position */
  position?: 'left' | 'right' | 'bottom'
  /** Panel width (for left/right) or height (for bottom) */
  size?: number | string
  /** Whether panel is collapsible */
  collapsible?: boolean
  /** Initial collapsed state */
  defaultCollapsed?: boolean
  /** Called when an artifact action is triggered */
  onAction?: (action: any, artifact: ContextualArtifact | CuratorArtifact) => void
  /** Called when an artifact is clicked */
  onArtifactClick?: (artifact: ContextualArtifact | CuratorArtifact) => void
  /** Called when panel is closed */
  onClose?: () => void
  /** Called to refresh artifacts */
  onRefresh?: () => void
  /** Maximum artifacts to show per category */
  maxPerCategory?: number
  /** Ecosystem slug for navigation */
  ecosystemSlug?: string
  /** Show header */
  showHeader?: boolean
  /** Compact mode */
  compact?: boolean
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const PanelContainer = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{ $position: string; $size: number | string }>(
  ({ $position, $size }) => ({
    display: 'flex',
    flexDirection: 'column',
    background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.95))',
    borderLeft: $position === 'right' ? '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))' : 'none',
    borderRight: $position === 'left' ? '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))' : 'none',
    borderTop: $position === 'bottom' ? '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))' : 'none',
    width: $position === 'bottom' ? '100%' : typeof $size === 'number' ? `${$size}px` : $size,
    height: $position === 'bottom' ? (typeof $size === 'number' ? `${$size}px` : $size) : '100%',
    overflow: 'hidden',
    position: 'relative',

    // Subtle gradient overlay
    '&::before': {
      content: '""',
      position: 'absolute',
      top: 0,
      left: 0,
      right: 0,
      height: '100px',
      background: 'linear-gradient(180deg, rgba(0, 240, 255, 0.03) 0%, transparent 100%)',
      pointerEvents: 'none',
    },
  })
)

const PanelHeader = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '12px',
  padding: '12px 16px',
  borderBottom: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  background: 'rgba(0, 240, 255, 0.02)',
})

const HeaderIcon = styled(Box)({
  width: '32px',
  height: '32px',
  borderRadius: '8px',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  background: 'linear-gradient(135deg, rgba(0, 240, 255, 0.15) 0%, rgba(0, 200, 255, 0.05) 100%)',
  border: '1px solid var(--game-primary, #00f0ff)',
  color: 'var(--game-primary, #00f0ff)',
  boxShadow: '0 0 10px var(--game-primary-glow, rgba(0, 240, 255, 0.2))',
})

const HeaderTitle = styled(Typography)({
  flex: 1,
  fontFamily: 'var(--game-font-heading)',
  fontWeight: 600,
  fontSize: '0.95rem',
  color: 'var(--game-text-primary, #ffffff)',
  letterSpacing: '0.02em',
})

const ActionButton = styled(IconButton)({
  padding: '6px',
  color: 'var(--game-text-muted, #64748b)',
  transition: 'all 0.2s ease',
  '&:hover': {
    color: 'var(--game-primary, #00f0ff)',
    background: 'rgba(0, 240, 255, 0.1)',
  },
})

const SearchContainer = styled(Box)({
  padding: '8px 12px',
  borderBottom: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
})

const StyledTextField = styled(TextField)({
  '& .MuiOutlinedInput-root': {
    background: 'rgba(0, 0, 0, 0.2)',
    borderRadius: '8px',
    fontSize: '0.85rem',
    '& fieldset': {
      borderColor: 'var(--game-border-subtle, rgba(0, 240, 255, 0.15))',
    },
    '&:hover fieldset': {
      borderColor: 'var(--game-border-medium, rgba(0, 240, 255, 0.3))',
    },
    '&.Mui-focused fieldset': {
      borderColor: 'var(--game-primary, #00f0ff)',
      borderWidth: '1px',
    },
  },
  '& .MuiOutlinedInput-input': {
    padding: '8px 12px',
    color: 'var(--game-text-primary, #ffffff)',
    '&::placeholder': {
      color: 'var(--game-text-muted, #64748b)',
    },
  },
})

const TabsContainer = styled(Box)({
  borderBottom: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
})

const StyledTabs = styled(Tabs)({
  minHeight: '36px',
  '& .MuiTabs-indicator': {
    background: 'var(--game-primary, #00f0ff)',
    height: '2px',
    boxShadow: '0 0 8px var(--game-primary-glow, rgba(0, 240, 255, 0.5))',
  },
})

const StyledTab = styled(Tab)({
  minHeight: '36px',
  minWidth: 'auto',
  padding: '6px 12px',
  fontSize: '0.75rem',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-muted, #64748b)',
  textTransform: 'none',
  '&.Mui-selected': {
    color: 'var(--game-primary, #00f0ff)',
  },
})

const KeywordsContainer = styled(Box)({
  padding: '8px 12px',
  display: 'flex',
  flexWrap: 'wrap',
  gap: '6px',
  borderBottom: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  background: 'rgba(0, 0, 0, 0.1)',
})

const KeywordChip = styled(Chip)({
  height: '22px',
  fontSize: '0.7rem',
  fontFamily: 'var(--game-font-body)',
  background: 'rgba(0, 240, 255, 0.08)',
  border: '1px solid rgba(0, 240, 255, 0.2)',
  color: 'var(--game-text-secondary, #94a3b8)',
  '& .MuiChip-label': {
    padding: '0 8px',
  },
  '&:hover': {
    background: 'rgba(0, 240, 255, 0.15)',
    borderColor: 'var(--game-primary, #00f0ff)',
  },
})

const ContentArea = styled(Box)({
  flex: 1,
  overflow: 'auto',
  padding: '12px',
  display: 'flex',
  flexDirection: 'column',
  gap: '8px',

  // Scrollbar styling
  '&::-webkit-scrollbar': {
    width: '6px',
  },
  '&::-webkit-scrollbar-track': {
    background: 'transparent',
  },
  '&::-webkit-scrollbar-thumb': {
    background: 'var(--game-border-medium, rgba(0, 240, 255, 0.2))',
    borderRadius: '3px',
    '&:hover': {
      background: 'var(--game-primary, #00f0ff)',
    },
  },
})

const EmptyState = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  justifyContent: 'center',
  padding: '32px 16px',
  textAlign: 'center',
  color: 'var(--game-text-muted, #64748b)',
})

const EmptyIcon = styled(Box)({
  width: '48px',
  height: '48px',
  borderRadius: '12px',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  background: 'rgba(0, 240, 255, 0.05)',
  border: '1px dashed rgba(0, 240, 255, 0.2)',
  marginBottom: '12px',
  color: 'var(--game-text-muted, #64748b)',
})

const CategoryHeader = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
  padding: '8px 4px',
  cursor: 'pointer',
  borderRadius: '6px',
  transition: 'background 0.2s ease',
  '&:hover': {
    background: 'rgba(0, 240, 255, 0.05)',
  },
})

const CategoryIcon = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $color: string }>(({ $color }) => ({
  width: '24px',
  height: '24px',
  borderRadius: '6px',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  background: alpha($color, 0.15),
  color: $color,
  fontSize: '0.9rem',
}))

const CategoryTitle = styled(Typography)({
  flex: 1,
  fontSize: '0.8rem',
  fontWeight: 600,
  fontFamily: 'var(--game-font-heading)',
  color: 'var(--game-text-primary, #ffffff)',
  textTransform: 'uppercase',
  letterSpacing: '0.05em',
})

const CategoryCount = styled(Typography)({
  fontSize: '0.7rem',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-muted, #64748b)',
  padding: '2px 8px',
  background: 'rgba(0, 0, 0, 0.2)',
  borderRadius: '10px',
})

const LoadingIndicator = styled(motion.div)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  padding: '24px',
  gap: '8px',
})

const LoadingDot = styled(motion.div)({
  width: '8px',
  height: '8px',
  borderRadius: '50%',
  background: 'var(--game-primary, #00f0ff)',
})

// =============================================================================
// HELPER FUNCTIONS
// =============================================================================

const CATEGORY_CONFIG: Record<ArtifactCategory, {
  label: string
  icon: React.ReactNode
  color: string
  types: ContextualDisplayType[]
}> = {
  all: {
    label: 'All',
    icon: <CuratorIcon fontSize="small" />,
    color: '#00f0ff',
    types: [],
  },
  definitions: {
    label: 'Definitions',
    icon: <DefinitionIcon fontSize="small" />,
    color: '#2196f3',
    types: ['definition', 'glossary_definition', 'reference', 'keyword_match', 'related_topic'],
  },
  entities: {
    label: 'Entities',
    icon: <AgentIcon fontSize="small" />,
    color: '#e91e63',
    types: ['agent', 'ecosystem', 'conversation'],
  },
  tasks: {
    label: 'Tasks',
    icon: <TaskIcon fontSize="small" />,
    color: '#f44336',
    types: ['task', 'workflow'],
  },
  content: {
    label: 'Content',
    icon: <ContentIcon fontSize="small" />,
    color: '#4caf50',
    types: ['content_link', 'document_ref', 'summary', 'memory', 'social_post'],
  },
  actions: {
    label: 'Actions',
    icon: <ActionIcon fontSize="small" />,
    color: '#ffc107',
    types: ['quick_action', 'analytics', 'status_brief'],
  },
}

function categorizeArtifact(artifact: ContextualArtifact | CuratorArtifact): ArtifactCategory {
  const displayType = artifact.display_type as ContextualDisplayType
  for (const [category, config] of Object.entries(CATEGORY_CONFIG)) {
    if (category !== 'all' && config.types.includes(displayType)) {
      return category as ArtifactCategory
    }
  }
  return 'content'
}

// =============================================================================
// COMPONENT
// =============================================================================

export function GameCuratorPanel({
  artifacts,
  keywords = [],
  isLoading = false,
  position = 'right',
  size = 340,
  collapsible = true,
  defaultCollapsed = false,
  onAction,
  onArtifactClick,
  onClose,
  onRefresh,
  maxPerCategory = 10,
  ecosystemSlug,
  showHeader = true,
  compact = false,
}: GameCuratorPanelProps) {
  const [isCollapsed, setIsCollapsed] = useState(defaultCollapsed)
  const [activeTab, setActiveTab] = useState<ArtifactCategory>('all')
  const [searchQuery, setSearchQuery] = useState('')
  const [expandedCategories, setExpandedCategories] = useState<Set<ArtifactCategory>>(
    new Set(['definitions', 'entities', 'content'])
  )

  // Categorize and filter artifacts
  const categorizedArtifacts = useMemo(() => {
    const result: Record<ArtifactCategory, (ContextualArtifact | CuratorArtifact)[]> = {
      all: [],
      definitions: [],
      entities: [],
      tasks: [],
      content: [],
      actions: [],
    }

    artifacts.forEach((artifact) => {
      const category = categorizeArtifact(artifact)
      result[category].push(artifact)
      result.all.push(artifact)
    })

    return result
  }, [artifacts])

  // Filter by search query
  const filteredArtifacts = useMemo(() => {
    if (!searchQuery.trim()) {
      return categorizedArtifacts
    }

    const query = searchQuery.toLowerCase()
    const filterFn = (artifact: ContextualArtifact | CuratorArtifact) => {
      const title = artifact.title?.toLowerCase() || ''
      const content = ('content' in artifact ? artifact.content : artifact.description)?.toLowerCase() || ''
      return title.includes(query) || content.includes(query)
    }

    const result: Record<ArtifactCategory, (ContextualArtifact | CuratorArtifact)[]> = {
      all: categorizedArtifacts.all.filter(filterFn),
      definitions: categorizedArtifacts.definitions.filter(filterFn),
      entities: categorizedArtifacts.entities.filter(filterFn),
      tasks: categorizedArtifacts.tasks.filter(filterFn),
      content: categorizedArtifacts.content.filter(filterFn),
      actions: categorizedArtifacts.actions.filter(filterFn),
    }

    return result
  }, [categorizedArtifacts, searchQuery])

  // Get artifacts for current view
  const displayArtifacts = filteredArtifacts[activeTab]

  // Toggle category expansion
  const toggleCategory = (category: ArtifactCategory) => {
    setExpandedCategories((prev) => {
      const next = new Set(prev)
      if (next.has(category)) {
        next.delete(category)
      } else {
        next.add(category)
      }
      return next
    })
  }

  // Render categorized view (for 'all' tab)
  const renderCategorizedView = () => {
    const categories: ArtifactCategory[] = ['definitions', 'entities', 'tasks', 'content', 'actions']

    return categories
      .filter((cat) => filteredArtifacts[cat].length > 0)
      .map((category) => {
        const config = CATEGORY_CONFIG[category]
        const categoryArtifacts = filteredArtifacts[category].slice(0, maxPerCategory)
        const isExpanded = expandedCategories.has(category)

        return (
          <Box key={category}>
            <CategoryHeader onClick={() => toggleCategory(category)}>
              <CategoryIcon $color={config.color}>{config.icon}</CategoryIcon>
              <CategoryTitle>{config.label}</CategoryTitle>
              <CategoryCount>{filteredArtifacts[category].length}</CategoryCount>
              {isExpanded ? (
                <CollapseIcon sx={{ fontSize: '1rem', color: 'var(--game-text-muted)' }} />
              ) : (
                <ExpandIcon sx={{ fontSize: '1rem', color: 'var(--game-text-muted)' }} />
              )}
            </CategoryHeader>
            <Collapse in={isExpanded}>
              <Box sx={{ pl: 1, display: 'flex', flexDirection: 'column', gap: 1, mb: 1 }}>
                {categoryArtifacts.map((artifact) => (
                  <GameArtifactCard
                    key={artifact.artifact_id}
                    artifact={artifact}
                    variant={compact ? 'compact' : 'default'}
                    onAction={onAction}
                    onClick={onArtifactClick}
                    ecosystemSlug={ecosystemSlug}
                  />
                ))}
                {filteredArtifacts[category].length > maxPerCategory && (
                  <Typography
                    variant="caption"
                    sx={{
                      color: 'var(--game-text-muted)',
                      textAlign: 'center',
                      py: 0.5,
                      cursor: 'pointer',
                      '&:hover': { color: 'var(--game-primary)' },
                    }}
                    onClick={() => setActiveTab(category)}
                  >
                    +{filteredArtifacts[category].length - maxPerCategory} more
                  </Typography>
                )}
              </Box>
            </Collapse>
          </Box>
        )
      })
  }

  // Render flat list (for specific category tabs)
  const renderFlatList = () => {
    const artifactsToShow = displayArtifacts.slice(0, maxPerCategory * 2)

    return (
      <>
        {artifactsToShow.map((artifact) => (
          <GameArtifactCard
            key={artifact.artifact_id}
            artifact={artifact}
            variant={compact ? 'compact' : 'default'}
            onAction={onAction}
            onClick={onArtifactClick}
            ecosystemSlug={ecosystemSlug}
          />
        ))}
        {displayArtifacts.length > artifactsToShow.length && (
          <Typography
            variant="caption"
            sx={{
              color: 'var(--game-text-muted)',
              textAlign: 'center',
              py: 1,
            }}
          >
            +{displayArtifacts.length - artifactsToShow.length} more artifacts
          </Typography>
        )}
      </>
    )
  }

  // Loading state
  if (isLoading) {
    return (
      <PanelContainer
        $position={position}
        $size={size}
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
      >
        {showHeader && (
          <PanelHeader>
            <HeaderIcon>
              <CuratorIcon fontSize="small" />
            </HeaderIcon>
            <HeaderTitle>Context</HeaderTitle>
          </PanelHeader>
        )}
        <LoadingIndicator>
          {[0, 1, 2].map((i) => (
            <LoadingDot
              key={i}
              animate={{
                y: [0, -8, 0],
                opacity: [0.5, 1, 0.5],
              }}
              transition={{
                duration: 0.6,
                repeat: Infinity,
                delay: i * 0.15,
              }}
            />
          ))}
        </LoadingIndicator>
      </PanelContainer>
    )
  }

  // Empty state
  if (artifacts.length === 0) {
    return (
      <PanelContainer
        $position={position}
        $size={size}
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
      >
        {showHeader && (
          <PanelHeader>
            <HeaderIcon>
              <CuratorIcon fontSize="small" />
            </HeaderIcon>
            <HeaderTitle>Context</HeaderTitle>
            {onClose && (
              <ActionButton onClick={onClose} size="small">
                <CloseIcon fontSize="small" />
              </ActionButton>
            )}
          </PanelHeader>
        )}
        <EmptyState>
          <EmptyIcon>
            <CuratorIcon />
          </EmptyIcon>
          <Typography
            variant="body2"
            sx={{ color: 'var(--game-text-muted)', fontFamily: 'var(--game-font-body)' }}
          >
            No contextual information available
          </Typography>
          <Typography
            variant="caption"
            sx={{ color: 'var(--game-text-muted)', mt: 0.5, opacity: 0.7 }}
          >
            Context will appear as the conversation develops
          </Typography>
        </EmptyState>
      </PanelContainer>
    )
  }

  return (
    <PanelContainer
      $position={position}
      $size={size}
      initial={{ opacity: 0, x: position === 'right' ? 20 : position === 'left' ? -20 : 0 }}
      animate={{ opacity: 1, x: 0 }}
      transition={{ duration: 0.2 }}
    >
      {/* Header */}
      {showHeader && (
        <PanelHeader>
          <HeaderIcon>
            <CuratorIcon fontSize="small" />
          </HeaderIcon>
          <HeaderTitle>
            <Badge
              badgeContent={artifacts.length}
              color="primary"
              sx={{
                '& .MuiBadge-badge': {
                  background: 'var(--game-primary)',
                  color: 'var(--game-surface-dark)',
                  fontSize: '0.65rem',
                  minWidth: '18px',
                  height: '18px',
                },
              }}
            >
              Context
            </Badge>
          </HeaderTitle>
          {onRefresh && (
            <GameTooltip title="Refresh context">
              <ActionButton onClick={onRefresh} size="small">
                <RefreshIcon fontSize="small" />
              </ActionButton>
            </GameTooltip>
          )}
          {collapsible && (
            <ActionButton onClick={() => setIsCollapsed(!isCollapsed)} size="small">
              {isCollapsed ? <ExpandIcon fontSize="small" /> : <CollapseIcon fontSize="small" />}
            </ActionButton>
          )}
          {onClose && (
            <ActionButton onClick={onClose} size="small">
              <CloseIcon fontSize="small" />
            </ActionButton>
          )}
        </PanelHeader>
      )}

      <Collapse in={!isCollapsed}>
        {/* Search */}
        <SearchContainer>
          <StyledTextField
            size="small"
            fullWidth
            placeholder="Search context..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            InputProps={{
              startAdornment: (
                <InputAdornment position="start">
                  <SearchIcon sx={{ fontSize: '1rem', color: 'var(--game-text-muted)' }} />
                </InputAdornment>
              ),
            }}
          />
        </SearchContainer>

        {/* Keywords */}
        {keywords.length > 0 && (
          <KeywordsContainer>
            {keywords.slice(0, 8).map((keyword, i) => (
              <KeywordChip
                key={i}
                label={keyword}
                size="small"
                onClick={() => setSearchQuery(keyword)}
              />
            ))}
          </KeywordsContainer>
        )}

        {/* Category Tabs */}
        <TabsContainer>
          <StyledTabs
            value={activeTab}
            onChange={(_, v) => setActiveTab(v)}
            variant="scrollable"
            scrollButtons="auto"
          >
            {Object.entries(CATEGORY_CONFIG).map(([key, config]) => {
              const count = filteredArtifacts[key as ArtifactCategory].length
              return (
                <StyledTab
                  key={key}
                  value={key}
                  label={
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                      {config.icon}
                      <span>{config.label}</span>
                      {count > 0 && (
                        <GameChip
                          label={count}
                          size="small"
                          sx={{
                            height: '16px',
                            fontSize: '0.65rem',
                            ml: 0.5,
                            background: alpha(config.color, 0.2),
                            color: config.color,
                            '& .MuiChip-label': { px: 0.5 },
                          }}
                        />
                      )}
                    </Box>
                  }
                />
              )
            })}
          </StyledTabs>
        </TabsContainer>

        {/* Content */}
        <ContentArea>
          <AnimatePresence mode="wait">
            <motion.div
              key={activeTab}
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -10 }}
              transition={{ duration: 0.15 }}
            >
              {activeTab === 'all' ? renderCategorizedView() : renderFlatList()}
            </motion.div>
          </AnimatePresence>
        </ContentArea>
      </Collapse>
    </PanelContainer>
  )
}

export default GameCuratorPanel
