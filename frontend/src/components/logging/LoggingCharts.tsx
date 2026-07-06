import React from 'react'
import StableIcon from '@mui/icons-material/Remove'
import TrendingDownIcon from '@mui/icons-material/TrendingDown'
import TrendingUpIcon from '@mui/icons-material/TrendingUp'
import {
  Box,
  Card,
  CardContent,
  Grid,
  Typography,
  useTheme
} from '@mui/material'
import {
  ArcElement,
  BarElement,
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
import { Bar, Doughnut, Line } from 'react-chartjs-2'


// Register Chart.js components
ChartJS.register(
  CategoryScale,
  LinearScale,
  BarElement,
  LineElement,
  PointElement,
  ArcElement,
  Title,
  Tooltip,
  Legend,
  Filler
);

// ============================================================================
// TYPES
// ============================================================================

export interface LogAnalytics {
  total_count: number;
  by_level: Record<string, number>;
  by_category: Record<string, number>;
  by_error_type: Record<string, number>;
  by_logger: Record<string, number>;
  by_hour: Record<string, { total: number; errors: number; warnings: number; info: number }>;
  by_date: Record<string, number>;
  duration_stats: {
    avg: number;
    min: number;
    max: number;
    count: number;
  } | null;
  top_errors: Array<{ message: string; count: number; level: string }>;
}

interface ChartCardProps {
  title: string;
  subtitle?: string;
  children: React.ReactNode;
  height?: number;
  action?: React.ReactNode;
}

// ============================================================================
// CHART CARD WRAPPER
// ============================================================================

const ChartCard: React.FC<ChartCardProps> = ({ 
  title, 
  subtitle, 
  children, 
  height = 400,
  action 
}) => {
  const theme = useTheme();
  
  return (
    <Card sx={{ height: '100%', minHeight: height + 100 }}>
      <CardContent>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', mb: 2 }}>
          <Box>
            <Typography variant="h6" gutterBottom sx={{ fontWeight: 600 }}>
              {title}
            </Typography>
            {subtitle && (
              <Typography variant="caption" color="text.secondary">
                {subtitle}
              </Typography>
            )}
          </Box>
          {action}
        </Box>
        <Box sx={{ height }}>
          {children}
        </Box>
      </CardContent>
    </Card>
  );
};

// ============================================================================
// LOG LEVEL DISTRIBUTION (Doughnut with center stats)
// ============================================================================

interface LogLevelDistributionProps {
  data: Record<string, number>;
  totalCount: number;
}

export const LogLevelDistribution: React.FC<LogLevelDistributionProps> = ({ 
  data, 
  totalCount 
}) => {
  const theme = useTheme();
  
  const levelOrder = ['CRITICAL', 'ERROR', 'WARNING', 'INFO', 'DEBUG'];
  const levelColors = {
    'CRITICAL': { bg: 'rgba(139, 0, 0, 0.8)', border: 'rgba(139, 0, 0, 1)' },
    'ERROR': { bg: 'rgba(244, 67, 54, 0.8)', border: 'rgba(244, 67, 54, 1)' },
    'WARNING': { bg: 'rgba(255, 152, 0, 0.8)', border: 'rgba(255, 152, 0, 1)' },
    'INFO': { bg: 'rgba(33, 150, 243, 0.8)', border: 'rgba(33, 150, 243, 1)' },
    'DEBUG': { bg: 'rgba(156, 39, 176, 0.6)', border: 'rgba(156, 39, 176, 1)' }
  };
  
  const orderedLabels = levelOrder.filter(level => data[level] > 0);
  const orderedData = orderedLabels.map(level => data[level]);
  const orderedColors = orderedLabels.map(level => levelColors[level as keyof typeof levelColors]);
  
  const errorCount = (data['CRITICAL'] || 0) + (data['ERROR'] || 0);
  const errorPercentage = totalCount > 0 ? ((errorCount / totalCount) * 100).toFixed(1) : '0.0';
  
  const chartData = {
    labels: orderedLabels,
    datasets: [{
      data: orderedData,
      backgroundColor: orderedColors.map(c => c.bg),
      borderColor: orderedColors.map(c => c.border),
      borderWidth: 2,
    }]
  };
  
  const options = {
    responsive: true,
    maintainAspectRatio: false,
    cutout: '65%',
    plugins: {
      legend: {
        position: 'right' as const,
        labels: {
          usePointStyle: true,
          padding: 20,
          font: {
            size: 12
          }
        }
      },
      tooltip: {
        callbacks: {
          label: (context: any) => {
            const label = context.label || '';
            const value = context.parsed || 0;
            const percentage = totalCount > 0 ? ((value / totalCount) * 100).toFixed(1) : '0.0';
            return `${label}: ${value} (${percentage}%)`;
          }
        }
      }
    }
  };
  
  return (
    <ChartCard 
      title="Log Level Distribution" 
      subtitle={`${totalCount} total logs · ${errorPercentage}% errors`}
      height={300}
    >
      <Box sx={{ position: 'relative', height: '100%' }}>
        <Doughnut data={chartData} options={options} />
        
        {/* Center Stats */}
        <Box sx={{
          position: 'absolute',
          top: '50%',
          left: '50%',
          transform: 'translate(-50%, -50%)',
          textAlign: 'center',
          pointerEvents: 'none'
        }}>
          <Typography variant="h4" sx={{ fontWeight: 700, lineHeight: 1 }}>
            {totalCount}
          </Typography>
          <Typography variant="caption" color="text.secondary">
            Total Logs
          </Typography>
        </Box>
      </Box>
    </ChartCard>
  );
};

// ============================================================================
// LOG VOLUME OVER TIME (Timeline with stacked levels)
// ============================================================================

interface LogVolumeTimelineProps {
  byHour: Record<string, { total: number; errors: number; warnings: number; info: number }>;
}

export const LogVolumeTimeline: React.FC<LogVolumeTimelineProps> = ({ byHour }) => {
  const theme = useTheme();
  
  const sortedHours = Object.keys(byHour).sort();
  
  const chartData = {
    labels: sortedHours,
    datasets: [
      {
        label: 'Errors',
        data: sortedHours.map(hour => byHour[hour].errors),
        backgroundColor: 'rgba(244, 67, 54, 0.8)',
        borderColor: 'rgba(244, 67, 54, 1)',
        borderWidth: 2,
        fill: true
      },
      {
        label: 'Warnings',
        data: sortedHours.map(hour => byHour[hour].warnings),
        backgroundColor: 'rgba(255, 152, 0, 0.7)',
        borderColor: 'rgba(255, 152, 0, 1)',
        borderWidth: 2,
        fill: true
      },
      {
        label: 'Info',
        data: sortedHours.map(hour => byHour[hour].info),
        backgroundColor: 'rgba(33, 150, 243, 0.5)',
        borderColor: 'rgba(33, 150, 243, 1)',
        borderWidth: 2,
        fill: true
      }
    ]
  };
  
  const options = {
    responsive: true,
    maintainAspectRatio: false,
    interaction: {
      mode: 'index' as const,
      intersect: false,
    },
    plugins: {
      legend: {
        position: 'top' as const,
      },
      tooltip: {
        mode: 'index' as const,
        intersect: false,
      }
    },
    scales: {
      x: {
        stacked: true,
        grid: {
          display: false
        }
      },
      y: {
        stacked: true,
        beginAtZero: true,
        title: {
          display: true,
          text: 'Log Count'
        }
      }
    }
  };
  
  return (
    <ChartCard 
      title="Log Activity Timeline" 
      subtitle="Stacked by severity"
      height={350}
    >
      <Line data={chartData} options={options} />
    </ChartCard>
  );
};

// ============================================================================
// TOP ERRORS (Horizontal Bar)
// ============================================================================

interface TopErrorsChartProps {
  topErrors: Array<{ message: string; count: number; level: string }>;
}

export const TopErrorsChart: React.FC<TopErrorsChartProps> = ({ topErrors }) => {
  const theme = useTheme();
  
  const truncateMessage = (msg: string, maxLength: number = 50) => {
    return msg.length > maxLength ? msg.substring(0, maxLength) + '...' : msg;
  };
  
  const labels = topErrors.map(e => truncateMessage(e.message));
  const data = topErrors.map(e => e.count);
  const colors = topErrors.map(e => {
    if (e.level === 'CRITICAL') return 'rgba(139, 0, 0, 0.8)';
    if (e.level === 'ERROR') return 'rgba(244, 67, 54, 0.8)';
    return 'rgba(255, 152, 0, 0.8)';
  });
  
  const chartData = {
    labels,
    datasets: [{
      label: 'Occurrences',
      data,
      backgroundColor: colors,
      borderColor: colors.map(c => c.replace('0.8', '1')),
      borderWidth: 1
    }]
  };
  
  const options = {
    indexAxis: 'y' as const,
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: {
        display: false
      },
      tooltip: {
        callbacks: {
          title: (context: any) => {
            const fullMessage = topErrors[context[0].dataIndex].message;
            return fullMessage.length > 80 ? fullMessage.substring(0, 80) + '...' : fullMessage;
          }
        }
      }
    },
    scales: {
      x: {
        beginAtZero: true,
        title: {
          display: true,
          text: 'Occurrences'
        }
      }
    }
  };
  
  return (
    <ChartCard 
      title="Most Frequent Errors" 
      subtitle={`Showing ${topErrors.length} error message${topErrors.length !== 1 ? 's' : ''}`}
      height={400}
    >
      <Bar data={chartData} options={options} />
    </ChartCard>
  );
};

// ============================================================================
// TOP CATEGORIES (Bar Chart)
// ============================================================================

interface TopCategoriesChartProps {
  byCategory: Record<string, number>;
}

// Category color mapping for consistent visual identity
const categoryColors: Record<string, { bg: string; border: string }> = {
  'llm': { bg: 'rgba(156, 39, 176, 0.7)', border: 'rgba(156, 39, 176, 1)' },
  'conversation': { bg: 'rgba(33, 150, 243, 0.7)', border: 'rgba(33, 150, 243, 1)' },
  'tool': { bg: 'rgba(0, 188, 212, 0.7)', border: 'rgba(0, 188, 212, 1)' },
  'memory': { bg: 'rgba(76, 175, 80, 0.7)', border: 'rgba(76, 175, 80, 1)' },
  'social': { bg: 'rgba(255, 152, 0, 0.7)', border: 'rgba(255, 152, 0, 1)' },
  'system': { bg: 'rgba(158, 158, 158, 0.7)', border: 'rgba(158, 158, 158, 1)' },
  'performance': { bg: 'rgba(63, 81, 181, 0.7)', border: 'rgba(63, 81, 181, 1)' },
  'scheduler': { bg: 'rgba(121, 85, 72, 0.7)', border: 'rgba(121, 85, 72, 1)' },
};

const getCategoryColor = (category: string) => {
  return categoryColors[category] || { bg: 'rgba(75, 192, 192, 0.7)', border: 'rgba(75, 192, 192, 1)' };
};

export const TopCategoriesChart: React.FC<TopCategoriesChartProps> = ({ byCategory }) => {
  const theme = useTheme();

  // Sort and take top 10
  const sorted = Object.entries(byCategory)
    .sort(([, a], [, b]) => b - a)
    .slice(0, 10);

  const labels = sorted.map(([category]) => category);
  const data = sorted.map(([, count]) => count);
  const colors = sorted.map(([category]) => getCategoryColor(category));

  const chartData = {
    labels,
    datasets: [{
      label: 'Log Count',
      data,
      backgroundColor: colors.map(c => c.bg),
      borderColor: colors.map(c => c.border),
      borderWidth: 2
    }]
  };

  const options = {
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: {
        display: false
      }
    },
    scales: {
      y: {
        beginAtZero: true,
        title: {
          display: true,
          text: 'Log Count'
        }
      }
    }
  };

  return (
    <ChartCard
      title="Operations by Category"
      subtitle={`${sorted.length} categories · colored by type`}
      height={350}
    >
      <Bar data={chartData} options={options} />
    </ChartCard>
  );
};

// ============================================================================
// GRID LAYOUT FOR ALL CHARTS
// ============================================================================

interface LoggingChartsGridProps {
  analytics: LogAnalytics | null;
  loading?: boolean;
}

export const LoggingChartsGrid: React.FC<LoggingChartsGridProps> = ({ analytics, loading }) => {
  if (loading) {
    return (
      <Box sx={{ p: 6, textAlign: 'center' }}>
        <Box sx={{ display: 'inline-flex', alignItems: 'center', gap: 2 }}>
          <Box sx={{
            width: 32,
            height: 32,
            borderRadius: '50%',
            border: '3px solid',
            borderColor: 'primary.main',
            borderTopColor: 'transparent',
            animation: 'spin 1s linear infinite',
            '@keyframes spin': {
              '0%': { transform: 'rotate(0deg)' },
              '100%': { transform: 'rotate(360deg)' }
            }
          }} />
          <Typography color="text.secondary">Loading analytics...</Typography>
        </Box>
      </Box>
    );
  }

  if (!analytics || analytics.total_count === 0) {
    return (
      <Card sx={{ p: 6, textAlign: 'center' }}>
        <Box sx={{ color: 'text.disabled', mb: 2 }}>
          <svg width="64" height="64" viewBox="0 0 24 24" fill="currentColor">
            <path d="M19 3H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zM9 17H7v-7h2v7zm4 0h-2V7h2v10zm4 0h-2v-4h2v4z"/>
          </svg>
        </Box>
        <Typography variant="h6" color="text.secondary" gutterBottom>
          No chart data available
        </Typography>
        <Typography variant="body2" color="text.disabled">
          Try adjusting your filters or selecting a different time range to see analytics.
        </Typography>
      </Card>
    );
  }
  
  return (
    <Grid container spacing={3} sx={{ mb: 3 }}>
      {/* Row 1: Distribution and Timeline */}
      <Grid item xs={12} md={6}>
        <LogLevelDistribution 
          data={analytics.by_level} 
          totalCount={analytics.total_count} 
        />
      </Grid>
      <Grid item xs={12} md={6}>
        <LogVolumeTimeline byHour={analytics.by_hour} />
      </Grid>
      
      {/* Row 2: Top Errors and Categories */}
      <Grid item xs={12} md={6}>
        <TopErrorsChart topErrors={analytics.top_errors} />
      </Grid>
      <Grid item xs={12} md={6}>
        <TopCategoriesChart byCategory={analytics.by_category} />
      </Grid>
    </Grid>
  );
};

