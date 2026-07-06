import React from 'react'
import LowPriorityIcon from '@mui/icons-material/ArrowDownward'
import DefaultIcon from '@mui/icons-material/List'
import HighPriorityIcon from '@mui/icons-material/PriorityHigh'
import WorkerIcon from '@mui/icons-material/WorkOutline'
import {
  Box,
  Card,
  CardContent,
  LinearProgress,
  Typography,
  useTheme
} from '@mui/material'

import { GameChip } from '../game'
interface ResourcePanelProps {
  activeWorkers: number;
  totalWorkers: number;
  queueDepths: {
    high_priority: number;
    default: number;
    low_priority: number;
  };
  activeTasks: number;
  workerConcurrency: number; // tasks per worker
}

export const ResourcePanel: React.FC<ResourcePanelProps> = ({
  activeWorkers,
  totalWorkers,
  queueDepths,
  activeTasks,
  workerConcurrency
}) => {
  const theme = useTheme();
  
  // Calculate system load
  const calculateSystemLoad = (): number => {
    const totalCapacity = activeWorkers * workerConcurrency;
    if (totalCapacity === 0) return 0;
    
    const load = (activeTasks / totalCapacity) * 100;
    return Math.min(100, Math.round(load));
  };
  
  const systemLoad = calculateSystemLoad();
  
  // Determine capacity status
  const getCapacityStatus = (load: number) => {
    if (load < 80) return {
      label: 'OK',
      color: 'var(--game-success)',
      bgcolor: 'var(--game-success-glow)'
    };
    if (load < 95) return {
      label: 'High',
      color: 'var(--game-warning)',
      bgcolor: 'var(--game-warning-glow)'
    };
    return {
      label: 'Critical',
      color: 'var(--game-danger)',
      bgcolor: 'var(--game-danger-glow)'
    };
  };
  
  const capacityStatus = getCapacityStatus(systemLoad);
  
  // Queue configuration
  const queues = [
    {
      name: 'High Priority',
      count: queueDepths.high_priority,
      color: theme.palette.error.main,
      icon: <HighPriorityIcon sx={{ fontSize: 16 }} />
    },
    {
      name: 'Default',
      count: queueDepths.default,
      color: theme.palette.primary.main,
      icon: <DefaultIcon sx={{ fontSize: 16 }} />
    },
    {
      name: 'Low Priority',
      count: queueDepths.low_priority,
      color: theme.palette.grey[500],
      icon: <LowPriorityIcon sx={{ fontSize: 16 }} />
    }
  ];
  
  // Calculate max for progress bar scaling
  const maxQueueDepth = Math.max(10, queueDepths.high_priority, queueDepths.default, queueDepths.low_priority);
  
  return (
    <Card sx={{ height: '100%', minHeight: 280 }}>
      <CardContent>
        <Typography variant="h6" gutterBottom sx={{ fontWeight: 600 }}>
          Workers & Queues
        </Typography>
        
        {/* Active Workers */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 2 }}>
          <WorkerIcon sx={{ color: 'primary.main' }} />
          <Box sx={{ flex: 1 }}>
            <Typography variant="body2" color="text.secondary">
              Workers Online
            </Typography>
            <Typography variant="h5" sx={{ fontWeight: 'bold', color: 'primary.main' }}>
              {activeWorkers} / {totalWorkers}
            </Typography>
          </Box>
          <Box sx={{ textAlign: 'right' }}>
            <Typography variant="caption" color="text.secondary">
              Concurrency
            </Typography>
            <Typography variant="body1" sx={{ fontWeight: 600 }}>
              {workerConcurrency}×
            </Typography>
          </Box>
        </Box>
        
        {/* Queue Depths */}
        <Box sx={{ mb: 2 }}>
          <Typography variant="caption" color="text.secondary" sx={{ mb: 1, display: 'block' }}>
            Queue Depths
          </Typography>
          
          {queues.map((queue) => (
            <Box key={queue.name} sx={{ mb: 1.5 }}>
              <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 0.5 }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                  {queue.icon}
                  <Typography variant="body2" sx={{ fontWeight: 500, fontSize: '0.8rem' }}>
                    {queue.name}
                  </Typography>
                </Box>
                <Typography 
                  variant="body2" 
                  sx={{ 
                    fontWeight: 'bold',
                    color: queue.count > 5 ? queue.color : 'text.primary',
                    fontSize: '0.85rem'
                  }}
                >
                  {queue.count}
                </Typography>
              </Box>
              <LinearProgress
                variant="determinate"
                value={(queue.count / maxQueueDepth) * 100}
                sx={{
                  height: 8,
                  borderRadius: 1,
                  bgcolor: 'var(--game-surface-light)',
                  '& .MuiLinearProgress-bar': {
                    bgcolor: queue.color,
                    borderRadius: 1,
                  }
                }}
              />
            </Box>
          ))}
        </Box>
        
        {/* System Load & Capacity Status */}
        <Box 
          sx={{ 
            display: 'flex', 
            alignItems: 'center', 
            justifyContent: 'space-between',
            gap: 2,
            pt: 1,
            borderTop: 1,
            borderColor: 'divider'
          }}
        >
          <Box>
            <Typography variant="caption" color="text.secondary">
              System Load
            </Typography>
            <Typography variant="h6" sx={{ fontWeight: 'bold' }}>
              {systemLoad}%
            </Typography>
          </Box>
          <GameChip
            label={capacityStatus.label}
            size="small"
            sx={{
              bgcolor: capacityStatus.bgcolor,
              color: capacityStatus.color,
              fontWeight: 700,
              fontSize: '0.75rem',
              height: 28,
              textTransform: 'uppercase',
              letterSpacing: 0.5
            }}
          />
        </Box>
      </CardContent>
    </Card>
  );
};

export default ResourcePanel;

