import React from 'react'
import TrendingDownIcon from '@mui/icons-material/TrendingDown'
import TrendingFlatIcon from '@mui/icons-material/TrendingFlat'
import TrendingUpIcon from '@mui/icons-material/TrendingUp'
import {
  Box,
  Card,
  CardContent,
  Typography,
  useTheme
} from '@mui/material'
import {
  CategoryScale,
  Chart as ChartJS,
  Filler,
  Legend,
  LineElement,
  LinearScale,
  PointElement,
  Title,
  Tooltip
} from 'chart.js'
import { Line } from 'react-chartjs-2'
import { GameChip } from '../game'

// Register Chart.js components (including Filler for area charts)
ChartJS.register(
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  Title,
  Tooltip,
  Legend,
  Filler
);

interface ThroughputPanelProps {
  currentThroughput: number; // tasks per minute (rolling 1-hour average)
  avgDuration: number; // seconds
  throughputHistory: number[]; // last 12 readings (2 minutes, 10-second polling)
}

export const ThroughputPanel: React.FC<ThroughputPanelProps> = ({
  currentThroughput,
  avgDuration,
  throughputHistory
}) => {
  const theme = useTheme();
  
  // Calculate trend vs previous reading
  const calculateTrend = (): { percentage: number; direction: 'up' | 'down' | 'flat' } => {
    if (throughputHistory.length < 2) return { percentage: 0, direction: 'flat' };
    
    const current = throughputHistory[throughputHistory.length - 1];
    const previous = throughputHistory[throughputHistory.length - 2];
    
    if (previous === 0) return { percentage: 0, direction: 'flat' };
    
    const change = ((current - previous) / previous) * 100;
    const absChange = Math.abs(change);
    
    if (absChange < 5) return { percentage: Math.round(change), direction: 'flat' };
    if (change > 0) return { percentage: Math.round(change), direction: 'up' };
    return { percentage: Math.round(change), direction: 'down' };
  };
  
  const trend = calculateTrend();
  
  // Generate time labels (last 2 minutes, 10-second polling intervals)
  const generateTimeLabels = (): string[] => {
    const labels: string[] = [];
    
    for (let i = 11; i >= 0; i--) {
      const secondsAgo = i * 10;
      // Show label every 30 seconds to avoid clutter
      if (i % 3 === 0) {
        labels.push(`-${secondsAgo}s`);
      } else {
        labels.push('');
      }
    }
    
    return labels;
  };
  
  const timeLabels = generateTimeLabels();
  
  // Chart data
  const chartData = {
    labels: timeLabels,
    datasets: [
      {
        label: 'Tasks/min',
        data: throughputHistory.length > 0 
          ? throughputHistory 
          : [currentThroughput], // Fallback to current if no history
        borderColor: theme.palette.primary.main,
        backgroundColor: 'var(--game-info-glow)',
        tension: 0.4, // Smooth curve
        fill: true,
        pointRadius: 3,
        pointHoverRadius: 5,
        pointBackgroundColor: theme.palette.primary.main,
        pointBorderColor: '#fff',
        pointBorderWidth: 2,
      },
    ],
  };
  
  const chartOptions = {
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: {
        display: false,
      },
      tooltip: {
        mode: 'index' as const,
        intersect: false,
        callbacks: {
          label: (context: any) => {
            return `${context.parsed.y.toFixed(1)} tasks/min`;
          },
        },
      },
    },
    scales: {
      x: {
        grid: {
          display: false,
        },
        ticks: {
          font: {
            size: 10,
          },
          color: theme.palette.text.secondary,
        },
      },
      y: {
        beginAtZero: true,
        grid: {
          color: 'rgba(255, 255, 255, 0.05)',
        },
        ticks: {
          font: {
            size: 10,
          },
          color: theme.palette.text.secondary,
          callback: (value: any) => `${value}`,
        },
      },
    },
    interaction: {
      mode: 'nearest' as const,
      axis: 'x' as const,
      intersect: false,
    },
  };
  
  // Trend icon
  const TrendIcon = trend.direction === 'up' ? TrendingUpIcon 
    : trend.direction === 'down' ? TrendingDownIcon 
    : TrendingFlatIcon;
  
  const trendColor = trend.direction === 'up' ? theme.palette.success.main
    : trend.direction === 'down' ? theme.palette.error.main
    : theme.palette.text.secondary;
  
  return (
    <Card sx={{ height: '100%', minHeight: 280 }}>
      <CardContent>
        <Typography variant="h6" gutterBottom sx={{ fontWeight: 600 }}>
          Task Performance
        </Typography>
        <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 1 }}>
          Rolling 1-hour average (updates every 10s)
        </Typography>
        
        {/* Current Throughput & Trend */}
        <Box sx={{ display: 'flex', alignItems: 'baseline', gap: 1, mb: 1 }}>
          <Typography variant="h4" sx={{ fontWeight: 'bold', color: 'primary.main' }}>
            {currentThroughput.toFixed(1)}
          </Typography>
          <Typography variant="body2" color="text.secondary">
            tasks/min
          </Typography>
          {trend.percentage !== 0 && (
            <GameChip
              icon={<TrendIcon sx={{ fontSize: 14 }} />}
              label={`${trend.percentage > 0 ? '+' : ''}${trend.percentage}%`}
              size="small"
              sx={{
                bgcolor: 'var(--game-surface-light)',
                color: trendColor,
                fontWeight: 600,
                height: 24,
                '& .MuiChip-icon': {
                  color: trendColor
                }
              }}
            />
          )}
        </Box>
        
        {/* Line Chart */}
        <Box sx={{ height: 120, mb: 1.5 }}>
          <Line data={chartData} options={chartOptions} />
        </Box>
        
        {/* Duration Stats */}
        <Box sx={{ display: 'flex', gap: 2, justifyContent: 'center' }}>
          <Box sx={{ textAlign: 'center' }}>
            <Typography variant="caption" color="text.secondary">
              Avg Duration
            </Typography>
            <Typography variant="body1" sx={{ fontWeight: 600 }}>
              {avgDuration.toFixed(1)}s
            </Typography>
          </Box>
          <Box 
            sx={{ 
              borderLeft: 1, 
              borderColor: 'divider',
              pl: 2,
              textAlign: 'center' 
            }}
          >
            <Typography variant="caption" color="text.secondary">
              Last 2 Minutes
            </Typography>
            <Typography variant="body1" sx={{ fontWeight: 600 }}>
              {throughputHistory.length > 0 
                ? `${throughputHistory.length} samples`
                : 'Building...'}
            </Typography>
          </Box>
        </Box>
      </CardContent>
    </Card>
  );
};

export default ThroughputPanel;

