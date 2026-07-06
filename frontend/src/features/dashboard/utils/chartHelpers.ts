import type { EcosystemDashboardData, PlatformDashboardData } from '../hooks/useDashboardData'
/**
 * Chart Helper Utilities
 * 
 * Functions to transform data into chart-compatible formats.
 */



type GrowthData = PlatformDashboardData['growth'] | EcosystemDashboardData['growth']

/**
 * Build line chart data from growth data
 * 
 * @param growth - Growth data from API
 * @param scopeType - 'platform' or 'ecosystem'
 * @returns Chart data object compatible with LineChart component
 */
export function buildGrowthChartData(
  growth: GrowthData,
  scopeType: 'platform' | 'ecosystem'
) {
  if (!growth) {
    return {
      labels: [],
      datasets: []
    }
  }
  
  // Create labels from date strings
  const labels = growth.growth_data.users.data.map((item) => {
    const date = new Date(item.date)
    if (growth.time_range === '1w') {
      return date.toLocaleDateString(undefined, { weekday: 'short' })
    }
    if (growth.time_range === '1m') {
      return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
    }
    return date.toLocaleDateString(undefined, { month: 'short', year: 'numeric' })
  })
  
  // Build datasets with proper Chart.js structure
  const datasets = [
    {
      label: scopeType === 'platform' ? 'Platform Users' : 'Active Users',
      data: growth.growth_data.users.data.map(item => item.count),
      borderColor: 'rgb(75, 192, 192)',
      backgroundColor: 'rgba(75, 192, 192, 0.5)',
      tension: 0.4
    },
    {
      label: 'Agents',
      data: growth.growth_data.agents.data.map(item => item.count),
      borderColor: 'rgb(255, 99, 132)',
      backgroundColor: 'rgba(255, 99, 132, 0.5)',
      tension: 0.4
    },
    {
      label: 'Conversations',
      data: growth.growth_data.conversations.data.map(item => item.count),
      borderColor: 'rgb(53, 162, 235)',
      backgroundColor: 'rgba(53, 162, 235, 0.5)',
      tension: 0.4
    }
  ]
  
  return {
    labels,
    datasets
  }
}

/**
 * Convert a simple key-value object to doughnut chart format
 * 
 * @param data - Simple object like { "Label A": 123, "Label B": 456 }
 * @returns Doughnut chart data structure
 */
export function objectToDoughnutData(data: Record<string, number> | undefined | null) {
  if (!data || Object.keys(data).length === 0) {
    return {
      labels: [],
      datasets: []
    }
  }

  const labels = Object.keys(data)
  const values = Object.values(data)
  
  // Generate colors
  const colors = labels.map((_, index) => {
    const hue = (index * 360) / labels.length
    return `hsl(${hue}, 70%, 60%)`
  })

  return {
    labels,
    datasets: [{
      data: values,
      backgroundColor: colors,
      borderColor: colors.map(c => c.replace('60%', '40%')),
      borderWidth: 1
    }]
  }
}

/**
 * Convert a simple key-value object to bar chart format
 * 
 * @param data - Simple object like { "Label A": 123, "Label B": 456 }
 * @returns Bar chart data structure
 */
export function objectToBarData(data: Record<string, number> | undefined | null) {
  if (!data || Object.keys(data).length === 0) {
    return {
      labels: [],
      datasets: []
    }
  }

  const labels = Object.keys(data)
  const values = Object.values(data)
  
  // Generate colors
  const colors = labels.map((_, index) => {
    const hue = (index * 360) / labels.length
    return `hsl(${hue}, 70%, 60%)`
  })

  return {
    labels,
    datasets: [{
      label: 'Value',
      data: values,
      backgroundColor: colors,
      borderColor: colors.map(c => c.replace('60%', '40%')),
      borderWidth: 1
    }]
  }
}

