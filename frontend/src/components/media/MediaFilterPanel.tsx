import React, { useCallback } from 'react'
import AvatarIcon from '@mui/icons-material/AccountCircle'
import HeroIcon from '@mui/icons-material/Article'
import AttachmentIcon from '@mui/icons-material/AttachFile'
import GeneratedIcon from '@mui/icons-material/AutoAwesome'
import EcosystemIcon from '@mui/icons-material/Business'
import LogoIcon from '@mui/icons-material/Business'
import GalleryIcon from '@mui/icons-material/Collections'
import DocumentIcon from '@mui/icons-material/Description'
import ImageIcon from '@mui/icons-material/Image'
import SearchIcon from '@mui/icons-material/Search'
import CoverIcon from '@mui/icons-material/Wallpaper'
import {
  Box,
  FormControl,
  InputAdornment,
  InputLabel,
  ListItemIcon,
  ListItemText,
  MenuItem,
  Select,
  Stack,
  TextField
} from '@mui/material'
import { api } from '../../api'
import type { MediaFilters, MediaType } from '../../types/media'
import { AsyncSearchAutocomplete, SearchOption } from '../common/AsyncSearchAutocomplete'
/**
 * MediaFilterPanel Component
 *
 * Filter panel for media discovery with search, kind, ecosystem, and sort options.
 * Uses async autocomplete for ecosystem filter to support large-scale deployments.
 */



// Get display info for lf_kind - matches ImageCard implementation
function getKindDisplayInfo(kind: string): { label: string; icon: React.ReactNode } {
  const k = kind?.toLowerCase() || ''
  if (k === 'avatar') return { label: 'Avatar', icon: <AvatarIcon fontSize="small" /> }
  if (k === 'logo') return { label: 'Logo', icon: <LogoIcon fontSize="small" /> }
  if (k === 'cover_photo' || k === 'branding') return { label: 'Cover', icon: <CoverIcon fontSize="small" /> }
  if (k === 'generated' || k === 'generated_image') return { label: 'AI Generated', icon: <GeneratedIcon fontSize="small" /> }
  if (k === 'hero_image') return { label: 'Hero Image', icon: <HeroIcon fontSize="small" /> }
  if (k === 'gallery') return { label: 'Gallery', icon: <GalleryIcon fontSize="small" /> }
  if (k === 'document' || k === 'authored_document' || k === 'vector_source') return { label: 'Document', icon: <DocumentIcon fontSize="small" /> }
  if (k === 'chat_attachment') return { label: 'Attachment', icon: <AttachmentIcon fontSize="small" /> }
  // Fallback
  const displayKind = kind.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase())
  return { label: displayKind || 'Other', icon: <ImageIcon fontSize="small" /> }
}

export interface MediaFilterPanelProps {
  mediaType: MediaType
  search: string
  onSearchChange: (value: string) => void
  selectedKind: string
  onKindChange: (value: string) => void
  selectedEcosystem?: string
  onEcosystemChange?: (value: string) => void
  sortBy: string
  onSortChange: (value: string) => void
  filters?: MediaFilters | null
  /** Whether to show the kind filter */
  showKindFilter?: boolean
  /** Whether to show the ecosystem filter */
  showEcosystemFilter?: boolean
  /** Whether this is in a compact view (e.g., tab) */
  compact?: boolean
}

const SORT_OPTIONS = [
  { value: 'recent', label: 'Most Recent' },
  { value: 'alphabetical', label: 'A-Z' },
  { value: 'size', label: 'Largest First' },
]

export function MediaFilterPanel({
  mediaType,
  search,
  onSearchChange,
  selectedKind,
  onKindChange,
  selectedEcosystem = '',
  onEcosystemChange,
  sortBy,
  onSortChange,
  filters,
  showKindFilter = true,
  showEcosystemFilter = true,
  compact = false,
}: MediaFilterPanelProps) {
  const kinds = filters?.kinds || []

  // Async search function for ecosystems - scales to tens of thousands
  const searchEcosystems = useCallback(async (query: string): Promise<SearchOption[]> => {
    try {
      const params: Record<string, string> = {
        limit: '20',
        sort_by: query ? 'alphabetical' : 'popular',
      }
      if (query) {
        params.search = query
      }
      const response = await api.get('/api/public/ecosystems', { params })
      const responseData = response.data
      const ecosystems = Array.isArray(responseData)
        ? responseData
        : Array.isArray(responseData?.ecosystems)
          ? responseData.ecosystems
          : Array.isArray(responseData?.results)
            ? responseData.results
            : []

      return ecosystems.map((eco: any) => ({
        id: eco.slug,
        label: eco.name,
        secondary: eco.agent_count ? `${eco.agent_count} agents` : undefined,
        icon: <EcosystemIcon fontSize="small" />,
      }))
    } catch (error) {
      console.error('Failed to search ecosystems:', error)
      return []
    }
  }, [])

  return (
    <Stack
      direction={compact ? 'column' : 'row'}
      spacing={2}
      sx={{
        mb: compact ? 2 : 3,
        flexWrap: 'wrap',
        alignItems: compact ? 'stretch' : 'flex-end',
      }}
    >
      {/* Search */}
      <TextField
        placeholder={`Search ${mediaType} by title or filename...`}
        value={search}
        onChange={(e) => onSearchChange(e.target.value)}
        size="small"
        sx={{
          flex: compact ? 'auto' : '1 1 360px',
          minWidth: compact ? '100%' : 280,
          maxWidth: compact ? '100%' : 520,
          '& .MuiOutlinedInput-root': {
            bgcolor: 'var(--game-surface-dark)',
            minHeight: 40,
            '& fieldset': {
              borderColor: 'var(--game-border-subtle)',
            },
            '&:hover fieldset': {
              borderColor: 'var(--game-border-medium)',
            },
            '&.Mui-focused fieldset': {
              borderColor: 'var(--game-primary)',
            },
          },
          '& .MuiInputBase-input': {
            color: 'var(--game-text-primary)',
          },
        }}
        InputProps={{
          startAdornment: (
            <InputAdornment position="start">
              <SearchIcon sx={{ color: 'var(--game-text-muted)' }} />
            </InputAdornment>
          ),
        }}
      />

      {/* Ecosystem Filter - async search for scalability */}
      {showEcosystemFilter && onEcosystemChange && (
        <AsyncSearchAutocomplete
          value={selectedEcosystem}
          onChange={onEcosystemChange}
          searchFn={searchEcosystems}
          placeholder="Search ecosystems..."
          label="Ecosystem"
          allOptionLabel="All Ecosystems"
          compact={compact}
        />
      )}

      {/* Kind Filter */}
      {showKindFilter && kinds.length > 0 && (
        <FormControl
          size="small"
          sx={{
            minWidth: { xs: '100%', sm: 190 },
            '& .MuiOutlinedInput-root': {
              bgcolor: 'var(--game-surface-dark)',
              minHeight: 40,
              '& fieldset': {
                borderColor: 'var(--game-border-subtle)',
              },
              '&:hover fieldset': {
                borderColor: 'var(--game-border-medium)',
              },
              '&.Mui-focused fieldset': {
                borderColor: 'var(--game-primary)',
              },
            },
            '& .MuiInputBase-input': {
              color: 'var(--game-text-primary)',
            },
            '& .MuiInputLabel-root': {
              color: 'var(--game-text-secondary)',
            },
            '& .MuiSelect-icon': {
              color: 'var(--game-text-muted)',
            },
          }}
        >
          <InputLabel>Type</InputLabel>
          <Select
            value={selectedKind}
            onChange={(e) => onKindChange(e.target.value)}
            label="Type"
            renderValue={(value) => {
              if (!value) return 'All Types'
              return getKindDisplayInfo(value).label
            }}
          >
            <MenuItem value="">
              <ListItemIcon sx={{ color: 'var(--game-text-muted)', minWidth: 36 }}>
                <ImageIcon fontSize="small" />
              </ListItemIcon>
              <ListItemText>All Types</ListItemText>
            </MenuItem>
            {kinds.map((kind) => {
              const info = getKindDisplayInfo(kind)
              return (
                <MenuItem key={kind} value={kind}>
                  <ListItemIcon sx={{ color: 'var(--game-primary)', minWidth: 36 }}>
                    {info.icon}
                  </ListItemIcon>
                  <ListItemText>{info.label}</ListItemText>
                </MenuItem>
              )
            })}
          </Select>
        </FormControl>
      )}

      {/* Sort */}
      <FormControl
        size="small"
        sx={{
          minWidth: { xs: '100%', sm: 180 },
          '& .MuiOutlinedInput-root': {
            bgcolor: 'var(--game-surface-dark)',
            minHeight: 40,
            '& fieldset': {
              borderColor: 'var(--game-border-subtle)',
            },
            '&:hover fieldset': {
              borderColor: 'var(--game-border-medium)',
            },
            '&.Mui-focused fieldset': {
              borderColor: 'var(--game-primary)',
            },
          },
          '& .MuiInputBase-input': {
            color: 'var(--game-text-primary)',
          },
          '& .MuiInputLabel-root': {
            color: 'var(--game-text-secondary)',
          },
          '& .MuiSelect-icon': {
            color: 'var(--game-text-muted)',
          },
        }}
      >
        <InputLabel>Sort</InputLabel>
        <Select
          value={sortBy}
          onChange={(e) => onSortChange(e.target.value)}
          label="Sort"
        >
          {SORT_OPTIONS.map((option) => (
            <MenuItem key={option.value} value={option.value}>
              {option.label}
            </MenuItem>
          ))}
        </Select>
      </FormControl>
    </Stack>
  )
}

export default MediaFilterPanel
