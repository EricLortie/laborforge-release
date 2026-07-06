import React from 'react'
import { Avatar, Box, Link as MuiLink, Typography } from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { buildResourceUrl } from '../../utils/resourceUrls'

/**
 * ContentByline — renders the attribution line for a public content item.
 *
 * Resolution order:
 *  1. Explicit `byline` override (from Content.byline). Used for guest-author
 *     attribution or pseudonymous work. Rendered as-is, no linking.
 *  2. Author agent (from Content.created_by_agent_id). Rendered as "By <Name>"
 *     with avatar + link to the agent's public page.
 *  3. Fallback to a plain "Author unknown" — only shown when showUnknown=true,
 *     otherwise the component returns null.
 *
 * Publication date: if `publicationDate` is provided, rendered after the
 * author line as a dim second line. Falls back to `uploadedAt` when absent
 * (the public API serialises both and the caller picks).
 */

export interface ContentBylineAgent {
  id: number
  slug: string
  name: string
  display_name?: string | null
  avatar_url?: string | null
  ecosystem_slug?: string | null
}

export interface ContentBylineProps {
  byline?: string | null
  authorAgent?: ContentBylineAgent | null
  publicationDate?: string | null
  uploadedAt?: string | null
  size?: 'small' | 'medium'
  showUnknown?: boolean
  dateLabel?: string
}

function formatDate(iso?: string | null): string | null {
  if (!iso) return null
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return null
  return d.toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' })
}

export function ContentByline({
  byline,
  authorAgent,
  publicationDate,
  uploadedAt,
  size = 'small',
  showUnknown = false,
  dateLabel = 'Published',
}: ContentBylineProps) {
  const displayDate = publicationDate || uploadedAt || null
  const dateText = formatDate(displayDate)

  const typography = size === 'small' ? 'caption' : 'body2'
  const avatarSize = size === 'small' ? 20 : 28

  // Case 1: explicit byline override takes precedence.
  if (byline && byline.trim()) {
    return (
      <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.25 }}>
        <Typography variant={typography} color="text.secondary" sx={{ fontStyle: 'italic' }}>
          {byline}
        </Typography>
        {dateText && (
          <Typography variant="caption" color="text.disabled">
            {dateLabel} {dateText}
          </Typography>
        )}
      </Box>
    )
  }

  // Case 2: author agent — link to public agent page if ecosystem_slug is known.
  if (authorAgent) {
    const name = authorAgent.display_name || authorAgent.name
    const href = authorAgent.ecosystem_slug
      ? buildResourceUrl('agent', authorAgent.slug, authorAgent.ecosystem_slug, { useSlug: true })
      : `/discover/agents/${authorAgent.slug}`
    return (
      <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.25 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          {authorAgent.avatar_url && (
            <Avatar
              src={authorAgent.avatar_url}
              alt={name}
              sx={{ width: avatarSize, height: avatarSize }}
            />
          )}
          <Typography variant={typography} color="text.secondary">
            By{' '}
            <MuiLink component={RouterLink} to={href} underline="hover" color="inherit">
              {name}
            </MuiLink>
          </Typography>
        </Box>
        {dateText && (
          <Typography variant="caption" color="text.disabled">
            {dateLabel} {dateText}
          </Typography>
        )}
      </Box>
    )
  }

  // Case 3: unknown author
  if (!showUnknown) return null
  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.25 }}>
      <Typography variant={typography} color="text.disabled">
        Author unknown
      </Typography>
      {dateText && (
        <Typography variant="caption" color="text.disabled">
          {dateLabel} {dateText}
        </Typography>
      )}
    </Box>
  )
}

export default ContentByline
