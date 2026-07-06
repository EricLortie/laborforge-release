import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  exportConversationDiagnosticsMarkdown,
  getConversationDiagnostics,
  type GetConversationDiagnosticsParams
} from '../../../api'
import type { DiagnosticReport } from '../../../types/conversationDiagnostics'
/**
 * useDiagnostics Hook
 *
 * React Query hook for fetching and managing conversation diagnostics data.
 */



const DIAGNOSTICS_QUERY_KEY = 'conversation-diagnostics'

interface UseDiagnosticsOptions extends GetConversationDiagnosticsParams {
  enabled?: boolean
  refetchInterval?: number | false
}

export function useDiagnostics(options: UseDiagnosticsOptions = {}) {
  const { enabled = true, refetchInterval = false, ...params } = options

  return useQuery<DiagnosticReport, Error>({
    queryKey: [DIAGNOSTICS_QUERY_KEY, params],
    queryFn: () => getConversationDiagnostics(params),
    enabled,
    refetchInterval,
    staleTime: 30000, // 30 seconds
    gcTime: 5 * 60 * 1000, // 5 minutes (previously cacheTime)
  })
}

export function useDiagnosticsExport() {
  const downloadMarkdown = async (params: GetConversationDiagnosticsParams = {}) => {
    try {
      const blob = await exportConversationDiagnosticsMarkdown(params)
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `conversation_diagnostics_${new Date().toISOString().slice(0, 19).replace(/[:-]/g, '')}.md`
      document.body.appendChild(link)
      link.click()
      document.body.removeChild(link)
      URL.revokeObjectURL(url)
      return true
    } catch (error) {
      console.error('Failed to export diagnostics:', error)
      throw error
    }
  }

  const downloadJson = async (data: DiagnosticReport) => {
    try {
      const blob = new Blob([JSON.stringify(data, null, 2)], {
        type: 'application/json',
      })
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `conversation_diagnostics_${new Date().toISOString().slice(0, 19).replace(/[:-]/g, '')}.json`
      document.body.appendChild(link)
      link.click()
      document.body.removeChild(link)
      URL.revokeObjectURL(url)
      return true
    } catch (error) {
      console.error('Failed to export diagnostics JSON:', error)
      throw error
    }
  }

  return { downloadMarkdown, downloadJson }
}

export function useInvalidateDiagnostics() {
  const queryClient = useQueryClient()

  return () => {
    queryClient.invalidateQueries({ queryKey: [DIAGNOSTICS_QUERY_KEY] })
  }
}
