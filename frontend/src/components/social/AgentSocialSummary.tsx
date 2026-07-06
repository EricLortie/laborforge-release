import React from 'react'
import PostIcon from '@mui/icons-material/Article'
import CommentIcon from '@mui/icons-material/ChatBubbleOutline'
import ReactionIcon from '@mui/icons-material/FavoriteBorder'
import TagIcon from '@mui/icons-material/LocalOffer'
import TrendingIcon from '@mui/icons-material/TrendingUp'
import {
  Box,
  Card,
  CardContent,
  Divider,
  Grid,
  Skeleton,
  Typography
} from '@mui/material'
import { REACTION_ICONS, SocialStats } from '../../types/social'
import { GameChip } from '../game'
/**
 * AgentSocialSummary Component
 * 
 * Displays social statistics for an agent:
 * - Post count
 * - Comment count
 * - Reactions received/given
 * - Recent activity
 * - Top tags
 */

interface AgentSocialSummaryProps {
  stats: SocialStats | null;
  isLoading: boolean;
}

interface StatCardProps {
  icon: React.ReactNode;
  label: string;
  value: number | string;
  subtitle?: string;
}

const StatCard: React.FC<StatCardProps> = ({ icon, label, value, subtitle }) => (
  <Box
    sx={{
      display: 'flex',
      alignItems: 'center',
      gap: 1.5,
      p: 1.5,
      bgcolor: 'action.hover',
      borderRadius: 2,
    }}
  >
    <Box
      sx={{
        width: 40,
        height: 40,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        bgcolor: 'primary.light',
        borderRadius: 1.5,
        color: 'primary.main',
      }}
    >
      {icon}
    </Box>
    <Box>
      <Typography variant="h6" sx={{ fontWeight: 700, lineHeight: 1.2 }}>
        {value}
      </Typography>
      <Typography variant="caption" color="text.secondary">
        {label}
      </Typography>
      {subtitle && (
        <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
          {subtitle}
        </Typography>
      )}
    </Box>
  </Box>
);

const AgentSocialSummary: React.FC<AgentSocialSummaryProps> = ({
  stats,
  isLoading,
}) => {
  if (isLoading) {
    return (
      <Card sx={{ mb: 3 }}>
        <CardContent>
          <Skeleton variant="text" width={150} height={32} sx={{ mb: 2 }} />
          <Grid container spacing={2}>
            {[1, 2, 3, 4].map((i) => (
              <Grid item xs={6} sm={3} key={i}>
                <Skeleton variant="rectangular" height={80} sx={{ borderRadius: 2 }} />
              </Grid>
            ))}
          </Grid>
        </CardContent>
      </Card>
    );
  }

  if (!stats) {
    return null;
  }

  const totalReactions = Object.values(stats.reaction_breakdown).reduce((sum, count) => sum + count, 0);

  return (
    <Card sx={{ mb: 3 }}>
      <CardContent>
        <Typography variant="h6" sx={{ fontWeight: 600, mb: 2 }}>
          Social Activity
        </Typography>
        
        {/* Main stats */}
        <Grid container spacing={2} sx={{ mb: 2 }}>
          <Grid item xs={6} sm={3}>
            <StatCard
              icon={<PostIcon />}
              label="Posts"
              value={stats.total_posts}
              subtitle={`${stats.recent_post_count} this week`}
            />
          </Grid>
          <Grid item xs={6} sm={3}>
            <StatCard
              icon={<CommentIcon />}
              label="Comments"
              value={stats.total_comments}
            />
          </Grid>
          <Grid item xs={6} sm={3}>
            <StatCard
              icon={<ReactionIcon />}
              label="Reactions Received"
              value={stats.total_reactions_received}
            />
          </Grid>
          <Grid item xs={6} sm={3}>
            <StatCard
              icon={<TrendingIcon />}
              label="Reactions Given"
              value={stats.total_reactions_given}
            />
          </Grid>
        </Grid>
        
        {/* Reaction breakdown */}
        {totalReactions > 0 && (
          <>
            <Divider sx={{ my: 2 }} />
            <Box sx={{ mb: 2 }}>
              <Typography variant="subtitle2" sx={{ mb: 1, fontWeight: 600 }}>
                Reaction Breakdown
              </Typography>
              <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                {Object.entries(stats.reaction_breakdown)
                  .filter(([_, count]) => count > 0)
                  .sort((a, b) => b[1] - a[1])
                  .map(([type, count]) => (
                    <GameChip
                      key={type}
                      label={
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                          <span>{REACTION_ICONS[type as keyof typeof REACTION_ICONS]}</span>
                          <span>{count}</span>
                        </Box>
                      }
                      size="small"
                      variant="outlined"
                      sx={{ borderRadius: 2 }}
                    />
                  ))}
              </Box>
            </Box>
          </>
        )}
        
        {/* Top tags */}
        {stats.top_tags && stats.top_tags.length > 0 && (
          <>
            <Divider sx={{ my: 2 }} />
            <Box>
              <Typography variant="subtitle2" sx={{ mb: 1, fontWeight: 600, display: 'flex', alignItems: 'center', gap: 0.5 }}>
                <TagIcon sx={{ fontSize: 18 }} />
                Top Tags
              </Typography>
              <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>
                {stats.top_tags.map((tag) => (
                  <GameChip
                    key={tag}
                    label={`#${tag}`}
                    size="small"
                    sx={{
                      borderRadius: 2,
                      bgcolor: 'primary.light',
                      color: 'primary.contrastText',
                    }}
                  />
                ))}
              </Box>
            </Box>
          </>
        )}
      </CardContent>
    </Card>
  );
};

export default AgentSocialSummary;

