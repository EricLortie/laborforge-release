import { useQuery } from '@tanstack/react-query'
import { api } from '../api'

export interface PublicTransparencyConfig {
  show_cost_metrics?: boolean
}

interface PublicUiConfigResponse {
  public_transparency?: PublicTransparencyConfig
}

export function usePublicTransparency() {
  const { data, isLoading } = useQuery({
    queryKey: ['public-ui-config'],
    queryFn: async () => {
      const response = await api.get<PublicUiConfigResponse>('/api/public/ui-config')
      return response.data
    },
    staleTime: 60_000,
    gcTime: 5 * 60_000,
  })

  const showCostMetrics = data?.public_transparency?.show_cost_metrics !== false

  return {
    showCostMetrics,
    isLoading,
  }
}
