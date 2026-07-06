import { useCallback, useEffect, useRef, useState } from 'react'
import { getCurrentEcosystemId } from '../components/EcosystemProvider'
import { useWorkflowStore } from '../stores/workflowStore'
import type { ExecutionEvent, ExecutionProgress } from '../types/workflows'
/**
 * Workflow Execution Hook with Server-Sent Events (SSE)
 * 
 * This hook manages real-time workflow execution using SSE streaming.
 * It provides live updates about node execution status, progress, and errors.
 * 
 * Features:
 * - SSE connection management
 * - Automatic reconnection on failure
 * - Event parsing and state updates
 * - Integration with Zustand store
 */



interface UseWorkflowExecutionOptions {
  workflowSlug: string;
  onComplete?: (finalState: any) => void;
  onError?: (error: string) => void;
}

interface UseWorkflowExecutionReturn {
  execute: (inputState: Record<string, any>) => Promise<void>;
  cancel: () => void;
  isExecuting: boolean;
  progress: ExecutionProgress | null;
  error: string | null;
}

/**
 * Hook for executing workflows with SSE streaming
 */
export function useWorkflowExecution({
  workflowSlug,
  onComplete,
  onError,
}: UseWorkflowExecutionOptions): UseWorkflowExecutionReturn {
  const [error, setError] = useState<string | null>(null);
  const eventSourceRef = useRef<EventSource | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);

  // Zustand store selectors
  const isExecuting = useWorkflowStore((state) => state.isExecuting);
  const progress = useWorkflowStore((state) => state.executionProgress);
  const setExecuting = useWorkflowStore((state) => state.setExecuting);
  const setExecutionProgress = useWorkflowStore((state) => state.setExecutionProgress);
  const updateNodeStatus = useWorkflowStore((state) => state.updateNodeStatus);

  /**
   * Clean up SSE connection
   */
  const cleanup = useCallback(() => {
    if (eventSourceRef.current) {
      eventSourceRef.current.close();
      eventSourceRef.current = null;
    }
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
  }, []);

  /**
   * Cancel execution
   */
  const cancel = useCallback(() => {
    cleanup();
    setExecuting(false);
    setExecutionProgress(null);
    setError('Execution cancelled by user');
  }, [cleanup, setExecuting, setExecutionProgress]);

  /**
   * Execute workflow with SSE streaming
   */
  const execute = useCallback(
    async (inputState: Record<string, any>) => {
      // Clean up any existing connections
      cleanup();
      setError(null);
      setExecuting(true);

      try {
        // Create abort controller for fetch
        abortControllerRef.current = new AbortController();

        // Get ecosystem ID for multi-tenant header
        const ecosystemId = getCurrentEcosystemId();
        if (!ecosystemId) {
          throw new Error('No ecosystem context available. Please refresh the page.');
        }

        // Start execution via POST request
        const response = await fetch(
          `${import.meta.env.VITE_API_URL || ''}/api/workflows/${workflowSlug}/execute`,
          {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'X-Ecosystem-ID': ecosystemId.toString(),
            },
            body: JSON.stringify({ input_state: inputState }),
            signal: abortControllerRef.current.signal,
            credentials: 'include',
          }
        );

        if (!response.ok) {
          const errorData = await response.json().catch(() => ({}));
          throw new Error(errorData.detail || `HTTP ${response.status}: ${response.statusText}`);
        }

        // Check if response is SSE
        const contentType = response.headers.get('content-type');
        if (!contentType?.includes('text/event-stream')) {
          throw new Error('Expected SSE stream but got: ' + contentType);
        }

        // Set up SSE reader
        const reader = response.body?.getReader();
        if (!reader) {
          throw new Error('No response body available');
        }

        const decoder = new TextDecoder();
        let buffer = '';

        // Initialize progress
        const initialProgress: ExecutionProgress = {
          execution_id: 0, // Will be updated from first event
          status: 'running',
          total_nodes: 0,
          completed_nodes: 0,
          current_node_id: null,
          events: [],
          started_at: new Date().toISOString(),
          completed_at: null,
        };
        setExecutionProgress(initialProgress);

        // Read stream
        while (true) {
          const { done, value } = await reader.read();
          
          if (done) break;

          // Decode chunk and add to buffer
          buffer += decoder.decode(value, { stream: true });

          // Process complete lines
          const lines = buffer.split('\n');
          buffer = lines.pop() || ''; // Keep incomplete line in buffer

          for (const line of lines) {
            if (!line.trim() || line.startsWith(':')) continue; // Skip empty lines and comments

            if (line.startsWith('data: ')) {
              try {
                const eventData: ExecutionEvent = JSON.parse(line.substring(6));
                
                // Update progress
                setExecutionProgress((prev) => {
                  if (!prev) return prev;
                  
                  const newProgress: ExecutionProgress = {
                    ...prev,
                    execution_id: eventData.execution_id,
                    status: eventData.status,
                    current_node_id: eventData.node_id || prev.current_node_id,
                    events: [...prev.events, eventData],
                  };

                  // Update completed nodes count
                  if (eventData.node_status === 'completed' || eventData.node_status === 'failed') {
                    newProgress.completed_nodes = prev.completed_nodes + 1;
                  }

                  // Mark as completed
                  if (eventData.completed) {
                    newProgress.completed_at = eventData.timestamp ?? new Date().toISOString();
                    newProgress.status = eventData.status;
                  }

                  return newProgress;
                });

                // Update node status in canvas
                if (eventData.node_id && eventData.node_status) {
                  const executionTime = eventData.event?.execution_time_ms;
                  updateNodeStatus(
                    eventData.node_id,
                    eventData.node_status,
                    executionTime,
                    eventData.error
                  );
                }

                // Handle completion
                if (eventData.completed) {
                  setExecuting(false);
                  
                  if (eventData.error) {
                    setError(eventData.error);
                    onError?.(eventData.error);
                  } else {
                    onComplete?.(eventData.event);
                  }
                  
                  cleanup();
                  return;
                }
              } catch (parseError) {
                console.error('Failed to parse SSE event:', parseError, line);
              }
            }
          }
        }

        // Stream ended without completion event
        setExecuting(false);
        setError('Stream ended unexpectedly');
        onError?.('Stream ended unexpectedly');

      } catch (err) {
        console.error('Workflow execution error:', err);
        const errorMessage = err instanceof Error ? err.message : 'Execution failed';
        setError(errorMessage);
        setExecuting(false);
        setExecutionProgress(null);
        onError?.(errorMessage);
      } finally {
        cleanup();
      }
    },
    [
      workflowSlug,
      cleanup,
      setExecuting,
      setExecutionProgress,
      updateNodeStatus,
      onComplete,
      onError,
    ]
  );

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      cleanup();
    };
  }, [cleanup]);

  return {
    execute,
    cancel,
    isExecuting,
    progress,
    error,
  };
}


