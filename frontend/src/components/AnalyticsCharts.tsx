import React from 'react'
import { Box } from '@mui/material'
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
  RadialLinearScale,
  Title,
  Tooltip
} from 'chart.js'
import { Bar, Doughnut, Line, Radar } from 'react-chartjs-2'
import { GameAlert } from './game/GameAlert'
import { GameChartCard } from './game/GameChartCard'


// Register Chart.js components
ChartJS.register(
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  BarElement,
  Title,
  Tooltip,
  Legend,
  ArcElement,
  RadialLinearScale,
  Filler
)

// ============================================================================
// GAME-STYLED CHART OPTIONS
// ============================================================================

/** Base options for all game-styled charts */
const gameChartOptionsBase = {
  responsive: true,
  maintainAspectRatio: false,
  plugins: {
    tooltip: {
      backgroundColor: 'rgba(15, 20, 30, 0.95)',
      titleColor: '#00d4ff',
      bodyColor: 'rgba(255, 255, 255, 0.9)',
      borderColor: 'rgba(0, 212, 255, 0.4)',
      borderWidth: 1,
      padding: 12,
      cornerRadius: 8,
    },
    legend: {
      labels: {
        color: 'rgba(255, 255, 255, 0.7)',
        font: { family: '"Inter", sans-serif', size: 11 },
        padding: 16,
      },
    },
  },
}

/** Options for charts with X/Y scales (line, bar) */
export const gameScaleOptions = {
  x: {
    grid: { color: 'rgba(255, 255, 255, 0.05)' },
    ticks: { color: 'rgba(255, 255, 255, 0.5)' },
    border: { color: 'rgba(255, 255, 255, 0.1)' },
  },
  y: {
    beginAtZero: true,
    grid: { color: 'rgba(255, 255, 255, 0.05)' },
    ticks: { color: 'rgba(255, 255, 255, 0.5)' },
    border: { display: false },
  },
}

/** Options for radar charts */
export const gameRadarScaleOptions = {
  r: {
    beginAtZero: true,
    max: 100,
    grid: { color: 'rgba(255, 255, 255, 0.1)' },
    angleLines: { color: 'rgba(255, 255, 255, 0.1)' },
    pointLabels: {
      color: 'rgba(255, 255, 255, 0.7)',
      font: { family: '"Inter", sans-serif', size: 11 },
    },
    ticks: {
      color: 'rgba(255, 255, 255, 0.5)',
      backdropColor: 'transparent',
    },
  },
}

// ============================================================================
// RAW CHART COMPONENTS (no wrapper - for use inside panels)
// ============================================================================

interface LineChartData {
  labels: string[]
  datasets: Array<{
    label: string
    data: number[]
    borderColor: string
    backgroundColor: string
    tension?: number
    fill?: boolean
  }>
}

interface RawLineChartProps {
  data: LineChartData
  height?: number | string
  legendPosition?: 'top' | 'bottom' | 'left' | 'right'
}

/** Raw line chart with game styling - no wrapper */
export const RawLineChart: React.FC<RawLineChartProps> = ({
  data,
  height = 250,
  legendPosition = 'top'
}) => {
  const options = {
    ...gameChartOptionsBase,
    plugins: {
      ...gameChartOptionsBase.plugins,
      legend: {
        ...gameChartOptionsBase.plugins.legend,
        position: legendPosition as 'top' | 'bottom' | 'left' | 'right',
      },
    },
    scales: gameScaleOptions,
  }

  return (
    <Box sx={{ height, position: 'relative' }}>
      <Line data={data} options={options} />
    </Box>
  )
}

interface BarChartData {
  labels: string[]
  datasets: Array<{
    label: string
    data: number[]
    backgroundColor: string | string[]
    borderColor?: string | string[]
    borderWidth?: number
  }>
}

interface RawBarChartProps {
  data: BarChartData
  height?: number | string
  legendPosition?: 'top' | 'bottom' | 'left' | 'right'
  horizontal?: boolean
}

/** Raw bar chart with game styling - no wrapper */
export const RawBarChart: React.FC<RawBarChartProps> = ({
  data,
  height = 250,
  legendPosition = 'top',
  horizontal = false
}) => {
  const options = {
    ...gameChartOptionsBase,
    indexAxis: (horizontal ? 'y' : 'x') as 'x' | 'y',
    plugins: {
      ...gameChartOptionsBase.plugins,
      legend: {
        ...gameChartOptionsBase.plugins.legend,
        position: legendPosition as 'top' | 'bottom' | 'left' | 'right',
      },
    },
    scales: gameScaleOptions,
  }

  return (
    <Box sx={{ height, position: 'relative' }}>
      <Bar data={data} options={options} />
    </Box>
  )
}

interface DoughnutChartData {
  labels: string[]
  datasets: Array<{
    data: number[]
    backgroundColor: string[]
    borderColor?: string[]
    borderWidth?: number
  }>
}

interface RawDoughnutChartProps {
  data: DoughnutChartData
  height?: number | string
  legendPosition?: 'top' | 'bottom' | 'left' | 'right'
  cutout?: string
}

/** Raw doughnut chart with game styling - no wrapper */
export const RawDoughnutChart: React.FC<RawDoughnutChartProps> = ({
  data,
  height = 250,
  legendPosition = 'bottom',
  cutout = '60%'
}) => {
  const options = {
    ...gameChartOptionsBase,
    cutout,
    plugins: {
      ...gameChartOptionsBase.plugins,
      legend: {
        ...gameChartOptionsBase.plugins.legend,
        position: legendPosition as 'top' | 'bottom' | 'left' | 'right',
        labels: {
          ...gameChartOptionsBase.plugins.legend.labels,
          usePointStyle: true,
        },
      },
    },
  }

  return (
    <Box sx={{ height, position: 'relative' }}>
      <Doughnut data={data} options={options} />
    </Box>
  )
}

interface RadarChartData {
  labels: string[]
  datasets: Array<{
    label: string
    data: number[]
    backgroundColor: string
    borderColor: string
    borderWidth?: number
  }>
}

interface RawRadarChartProps {
  data: RadarChartData
  height?: number | string
  legendPosition?: 'top' | 'bottom' | 'left' | 'right'
}

/** Raw radar chart with game styling - no wrapper */
export const RawRadarChart: React.FC<RawRadarChartProps> = ({
  data,
  height = 250,
  legendPosition = 'top'
}) => {
  const options = {
    ...gameChartOptionsBase,
    plugins: {
      ...gameChartOptionsBase.plugins,
      legend: {
        ...gameChartOptionsBase.plugins.legend,
        position: legendPosition as 'top' | 'bottom' | 'left' | 'right',
      },
    },
    scales: gameRadarScaleOptions,
  }

  return (
    <Box sx={{ height, position: 'relative' }}>
      <Radar data={data} options={options} />
    </Box>
  )
}

// ============================================================================
// WRAPPED CHART COMPONENTS (with GameChartCard - for standalone use)
// ============================================================================

interface LineChartProps {
  data: LineChartData
  title: string
  placeholder?: boolean
  height?: number
}

/** Line chart wrapped in GameChartCard */
export const LineChart: React.FC<LineChartProps> = ({ data, title, placeholder = false, height = 300 }) => (
  <GameChartCard title={title} height={height} size="md" glowColor="var(--game-primary)">
    {placeholder ? (
      <Box sx={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <GameAlert severity="info" variant="standard">Coming Soon</GameAlert>
      </Box>
    ) : (
      <RawLineChart data={data} height="100%" />
    )}
  </GameChartCard>
)

interface BarChartProps {
  data: BarChartData
  title: string
  placeholder?: boolean
  height?: number
}

/** Bar chart wrapped in GameChartCard */
export const BarChart: React.FC<BarChartProps> = ({ data, title, placeholder = false, height = 300 }) => (
  <GameChartCard title={title} height={height} size="md" glowColor="var(--game-primary)">
    {placeholder ? (
      <Box sx={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <GameAlert severity="info" variant="standard">Coming Soon</GameAlert>
      </Box>
    ) : (
      <RawBarChart data={data} height="100%" />
    )}
  </GameChartCard>
)

interface DoughnutChartProps {
  data: DoughnutChartData
  title: string
  placeholder?: boolean
  height?: number
}

/** Doughnut chart wrapped in GameChartCard */
export const DoughnutChart: React.FC<DoughnutChartProps> = ({ data, title, placeholder = false, height = 300 }) => (
  <GameChartCard title={title} height={height} size="md" glowColor="var(--game-primary)">
    {placeholder ? (
      <Box sx={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <GameAlert severity="info" variant="standard">Coming Soon</GameAlert>
      </Box>
    ) : (
      <RawDoughnutChart data={data} height="100%" />
    )}
  </GameChartCard>
)

interface RadarChartProps {
  data: RadarChartData
  title: string
  placeholder?: boolean
  height?: number
}

/** Radar chart wrapped in GameChartCard */
export const RadarChart: React.FC<RadarChartProps> = ({ data, title, placeholder = false, height = 300 }) => (
  <GameChartCard title={title} height={height} size="md" glowColor="var(--game-primary)">
    {placeholder ? (
      <Box sx={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <GameAlert severity="info" variant="standard">Coming Soon</GameAlert>
      </Box>
    ) : (
      <RawRadarChart data={data} height="100%" />
    )}
  </GameChartCard>
)

// ============================================================================
// PLACEHOLDER COMPONENTS
// ============================================================================

export const PlaceholderChart: React.FC<{ title: string; description: string }> = ({ title, description }) => (
  <GameChartCard title={title} height={300} size="md" glowColor="var(--game-primary)">
    <Box sx={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
      <GameAlert severity="info" variant="standard">{description}</GameAlert>
    </Box>
  </GameChartCard>
)

// ============================================================================
// UTILITY FUNCTIONS
// ============================================================================

export const generateColors = (count: number): string[] => {
  const colors = [
    '#00d4ff', // game primary
    '#a855f7', // purple
    '#22c55e', // green
    '#f59e0b', // amber
    '#ef4444', // red
    '#3b82f6', // blue
    '#ec4899', // pink
    '#14b8a6', // teal
  ]

  const result = []
  for (let i = 0; i < count; i++) {
    result.push(colors[i % colors.length])
  }
  return result
}

export const formatCurrency = (value: number): string => {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
  }).format(value)
}

export const formatPercentage = (value: number): string => {
  return `${(value * 100).toFixed(1)}%`
}

export const formatNumber = (value: number): string => {
  return new Intl.NumberFormat('en-US').format(value)
}
