/**
 * Presentation helpers for the generalized link system: icon resolution + label
 * / handle / tooltip derivation + sorting. Extracted from the original profile
 * `EntityLinks` so every link surface (profiles, agents, ecosystems, donate)
 * resolves icons and labels identically.
 *
 * Icon strategy: MUI Material Icons cover common platforms directly (GitHub,
 * LinkedIn, X, YouTube, Email, RSS). Platform-specific marks not in MUI's set
 * (Substack, Bluesky, Mastodon, Ko-fi, itch.io, …) fall back to a
 * category-appropriate icon; the label + tooltip identify the platform. A
 * link's own `metadata.favicon_url` (once unfurled) takes precedence in
 * `LinkCard`, so this is only the no-metadata fallback.
 */
import React from 'react'
import GitHubIcon from '@mui/icons-material/GitHub'
import LinkIcon from '@mui/icons-material/Language'
import LinkedInIcon from '@mui/icons-material/LinkedIn'
import TwitterIcon from '@mui/icons-material/Twitter'
import ArticleIcon from '@mui/icons-material/Article'
import YouTubeIcon from '@mui/icons-material/YouTube'
import EmailIcon from '@mui/icons-material/Email'
import RssIcon from '@mui/icons-material/RssFeed'
import MusicNoteIcon from '@mui/icons-material/MusicNote'
import ArtIcon from '@mui/icons-material/Brush'
import CodeIcon from '@mui/icons-material/Code'
import PhotoIcon from '@mui/icons-material/PhotoCamera'
import VideoIcon from '@mui/icons-material/PlayCircle'
import FavoriteIcon from '@mui/icons-material/Favorite'
import SportsEsportsIcon from '@mui/icons-material/SportsEsports'
import type { DisplayLink } from './types'

const slugToIcon: Record<string, React.ReactNode> = {
  github: <GitHubIcon />,
  gitlab: <CodeIcon />,
  linkedin: <LinkedInIcon />,
  x: <TwitterIcon />,
  twitter: <TwitterIcon />,
  youtube: <YouTubeIcon />,
  email: <EmailIcon />,
  rss: <RssIcon />,
  instagram: <PhotoIcon />,
  vimeo: <VideoIcon />,
  twitch: <VideoIcon />,
  // crowdfunding / support platforms
  kofi: <FavoriteIcon />,
  patreon: <FavoriteIcon />,
  opencollective: <FavoriteIcon />,
  liberapay: <FavoriteIcon />,
  buymeacoffee: <FavoriteIcon />,
  kickstarter: <FavoriteIcon />,
  indiegogo: <FavoriteIcon />,
  itch: <SportsEsportsIcon />,
  steam: <SportsEsportsIcon />,
}

const categoryToIcon: Record<string, React.ReactNode> = {
  code: <CodeIcon />,
  writing: <ArticleIcon />,
  music: <MusicNoteIcon />,
  audio: <MusicNoteIcon />,
  video: <VideoIcon />,
  art: <ArtIcon />,
  professional: <LinkedInIcon />,
  social: <LinkIcon />,
  support: <FavoriteIcon />,
  crowdfunding: <FavoriteIcon />,
  gaming: <SportsEsportsIcon />,
  misc: <LinkIcon />,
  custom: <LinkIcon />,
}

/** MUI fallback icon for a link (when no favicon has been unfurled). */
export function getLinkIcon(link: DisplayLink): React.ReactNode {
  const platform = link.platform
  if (platform) {
    const direct = slugToIcon[platform.slug]
    if (direct) return direct
    const byCategory = categoryToIcon[platform.category]
    if (byCategory) return byCategory
  }
  return <LinkIcon />
}

function hostnameOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return url
  }
}

/** Display label: explicit override → platform name → unfurl site/title → host. */
export function getLinkLabel(link: DisplayLink): string {
  if (link.display_label && link.display_label.trim()) return link.display_label.trim()
  if (link.platform?.display_name) return link.platform.display_name
  if (link.metadata?.site_name) return link.metadata.site_name
  if (link.metadata?.title) return link.metadata.title
  return hostnameOf(link.url)
}

/** Secondary line: the path/handle (or host) — the "@you" under the label. */
export function getLinkHandle(link: DisplayLink): string {
  try {
    const u = new URL(link.url)
    const path = u.pathname.replace(/^\/+|\/+$/g, '')
    return path || u.hostname.replace(/^www\./, '')
  } catch {
    return link.url
  }
}

export function getLinkTooltip(link: DisplayLink): string {
  const label = getLinkLabel(link)
  const host = hostnameOf(link.url)
  return label === host ? link.url : `${label} — ${link.url}`
}

/** Pinned first, then by `display_order`, then by id. `pinnedOnly` filters out the rest. */
export function sortLinks(links: DisplayLink[], pinnedOnly = false): DisplayLink[] {
  let entries = (links || []).slice()
  if (pinnedOnly) entries = entries.filter((l) => !!l.pinned)
  entries.sort((a, b) => {
    const ap = a.pinned ? 1 : 0
    const bp = b.pinned ? 1 : 0
    if (ap !== bp) return bp - ap
    const ao = a.display_order ?? 100
    const bo = b.display_order ?? 100
    if (ao !== bo) return ao - bo
    return String(a.id).localeCompare(String(b.id))
  })
  return entries
}
