import { useCallback, useEffect, useRef, useState } from 'react'
import {
  getConversationSessionHUD,
  getPublicConversationSessionHUD,
} from '../api'
import type { ChatSessionHUD } from '../types/chatSessionHud'
import { logger } from '../utils/logger'

const log = logger.scope('useChatSessionHUD')

export interface UseChatSessionHUDOptions {
  conversationId?: number | null
  /** Slug or numeric id string — used when conversationId is absent */
  conversationSlug?: string | null
  ecosystemId?: number
  usePublicEndpoint?: boolean
  enabled?: boolean
}

export interface UseChatSessionHUDReturn {
  hud: ChatSessionHUD | null
  isLoading: boolean
  error: string | null
  refetch: () => Promise<void>
  invalidateOnSend: () => void
}

export function useChatSessionHUD({
  conversationId = null,
  conversationSlug = null,
  ecosystemId,
  usePublicEndpoint = false,
  enabled = true,
}: UseChatSessionHUDOptions): UseChatSessionHUDReturn {
  const conversationKey =
    conversationSlug ?? (conversationId != null ? String(conversationId) : null)

  const [hud, setHud] = useState<ChatSessionHUD | null>(null)
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const inFlightRef = useRef(false)

  const refetch = useCallback(async () => {
    if (!conversationKey || !enabled) {
      setHud(null)
      return
    }
    if (inFlightRef.current) return
    inFlightRef.current = true
    setIsLoading(true)
    setError(null)
    try {
      const payload = usePublicEndpoint
        ? await getPublicConversationSessionHUD(Number(conversationKey))
        : await getConversationSessionHUD(conversationKey, { ecosystemId })
      setHud(payload)
    } catch (err) {
      log.error('Failed to load session HUD:', err)
      setError(err instanceof Error ? err.message : 'Failed to load session HUD')
    } finally {
      setIsLoading(false)
      inFlightRef.current = false
    }
  }, [conversationKey, ecosystemId, usePublicEndpoint, enabled])

  const invalidateOnSend = useCallback(() => {
    void refetch()
  }, [refetch])

  useEffect(() => {
    void refetch()
  }, [refetch])

  return {
    hud,
    isLoading,
    error,
    refetch,
    invalidateOnSend,
  }
}

export default useChatSessionHUD
