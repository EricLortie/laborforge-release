import React from 'react'
import {
  Box,
  Card,
  CardContent,
  Skeleton,
  Typography
} from '@mui/material'


export const PlatformHealthSkeleton: React.FC = () => {
  return (
    <Card sx={{ height: '100%', minHeight: 280 }}>
      <CardContent>
        <Typography variant="h6" gutterBottom sx={{ fontWeight: 600 }}>
          Platform Health
        </Typography>
        
        {/* Skeleton for Doughnut Chart */}
        <Box 
          sx={{ 
            display: 'flex', 
            justifyContent: 'center', 
            alignItems: 'center',
            height: 180, 
            mb: 2 
          }}
        >
          <Skeleton 
            variant="circular" 
            width={150} 
            height={150}
            sx={{ bgcolor: 'action.hover' }}
          />
        </Box>
        
        {/* Skeleton for Stats Chips */}
        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, justifyContent: 'center' }}>
          <Skeleton variant="rounded" width={100} height={24} sx={{ borderRadius: 4 }} />
          <Skeleton variant="rounded" width={90} height={24} sx={{ borderRadius: 4 }} />
          <Skeleton variant="rounded" width={95} height={24} sx={{ borderRadius: 4 }} />
          <Skeleton variant="rounded" width={90} height={24} sx={{ borderRadius: 4 }} />
        </Box>
      </CardContent>
    </Card>
  );
};

export const ThroughputSkeleton: React.FC = () => {
  return (
    <Card sx={{ height: '100%', minHeight: 280 }}>
      <CardContent>
        <Typography variant="h6" gutterBottom sx={{ fontWeight: 600 }}>
          Task Performance
        </Typography>
        
        {/* Skeleton for throughput value */}
        <Box sx={{ display: 'flex', alignItems: 'center', mb: 1, gap: 1 }}>
          <Skeleton variant="text" width={150} height={40} />
          <Skeleton variant="circular" width={20} height={20} />
          <Skeleton variant="text" width={40} height={30} />
        </Box>
        
        {/* Skeleton for chart */}
        <Box sx={{ height: 120, mb: 2, display: 'flex', alignItems: 'flex-end', gap: 1 }}>
          <Skeleton variant="rectangular" width="100%" height="60%" sx={{ borderRadius: 1 }} />
        </Box>
        
        {/* Skeleton for avg duration */}
        <Skeleton variant="text" width={150} height={20} />
      </CardContent>
    </Card>
  );
};

export const ResourceSkeleton: React.FC = () => {
  return (
    <Card sx={{ height: '100%', minHeight: 280 }}>
      <CardContent>
        <Typography variant="h6" gutterBottom sx={{ fontWeight: 600 }}>
          Workers & Queues
        </Typography>
        
        {/* Skeleton for workers online */}
        <Box sx={{ display: 'flex', alignItems: 'center', mb: 2 }}>
          <Skeleton variant="circular" width={24} height={24} sx={{ mr: 1 }} />
          <Skeleton variant="text" width={120} height={40} />
          <Skeleton variant="text" width={80} height={20} sx={{ ml: 1 }} />
        </Box>
        
        {/* Skeleton for queue depths */}
        <Box sx={{ mb: 2 }}>
          <Skeleton variant="text" width={180} height={20} sx={{ mb: 0.5 }} />
          <Skeleton variant="rectangular" width="100%" height={10} sx={{ borderRadius: 5, mb: 1 }} />
          
          <Skeleton variant="text" width={140} height={20} sx={{ mb: 0.5, mt: 1 }} />
          <Skeleton variant="rectangular" width="100%" height={10} sx={{ borderRadius: 5, mb: 1 }} />
          
          <Skeleton variant="text" width={160} height={20} sx={{ mb: 0.5, mt: 1 }} />
          <Skeleton variant="rectangular" width="100%" height={10} sx={{ borderRadius: 5 }} />
        </Box>
        
        {/* Skeleton for system load */}
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mt: 2 }}>
          <Skeleton variant="text" width={120} height={24} />
          <Skeleton variant="rounded" width={60} height={28} sx={{ borderRadius: 2 }} />
        </Box>
      </CardContent>
    </Card>
  );
};

// Backwards compatibility alias
export const SystemHealthSkeleton = PlatformHealthSkeleton

export default {
  PlatformHealthSkeleton,
  SystemHealthSkeleton,
  ThroughputSkeleton,
  ResourceSkeleton
};

