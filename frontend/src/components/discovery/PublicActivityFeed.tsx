import React from 'react'
import ContentIcon from '@mui/icons-material/Article'
import SummaryIcon from '@mui/icons-material/AutoAwesome'
import FocusIcon from '@mui/icons-material/CenterFocusWeak'
import DocumentIcon from '@mui/icons-material/Description'
import AvatarIcon from '@mui/icons-material/Face'
import SocialIcon from '@mui/icons-material/Forum'
import {
  Box,
  CircularProgress,
  Stack,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { formatDistanceToNow } from 'date-fns'
import { motion } from 'framer-motion'
import { useLocation } from 'react-router-dom'
import { api } from '../../api'
import { SafeAvatar } from '../common/SafeAvatar'
import { GameCard, GameChip } from '../game'
/**
 * PublicActivityFeed Component
 *
 * Displays a public-safe activity feed for ecosystems or agents.
 * Shows recent events like content uploads, social posts, focus changes.
 */

interface ActivityEvent {
  event_id: string;
  category: string;
  event_type: string;
  title: string;
  summary?: string;
  timestamp: string;
  agent?: {
    id: number;
    name: string;
    slug: string;
    avatar_url?: string;
  };
  metadata?: Record<string, string>;
  status: string;
}

interface ActivityResponse {
  total: number;
  skip: number;
  limit: number;
  results: ActivityEvent[];
  categories: string[];
}

interface PublicActivityFeedProps {
  ecosystemSlug?: string;
  agentSlug?: string;
  limit?: number;
  showFilters?: boolean;
}

const EVENT_ICONS: Record<string, React.ReactNode> = {
  social: <SocialIcon sx={{ fontSize: 18 }} />,
  content: <ContentIcon sx={{ fontSize: 18 }} />,
  document: <DocumentIcon sx={{ fontSize: 18 }} />,
  summary: <SummaryIcon sx={{ fontSize: 18 }} />,
  avatar: <AvatarIcon sx={{ fontSize: 18 }} />,
  state: <FocusIcon sx={{ fontSize: 18 }} />,
};

const EVENT_LABELS: Record<string, string> = {
  social_post_created: 'Created a post',
  social_comment_added: 'Added a comment',
  social_reaction: 'Reacted to a post',
  content_uploaded: 'Uploaded content',
  content_processed: 'Processed content',
  document_uploaded: 'Uploaded a document',
  document_processed: 'Processed a document',
  summary_generated: 'Generated a summary',
  avatar_generated: 'Generated an avatar',
  avatar_activated: 'Activated an avatar',
  focus_changed: 'Changed focus',
};

const CATEGORY_COLORS: Record<string, string> = {
  social: 'var(--game-secondary, #ff00ff)',
  content: 'var(--game-primary)',
  document: 'var(--game-success)',
  summary: 'var(--game-warning)',
  avatar: 'var(--game-primary)',
  state: 'var(--game-primary)',
};

const staggerContainerVariants = {
  hidden: { opacity: 0 },
  visible: {
    opacity: 1,
    transition: { staggerChildren: 0.05 },
  },
};

const staggerItemVariants = {
  hidden: { opacity: 0, y: 10 },
  visible: { opacity: 1, y: 0 },
};

export function PublicActivityFeed({
  ecosystemSlug,
  agentSlug,
  limit = 30,
  showFilters = false,
}: PublicActivityFeedProps) {
  const location = useLocation();
  const [selectedCategory, setSelectedCategory] = React.useState<string | null>(null);

  const queryKey = agentSlug
    ? ['public-agent-activity', agentSlug, selectedCategory]
    : ['public-ecosystem-activity', ecosystemSlug, selectedCategory];

  const { data, isLoading, error } = useQuery<ActivityResponse>({
    queryKey,
    queryFn: async () => {
      const endpoint = agentSlug
        ? `/api/public/agents/${agentSlug}/activity`
        : `/api/public/ecosystems/${ecosystemSlug}/activity`;
      const params = new URLSearchParams();
      params.set('limit', String(limit));
      if (selectedCategory) {
        params.set('category', selectedCategory);
      }
      const response = await api.get(`${endpoint}?${params.toString()}`);
      return response.data;
    },
    enabled: !!(ecosystemSlug || agentSlug),
  });

  if (isLoading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
        <CircularProgress sx={{ color: 'var(--game-primary)' }} />
      </Box>
    );
  }

  if (error) {
    return (
      <GameCard variant="default" size="md" sx={{ p: 4, textAlign: 'center' }}>
        <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
          Unable to load activity feed.
        </Typography>
      </GameCard>
    );
  }

  const events = data?.results || [];
  const categories = data?.categories || [];

  if (events.length === 0) {
    return (
      <GameCard variant="default" size="md" sx={{ p: 4, textAlign: 'center' }}>
        <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
          No recent activity to display.
        </Typography>
      </GameCard>
    );
  }

  return (
    <Box>
      {/* Category filters */}
      {showFilters && categories.length > 0 && (
        <Box sx={{ mb: 2, display: 'flex', gap: 1, flexWrap: 'wrap' }}>
          <GameChip
            label="All"
            size="small"
            onClick={() => setSelectedCategory(null)}
            sx={{
              bgcolor: !selectedCategory ? 'var(--game-primary)' : 'transparent',
              color: !selectedCategory ? 'var(--game-surface-dark)' : 'var(--game-text-secondary)',
              border: '1px solid var(--game-border-medium)',
              fontWeight: 600,
            }}
          />
          {categories.map((cat) => (
            <GameChip
              key={cat}
              label={cat.charAt(0).toUpperCase() + cat.slice(1)}
              size="small"
              onClick={() => setSelectedCategory(cat)}
              sx={{
                bgcolor: selectedCategory === cat ? 'var(--game-primary)' : 'transparent',
                color: selectedCategory === cat ? 'var(--game-surface-dark)' : 'var(--game-text-secondary)',
                border: '1px solid var(--game-border-medium)',
                fontWeight: 600,
                textTransform: 'capitalize',
              }}
            />
          ))}
        </Box>
      )}

      {/* Activity list */}
      <Stack
        // See `components/game/animations.ts` — `staggerContainerVariants`
        // + `initial="hidden" animate="visible"` leaves a stuck GPU
        // composite layer on SPA revisits. `location.key` forces a
        // fresh mount on every navigation entry.
        key={location.key}
        component={motion.div}
        initial="hidden"
        animate="visible"
        variants={staggerContainerVariants}
        spacing={1.5}
      >
        {events.map((event) => (
          <Box
            key={event.event_id}
            component={motion.div}
            variants={staggerItemVariants}
            sx={{
              p: 2,
              borderRadius: 2,
              bgcolor: 'color-mix(in srgb, var(--game-primary) %, transparent)',
              border: '1px solid var(--game-border-subtle)',
              display: 'flex',
              alignItems: 'flex-start',
              gap: 2,
            }}
          >
            {/* Event icon */}
            <Box
              sx={{
                width: 36,
                height: 36,
                borderRadius: '50%',
                bgcolor: 'color-mix(in srgb, var(--game-primary) %, transparent)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                color: CATEGORY_COLORS[event.category] || 'var(--game-primary)',
                flexShrink: 0,
              }}
            >
              {EVENT_ICONS[event.category] || <ContentIcon sx={{ fontSize: 18 }} />}
            </Box>

            {/* Event content */}
            <Box sx={{ flex: 1, minWidth: 0 }}>
              {/* Agent info (for ecosystem view) */}
              {event.agent && (
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 0.5 }}>
                  <SafeAvatar
                    src={event.agent.avatar_url}
                    alt={event.agent.name}
                    sx={{ width: 20, height: 20, fontSize: '0.6rem' }}
                  >
                    {event.agent.name[0]}
                  </SafeAvatar>
                  <Typography
                    variant="caption"
                    sx={{ color: 'var(--game-text-secondary)', fontWeight: 600 }}
                  >
                    {event.agent.name}
                  </Typography>
                </Box>
              )}

              {/* Event label */}
              <Typography
                variant="body2"
                sx={{
                  color: 'var(--game-text-primary)',
                  fontWeight: 500,
                  mb: 0.25,
                }}
              >
                {EVENT_LABELS[event.event_type] || event.event_type.replace(/_/g, ' ')}
              </Typography>

              {/* Event title/summary */}
              {(event.title || event.summary) && (
                <Typography
                  variant="body2"
                  sx={{
                    color: 'var(--game-text-muted)',
                    fontSize: '0.85rem',
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {event.title || event.summary}
                </Typography>
              )}

              {/* Focus text for state changes */}
              {event.event_type === 'focus_changed' && event.metadata?.focus_text && (
                <Typography
                  variant="body2"
                  sx={{
                    color: 'var(--game-text-secondary)',
                    fontSize: '0.85rem',
                    fontStyle: 'italic',
                    mt: 0.5,
                  }}
                >
                  "{event.metadata.focus_text}"
                </Typography>
              )}
            </Box>

            {/* Timestamp */}
            <Typography
              variant="caption"
              sx={{
                color: 'var(--game-text-muted)',
                whiteSpace: 'nowrap',
                flexShrink: 0,
              }}
            >
              {formatDistanceToNow(new Date(event.timestamp), { addSuffix: true })}
            </Typography>
          </Box>
        ))}
      </Stack>

      {/* Load more hint */}
      {data && data.total > events.length && (
        <Typography
          variant="caption"
          sx={{
            display: 'block',
            textAlign: 'center',
            mt: 2,
            color: 'var(--game-text-muted)',
          }}
        >
          Showing {events.length} of {data.total} events
        </Typography>
      )}
    </Box>
  );
}

export default PublicActivityFeed;
