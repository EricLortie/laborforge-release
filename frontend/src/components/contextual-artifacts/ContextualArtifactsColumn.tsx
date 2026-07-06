import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import AutoStoriesIcon from '@mui/icons-material/AutoStories'
import ClearIcon from '@mui/icons-material/Clear'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import RefreshIcon from '@mui/icons-material/Refresh'
import SearchIcon from '@mui/icons-material/Search'
import WarningAmberIcon from '@mui/icons-material/WarningAmber'
import {
  Badge,
  Box,
  Collapse,
  Divider,
  Fade,
  IconButton,
  InputBase,
  Paper,
  Typography
} from '@mui/material'
import type { Artifact, ContextualArtifact } from '../../types/artifacts'
import { ArtifactDetailPanel } from './ArtifactDetailPanel'
import { ContextualArtifactRenderer } from './ContextualArtifactRenderer'
import { GameChip, GameTooltip } from '../game'
/**
 * Contextual Artifacts Column Component
 * 
 * Sidebar column that displays contextual artifacts during podcast mode.
 * Shows real-time context like definitions, content links, and semantic matches
 * based on the ongoing conversation.
 * 
 * Features:
 * - Display list of artifacts or single expanded artifact
 * - Support for "fill panel" mode where one artifact takes over
 * - Keywords display with chips
 * - Refresh and clear controls
 */

interface ContextualArtifactsColumnProps {
  /** Current artifacts to display */
  artifacts: Artifact[]
  /** Keywords extracted from the conversation */
  keywords?: string[]
  /** Whether artifacts are being loaded */
  isLoading?: boolean
  /** Error from the last artifacts fetch (null/undefined when healthy) */
  error?: string | null
  /** Callback to manually refresh artifacts */
  onRefresh?: () => void
  /** Callback to clear all artifacts */
  onClear?: () => void
  /** Ids of pinned artifacts (rendered with a filled pin, survive clear) */
  pinnedArtifactIds?: ReadonlySet<string>
  /** Toggle a pin by artifact id */
  onTogglePin?: (artifactId: string) => void
  /** Whether the column is expanded */
  defaultExpanded?: boolean
  /** Maximum artifacts to display */
  maxArtifacts?: number
  /** Column width */
  width?: number | string
  /** Show header with controls */
  showHeader?: boolean
  /** Ecosystem slug for building URLs */
  ecosystemSlug?: string
}

export const ContextualArtifactsColumn: React.FC<ContextualArtifactsColumnProps> = ({
  artifacts,
  keywords = [],
  isLoading = false,
  error = null,
  onRefresh,
  onClear,
  pinnedArtifactIds,
  onTogglePin,
  defaultExpanded = true,
  maxArtifacts = 10,
  width = 320,
  showHeader = true,
  ecosystemSlug
}) => {
  const [expanded, setExpanded] = useState(defaultExpanded)
  const [animateNew, setAnimateNew] = useState(false)
  const [panelArtifact, setPanelArtifact] = useState<ContextualArtifact | null>(null)
  const prevArtifactCount = useRef(artifacts.length)

  // Animate when new artifacts arrive
  useEffect(() => {
    if (artifacts.length > prevArtifactCount.current) {
      setAnimateNew(true)
      const timer = setTimeout(() => setAnimateNew(false), 500)
      return () => clearTimeout(timer)
    }
    prevArtifactCount.current = artifacts.length
  }, [artifacts.length])

  // Clear panel artifact when artifacts change significantly
  useEffect(() => {
    if (panelArtifact && artifacts.length === 0) {
      setPanelArtifact(null)
    }
  }, [artifacts.length, panelArtifact])

  const handleToggleExpanded = useCallback(() => {
    setExpanded(prev => !prev)
  }, [])

  const handleFillPanel = useCallback((artifact: ContextualArtifact) => {
    setPanelArtifact(artifact)
  }, [])

  const handleClosePanel = useCallback(() => {
    setPanelArtifact(null)
  }, [])

  // --- Search + type filtering (display-local; no backend, no persistence) ---
  const [searchQuery, setSearchQuery] = useState('')
  const [disabledTypes, setDisabledTypes] = useState<Set<string>>(new Set())

  const distinctTypes = useMemo(() => {
    const s = new Set<string>()
    for (const a of artifacts) if (a.display_type) s.add(a.display_type)
    return Array.from(s).sort()
  }, [artifacts])

  const handleTypeToggle = useCallback((type: string) => {
    setDisabledTypes(prev => {
      const next = new Set(prev)
      if (next.has(type)) next.delete(type)
      else next.add(type)
      return next
    })
  }, [])

  const filteredArtifacts = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return artifacts.filter(a => {
      if (a.display_type && disabledTypes.has(a.display_type)) return false
      if (!q) return true
      const hay = `${a.title || ''} ${(a as any).content || ''} ${a.description || ''}`.toLowerCase()
      return hay.includes(q)
    })
  }, [artifacts, disabledTypes, searchQuery])

  const hasArtifacts = artifacts.length > 0
  const hasKeywords = keywords.length > 0

  return (
    <Paper
      elevation={0}
      sx={{
        width,
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
        bgcolor: 'var(--game-surface-medium)',
        backgroundImage: 'none',
        color: 'var(--game-text-primary)',
        borderLeft: '1px solid var(--game-border-subtle)',
        overflow: 'hidden',
        transition: 'all 0.3s ease',
        ...(animateNew && {
          animation: 'gameArtifactPulse 0.5s ease-in-out',
          '@keyframes gameArtifactPulse': {
            '0%': { borderLeftColor: 'var(--game-border-subtle)' },
            '50%': { borderLeftColor: 'var(--game-primary)' },
            '100%': { borderLeftColor: 'var(--game-border-subtle)' }
          }
        })
      }}
    >
      {/* When an artifact fills the panel */}
      {panelArtifact ? (
        <Fade in timeout={200}>
          <Box sx={{ height: '100%' }}>
            <ArtifactDetailPanel
              artifact={panelArtifact}
              onClose={handleClosePanel}
              ecosystemSlug={ecosystemSlug}
            />
          </Box>
        </Fade>
      ) : (
        <>
          {/* Header */}
          {showHeader && (
            <Box
              sx={{
                px: 2,
                py: 1.5,
                display: 'flex',
                alignItems: 'center',
                gap: 1,
                borderBottom: '1px solid var(--game-border-subtle)',
                bgcolor: 'var(--game-primary-glow)',
              }}
            >
              <Badge 
                badgeContent={artifacts.length} 
                color="primary" 
                max={9}
                invisible={!hasArtifacts}
              >
                <AutoStoriesIcon sx={{ color: 'primary.main', fontSize: 20 }} />
              </Badge>
              
              <Typography 
                variant="subtitle2" 
                sx={{ 
                  fontWeight: 600,
                  flex: 1,
                  color: 'text.primary'
                }}
              >
                Context
              </Typography>

              {/* Action buttons */}
              <Box sx={{ display: 'flex', gap: 0.5 }}>
                {onRefresh && (
                  <GameTooltip title="Refresh context">
                    <IconButton 
                      size="small" 
                      onClick={onRefresh}
                      disabled={isLoading}
                    >
                      <RefreshIcon 
                        sx={{ 
                          fontSize: 18,
                          animation: isLoading ? 'spin 1s linear infinite' : 'none',
                          '@keyframes spin': {
                            '100%': { transform: 'rotate(360deg)' }
                          }
                        }} 
                      />
                    </IconButton>
                  </GameTooltip>
                )}
                
                {onClear && hasArtifacts && (
                  <GameTooltip title="Clear context">
                    <IconButton size="small" onClick={onClear}>
                      <ClearIcon sx={{ fontSize: 18 }} />
                    </IconButton>
                  </GameTooltip>
                )}

                <IconButton size="small" onClick={handleToggleExpanded}>
                  {expanded ? (
                    <ExpandLessIcon sx={{ fontSize: 18 }} />
                  ) : (
                    <ExpandMoreIcon sx={{ fontSize: 18 }} />
                  )}
                </IconButton>
              </Box>
            </Box>
          )}

          {/* Content */}
          <Collapse in={expanded} sx={{ flex: 1, overflow: 'hidden' }}>
            <Box
              sx={{
                p: 2,
                height: '100%',
                overflowY: 'auto',
                display: 'flex',
                flexDirection: 'column',
                gap: 2
              }}
            >
              {/* Filter bar: keyword search + per-type toggles. Only shown once
                  there are a few artifacts, to avoid clutter on small sets. */}
              {hasArtifacts && artifacts.length >= 3 && (
                <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
                  <Box
                    sx={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 0.75,
                      px: 1,
                      py: 0.25,
                      borderRadius: 'var(--game-radius-sm, 6px)',
                      border: '1px solid var(--game-border-subtle)',
                      bgcolor: 'var(--game-surface-transparent)',
                    }}
                  >
                    <SearchIcon sx={{ fontSize: 15, color: 'text.secondary' }} />
                    <InputBase
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                      placeholder="Filter artifacts…"
                      sx={{ fontSize: '0.75rem', flex: 1, color: 'var(--game-text-primary)' }}
                      inputProps={{ 'aria-label': 'Filter artifacts' }}
                    />
                    {searchQuery && (
                      <IconButton size="small" onClick={() => setSearchQuery('')} aria-label="Clear filter" sx={{ p: 0.25 }}>
                        <ClearIcon sx={{ fontSize: 14 }} />
                      </IconButton>
                    )}
                  </Box>
                  {distinctTypes.length > 1 && (
                    <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                      {distinctTypes.map((type) => {
                        const enabled = !disabledTypes.has(type)
                        return (
                          <GameChip
                            key={type}
                            label={type.replace(/_/g, ' ')}
                            size="small"
                            variant={enabled ? 'filled' : 'outlined'}
                            onClick={() => handleTypeToggle(type)}
                            sx={{
                              fontSize: '0.62rem',
                              height: 20,
                              cursor: 'pointer',
                              opacity: enabled ? 1 : 0.55,
                            }}
                          />
                        )
                      })}
                    </Box>
                  )}
                </Box>
              )}

              {/* Keywords section */}
              {hasKeywords && (
                <Box sx={{ mb: 0.5 }}>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
                    <SearchIcon sx={{ fontSize: 14, color: 'text.secondary' }} />
                    <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 500 }}>
                      Keywords detected
                    </Typography>
                  </Box>
                  <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                    {keywords.slice(0, 8).map((keyword, i) => (
                      <GameChip
                        key={i}
                        label={keyword}
                        size="small"
                        variant="outlined"
                        sx={{
                          fontSize: '0.65rem',
                          height: 20,
                          borderColor: 'var(--game-border-medium)',
                          color: 'var(--game-text-secondary)',
                          bgcolor: 'var(--game-surface-transparent)',
                          '&:hover': {
                            bgcolor: 'var(--game-primary-glow)',
                            borderColor: 'var(--game-primary)',
                          }
                        }}
                      />
                    ))}
                    {keywords.length > 8 && (
                      <GameChip
                        label={`+${keywords.length - 8}`}
                        size="small"
                        variant="outlined"
                        sx={{ fontSize: '0.65rem', height: 20 }}
                      />
                    )}
                  </Box>
                </Box>
              )}

              {hasKeywords && hasArtifacts && <Divider sx={{ my: 0.5 }} />}

              {/* Artifacts */}
              {hasArtifacts ? (
                filteredArtifacts.length > 0 ? (
                  <ContextualArtifactRenderer
                    artifacts={filteredArtifacts}
                    isLoading={isLoading}
                    maxArtifacts={maxArtifacts}
                    ecosystemSlug={ecosystemSlug}
                    onFillPanel={handleFillPanel}
                    pinnedArtifactIds={pinnedArtifactIds}
                    onTogglePin={onTogglePin}
                  />
                ) : (
                  <Typography variant="caption" color="text.secondary" align="center" sx={{ py: 3, opacity: 0.7 }}>
                    No artifacts match your filter.
                  </Typography>
                )
              ) : isLoading ? (
                <ContextualArtifactRenderer
                  artifacts={[]}
                  isLoading={true}
                  maxArtifacts={3}
                />
              ) : error ? (
                <Box
                  sx={{
                    flex: 1,
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'center',
                    justifyContent: 'center',
                    py: 4,
                    color: 'text.secondary'
                  }}
                >
                  <WarningAmberIcon sx={{ fontSize: 40, mb: 2, opacity: 0.5, color: 'warning.main' }} />
                  <Typography variant="body2" align="center" sx={{ opacity: 0.8, fontSize: '0.85rem' }}>
                    Context analysis is unavailable right now
                  </Typography>
                  <Typography variant="caption" align="center" sx={{ mt: 1, opacity: 0.6 }}>
                    {error}
                  </Typography>
                  {onRefresh && (
                    <Typography
                      variant="caption"
                      align="center"
                      onClick={onRefresh}
                      sx={{
                        mt: 1.5,
                        cursor: 'pointer',
                        color: 'var(--game-primary)',
                        '&:hover': { textDecoration: 'underline' }
                      }}
                    >
                      Try again
                    </Typography>
                  )}
                </Box>
              ) : (
                <Box
                  sx={{
                    flex: 1,
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'center',
                    justifyContent: 'center',
                    py: 4,
                    color: 'text.secondary'
                  }}
                >
                  <AutoStoriesIcon sx={{ fontSize: 40, mb: 2, opacity: 0.3 }} />
                  <Typography variant="body2" align="center" sx={{ opacity: 0.7, fontSize: '0.85rem' }}>
                    Contextual information will appear here
                  </Typography>
                  <Typography variant="caption" align="center" sx={{ mt: 1, opacity: 0.5 }}>
                    Agents, content, definitions, and more
                  </Typography>
                </Box>
              )}
            </Box>
          </Collapse>

          {/* Collapsed indicator */}
          {!expanded && hasArtifacts && (
            <Box 
              sx={{ 
                px: 2, 
                py: 1, 
                display: 'flex', 
                alignItems: 'center', 
                gap: 1,
                cursor: 'pointer',
                '&:hover': { bgcolor: 'action.hover' }
              }}
              onClick={handleToggleExpanded}
            >
              <Typography variant="caption" color="text.secondary">
                {artifacts.length} contextual item{artifacts.length !== 1 ? 's' : ''} available
              </Typography>
            </Box>
          )}
        </>
      )}
    </Paper>
  )
}

export default ContextualArtifactsColumn
