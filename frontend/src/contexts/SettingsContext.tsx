import React, { ReactNode, createContext, useContext } from 'react'
import { useSettingsState } from '../hooks/useSettingsState'
import type { Settings } from '../types'


interface SettingsContextType {
  // State
  form: any;
  modelTesting: any;
  providers: Record<string, any>;
  providerModels: Record<string, any[]>;
  providerModelsLoading: Record<string, boolean>;
  providerModelsError: Record<string, string | null>;
  providerConfigs: Record<string, any>;
  dialogs: any;
  tools: any[];
  toolLoading: boolean;
  toolError: string | null;
  capabilityModels: Record<string, string>;
  loadingCapabilityModels: boolean;
  
  // Save state
  isDirty: boolean;
  isSaving: boolean;
  saveError: string | null;
  lastSaved: Date | null;
  
  // Provider configuration state
  selectedProvider: string;
  selectedModel: string;
  apiKey: string;
  customEndpoint: string;
  customConfig: string;
  testingConnection: string | null;
  testResult: any;
  testDialog: boolean;
  modelsDialog: boolean;
  selectedProviderModels: any;
  loadingModels: boolean;
  
  // Ecosystem state
  ecosystemId: number;
  
  // Actions
  updateFormField: (field: string, value: any) => void;
  updateNestedField: (path: string[], value: any) => void;
  updateModelTesting: (field: string, value: any) => void;
  setDialog: (dialogName: "apiKey" | "test" | "models" | "toolConfig" | "toolTest", open: boolean) => void;
  markAsSaved: () => void;
  resetChanges: () => void;
  
  // Custom save handler management (for tabs with their own save logic)
  registerCustomSaveHandler: (saveHandler: () => Promise<void>, resetHandler?: () => void) => void;
  unregisterCustomSaveHandler: () => void;
  getCustomSaveHandler: () => (() => Promise<void>) | null;
  setIsDirty: (dirty: boolean) => void;
  
  // Setters
  setForm: (form: any) => void;
  setProviders: (providers: Record<string, any>) => void;
  setProviderModels: (models: Record<string, any[]>) => void;
  setProviderConfigs: (configs: Record<string, any>) => void;
  setTools: (tools: any[]) => void;
  setToolLoading: (loading: boolean) => void;
  setToolError: (error: string | null) => void;
  setCapabilityModels: React.Dispatch<React.SetStateAction<Record<string, string>>>;
  setLoadingCapabilityModels: (loading: boolean) => void;
  setSelectedProvider: (provider: string) => void;
  setSelectedModel: (model: string) => void;
  setApiKey: (key: string) => void;
  setCustomEndpoint: (endpoint: string) => void;
  setCustomConfig: (config: string) => void;
  setTestingConnection: (connection: string | null) => void;
  setTestResult: (result: any) => void;
  setTestDialog: (open: boolean) => void;
  setModelsDialog: (open: boolean) => void;
  setSelectedProviderModels: (models: any) => void;
  setLoadingModels: (loading: boolean) => void;
  setEcosystemId: (id: number) => void;
  setIsSaving: (saving: boolean) => void;
  setSaveError: (error: string | null) => void;
  fetchProviderModels: (provider: string, loader: (p: string) => Promise<any>) => Promise<void>;
  clearProviderModels: (provider?: string) => void;
}

const SettingsContext = createContext<SettingsContextType | undefined>(undefined);

interface SettingsProviderProps {
  children: ReactNode;
  initialSettings?: Settings;
  initialProviders?: Record<string, any>;
  initialTools?: any[];
  initialDefaultModels?: Record<string, string>;
}

export function SettingsProvider({ children, initialSettings, initialProviders, initialTools, initialDefaultModels }: SettingsProviderProps) {
  const settingsState = useSettingsState(initialSettings);
  
  // Update the providers, tools, and default models data when they're available
  React.useEffect(() => {
    if (initialProviders) {
      settingsState.setProviders(initialProviders);
    }
    if (initialTools) {
      settingsState.setTools(initialTools);
    }
    if (initialDefaultModels) {
      settingsState.setCapabilityModels(initialDefaultModels);
    }
  }, [initialProviders, initialTools, initialDefaultModels, settingsState.setProviders, settingsState.setTools, settingsState.setCapabilityModels]);
  
  return (
    <SettingsContext.Provider value={settingsState}>
      {children}
    </SettingsContext.Provider>
  );
}

export function useSettings() {
  const context = useContext(SettingsContext);
  if (context === undefined) {
    throw new Error('useSettings must be used within a SettingsProvider');
  }
  return context;
} 