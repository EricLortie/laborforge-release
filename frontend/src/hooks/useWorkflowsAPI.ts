import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api'
import type {
  DeployVersionRequest,
  ForkWorkflowRequest,
  LangGraphWorkflow,
  NodeTypeMetadata,
  PublishTemplateRequest,
  RollbackRequest,
  ShareWorkflowRequest,
  TemplateInstantiateRequest,
  TemplateInstantiateResponse,
  TemplateListItem,
  VersionCompareResult,
  WorkflowCreateRequest,
  WorkflowExecuteRequest,
  WorkflowExecution,
  WorkflowHealth,
  WorkflowMetricsSnapshot,
  WorkflowPreExecutionResult,
  WorkflowTrends,
  WorkflowUpdateRequest,
  WorkflowValidationResponse,
  WorkflowVersion
} from '../types/workflows'
/**
 * React Query Hooks for Workflows API
 * 
 * These hooks provide type-safe, cached access to the workflows API
 * with automatic refetching, error handling, and optimistic updates.
 * 
 * Following TanStack Query best practices:
 * - Separate hooks for queries and mutations
 * - Proper query key management
 * - Optimistic updates where appropriate
 * - Error handling and retry logic
 */



// ─── Query Keys ─────────────────────────────────────────────────────

/**
 * Centralized query keys for cache management
 * Uses slug strings for workflow-specific lookups (slug-based API)
 */
export const workflowKeys = {
  all: ['workflows'] as const,
  lists: () => [...workflowKeys.all, 'list'] as const,
  list: (ecosystemId: number) => [...workflowKeys.lists(), ecosystemId] as const,
  details: () => [...workflowKeys.all, 'detail'] as const,
  detail: (slug: string) => [...workflowKeys.details(), slug] as const,
  executions: (slug: string) => [...workflowKeys.detail(slug), 'executions'] as const,
  execution: (slug: string, executionId: number) =>
    [...workflowKeys.executions(slug), executionId] as const,
  nodeTypes: () => ['node-types'] as const,
  nodeTypeCatalog: () => ['node-type-catalog'] as const,
  preExecution: (slug: string) => [...workflowKeys.detail(slug), 'pre-execution'] as const,
  resources: {
    collections: () => ['workflow-resources', 'collections'] as const,
    embeddingModels: () => ['workflow-resources', 'embedding-models'] as const,
    ttsVoices: () => ['workflow-resources', 'tts-voices'] as const,
  },
  // Template keys (Phase 9)
  templates: () => [...workflowKeys.all, 'templates'] as const,
  templatesByCategory: (category: string) => [...workflowKeys.templates(), category] as const,
  shared: () => [...workflowKeys.all, 'shared'] as const,
  // Version keys (Phase 8)
  versions: (slug: string) => [...workflowKeys.detail(slug), 'versions'] as const,
  versionCompare: (slug: string, v1: number, v2: number) =>
    [...workflowKeys.versions(slug), 'compare', v1, v2] as const,
  // Metrics keys (Phase 7)
  metrics: {
    all: () => ['workflow-metrics'] as const,
    workflow: (slug: string) => ['workflow-metrics', slug] as const,
    trends: (slug: string, period?: string) => ['workflow-metrics', slug, 'trends', period] as const,
    health: (slug: string) => ['workflow-metrics', slug, 'health'] as const,
  },
};

// ─── Queries ────────────────────────────────────────────────────────

/**
 * Fetch all workflows for an ecosystem
 */
export function useWorkflows(ecosystemId: number) {
  return useQuery({
    queryKey: workflowKeys.list(ecosystemId),
    queryFn: async () => {
      const response = await api.get<LangGraphWorkflow[]>(
        `/api/workflows/`  // Trailing slash required by FastAPI
      );
      return response.data;
    },
    enabled: !!ecosystemId,
    staleTime: 30000, // 30 seconds
  });
}

/**
 * Fetch a single workflow by slug
 */
export function useWorkflow(slug: string | null) {
  return useQuery({
    queryKey: workflowKeys.detail(slug!),
    queryFn: async () => {
      const response = await api.get<LangGraphWorkflow>(
        `/api/workflows/${slug}`
      );
      return response.data;
    },
    enabled: !!slug,
    staleTime: 30000,
  });
}

/**
 * Fetch execution history for a workflow
 */
export function useWorkflowExecutions(slug: string | null) {
  return useQuery({
    queryKey: workflowKeys.executions(slug!),
    queryFn: async () => {
      const response = await api.get<WorkflowExecution[]>(
        `/api/workflows/${slug}/executions`
      );
      return response.data;
    },
    enabled: !!slug,
    staleTime: 10000, // 10 seconds
  });
}

/**
 * Fetch a single execution by ID
 */
export function useWorkflowExecutionById(slug: string, executionId: number) {
  return useQuery({
    queryKey: workflowKeys.execution(slug, executionId),
    queryFn: async () => {
      const response = await api.get<WorkflowExecution>(
        `/api/workflows/${slug}/executions/${executionId}`
      );
      return response.data;
    },
    enabled: !!slug && !!executionId,
    staleTime: 5000,
  });
}

/**
 * Fetch available node types
 */
export function useNodeTypes() {
  return useQuery({
    queryKey: workflowKeys.nodeTypes(),
    queryFn: async () => {
      const response = await api.get<string[]>(
        '/api/workflows/node-types'
      );
      return response.data;
    },
    staleTime: Infinity, // Node types don't change
  });
}

export function useNodeTypeCatalog() {
  return useQuery({
    queryKey: workflowKeys.nodeTypeCatalog(),
    queryFn: async () => {
      const response = await api.get<NodeTypeMetadata[]>(
        '/api/workflows/node-types/catalog'
      );
      return response.data;
    },
    staleTime: Infinity,
  });
}

// ─── Mutations ──────────────────────────────────────────────────────

/**
 * Create a new workflow
 */
export function useCreateWorkflow(ecosystemId: number) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (data: WorkflowCreateRequest) => {
      const response = await api.post<LangGraphWorkflow>(
        '/api/workflows/',
        {
          ...data,
          ecosystem_id: ecosystemId,
        }
      );
      return response.data;
    },
    onSuccess: (newWorkflow) => {
      // Invalidate and refetch workflows list
      queryClient.invalidateQueries({ 
        queryKey: workflowKeys.list(ecosystemId) 
      });
      
      // Add the new workflow to the cache
      queryClient.setQueryData(
        workflowKeys.detail(newWorkflow.slug),
        newWorkflow
      );
    },
  });
}

/**
 * Update an existing workflow
 */
export function useUpdateWorkflow(slug: string, ecosystemId: number) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (data: WorkflowUpdateRequest) => {
      const response = await api.put<LangGraphWorkflow>(
        `/api/workflows/${slug}`,
        data
      );
      return response.data;
    },
    onMutate: async (newData) => {
      // Cancel outgoing refetches
      await queryClient.cancelQueries({
        queryKey: workflowKeys.detail(slug)
      });

      // Snapshot previous value
      const previousWorkflow = queryClient.getQueryData<LangGraphWorkflow>(
        workflowKeys.detail(slug)
      );

      // Optimistically update
      if (previousWorkflow) {
        queryClient.setQueryData<LangGraphWorkflow>(
          workflowKeys.detail(slug),
          {
            ...previousWorkflow,
            ...newData,
          }
        );
      }

      return { previousWorkflow };
    },
    onError: (_err, _newData, context) => {
      // Rollback on error
      if (context?.previousWorkflow) {
        queryClient.setQueryData(
          workflowKeys.detail(slug),
          context.previousWorkflow
        );
      }
    },
    onSettled: () => {
      // Refetch after mutation
      queryClient.invalidateQueries({
        queryKey: workflowKeys.detail(slug)
      });
      queryClient.invalidateQueries({
        queryKey: workflowKeys.list(ecosystemId)
      });
    },
  });
}

/**
 * Delete a workflow
 */
export function useDeleteWorkflow(ecosystemId: number) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (slug: string) => {
      await api.delete(`/api/workflows/${slug}`);
      return slug;
    },
    onSuccess: (deletedSlug) => {
      // Remove from cache
      queryClient.removeQueries({
        queryKey: workflowKeys.detail(deletedSlug)
      });

      // Invalidate list
      queryClient.invalidateQueries({
        queryKey: workflowKeys.list(ecosystemId)
      });
    },
  });
}

/**
 * Validate a workflow
 */
export function useValidateWorkflow(slug: string) {
  return useMutation({
    mutationFn: async () => {
      const response = await api.post<WorkflowValidationResponse>(
        `/api/workflows/${slug}/validate`
      );
      return response.data;
    },
  });
}

export function useValidateWorkflowExecution(slug: string) {
  return useMutation({
    mutationFn: async (inputState: Record<string, any>) => {
      const response = await api.post<WorkflowPreExecutionResult>(
        `/api/workflows/${slug}/validate-execution`,
        inputState
      );
      return response.data;
    },
  });
}

/**
 * Cancel a running execution
 */
export function useCancelExecution(slug: string) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (executionId: number) => {
      await api.post(`/api/workflows/${slug}/executions/${executionId}/cancel`);
      return executionId;
    },
    onSuccess: (executionId) => {
      // Invalidate execution data
      queryClient.invalidateQueries({
        queryKey: workflowKeys.execution(slug, executionId)
      });
      queryClient.invalidateQueries({
        queryKey: workflowKeys.executions(slug)
      });
    },
  });
}

// ─── Execution Hook (SSE) ───────────────────────────────────────────

/**
 * Execute a workflow with Server-Sent Events streaming
 *
 * This hook manages the SSE connection and provides real-time updates
 * about workflow execution progress.
 */
export function useExecuteWorkflow(slug: string) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (data: WorkflowExecuteRequest) => {
      // Start the execution
      const response = await api.post(
        `/api/workflows/${slug}/execute`,
        data
      );
      return response.data;
    },
    onSuccess: () => {
      // Invalidate executions list after starting
      queryClient.invalidateQueries({
        queryKey: workflowKeys.executions(slug)
      });
    },
  });
}

// ─── Helper Functions ───────────────────────────────────────────────

/**
 * Prefetch a workflow for faster navigation
 */
export function usePrefetchWorkflow() {
  const queryClient = useQueryClient();

  return (slug: string) => {
    queryClient.prefetchQuery({
      queryKey: workflowKeys.detail(slug),
      queryFn: async () => {
        const response = await api.get<LangGraphWorkflow>(
          `/api/workflows/${slug}`
        );
        return response.data;
      },
    });
  };
}

// ─── Phase 2: Dynamic Resource Hooks ────────────────────────────────

/**
 * Fetch available vector collections for workflow nodes
 */
export function useWorkflowCollections() {
  return useQuery({
    queryKey: workflowKeys.resources.collections(),
    queryFn: async () => {
      const response = await api.get<{
        collections: Array<{
          name: string;
          description: string | null;
          document_count: number;
          embedding_model: string | null;
          provider: string | null;
          auto_created: boolean;
        }>;
      }>('/api/workflows/resources/collections');
      return response.data.collections;
    },
    staleTime: 60000, // 1 minute
  });
}

/**
 * Fetch available embedding models for workflow nodes
 */
export function useWorkflowEmbeddingModels() {
  return useQuery({
    queryKey: workflowKeys.resources.embeddingModels(),
    queryFn: async () => {
      const response = await api.get<{
        models: Array<{
          id: string;
          name: string;
          provider: string;
          dimensions: number | null;
          max_tokens: number | null;
        }>;
      }>('/api/workflows/resources/embedding-models');
      return response.data.models;
    },
    staleTime: 300000, // 5 minutes
  });
}

/**
 * Fetch available TTS voices for workflow nodes
 */
export function useWorkflowTTSVoices() {
  return useQuery({
    queryKey: workflowKeys.resources.ttsVoices(),
    queryFn: async () => {
      const response = await api.get<{
        voices: Array<{
          id: string;
          name: string;
          provider: string;
          description: string;
          language: string;
          gender: string;
          category: string;
        }>;
      }>('/api/workflows/resources/tts-voices');
      return response.data.voices;
    },
    staleTime: 300000, // 5 minutes
  });
}

// ═══════════════════════════════════════════════════════════════════════
// PHASE 9: TEMPLATES & SHARING
// ═══════════════════════════════════════════════════════════════════════

/**
 * Fetch available workflow templates
 */
export function useWorkflowTemplates(category?: string) {
  return useQuery({
    queryKey: category ? workflowKeys.templatesByCategory(category) : workflowKeys.templates(),
    queryFn: async () => {
      const params = new URLSearchParams();
      if (category) params.append('category', category);
      const response = await api.get<{
        total: number;
        templates: TemplateListItem[];
        categories: string[];
      }>(`/api/workflows/templates?${params}`);
      return response.data;
    },
    staleTime: 60000, // 1 minute
  });
}

/**
 * Fetch publicly shared workflows
 */
export function useSharedWorkflows() {
  return useQuery({
    queryKey: workflowKeys.shared(),
    queryFn: async () => {
      const response = await api.get<{
        total: number;
        workflows: LangGraphWorkflow[];
      }>('/api/workflows/shared');
      return response.data;
    },
    staleTime: 60000,
  });
}

/**
 * Instantiate a workflow from a template
 */
export function useInstantiateTemplate(ecosystemId: number) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async ({
      templateId,
      data,
    }: {
      templateId: number;
      data: TemplateInstantiateRequest;
    }) => {
      const response = await api.post<TemplateInstantiateResponse>(
        `/api/workflows/templates/${templateId}/instantiate`,
        data
      );
      return response.data;
    },
    onSuccess: (result) => {
      // Invalidate workflow list
      queryClient.invalidateQueries({ queryKey: workflowKeys.list(ecosystemId) });
      queryClient.invalidateQueries({ queryKey: workflowKeys.details() });
    },
  });
}

/**
 * Publish a workflow as a template
 */
export function usePublishTemplate(slug: string, ecosystemId: number) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (data: PublishTemplateRequest) => {
      const response = await api.post<{
        success: boolean;
        workflow_id: number;
        is_template: boolean;
        template_category: string;
        message: string;
      }>(`/api/workflows/${slug}/publish-template`, data);
      return response.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: workflowKeys.detail(slug) });
      queryClient.invalidateQueries({ queryKey: workflowKeys.list(ecosystemId) });
      queryClient.invalidateQueries({ queryKey: workflowKeys.templates() });
    },
  });
}

/**
 * Unpublish a workflow (remove template status)
 */
export function useUnpublishTemplate(slug: string, ecosystemId: number) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async () => {
      const response = await api.post<{
        success: boolean;
        workflow_id: number;
        is_template: boolean;
        message: string;
      }>(`/api/workflows/${slug}/unpublish-template`);
      return response.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: workflowKeys.detail(slug) });
      queryClient.invalidateQueries({ queryKey: workflowKeys.list(ecosystemId) });
      queryClient.invalidateQueries({ queryKey: workflowKeys.templates() });
    },
  });
}

/**
 * Share or unshare a workflow publicly
 */
export function useShareWorkflow(slug: string, ecosystemId: number) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (data: ShareWorkflowRequest) => {
      const response = await api.post<{
        success: boolean;
        workflow_id: number;
        is_public: boolean;
        message: string;
      }>(`/api/workflows/${slug}/share`, data);
      return response.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: workflowKeys.detail(slug) });
      queryClient.invalidateQueries({ queryKey: workflowKeys.list(ecosystemId) });
      queryClient.invalidateQueries({ queryKey: workflowKeys.shared() });
    },
  });
}

// ═══════════════════════════════════════════════════════════════════════
// PHASE 8: VERSIONING
// ═══════════════════════════════════════════════════════════════════════

/**
 * Fetch version history for a workflow
 */
export function useWorkflowVersions(slug: string | null) {
  return useQuery({
    queryKey: workflowKeys.versions(slug!),
    queryFn: async () => {
      const response = await api.get<{
        workflow_id: number;
        workflow_name: string;
        current_version: number;
        total_versions: number;
        versions: WorkflowVersion[];
      }>(`/api/workflows/${slug}/versions`);
      return response.data;
    },
    enabled: !!slug,
    staleTime: 30000,
  });
}

/**
 * Compare two workflow versions
 */
export function useCompareVersions(slug: string, versionA: number, versionB: number) {
  return useQuery({
    queryKey: workflowKeys.versionCompare(slug, versionA, versionB),
    queryFn: async () => {
      const response = await api.get<VersionCompareResult>(
        `/api/workflows/${slug}/versions/compare?from_version=${versionA}&to_version=${versionB}`
      );
      return response.data;
    },
    enabled: !!slug && versionA > 0 && versionB > 0,
    staleTime: Infinity, // Version comparisons don't change
  });
}

/**
 * Deploy a specific version to a workspace
 */
export function useDeployVersion(slug: string) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async ({
      versionNumber,
      data,
    }: {
      versionNumber: number;
      data: DeployVersionRequest;
    }) => {
      const response = await api.post<{
        success: boolean;
        deployment_id: number;
        version_number: number;
        workspace: string;
        message: string;
      }>(`/api/workflows/${slug}/versions/${versionNumber}/deploy`, data);
      return response.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: workflowKeys.versions(slug) });
      queryClient.invalidateQueries({ queryKey: workflowKeys.detail(slug) });
    },
  });
}

/**
 * Rollback to a previous version
 */
export function useRollbackWorkflow(slug: string, ecosystemId: number) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (data: RollbackRequest) => {
      const response = await api.post<{
        success: boolean;
        workflow_id: number;
        rolled_back_to_version: number;
        new_version: number;
        message: string;
      }>(`/api/workflows/${slug}/versions/rollback`, data);
      return response.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: workflowKeys.versions(slug) });
      queryClient.invalidateQueries({ queryKey: workflowKeys.detail(slug) });
      queryClient.invalidateQueries({ queryKey: workflowKeys.list(ecosystemId) });
    },
  });
}

/**
 * Fork a workflow (optionally to another ecosystem)
 */
export function useForkWorkflow(slug: string, ecosystemId: number) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (data: ForkWorkflowRequest) => {
      const response = await api.post<{
        success: boolean;
        new_workflow_id: number;
        new_workflow_slug: string;
        forked_from: {
          workflow_id: number;
          workflow_slug: string;
          workflow_name: string;
          version_number: number;
        };
        message: string;
      }>(`/api/workflows/${slug}/versions/${data.version_number}/fork?new_slug=${data.new_slug}`, data);
      return response.data;
    },
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: workflowKeys.list(ecosystemId) });
      // If forked to different ecosystem, that list will be stale too
      queryClient.invalidateQueries({ queryKey: workflowKeys.lists() });
    },
  });
}

// ═══════════════════════════════════════════════════════════════════════
// PHASE 7: METRICS & ANALYTICS
// ═══════════════════════════════════════════════════════════════════════

/**
 * Fetch metrics snapshots for a workflow
 */
export function useWorkflowMetrics(
  slug: string | null,
  options?: {
    aggregationLevel?: 'hourly' | 'daily' | 'weekly';
    limit?: number;
  }
) {
  return useQuery({
    queryKey: workflowKeys.metrics.workflow(slug!),
    queryFn: async () => {
      const params = new URLSearchParams();
      if (options?.aggregationLevel) params.append('aggregation_level', options.aggregationLevel);
      if (options?.limit) params.append('limit', String(options.limit));
      const response = await api.get<{
        workflow_id: number;
        metrics: WorkflowMetricsSnapshot[];
      }>(`/api/workflows/${slug}/metrics?${params}`);
      return response.data;
    },
    enabled: !!slug,
    staleTime: 60000, // 1 minute
  });
}

/**
 * Fetch workflow execution trends
 */
export function useWorkflowTrends(
  slug: string | null,
  period: '24h' | '7d' | '30d' = '7d'
) {
  return useQuery({
    queryKey: workflowKeys.metrics.trends(slug!, period),
    queryFn: async () => {
      const response = await api.get<WorkflowTrends>(
        `/api/workflows/${slug}/analytics/health?period=${period}`
      );
      return response.data;
    },
    enabled: !!slug,
    staleTime: 300000, // 5 minutes
  });
}

/**
 * Fetch workflow health status
 */
export function useWorkflowHealth(slug: string | null) {
  return useQuery({
    queryKey: workflowKeys.metrics.health(slug!),
    queryFn: async () => {
      const response = await api.get<WorkflowHealth>(
        `/api/workflows/${slug}/analytics/health`
      );
      return response.data;
    },
    enabled: !!slug,
    staleTime: 60000, // 1 minute
    refetchInterval: 60000, // Auto-refresh every minute
  });
}

/**
 * Fetch global workflow metrics (across all workflows)
 */
export function useGlobalWorkflowMetrics() {
  return useQuery({
    queryKey: workflowKeys.metrics.all(),
    queryFn: async () => {
      const response = await api.get<{
        total_workflows: number;
        total_executions_24h: number;
        avg_success_rate: number;
        total_cost_24h: number;
        top_workflows: Array<{
          id: number;
          name: string;
          executions: number;
          success_rate: number;
        }>;
      }>('/api/workflows/metrics/summary');
      return response.data;
    },
    staleTime: 300000, // 5 minutes
  });
}

