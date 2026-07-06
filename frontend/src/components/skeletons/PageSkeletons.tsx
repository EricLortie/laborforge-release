import React from 'react'
import {
  Box,
  Card,
  CardContent,
  Grid,
  Paper,
  Skeleton
} from '@mui/material'
import { useMarkRouteReady } from '../../stores/routeLoadingStore'
/**
 * PageSkeletons - Reusable loading skeleton components for Suspense boundaries
 *
 * These components match the structure of their corresponding pages to provide
 * a smooth loading experience when using React Query v5's useSuspenseQuery.
 */



/**
 * AgentViewPageSkeleton - Loading skeleton for AgentViewPage
 *
 * Matches the structure of the agent view page with placeholder skeletons.
 */
export function AgentViewPageSkeleton() {
  return (
    <Box sx={{ p: 3 }}>
      {/* Header */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, mb: 3 }}>
        <Skeleton variant="circular" width={40} height={40} />
        <Box sx={{ flex: 1 }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
            <Skeleton variant="text" width={200} height={40} />
            <Skeleton variant="rectangular" width={60} height={30} sx={{ borderRadius: 1 }} />
          </Box>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
            <Skeleton variant="text" width={100} />
            <Skeleton variant="text" width={80} />
          </Box>
        </Box>
      </Box>

      <Grid container spacing={3}>
        {/* Agent Autonomy Section */}
        <Grid item xs={12}>
          <Paper sx={{ p: 3 }}>
            <Skeleton variant="text" width={250} height={32} />
            <Skeleton variant="text" width="60%" height={20} sx={{ mt: 1 }} />
            <Box sx={{ mt: 3 }}>
              <Grid container spacing={2}>
                <Grid item xs={12} md={6}>
                  <Card variant="outlined">
                    <CardContent>
                      <Skeleton variant="text" width={150} height={24} />
                      <Skeleton variant="text" width="80%" height={18} sx={{ mt: 1 }} />
                      <Skeleton variant="rectangular" width={100} height={36} sx={{ mt: 2, borderRadius: 1 }} />
                    </CardContent>
                  </Card>
                </Grid>
                <Grid item xs={12} md={6}>
                  <Card variant="outlined">
                    <CardContent>
                      <Skeleton variant="text" width={150} height={24} />
                      <Skeleton variant="text" width="80%" height={18} sx={{ mt: 1 }} />
                      <Skeleton variant="rectangular" width={100} height={36} sx={{ mt: 2, borderRadius: 1 }} />
                    </CardContent>
                  </Card>
                </Grid>
              </Grid>
            </Box>
          </Paper>
        </Grid>

        {/* Jobs Panel */}
        <Grid item xs={12}>
          <Paper sx={{ p: 3 }}>
            <Skeleton variant="text" width={180} height={28} />
            <Skeleton variant="rectangular" width="100%" height={100} sx={{ mt: 2, borderRadius: 1 }} />
          </Paper>
        </Grid>

        {/* Chat CTA */}
        <Grid item xs={12}>
          <Paper sx={{ p: 3 }}>
            <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <Box>
                <Skeleton variant="text" width={300} height={32} />
                <Skeleton variant="text" width={200} height={20} sx={{ mt: 1 }} />
              </Box>
              <Skeleton variant="rectangular" width={160} height={48} sx={{ borderRadius: 1 }} />
            </Box>
          </Paper>
        </Grid>

        {/* Main Content - 2 Column */}
        <Grid item xs={12} md={8}>
          <Paper sx={{ p: 3 }}>
            <Skeleton variant="text" width={180} height={28} />
            <Grid container spacing={2} sx={{ mt: 1 }}>
              <Grid item xs={6}>
                <Skeleton variant="text" width={100} height={18} />
                <Skeleton variant="text" width={120} height={20} />
              </Grid>
              <Grid item xs={6}>
                <Skeleton variant="text" width={100} height={18} />
                <Skeleton variant="text" width={120} height={20} />
              </Grid>
              <Grid item xs={6}>
                <Skeleton variant="text" width={100} height={18} />
                <Skeleton variant="text" width={120} height={20} />
              </Grid>
              <Grid item xs={6}>
                <Skeleton variant="text" width={100} height={18} />
                <Skeleton variant="text" width={120} height={20} />
              </Grid>
            </Grid>
          </Paper>
        </Grid>

        {/* Sidebar */}
        <Grid item xs={12} md={4}>
          <Paper sx={{ p: 3 }}>
            <Skeleton variant="text" width={120} height={24} />
            <Skeleton variant="rectangular" width="100%" height={80} sx={{ mt: 2, borderRadius: 1 }} />
          </Paper>
        </Grid>
      </Grid>
    </Box>
  );
}

/**
 * ConversationPageSkeleton - Loading skeleton for conversation/chat pages
 */
export function ConversationPageSkeleton() {
  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%', p: 2 }}>
      {/* Header */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, mb: 2 }}>
        <Skeleton variant="circular" width={48} height={48} />
        <Box sx={{ flex: 1 }}>
          <Skeleton variant="text" width={150} height={24} />
          <Skeleton variant="text" width={100} height={18} />
        </Box>
      </Box>

      {/* Messages area */}
      <Box sx={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 2 }}>
        {/* User message */}
        <Box sx={{ display: 'flex', justifyContent: 'flex-end' }}>
          <Skeleton
            variant="rectangular"
            width="60%"
            height={60}
            sx={{ borderRadius: 2 }}
          />
        </Box>
        {/* Assistant message */}
        <Box sx={{ display: 'flex', justifyContent: 'flex-start' }}>
          <Skeleton
            variant="rectangular"
            width="70%"
            height={100}
            sx={{ borderRadius: 2 }}
          />
        </Box>
        {/* User message */}
        <Box sx={{ display: 'flex', justifyContent: 'flex-end' }}>
          <Skeleton
            variant="rectangular"
            width="50%"
            height={40}
            sx={{ borderRadius: 2 }}
          />
        </Box>
      </Box>

      {/* Input area */}
      <Box sx={{ mt: 2 }}>
        <Skeleton variant="rectangular" width="100%" height={56} sx={{ borderRadius: 2 }} />
      </Box>
    </Box>
  );
}

/**
 * DashboardSkeleton - Loading skeleton for dashboard pages
 */
export function DashboardSkeleton() {
  return (
    <Box sx={{ p: 3 }}>
      {/* Title */}
      <Skeleton variant="text" width={200} height={40} sx={{ mb: 3 }} />

      {/* Stats cards */}
      <Grid container spacing={3} sx={{ mb: 3 }}>
        {[1, 2, 3, 4].map((i) => (
          <Grid item xs={12} sm={6} md={3} key={i}>
            <Card>
              <CardContent>
                <Skeleton variant="text" width={80} height={18} />
                <Skeleton variant="text" width={60} height={36} sx={{ mt: 1 }} />
              </CardContent>
            </Card>
          </Grid>
        ))}
      </Grid>

      {/* Charts */}
      <Grid container spacing={3}>
        <Grid item xs={12} md={8}>
          <Paper sx={{ p: 3 }}>
            <Skeleton variant="text" width={150} height={24} />
            <Skeleton variant="rectangular" width="100%" height={300} sx={{ mt: 2, borderRadius: 1 }} />
          </Paper>
        </Grid>
        <Grid item xs={12} md={4}>
          <Paper sx={{ p: 3 }}>
            <Skeleton variant="text" width={120} height={24} />
            <Skeleton variant="rectangular" width="100%" height={300} sx={{ mt: 2, borderRadius: 1 }} />
          </Paper>
        </Grid>
      </Grid>
    </Box>
  );
}

/**
 * ListPageSkeleton - Generic loading skeleton for list pages
 */
export function ListPageSkeleton({ rows = 5 }: { rows?: number }) {
  return (
    <Box sx={{ p: 3 }}>
      {/* Header with search */}
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 3 }}>
        <Skeleton variant="text" width={150} height={36} />
        <Box sx={{ display: 'flex', gap: 2 }}>
          <Skeleton variant="rectangular" width={200} height={40} sx={{ borderRadius: 1 }} />
          <Skeleton variant="rectangular" width={100} height={40} sx={{ borderRadius: 1 }} />
        </Box>
      </Box>

      {/* List items */}
      <Paper>
        {Array.from({ length: rows }).map((_, i) => (
          <Box
            key={i}
            sx={{
              p: 2,
              borderBottom: i < rows - 1 ? '1px solid' : 'none',
              borderColor: 'divider',
              display: 'flex',
              alignItems: 'center',
              gap: 2,
            }}
          >
            <Skeleton variant="circular" width={40} height={40} />
            <Box sx={{ flex: 1 }}>
              <Skeleton variant="text" width="30%" height={22} />
              <Skeleton variant="text" width="50%" height={18} />
            </Box>
            <Skeleton variant="rectangular" width={80} height={32} sx={{ borderRadius: 1 }} />
          </Box>
        ))}
      </Paper>
    </Box>
  );
}

/**
 * CardGridSkeleton - Generic loading skeleton for card grid layouts
 */
export function CardGridSkeleton({ cards = 6 }: { cards?: number }) {
  return (
    <Box sx={{ p: 3 }}>
      <Skeleton variant="text" width={200} height={36} sx={{ mb: 3 }} />
      <Grid container spacing={3}>
        {Array.from({ length: cards }).map((_, i) => (
          <Grid item xs={12} sm={6} md={4} key={i}>
            <Card>
              <Skeleton variant="rectangular" width="100%" height={140} />
              <CardContent>
                <Skeleton variant="text" width="80%" height={24} />
                <Skeleton variant="text" width="60%" height={18} sx={{ mt: 1 }} />
                <Skeleton variant="text" width="40%" height={18} sx={{ mt: 0.5 }} />
              </CardContent>
            </Card>
          </Grid>
        ))}
      </Grid>
    </Box>
  );
}

/**
 * DiscoverPageSkeleton - Loading skeleton for discover pages
 *
 * Matches the game-themed discover page structure with header, filters, and card grid.
 */
export function DiscoverPageSkeleton() {
  // While this skeleton is mounted, the page's useSuspenseQuery content is
  // suspended/loading — hold the navigation overlay until it resolves
  // (routeLoadingStore). Safe: this component is only ever a <Suspense> fallback.
  useMarkRouteReady(true)
  return (
    <Box sx={{ p: { xs: 2, sm: 4 }, maxWidth: 'xl', mx: 'auto' }}>
      {/* Header */}
      <Box sx={{ mb: 4 }}>
        <Skeleton
          variant="text"
          width={300}
          height={48}
          sx={{ bgcolor: 'rgba(0, 240, 255, 0.1)' }}
        />
        <Skeleton
          variant="text"
          width={400}
          height={24}
          sx={{ mt: 1, bgcolor: 'rgba(0, 240, 255, 0.05)' }}
        />
      </Box>

      {/* Search/Filter Bar */}
      <Box sx={{ display: 'flex', gap: 2, mb: 4, flexWrap: 'wrap' }}>
        <Skeleton
          variant="rectangular"
          width={300}
          height={40}
          sx={{ borderRadius: 1, bgcolor: 'rgba(0, 240, 255, 0.08)' }}
        />
        <Skeleton
          variant="rectangular"
          width={150}
          height={40}
          sx={{ borderRadius: 1, bgcolor: 'rgba(0, 240, 255, 0.08)' }}
        />
        <Skeleton
          variant="rectangular"
          width={150}
          height={40}
          sx={{ borderRadius: 1, bgcolor: 'rgba(0, 240, 255, 0.08)' }}
        />
      </Box>

      {/* Card Grid */}
      <Grid container spacing={3}>
        {Array.from({ length: 6 }).map((_, i) => (
          <Grid item xs={12} sm={6} md={4} key={i}>
            <Card
              sx={{
                bgcolor: 'rgba(10, 25, 41, 0.8)',
                border: '1px solid rgba(0, 240, 255, 0.15)',
              }}
            >
              <Skeleton
                variant="rectangular"
                width="100%"
                height={140}
                sx={{ bgcolor: 'rgba(0, 240, 255, 0.05)' }}
              />
              <CardContent>
                <Skeleton
                  variant="text"
                  width="70%"
                  height={28}
                  sx={{ bgcolor: 'rgba(0, 240, 255, 0.08)' }}
                />
                <Skeleton
                  variant="text"
                  width="90%"
                  height={18}
                  sx={{ mt: 1, bgcolor: 'rgba(0, 240, 255, 0.05)' }}
                />
                <Skeleton
                  variant="text"
                  width="60%"
                  height={18}
                  sx={{ mt: 0.5, bgcolor: 'rgba(0, 240, 255, 0.05)' }}
                />
                <Box sx={{ display: 'flex', gap: 1, mt: 2 }}>
                  <Skeleton
                    variant="rectangular"
                    width={60}
                    height={24}
                    sx={{ borderRadius: 1, bgcolor: 'rgba(0, 240, 255, 0.08)' }}
                  />
                  <Skeleton
                    variant="rectangular"
                    width={60}
                    height={24}
                    sx={{ borderRadius: 1, bgcolor: 'rgba(0, 240, 255, 0.08)' }}
                  />
                </Box>
              </CardContent>
            </Card>
          </Grid>
        ))}
      </Grid>
    </Box>
  );
}

export default {
  AgentViewPageSkeleton,
  ConversationPageSkeleton,
  DashboardSkeleton,
  ListPageSkeleton,
  CardGridSkeleton,
  DiscoverPageSkeleton,
};
