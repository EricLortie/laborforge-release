import React from 'react'
import Article from '@mui/icons-material/Article'
import Refresh from '@mui/icons-material/Refresh'
import Speed from '@mui/icons-material/Speed'
import Storage from '@mui/icons-material/Storage'
import TrendingUp from '@mui/icons-material/TrendingUp'
import {
  Box,
  Card,
  CardContent,
  CircularProgress,
  Grid,
  IconButton,
  Typography
} from '@mui/material'
import { useVectorAnalytics } from '../hooks/useVectorAnalytics'
import { GameChip, GameTooltip } from './game'

interface VectorAnalyticsWidgetProps {
  title?: string;
  showRefreshButton?: boolean;
  compact?: boolean;
  onRefresh?: () => void;
}

/**
 * Reusable analytics widget that can be embedded in other pages/components
 * Demonstrates how to use the analytics service throughout the app
 */
export const VectorAnalyticsWidget: React.FC<VectorAnalyticsWidgetProps> = ({
  title = "Vector Database Analytics",
  showRefreshButton = true,
  compact = false,
  onRefresh
}) => {
  const {
    totalDocuments,
    completedDocuments,
    processingDocuments,
    failedDocuments,
    totalCollections,
    totalChunks,
    totalTokens,
    isLoading,
    refetch
  } = useVectorAnalytics();

  const handleRefresh = () => {
    refetch();
    onRefresh?.();
  };

  if (isLoading) {
    return (
      <Card>
        <CardContent>
          <Box display="flex" justifyContent="center" alignItems="center" minHeight={compact ? 100 : 200}>
            <CircularProgress />
          </Box>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardContent>
        <Box display="flex" justifyContent="space-between" alignItems="center" mb={2}>
          <Typography variant="h6">{title}</Typography>
          {showRefreshButton && (
            <GameTooltip title="Refresh analytics">
              <IconButton size="small" onClick={handleRefresh}>
                <Refresh />
              </IconButton>
            </GameTooltip>
          )}
        </Box>

        {compact ? (
          // Compact view for embedding in other components
          <Grid container spacing={2}>
            <Grid item xs={6}>
              <Box textAlign="center">
                <Typography variant="h4" color="primary">
                  {totalDocuments}
                </Typography>
                <Typography variant="caption" color="textSecondary">
                  Documents
                </Typography>
              </Box>
            </Grid>
            <Grid item xs={6}>
              <Box textAlign="center">
                <Typography variant="h4" color="success.main">
                  {completedDocuments}
                </Typography>
                <Typography variant="caption" color="textSecondary">
                  Processed
                </Typography>
              </Box>
            </Grid>
          </Grid>
        ) : (
          // Full view with all metrics
          <Grid container spacing={3}>
            <Grid item xs={12} sm={6} md={3}>
              <Box textAlign="center">
                <Storage color="primary" sx={{ fontSize: 40, mb: 1 }} />
                <Typography variant="h4">{totalDocuments}</Typography>
                <Typography variant="body2" color="textSecondary">Total Documents</Typography>
              </Box>
            </Grid>
            
            <Grid item xs={12} sm={6} md={3}>
              <Box textAlign="center">
                <Article color="success" sx={{ fontSize: 40, mb: 1 }} />
                <Typography variant="h4" color="success.main">{completedDocuments}</Typography>
                <Typography variant="body2" color="textSecondary">Processed</Typography>
              </Box>
            </Grid>
            
            <Grid item xs={12} sm={6} md={3}>
              <Box textAlign="center">
                <Speed color="warning" sx={{ fontSize: 40, mb: 1 }} />
                <Typography variant="h4" color="warning.main">{processingDocuments}</Typography>
                <Typography variant="body2" color="textSecondary">Processing</Typography>
              </Box>
            </Grid>
            
            <Grid item xs={12} sm={6} md={3}>
              <Box textAlign="center">
                <TrendingUp color="error" sx={{ fontSize: 40, mb: 1 }} />
                <Typography variant="h4" color="error.main">{failedDocuments}</Typography>
                <Typography variant="body2" color="textSecondary">Failed</Typography>
              </Box>
            </Grid>
          </Grid>
        )}

        {/* Additional stats */}
        {!compact && (
          <Box mt={3}>
            <Grid container spacing={2}>
              <Grid item xs={12} sm={4}>
                <Box display="flex" alignItems="center" gap={1}>
                  <Storage color="primary" />
                  <Typography variant="body2">
                    {totalCollections} Collections
                  </Typography>
                </Box>
              </Grid>
              <Grid item xs={12} sm={4}>
                <Box display="flex" alignItems="center" gap={1}>
                  <Article color="primary" />
                  <Typography variant="body2">
                    {totalChunks.toLocaleString()} Chunks
                  </Typography>
                </Box>
              </Grid>
              <Grid item xs={12} sm={4}>
                <Box display="flex" alignItems="center" gap={1}>
                  <TrendingUp color="primary" />
                  <Typography variant="body2">
                    {totalTokens.toLocaleString()} Tokens
                  </Typography>
                </Box>
              </Grid>
            </Grid>
          </Box>
        )}
      </CardContent>
    </Card>
  );
};

export default VectorAnalyticsWidget; 