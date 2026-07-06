import { useQuery } from '@tanstack/react-query'

import { api } from '../api'

/** Admin ecosystem `settings.guidance.statement` — platform art-project framing. */
export function usePlatformGuidance() {
  return useQuery({
    queryKey: ['platform-guidance'],
    queryFn: async () => {
      try {
        const response = await api.get('/api/public/platform/guidance')
        const raw = response.data?.statement
        return typeof raw === 'string' && raw.trim()
          ? raw.replace(/\s+/g, ' ').trim()
          : null
      } catch {
        return null
      }
    },
  })
}
