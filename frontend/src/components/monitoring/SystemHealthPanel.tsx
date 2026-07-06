import React from 'react'
import SuccessIcon from '@mui/icons-material/CheckCircle'
import ErrorIcon from '@mui/icons-material/Error'
import ActiveIcon from '@mui/icons-material/HourglassEmpty'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Box,
  Card,
  CardContent,
  Typography,
  useTheme
} from '@mui/material'
import { Doughnut } from 'react-chartjs-2'
import { GameChip } from '../game'

interface PlatformHealthPanelProps {
  totalTasks: number;
  successCount: number;
  failureCount: number;
  warningCount: number;
  activeTasks: number;
}

export const PlatformHealthPanel: React.FC<PlatformHealthPanelProps> = ({
  totalTasks,
  successCount,
  failureCount,
  warningCount,
  activeTasks
}) => {
  const theme = useTheme();
  
  // Calculate health score (0-100%)
  const calculateHealthScore = (): number => {
    if (totalTasks === 0) return 100; // No tasks = healthy by default
    
    const successRate = (successCount / totalTasks) * 100;
    
    // Penalize for errors: each failure reduces score
    const errorPenalty = Math.min(failureCount, 10); // Cap at 10 points
    const healthScore = Math.max(0, Math.min(100, successRate - errorPenalty));
    
    return Math.round(healthScore);
  };
  
  const healthScore = calculateHealthScore();
  
  // Determine health status and color
  const getHealthStatus = (score: number) => {
    if (score >= 90) return { label: 'Healthy', color: theme.palette.success.main };
    if (score >= 70) return { label: 'Degraded', color: theme.palette.warning.main };
    return { label: 'Unhealthy', color: theme.palette.error.main };
  };
  
  const healthStatus = getHealthStatus(healthScore);
  
  // Chart data
  const chartData = {
    labels: ['Success', 'Failures'],
    datasets: [
      {
        data: [successCount || 1, failureCount || 0], // Avoid empty chart
        backgroundColor: [
          theme.palette.success.main,
          theme.palette.error.main
        ],
        borderColor: [
          theme.palette.success.light,
          theme.palette.error.light
        ],
        borderWidth: 2,
      },
    ],
  };
  
  const chartOptions = {
    responsive: true,
    maintainAspectRatio: false,
    cutout: '70%', // Donut hole size
    plugins: {
      legend: {
        display: false,
      },
      tooltip: {
        callbacks: {
          label: (context: any) => {
            const label = context.label || '';
            const value = context.parsed || 0;
            const total = successCount + failureCount;
            const percentage = total > 0 ? Math.round((value / total) * 100) : 0;
            return `${label}: ${value} (${percentage}%)`;
          },
        },
      },
    },
  };
  
  return (
    <Card sx={{ height: '100%', minHeight: 280 }}>
      <CardContent>
        <Typography variant="h6" gutterBottom sx={{ fontWeight: 600 }}>
          System Health
        </Typography>
        
        {/* Doughnut Chart with Center Text */}
        <Box sx={{ position: 'relative', height: 180, mb: 2 }}>
          <Doughnut data={chartData} options={chartOptions} />
          
          {/* Center text overlay */}
          <Box
            sx={{
              position: 'absolute',
              top: '50%',
              left: '50%',
              transform: 'translate(-50%, -50%)',
              textAlign: 'center',
            }}
          >
            <Typography 
              sx={{ 
                fontSize: '2.5rem', // Reduced from h3 (3rem) to handle 3 digits
                fontWeight: 'bold',
                color: healthStatus.color,
                lineHeight: 1
              }}
            >
              {healthScore}%
            </Typography>
            <Typography 
              variant="caption" 
              sx={{ 
                color: healthStatus.color,
                fontWeight: 600,
                textTransform: 'uppercase',
                letterSpacing: 0.5
              }}
            >
              {healthStatus.label}
            </Typography>
          </Box>
        </Box>
        
        {/* Stats Chips */}
        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, justifyContent: 'center' }}>
          <GameChip
            icon={<SuccessIcon sx={{ fontSize: 16 }} />}
            label={`${successCount} Success`}
            size="small"
            sx={{
              bgcolor: 'var(--game-success-glow)',
              color: 'var(--game-success)',
              fontWeight: 600,
              '& .MuiChip-icon': {
                color: 'inherit'
              }
            }}
          />
          <GameChip
            icon={<WarningIcon sx={{ fontSize: 16 }} />}
            label={`${warningCount} Warn`}
            size="small"
            sx={{
              bgcolor: 'var(--game-warning-glow)',
              color: 'var(--game-warning)',
              fontWeight: 600,
              '& .MuiChip-icon': {
                color: 'inherit'
              }
            }}
          />
          <GameChip
            icon={<ErrorIcon sx={{ fontSize: 16 }} />}
            label={`${failureCount} Error`}
            size="small"
            sx={{
              bgcolor: 'var(--game-danger-glow)',
              color: 'var(--game-danger)',
              fontWeight: 600,
              '& .MuiChip-icon': {
                color: 'inherit'
              }
            }}
          />
          <GameChip
            icon={<ActiveIcon sx={{ fontSize: 16 }} />}
            label={`${activeTasks} Active`}
            size="small"
            sx={{
              bgcolor: 'var(--game-info-glow)',
              color: 'var(--game-info)',
              fontWeight: 600,
              '& .MuiChip-icon': {
                color: 'inherit'
              }
            }}
          />
        </Box>
      </CardContent>
    </Card>
  );
};

// Backwards compatibility alias
export const SystemHealthPanel = PlatformHealthPanel

export default PlatformHealthPanel;

