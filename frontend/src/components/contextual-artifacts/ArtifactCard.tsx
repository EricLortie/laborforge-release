import React, { useCallback, useState } from 'react'
import BookmarkBorderIcon from '@mui/icons-material/BookmarkBorder'
import ContentCopyIcon from '@mui/icons-material/ContentCopy'
import FullscreenIcon from '@mui/icons-material/Fullscreen'
import MoreVertIcon from '@mui/icons-material/MoreVert'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import ViewSidebarIcon from '@mui/icons-material/ViewSidebar'
import VisibilityIcon from '@mui/icons-material/Visibility'
import {
  Box,
  Divider,
  IconButton,
  ListItemIcon,
  ListItemText,
  MenuItem,
  Paper,
  Typography,
  alpha
} from '@mui/material'
import type { ArtifactAccessLevel, ArtifactAction } from '../../types/artifacts'
import { GameChip, GameMenu, GameTooltip } from '../game'
/**
 * ArtifactCard - Base interactive card component for contextual artifacts
 * 
 * Provides:
 * - Consistent styling across all artifact types
 * - Light/dark theme support
 * - Interactive actions (open in tab, modal, fill panel)
 * - Hover/focus states
 * - Accessibility support
 */

/**
 * Per-artifact-type accent colors. These are category encodings (each
 * type has a distinct hue) and are intentionally tinted hexes — they
 * stack ON TOP OF the GameTheme surface, with `alpha()` used to keep
 * them subtle. Background and text always come from --game-* tokens
 * so the card's surface still tracks the active preset.
 */
export const ARTIFACT_COLORS = {
  // Knowledge artifacts
  definition: { accent: '#2196f3' },
  reference: { accent: '#9c27b0' },
  keyword_match: { accent: '#ff9800' },
  related_topic: { accent: '#4caf50' },
  content_link: { accent: '#03a9f4' },

  // App entity artifacts
  agent: { accent: '#673ab7' },
  ecosystem: { accent: '#009688' },
  conversation: { accent: '#e91e63' },
  document_ref: { accent: '#ffc107' },
  summary: { accent: '#8bc34a' },
  memory: { accent: '#5c6bc0' },
  task: { accent: '#f44336' },
  workflow: { accent: '#00bcd4' },
  social_post: { accent: '#ff5722' },
  analytics: { accent: '#607d8b' },
  quick_action: { accent: '#cddc39' },
} as const

export type ArtifactColorType = keyof typeof ARTIFACT_COLORS

interface ArtifactCardProps {
  /** Artifact type for styling */
  artifactType: ArtifactColorType
  /** Card title */
  title: string
  /** Optional subtitle */
  subtitle?: string
  /** Optional icon component */
  icon?: React.ReactNode
  /** Card content */
  children: React.ReactNode
  /** Access level indicator */
  accessLevel?: ArtifactAccessLevel
  /** Relevance score (0-1) */
  relevanceScore?: number
  /** Available actions */
  actions?: ArtifactAction[]
  /** URL to open in new tab */
  openUrl?: string
  /** Callback when expand to panel is clicked */
  onExpandToPanel?: () => void
  /** Callback when expand to modal is clicked */
  onExpandToModal?: () => void
  /** Whether the artifact is expandable in panel */
  expandable?: boolean
  /** Custom footer content */
  footer?: React.ReactNode
  /** Whether to show the action buttons */
  showActions?: boolean
}

export const ArtifactCard: React.FC<ArtifactCardProps> = ({
  artifactType,
  title,
  subtitle,
  icon,
  children,
  accessLevel,
  relevanceScore,
  actions = [],
  openUrl,
  onExpandToPanel,
  onExpandToModal,
  expandable = true,
  footer,
  showActions = true,
}) => {
  const colors = ARTIFACT_COLORS[artifactType] || ARTIFACT_COLORS.keyword_match

  const [menuAnchor, setMenuAnchor] = useState<null | HTMLElement>(null)
  const [isHovered, setIsHovered] = useState(false)
  
  const handleMenuOpen = useCallback((event: React.MouseEvent<HTMLElement>) => {
    event.stopPropagation()
    setMenuAnchor(event.currentTarget)
  }, [])
  
  const handleMenuClose = useCallback(() => {
    setMenuAnchor(null)
  }, [])
  
  const handleOpenInNewTab = useCallback(() => {
    if (openUrl) {
      window.open(openUrl, '_blank', 'noopener,noreferrer')
    }
    handleMenuClose()
  }, [openUrl, handleMenuClose])
  
  const handleExpandToPanel = useCallback(() => {
    onExpandToPanel?.()
    handleMenuClose()
  }, [onExpandToPanel, handleMenuClose])
  
  const handleExpandToModal = useCallback(() => {
    onExpandToModal?.()
    handleMenuClose()
  }, [onExpandToModal, handleMenuClose])
  
  const handleCopy = useCallback(() => {
    const textContent = `${title}${subtitle ? ` - ${subtitle}` : ''}`
    navigator.clipboard.writeText(textContent)
    handleMenuClose()
  }, [title, subtitle, handleMenuClose])
  
  const accentColor = colors.accent

  return (
    <Paper
      elevation={0}
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
      sx={{
        position: 'relative',
        overflow: 'hidden',
        borderRadius: 'var(--game-radius-md)',
        border: '1px solid',
        borderColor: isHovered ? accentColor : 'var(--game-border-subtle)',
        bgcolor: 'var(--game-surface-medium)',
        backgroundImage: 'none',
        transition:
          'border-color var(--game-transition-fast) ease, box-shadow var(--game-transition-fast) ease, transform var(--game-transition-fast) ease',
        transform: isHovered ? 'translateY(-1px)' : 'none',
        cursor: expandable ? 'pointer' : 'default',
        ...(isHovered && {
          boxShadow: `0 8px 24px rgba(0, 0, 0, 0.3), 0 0 12px ${alpha(accentColor, 0.2)}`,
        }),
        '&::before': {
          content: '""',
          position: 'absolute',
          left: 0,
          top: 0,
          bottom: 0,
          width: 4,
          bgcolor: accentColor,
        },
      }}
      onClick={expandable && onExpandToPanel ? handleExpandToPanel : undefined}
    >
      {/* Header */}
      <Box sx={{ p: 2, pb: 1 }}>
        <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1.5 }}>
          {/* Icon */}
          {icon && (
            <Box
              sx={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                width: 36,
                height: 36,
                borderRadius: 'var(--game-radius-sm)',
                bgcolor: alpha(accentColor, 0.15),
                color: accentColor,
                flexShrink: 0,
              }}
            >
              {icon}
            </Box>
          )}

          {/* Title & Subtitle */}
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Typography
              variant="subtitle2"
              sx={{
                fontWeight: 600,
                color: 'var(--game-text-primary)',
                lineHeight: 1.3,
                display: '-webkit-box',
                WebkitLineClamp: 2,
                WebkitBoxOrient: 'vertical',
                overflow: 'hidden',
              }}
            >
              {title}
            </Typography>
            {subtitle && (
              <Typography
                variant="caption"
                sx={{
                  color: 'var(--game-text-secondary)',
                  display: 'block',
                  mt: 0.25,
                }}
              >
                {subtitle}
              </Typography>
            )}
          </Box>
          
          {/* Actions */}
          {showActions && (
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, flexShrink: 0 }}>
              {/* Relevance indicator */}
              {relevanceScore !== undefined && relevanceScore >= 0.8 && (
                <GameChip
                  label="High"
                  size="small"
                  sx={{
                    height: 20,
                    fontSize: '0.65rem',
                    bgcolor: alpha(colors.accent, 0.2),
                    color: colors.accent,
                    fontWeight: 600,
                  }}
                />
              )}
              
              {/* Quick actions on hover */}
              {isHovered && (
                <>
                  {openUrl && (
                    <GameTooltip title="Open in new tab">
                      <IconButton
                        size="small"
                        onClick={(e) => { e.stopPropagation(); handleOpenInNewTab() }}
                        sx={{ color: 'text.secondary' }}
                      >
                        <OpenInNewIcon fontSize="small" />
                      </IconButton>
                    </GameTooltip>
                  )}
                  {onExpandToModal && (
                    <GameTooltip title="Expand">
                      <IconButton
                        size="small"
                        onClick={(e) => { e.stopPropagation(); handleExpandToModal() }}
                        sx={{ color: 'text.secondary' }}
                      >
                        <FullscreenIcon fontSize="small" />
                      </IconButton>
                    </GameTooltip>
                  )}
                </>
              )}
              
              {/* More menu */}
              <IconButton
                size="small"
                onClick={handleMenuOpen}
                sx={{ 
                  color: 'text.secondary',
                  opacity: isHovered ? 1 : 0.5,
                }}
              >
                <MoreVertIcon fontSize="small" />
              </IconButton>
            </Box>
          )}
        </Box>
        
        {/* Access level badge */}
        {accessLevel && accessLevel !== 'public' && (
          <GameChip
            icon={<VisibilityIcon sx={{ fontSize: 12 }} />}
            label={accessLevel}
            size="small"
            sx={{
              mt: 1,
              height: 18,
              fontSize: '0.6rem',
              bgcolor: 'var(--game-warning-glow)',
              color: 'var(--game-warning)',
            }}
          />
        )}
      </Box>
      
      {/* Content */}
      <Box sx={{ px: 2, pb: 2 }}>
        {children}
      </Box>
      
      {/* Footer */}
      {footer && (
        <Box
          sx={{
            px: 2,
            py: 1,
            borderTop: '1px solid',
            borderColor: alpha(accentColor, 0.2),
            bgcolor: alpha(accentColor, 0.05),
          }}
        >
          {footer}
        </Box>
      )}
      
      {/* Actions menu */}
      <GameMenu
        anchorEl={menuAnchor}
        open={Boolean(menuAnchor)}
        onClose={handleMenuClose}
        onClick={(e) => e.stopPropagation()}
        transformOrigin={{ horizontal: 'right', vertical: 'top' }}
        anchorOrigin={{ horizontal: 'right', vertical: 'bottom' }}
      >
        {openUrl && (
          <MenuItem onClick={handleOpenInNewTab}>
            <ListItemIcon>
              <OpenInNewIcon fontSize="small" />
            </ListItemIcon>
            <ListItemText>Open in new tab</ListItemText>
          </MenuItem>
        )}
        
        {onExpandToModal && (
          <MenuItem onClick={handleExpandToModal}>
            <ListItemIcon>
              <FullscreenIcon fontSize="small" />
            </ListItemIcon>
            <ListItemText>Expand in modal</ListItemText>
          </MenuItem>
        )}
        
        {onExpandToPanel && (
          <MenuItem onClick={handleExpandToPanel}>
            <ListItemIcon>
              <ViewSidebarIcon fontSize="small" />
            </ListItemIcon>
            <ListItemText>View in panel</ListItemText>
          </MenuItem>
        )}
        
        {(openUrl || onExpandToModal || onExpandToPanel) && <Divider />}
        
        <MenuItem onClick={handleCopy}>
          <ListItemIcon>
            <ContentCopyIcon fontSize="small" />
          </ListItemIcon>
          <ListItemText>Copy title</ListItemText>
        </MenuItem>
        
        <MenuItem onClick={handleMenuClose}>
          <ListItemIcon>
            <BookmarkBorderIcon fontSize="small" />
          </ListItemIcon>
          <ListItemText>Bookmark</ListItemText>
        </MenuItem>
        
        {/* Custom actions */}
        {actions.length > 0 && (
          <>
            <Divider />
            {actions.map((action, index) => (
              <MenuItem
                key={index}
                onClick={() => {
                  if (action.url) {
                    if (action.type === 'open_tab') {
                      window.open(action.url, '_blank')
                    } else if (action.type === 'navigate') {
                      window.location.href = action.url
                    }
                  }
                  handleMenuClose()
                }}
              >
                <ListItemText>{action.label}</ListItemText>
              </MenuItem>
            ))}
          </>
        )}
      </GameMenu>
    </Paper>
  )
}

export default ArtifactCard
