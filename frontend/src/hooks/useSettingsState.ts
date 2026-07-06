import { useCallback, useEffect, useRef, useState } from 'react'
import type { Settings } from '../types'


// Extend Settings type to include model_errors
type SettingsWithErrors = Settings & {
  model_errors: Record<string, string>
}

export function useSettingsState(initialSettings?: Settings) {
  // Save state tracking
  const [isDirty, setIsDirty] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [lastSaved, setLastSaved] = useState<Date | null>(null);
  const initialFormRef = useRef<SettingsWithErrors | null>(null);
  
  // Custom save handler for tabs with their own save logic (e.g., Privacy tab)
  const customSaveHandlerRef = useRef<(() => Promise<void>) | null>(null);
  const customResetHandlerRef = useRef<(() => void) | null>(null);

  // Main form state
  const [form, setForm] = useState<SettingsWithErrors>({
    default_agent: '',
    llm_provider: 'ollama',
    default_model_text_generation: '',
    default_model_embedding: '',
    default_model_image_gen: '',
    default_model_reasoning: '',
    local_dev: {
      enabled: false,
      provider: 'ollama',
      endpoint: 'http://localhost:11434'
    },
    providers: {},
    providers_config: {},
    available_models: {},
    model_errors: {},
    langchain: {
      memory_enabled: true,
      memory_window: 10,
      providers_supported: ['ollama', 'openai', 'anthropic'],
      version: '0.1.0'
    },
    tool_prompts: {},
    system_prompt: '',
    ecosystem_prompt: ''
  });

  // Model testing state
  const [modelTesting, setModelTesting] = useState({
    selectedProvider: '',
    selectedModel: '',
    selectedMode: 'standard' as 'standard' | 'streaming',
    testingConnection: null as string | null,
    modelSearchTerm: '',
    selectedCapability: '',
    sortBy: 'name'
  });

  // Provider system state
  const [providers, setProviders] = useState<Record<string, any>>({});
  const [providerModels, setProviderModels] = useState<Record<string, any[]>>({});
  const [providerModelsLoading, setProviderModelsLoading] = useState<Record<string, boolean>>({});
  const [providerModelsError, setProviderModelsError] = useState<Record<string, string | null>>({});
  const [providerConfigs, setProviderConfigs] = useState<Record<string, any>>({});

  // Dialog states
  const [dialogs, setDialogs] = useState({
    apiKey: false,
    test: false,
    models: false,
    toolConfig: false,
    toolTest: false
  });

  // Tool management state
  const [tools, setTools] = useState<any[]>([]);
  const [toolLoading, setToolLoading] = useState(false);
  const [toolError, setToolError] = useState<string | null>(null);

  // Capability models state
  const [capabilityModels, setCapabilityModels] = useState<Record<string, string>>({});
  const [loadingCapabilityModels, setLoadingCapabilityModels] = useState(false);
  
  // Provider configuration state
  const [selectedProvider, setSelectedProvider] = useState<string>('');
  const [selectedModel, setSelectedModel] = useState<string>('');
  const [apiKey, setApiKey] = useState<string>('');
  const [customEndpoint, setCustomEndpoint] = useState<string>('');
  const [customConfig, setCustomConfig] = useState<string>('');
  const [testingConnection, setTestingConnection] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<any>(null);
  const [testDialog, setTestDialog] = useState<boolean>(false);
  const [modelsDialog, setModelsDialog] = useState<boolean>(false);
  const [selectedProviderModels, setSelectedProviderModels] = useState<any>(null);
  const [loadingModels, setLoadingModels] = useState<boolean>(false);
  
  // Ecosystem state
  const [ecosystemId, setEcosystemId] = useState<number>(1);

  // Update form when settings load
  useEffect(() => {
    if (initialSettings) {
      const newForm = {
        ...initialSettings,
        model_errors: {} // Initialize with empty model_errors
      };
      setForm(newForm);
      initialFormRef.current = newForm;
      setIsDirty(false);
    }
  }, [initialSettings]);

  // Helper function to update form fields (marks as dirty)
  const updateFormField = useCallback((field: string, value: any) => {
    setForm(prev => ({
      ...prev,
      [field]: value
    }));
    setIsDirty(true);
    setSaveError(null);
  }, []);

  // Helper function to update nested form fields (marks as dirty)
  const updateNestedField = useCallback((path: string[], value: any) => {
    setForm(prev => {
      const newForm = { ...prev };
      let current: any = newForm;
      
      // Navigate to the nested location
      for (let i = 0; i < path.length - 1; i++) {
        current = current[path[i]];
      }
      
      // Set the final value
      current[path[path.length - 1]] = value;
      return newForm;
    });
    setIsDirty(true);
    setSaveError(null);
  }, []);

  // Mark settings as saved (called after successful save)
  const markAsSaved = useCallback(() => {
    setIsDirty(false);
    setLastSaved(new Date());
    setSaveError(null);
    initialFormRef.current = form;
  }, [form]);

  // Reset dirty state (e.g., after discarding changes)
  const resetChanges = useCallback(() => {
    // If there's a custom reset handler, call it
    if (customResetHandlerRef.current) {
      customResetHandlerRef.current();
    } else if (initialFormRef.current) {
      setForm(initialFormRef.current);
    }
    setIsDirty(false);
    setSaveError(null);
  }, []);

  // Register a custom save handler (for tabs with their own save logic)
  const registerCustomSaveHandler = useCallback((
    saveHandler: () => Promise<void>,
    resetHandler?: () => void
  ) => {
    customSaveHandlerRef.current = saveHandler;
    customResetHandlerRef.current = resetHandler || null;
  }, []);

  // Unregister custom save handler (when tab unmounts)
  const unregisterCustomSaveHandler = useCallback(() => {
    customSaveHandlerRef.current = null;
    customResetHandlerRef.current = null;
  }, []);

  // Get the current custom save handler (for the save bar to call)
  const getCustomSaveHandler = useCallback(() => {
    return customSaveHandlerRef.current;
  }, []);

  // Helper function to update model testing state
  const updateModelTesting = (field: string, value: any) => {
    setModelTesting(prev => ({
      ...prev,
      [field]: value
    }));
  };

  // Provider/model helpers
  const fetchProviderModels = async (provider: string, loader: (p: string) => Promise<any>): Promise<void> => {
    if (!provider || providerModelsLoading[provider]) {
      return;
    }

    setProviderModelsLoading(prev => ({ ...prev, [provider]: true }));
    setProviderModelsError(prev => ({ ...prev, [provider]: null }));

    try {
      const response = await loader(provider);
      const models = response?.data?.models || response?.data || [];
      setProviderModels(prev => ({ ...prev, [provider]: models }));
    } catch (err: any) {
      const message = err?.message || 'Failed to load provider models';
      setProviderModelsError(prev => ({ ...prev, [provider]: message }));
      setProviderModels(prev => ({ ...prev, [provider]: [] }));
    } finally {
      setProviderModelsLoading(prev => ({ ...prev, [provider]: false }));
    }
  };

  const clearProviderModels = (provider?: string) => {
    if (provider) {
      setProviderModels(prev => {
        const next = { ...prev };
        delete next[provider];
        return next;
      });
      setProviderModelsLoading(prev => {
        const next = { ...prev };
        delete next[provider];
        return next;
      });
      setProviderModelsError(prev => {
        const next = { ...prev };
        delete next[provider];
        return next;
      });
      return;
    }

    setProviderModels({});
    setProviderModelsLoading({});
    setProviderModelsError({});
  };

  // Helper function to open/close dialogs
  const setDialog = (dialogName: keyof typeof dialogs, open: boolean) => {
    setDialogs(prev => ({
      ...prev,
      [dialogName]: open
    }));
  };

  return {
    // State
    form,
    modelTesting,
    providers,
    providerModels,
    providerModelsLoading,
    providerModelsError,
    providerConfigs,
    dialogs,
    tools,
    toolLoading,
    toolError,
    capabilityModels,
    loadingCapabilityModels,
    
    // Save state
    isDirty,
    isSaving,
    saveError,
    lastSaved,
    
    // Provider configuration state
    selectedProvider,
    selectedModel,
    apiKey,
    customEndpoint,
    customConfig,
    testingConnection,
    testResult,
    testDialog,
    modelsDialog,
    selectedProviderModels,
    loadingModels,
    
    // Ecosystem state
    ecosystemId,
    
    // Setters
    setForm,
    setProviders,
    setProviderModels,
    setProviderConfigs,
    setTools,
    setToolLoading,
    setToolError,
    setCapabilityModels,
    setLoadingCapabilityModels,
    setSelectedProvider,
    setSelectedModel,
    setApiKey,
    setCustomEndpoint,
    setCustomConfig,
    setTestingConnection,
    setTestResult,
    setTestDialog,
    setModelsDialog,
    setSelectedProviderModels,
    setLoadingModels,
    setEcosystemId,
    setIsSaving,
    setSaveError,
    
    // Helper functions
    updateFormField,
    updateNestedField,
    updateModelTesting,
    fetchProviderModels,
    clearProviderModels,
    setDialog,
    markAsSaved,
    resetChanges,
    
    // Custom save handler management
    registerCustomSaveHandler,
    unregisterCustomSaveHandler,
    getCustomSaveHandler,
    setIsDirty
  };
} 