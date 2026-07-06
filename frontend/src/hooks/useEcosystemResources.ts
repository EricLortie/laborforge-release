import { useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import { useWorkflowStore } from '../stores/workflowStore'
import type { Agent, FileProvider, Prompt, Tool, VectorProvider } from '../types/workflows'
import { useWorkflowCollections, useWorkflowEmbeddingModels, useWorkflowTTSVoices } from './useWorkflowsAPI'
/**
 * Ecosystem Resources Hook
 * 
 * This hook fetches and manages all ecosystem resources needed for
 * the workflow builder: agents, tools, prompts, vector providers, etc.
 * 
 * It integrates with the Zustand store to provide centralized access
 * to these resources throughout the workflow builder.
 */



interface UseEcosystemResourcesOptions {
  ecosystemId: number;
  enabled?: boolean;
}

/**
 * Fetch and manage ecosystem resources for workflow builder
 */
export function useEcosystemResources({
  ecosystemId,
  enabled = true,
}: UseEcosystemResourcesOptions) {
  // Zustand store actions
  const setAgents = useWorkflowStore((state) => state.setAgents);
  const setTools = useWorkflowStore((state) => state.setTools);
  const setPrompts = useWorkflowStore((state) => state.setPrompts);
  const setVectorProviders = useWorkflowStore((state) => state.setVectorProviders);
  const setFileProviders = useWorkflowStore((state) => state.setFileProviders);

  // Fetch agents
  const agentsQuery = useQuery({
    queryKey: ['agents', ecosystemId],
    queryFn: async () => {
      const response = await api.get<Agent[]>(
        `/api/agents?ecosystem_id=${ecosystemId}`
      );
      return response.data;
    },
    enabled: enabled && !!ecosystemId,
    staleTime: 60000, // 1 minute
  });

  // Fetch tools (optional - returns empty array if endpoint doesn't exist)
  const toolsQuery = useQuery({
    queryKey: ['tools', ecosystemId],
    queryFn: async () => {
      try {
        const response = await api.get<Tool[]>(
          `/api/tools?ecosystem_id=${ecosystemId}`
        );
        return response.data;
      } catch (error: any) {
        // If endpoint doesn't exist (404), return empty array
        if (error.response?.status === 404) {
          return [];
        }
        throw error;
      }
    },
    enabled: enabled && !!ecosystemId,
    staleTime: 60000,
    retry: false, // Don't retry 404s
  });

  // Fetch prompts (optional - returns empty array if endpoint doesn't exist)
  const promptsQuery = useQuery({
    queryKey: ['prompts', ecosystemId],
    queryFn: async () => {
      try {
        const response = await api.get<Prompt[]>(
          `/api/prompts?ecosystem_id=${ecosystemId}`
        );
        return response.data;
      } catch (error: any) {
        // If endpoint doesn't exist (404), return empty array
        if (error.response?.status === 404) {
          return [];
        }
        throw error;
      }
    },
    enabled: enabled && !!ecosystemId,
    staleTime: 60000,
    retry: false, // Don't retry 404s
  });

  // Fetch vector providers
  const vectorProvidersQuery = useQuery({
    queryKey: ['vector-providers', ecosystemId],
    queryFn: async () => {
      const response = await api.get<VectorProvider[]>(
        `/api/vector-db/providers?ecosystem_id=${ecosystemId}`
      );
      return response.data;
    },
    enabled: enabled && !!ecosystemId,
    staleTime: 60000,
  });

  // Fetch file providers
  const fileProvidersQuery = useQuery({
    queryKey: ['file-providers', ecosystemId],
    queryFn: async () => {
      const response = await api.get<FileProvider[]>(
        `/api/file-storage/providers?ecosystem_id=${ecosystemId}`
      );
      return response.data;
    },
    enabled: enabled && !!ecosystemId,
    staleTime: 60000,
  });

  // Phase 2: Fetch dynamic workflow resources
  const collectionsQuery = useWorkflowCollections();
  const embeddingModelsQuery = useWorkflowEmbeddingModels();
  const ttsVoicesQuery = useWorkflowTTSVoices();

  // Update Zustand store when data changes
  useEffect(() => {
    if (agentsQuery.data) {
      setAgents(agentsQuery.data);
    }
  }, [agentsQuery.data, setAgents]);

  useEffect(() => {
    if (toolsQuery.data) {
      setTools(toolsQuery.data);
    }
  }, [toolsQuery.data, setTools]);

  useEffect(() => {
    if (promptsQuery.data) {
      setPrompts(promptsQuery.data);
    }
  }, [promptsQuery.data, setPrompts]);

  useEffect(() => {
    if (vectorProvidersQuery.data) {
      setVectorProviders(vectorProvidersQuery.data);
    }
  }, [vectorProvidersQuery.data, setVectorProviders]);

  useEffect(() => {
    if (fileProvidersQuery.data) {
      setFileProviders(fileProvidersQuery.data);
    }
  }, [fileProvidersQuery.data, setFileProviders]);

  // Aggregate loading and error states
  const isLoading =
    agentsQuery.isLoading ||
    toolsQuery.isLoading ||
    promptsQuery.isLoading ||
    vectorProvidersQuery.isLoading ||
    fileProvidersQuery.isLoading ||
    collectionsQuery.isLoading ||
    embeddingModelsQuery.isLoading ||
    ttsVoicesQuery.isLoading;

  const isError =
    agentsQuery.isError ||
    toolsQuery.isError ||
    promptsQuery.isError ||
    vectorProvidersQuery.isError ||
    fileProvidersQuery.isError ||
    collectionsQuery.isError ||
    embeddingModelsQuery.isError ||
    ttsVoicesQuery.isError;

  const error =
    agentsQuery.error ||
    toolsQuery.error ||
    promptsQuery.error ||
    vectorProvidersQuery.error ||
    fileProvidersQuery.error ||
    collectionsQuery.error ||
    embeddingModelsQuery.error ||
    ttsVoicesQuery.error;

  // Refetch all resources
  const refetchAll = () => {
    agentsQuery.refetch();
    toolsQuery.refetch();
    promptsQuery.refetch();
    vectorProvidersQuery.refetch();
    fileProvidersQuery.refetch();
    collectionsQuery.refetch();
    embeddingModelsQuery.refetch();
    ttsVoicesQuery.refetch();
  };

  return {
    agents: agentsQuery.data || [],
    tools: toolsQuery.data || [],
    prompts: promptsQuery.data || [],
    vectorProviders: vectorProvidersQuery.data || [],
    fileProviders: fileProvidersQuery.data || [],
    collections: collectionsQuery.data || [],
    embeddingModels: embeddingModelsQuery.data || [],
    ttsVoices: ttsVoicesQuery.data || [],
    isLoading,
    isError,
    error,
    refetchAll,
  };
}


