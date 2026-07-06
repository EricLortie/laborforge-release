import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api } from '../api'


export interface ProcessingOptions {
  chunking_strategy?: string
  chunk_size?: number
  chunk_overlap?: number
  embedding_model?: string
  agent_id?: number
}

export interface VectorProcessingResult {
  success: boolean
  message: string
  rag_task_id: string
  vector_processing_status: string
  collection_name: string
  chunk_size: number
  chunk_overlap: number
}

export interface VectorStatus {
  content_id: number
  vector_processing_status: 'not_started' | 'pending' | 'processing' | 'completed' | 'failed'
  vector_document_id?: number
  vector_collection_id?: number
  vector_processed_at?: string
  vector_processing_error?: string
}

export const useVectorProcessing = () => {
  const [processingStatus, setProcessingStatus] = useState<Record<number, string>>({})
  const queryClient = useQueryClient()

  const processContentForVector = useMutation<
    VectorProcessingResult,
    Error,
    { contentId: number; collectionName?: string; options?: ProcessingOptions }
  >({
    mutationFn: async ({ contentId, collectionName, options }) => {
      const formData = new FormData()
      
      // Send chunking_strategy and other options directly
      if (options) {
        if (options.chunking_strategy !== undefined) {
          formData.append('chunking_strategy', options.chunking_strategy)
        }
        if (options.chunk_size !== undefined) {
          formData.append('chunk_size', options.chunk_size.toString())
        }
        if (options.chunk_overlap !== undefined) {
          formData.append('chunk_overlap', options.chunk_overlap.toString())
        }
        if (options.agent_id !== undefined) {
          formData.append('agent_id', options.agent_id.toString())
        }
      }
      
      const response = await api.post<VectorProcessingResult>(
        `/api/content/${contentId}/process-vector`,
        formData
      )
      
      return response.data
    },
    onMutate: ({ contentId }) => {
      // Update local status immediately for optimistic UI
      setProcessingStatus(prev => ({ ...prev, [contentId]: 'processing' }))
    },
    onSuccess: ({ vector_processing_status, collection_name, chunk_size, chunk_overlap }, { contentId }) => {
      // Update local status
      setProcessingStatus(prev => ({ ...prev, [contentId]: 'completed' }))
      
      // Invalidate relevant queries to refresh data
      queryClient.invalidateQueries({ queryKey: ['content'] })
      queryClient.invalidateQueries({ queryKey: ['vector-status', contentId] })
      
      console.log(`Vector processing completed for content ${contentId}:`, {
        vector_processing_status,
        collection_name,
        chunk_size,
        chunk_overlap
      })
    },
    onError: (error, { contentId }) => {
      // Update local status to failed
      setProcessingStatus(prev => ({ ...prev, [contentId]: 'failed' }))
      
      console.error(`Vector processing failed for content ${contentId}:`, error)
    }
  })

  const getVectorStatus = async (contentId: number): Promise<VectorStatus> => {
    try {
      const response = await api.get<VectorStatus>(`/api/content/${contentId}/vector-status`)
      return response.data
    } catch (error) {
      console.error(`Error getting vector status for content ${contentId}:`, error)
      throw error
    }
  }

  const getProcessingStatus = (contentId: number): string => {
    return processingStatus[contentId] || 'not_started'
  }

  const resetProcessingStatus = (contentId: number) => {
    setProcessingStatus(prev => {
      const newStatus = { ...prev }
      delete newStatus[contentId]
      return newStatus
    })
  }

  return {
    processContentForVector: processContentForVector.mutate,
    getVectorStatus,
    getProcessingStatus,
    resetProcessingStatus,
    isProcessing: processContentForVector.isPending,
    error: processContentForVector.error
  }
} 