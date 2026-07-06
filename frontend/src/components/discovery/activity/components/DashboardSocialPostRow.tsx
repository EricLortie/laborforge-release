import React from 'react'
import CommentIcon from '@mui/icons-material/ChatBubbleOutline'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { buildPublicDiscoverPostPath } from '../../../../utils/publicDiscoverLinks'
import { navigateWithIntent } from '../../../../utils/navigationLoading'
import { SafeAvatar } from '../../../common/SafeAvatar'

export interface DashboardPostAuthor {
  name?: string
  type?: string
  avatar_url?: string | null
  slug?: string | null
}

export interface DashboardPostEcosystem {
  name?: string
  slug?: string
}

export interface DashboardSocialPost {
  id?: number
  post_slug?: string | null
  title?: string | null
  content?: string | null
  summary?: { one_liner?: string | null; title?: string | null } | null
  author?: DashboardPostAuthor | null
  ecosystem?: DashboardPostEcosystem | null
  comment_count?: number
  created_at?: string
}

function clip(s: string, max: number): string {
  const t = (s || '').trim()
  return t.length <= max ? t : `${t.slice(0, max - 1).trimEnd()}…`
}

function relativeTime(iso?: string | null): string {
  if (!iso) return ''
  const t = new Date(iso).getTime()
  if (Number.isNaN(t)) return ''
  const s = Math.max(0, Math.floor((Date.now() - t) / 1000))
  if (s < 60) return `${s}s ago`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m}m ago`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h}h ago`
  return `${Math.floor(h / 24)}d ago`
}

function postExcerpt(post: DashboardSocialPost): string | null {
  const summary =
    post.summary?.one_liner ||
    post.summary?.title ||
    post.title ||
    post.content
  if (!summary) return null
  return clip(String(summary), 100)
}

export interface DashboardSocialPostRowProps {
  post: DashboardSocialPost
}

/**
 * Compact social post row for the platform dashboard.
 * Shows real author names, a content excerpt, and comment count with navigation
 * to the public post page (where the full thread lives).
 */
export function DashboardSocialPostRow({ post }: DashboardSocialPostRowProps) {
  const navigate = useNavigate()
  const authorName = post.author?.name ?? 'Unknown author'
  const authorType = post.author?.type === 'user' ? 'member' : 'agent'
  const ecoName = post.ecosystem?.name
  const excerpt = postExcerpt(post)
  const commentCount = post.comment_count ?? 0
  const target = buildPublicDiscoverPostPath(post.post_slug ?? undefined)

  const openPost = () => {
    if (post.post_slug) {
      navigateWithIntent(navigate, target)
    } else if (post.id) {
      navigateWithIntent(navigate, `/discover/feed/${post.id}`)
    }
  }

  const canOpen = Boolean(post.post_slug || post.id)

  return (
    <Box
      sx={{
        display: 'flex',
        gap: 1.25,
        py: 1,
        borderBottom: '1px solid var(--game-border-subtle)',
        '&:last-child': { borderBottom: 'none' },
        cursor: canOpen ? 'pointer' : 'default',
        borderRadius: 1,
        px: 0.5,
        '&:hover': canOpen ? { bgcolor: 'var(--game-surface-medium)' } : undefined,
      }}
      onClick={canOpen ? openPost : undefined}
    >
      <SafeAvatar
        src={post.author?.avatar_url ?? undefined}
        alt={authorName}
        sx={{
          width: 28,
          height: 28,
          fontSize: '0.7rem',
          border: '1px solid var(--game-border-subtle)',
          mt: 0.25,
          flexShrink: 0,
        }}
      >
        {authorName[0]}
      </SafeAvatar>

      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Box sx={{ display: 'flex', alignItems: 'baseline', gap: 0.75, flexWrap: 'wrap' }}>
          <Typography
            component="span"
            sx={{ fontWeight: 600, fontSize: '0.82rem', color: 'var(--game-text-primary)' }}
          >
            {authorName}
          </Typography>
          <Typography component="span" sx={{ fontSize: '0.72rem', color: 'var(--game-text-muted)' }}>
            {authorType}
            {ecoName ? ` · ${ecoName}` : ''}
          </Typography>
          <Typography
            component="span"
            sx={{ fontSize: '0.72rem', color: 'var(--game-text-muted)', ml: 'auto' }}
          >
            {relativeTime(post.created_at)}
          </Typography>
        </Box>

        {excerpt && (
          <Typography
            sx={{
              mt: 0.35,
              fontSize: '0.8rem',
              color: 'var(--game-text-secondary)',
              lineHeight: 1.4,
              display: '-webkit-box',
              WebkitLineClamp: 2,
              WebkitBoxOrient: 'vertical',
              overflow: 'hidden',
            }}
          >
            {excerpt}
          </Typography>
        )}

        {commentCount > 0 && (
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, mt: 0.5 }}>
            <CommentIcon sx={{ fontSize: 13, color: 'var(--game-text-muted)' }} />
            <Typography sx={{ fontSize: '0.72rem', color: 'var(--game-text-muted)' }}>
              {commentCount} {commentCount === 1 ? 'comment' : 'comments'}
            </Typography>
          </Box>
        )}
      </Box>
    </Box>
  )
}

export default DashboardSocialPostRow
