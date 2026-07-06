import React, { useMemo } from 'react'
import GitHubIcon from '@mui/icons-material/GitHub'
import LinkIcon from '@mui/icons-material/Language'
import LinkedInIcon from '@mui/icons-material/LinkedIn'
import TwitterIcon from '@mui/icons-material/Twitter'
import { Box, IconButton, Typography, type SxProps, type Theme } from '@mui/material'
import { GameCard, GameTooltip } from '../../game'

export type PublicProfileSocialLinkVariant = 'icons' | 'cards'

export interface PublicProfileSocialLinksProps {
  socialLinks: Record<string, string>
  variant?: PublicProfileSocialLinkVariant
  sx?: SxProps<Theme>
  agentSection?: string
}

const socialIcons: Record<string, React.ReactNode> = {
  github: <GitHubIcon />,
  twitter: <TwitterIcon />,
  linkedin: <LinkedInIcon />,
  x: <TwitterIcon />,
}

function getSocialIcon(platform: string): React.ReactNode {
  const key = platform.toLowerCase()
  return socialIcons[key] || <LinkIcon />
}

function getSocialUrl(platform: string, handle: string): string {
  const key = platform.toLowerCase()
  if (handle.startsWith('http://') || handle.startsWith('https://')) {
    return handle
  }
  switch (key) {
    case 'github':
      return `https://github.com/${handle}`
    case 'twitter':
    case 'x':
      return `https://x.com/${handle}`
    case 'linkedin':
      return `https://linkedin.com/in/${handle}`
    default:
      return handle.startsWith('http') ? handle : `https://${handle}`
  }
}

export function PublicProfileSocialLinks({
  socialLinks,
  variant = 'icons',
  sx,
  agentSection = 'social',
}: PublicProfileSocialLinksProps) {
  const entries = useMemo(
    () =>
      Object.entries(socialLinks).filter(
        ([platform, handle]) => platform.trim().length > 0 && handle.trim().length > 0
      ),
    [socialLinks]
  )

  if (entries.length === 0) {
    return null
  }

  if (variant === 'cards') {
    return (
      <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1, ...sx }}>
        {entries.map(([platform, handle]) => (
          <GameCard
            key={platform}
            variant="default"
            size="sm"
            interactive
            sx={{ p: 1.5 }}
            onClick={() => window.open(getSocialUrl(platform, handle), '_blank', 'noopener,noreferrer')}
            agentId={`social-${platform}`}
            agentContext={{ section: agentSection }}
          >
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
              <Box sx={{ color: 'var(--game-accent)' }}>{getSocialIcon(platform)}</Box>
              <Box sx={{ flex: 1, minWidth: 0 }}>
                <Typography
                  variant="body2"
                  sx={{
                    color: 'var(--game-text-primary)',
                    fontWeight: 500,
                    textTransform: 'capitalize',
                  }}
                >
                  {platform}
                </Typography>
                <Typography
                  variant="caption"
                  sx={{
                    color: 'var(--game-text-muted)',
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                    display: 'block',
                  }}
                >
                  {handle}
                </Typography>
              </Box>
            </Box>
          </GameCard>
        ))}
      </Box>
    )
  }

  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, ...sx }}>
      {entries.map(([platform, handle]) => (
        <GameTooltip key={platform} title={`${platform}: ${handle}`}>
          <IconButton
            component="a"
            href={getSocialUrl(platform, handle)}
            target="_blank"
            rel="noopener noreferrer"
            sx={{
              color: 'var(--game-text-muted)',
              '&:hover': {
                color: 'var(--game-accent)',
                bgcolor: 'rgba(var(--game-accent-rgb), 0.1)',
              },
            }}
            data-agent-id={`social-${platform}`}
            data-agent-section={agentSection}
          >
            {getSocialIcon(platform)}
          </IconButton>
        </GameTooltip>
      ))}
    </Box>
  )
}

export default PublicProfileSocialLinks
