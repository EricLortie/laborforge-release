import React, { memo, useMemo } from 'react'
import { Box } from '@mui/material'
import {
  ArcElement,
  BarElement,
  CategoryScale,
  Chart as ChartJS,
  Legend,
  LinearScale,
  Title,
  Tooltip,
  type ChartData,
  type ChartOptions,
} from 'chart.js'
import { Bar, Doughnut } from 'react-chartjs-2'

ChartJS.register(CategoryScale, LinearScale, BarElement, Title, Tooltip, Legend, ArcElement)

type LegendPosition = 'top' | 'bottom' | 'left' | 'right'

export interface PublicDashboardBarChartProps {
  data: ChartData<'bar', number[], string>
  height?: number | string
  legendPosition?: LegendPosition
  horizontal?: boolean
}

export interface PublicDashboardDoughnutChartProps {
  data: ChartData<'doughnut', number[], string>
  height?: number | string
  legendPosition?: LegendPosition
  cutout?: string
}

const chartBaseOptions = {
  responsive: true,
  maintainAspectRatio: false,
  animation: false,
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
} satisfies ChartOptions<'bar' | 'doughnut'>

const barScales = {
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
} satisfies NonNullable<ChartOptions<'bar'>['scales']>

export const PublicDashboardBarChart = memo(({
  data,
  height = 280,
  legendPosition = 'top',
  horizontal = false,
}: PublicDashboardBarChartProps) => {
  const options = useMemo<ChartOptions<'bar'>>(() => ({
    ...chartBaseOptions,
    indexAxis: horizontal ? 'y' : 'x',
    plugins: {
      ...chartBaseOptions.plugins,
      legend: {
        ...chartBaseOptions.plugins?.legend,
        position: legendPosition,
      },
    },
    scales: barScales,
  }), [horizontal, legendPosition])

  return (
    <Box sx={{ height, position: 'relative' }}>
      <Bar data={data} options={options} />
    </Box>
  )
})

PublicDashboardBarChart.displayName = 'PublicDashboardBarChart'

export const PublicDashboardDoughnutChart = memo(({
  data,
  height = 240,
  legendPosition = 'bottom',
  cutout = '62%',
}: PublicDashboardDoughnutChartProps) => {
  const options = useMemo<ChartOptions<'doughnut'>>(() => ({
    ...chartBaseOptions,
    cutout,
    plugins: {
      ...chartBaseOptions.plugins,
      legend: {
        ...chartBaseOptions.plugins?.legend,
        position: legendPosition,
        labels: {
          ...chartBaseOptions.plugins?.legend?.labels,
          usePointStyle: true,
        },
      },
    },
  }), [cutout, legendPosition])

  return (
    <Box sx={{ height, position: 'relative' }}>
      <Doughnut data={data} options={options} />
    </Box>
  )
})

PublicDashboardDoughnutChart.displayName = 'PublicDashboardDoughnutChart'
