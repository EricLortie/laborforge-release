import React, { useCallback, useEffect, useState } from 'react'
import SaveIcon from '@mui/icons-material/Save'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Snackbar,
  Typography
} from '@mui/material'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import { isAdminEcosystem } from '../../constants/ecosystems'
import { useSettings } from '../../contexts/SettingsContext'
import { ModelNameParser } from '../../utils/modelNameParser'
import { DiscoveryPageHeader } from '../common'
import { useEcosystem } from '../EcosystemProvider'
import { ModelCapabilityCard, PushModelDialog } from '../models'
import { useSession } from '../SessionManager'


// Capabilities and their order
const CAPABILITIES = [
  'text_generation',
  'embedding',
  'image_generation',
  'image_analysis',
  'audio_generation',
  'audio_transcription',
  'video_generation',
  'avatar_video_generation',
  'video_analysis',
  'reasoning',
  'code_generation',
  'multimodal',
];

export default function ModelConfigurationTab() {
  const {
    capabilityModels,
    loadingCapabilityModels,
    setCapabilityModels
  } = useSettings();

  const queryClient = useQueryClient();
  const { id: ecosystemId } = useEcosystem();
  const { user } = useSession();
  const isSuperuser = user?.is_superuser || false;

  // Capabilities are expected to evolve over time. The backend controls which capability
  // slots are visible to non-admin ecosystems (cascading from admin config).
  // We keep CAPABILITIES here as an ordering template.
  const [visibleCapabilities, setVisibleCapabilities] = useState<string[]>(CAPABILITIES);

  // Track staged changes
  const [stagedChanges, setStagedChanges] = useState<Record<string, {
    value: string;
    extraConfig?: Record<string, any>;
  }>>({});
  const [saving, setSaving] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  // Push dialog state
  const [pushDialogOpen, setPushDialogOpen] = useState(false);
  const [pushCapability, setPushCapability] = useState('text_generation');
  const [pushMode, setPushMode] = useState<'agents' | 'ecosystems' | 'all_agents' | 'platform_ecosystems' | 'platform_agents'>('agents');

  // Extra config for capabilities that need it (voice, avatar, etc.)
  const [extraConfigs, setExtraConfigs] = useState<Record<string, Record<string, any>>>({});

  // Load extra configs from settings on mount
  useEffect(() => {
    const loadExtraConfigs = async () => {
      try {
        const settingsResponse = await api.get('/api/settings');
        const providerConfigs = settingsResponse.data.provider_configs || {};
        
        // Extract voice config for audio_generation
        const audioModel = capabilityModels.audio_generation || '';
        const audioProvider = ModelNameParser.parseProviderModel(audioModel).provider;
        if (audioProvider && providerConfigs[audioProvider]) {
          setExtraConfigs(prev => ({
            ...prev,
            audio_generation: {
              voice_id: providerConfigs[audioProvider].default_voice_id || 
                        providerConfigs[audioProvider].connection_config?.default_voice_id || '',
              stability: providerConfigs[audioProvider].voice_settings?.stability,
              similarity_boost: providerConfigs[audioProvider].voice_settings?.similarity_boost,
            }
          }));
        }

        // Extract avatar/voice config for avatar_video_generation
        const videoModel = capabilityModels.avatar_video_generation || '';
        const videoProvider = ModelNameParser.parseProviderModel(videoModel).provider || videoModel;
        if (videoProvider && providerConfigs[videoProvider]) {
          setExtraConfigs(prev => ({
            ...prev,
            avatar_video_generation: {
              avatar_id: providerConfigs[videoProvider].default_avatar_id ||
                         providerConfigs[videoProvider].connection_config?.default_avatar_id || '',
              voice_id: providerConfigs[videoProvider].default_voice_id ||
                        providerConfigs[videoProvider].connection_config?.default_voice_id || '',
            }
          }));
        }
      } catch (error) {
        console.error('Failed to load extra configs:', error);
      }
    };

    if (!loadingCapabilityModels) {
      loadExtraConfigs();
    }
  }, [capabilityModels, loadingCapabilityModels]);

  // Load capability visibility (admin sees all; non-admin may hide experimental slots)
  useEffect(() => {
    const loadVisibleCapabilities = async () => {
      try {
        if (isAdminEcosystem(ecosystemId)) {
          setVisibleCapabilities(CAPABILITIES);
          return;
        }
        const res = await api.get('/api/settings/capabilities');
        const allowed = new Set(Object.keys(res.data || {}));
        setVisibleCapabilities(CAPABILITIES.filter((c) => allowed.has(c)));
      } catch (_e) {
        // Fail open to the static list if the endpoint is unavailable.
        setVisibleCapabilities(CAPABILITIES);
      }
    };

    loadVisibleCapabilities();
  }, [ecosystemId]);

  // Check if there are unsaved changes
  const hasUnsavedChanges = Object.keys(stagedChanges).length > 0;

  const handleCapabilityChange = useCallback((capability: string, value: string, extraConfig?: Record<string, any>) => {
    // Stage the change
    setStagedChanges(prev => ({
      ...prev,
      [capability]: { value, extraConfig }
    }));

    // Also update the context immediately for visual feedback
    setCapabilityModels(prev => ({ ...prev, [capability]: value }));

    // Update extra configs
    if (extraConfig) {
      setExtraConfigs(prev => ({ ...prev, [capability]: extraConfig }));
    }
  }, [setCapabilityModels]);

  const handleSave = async () => {
    try {
      setSaving(true);
      setSaveError(null);

      // Build the final capability models object
      const finalModels = { ...capabilityModels };
      Object.entries(stagedChanges).forEach(([capability, change]) => {
        finalModels[capability] = change.value;
      });

      // Save capability models
      await api.post('/api/settings/default-models', finalModels);

      // Save extra configs (voice, avatar, etc.)
      for (const [capability, config] of Object.entries(stagedChanges)) {
        if (config.extraConfig && Object.keys(config.extraConfig).length > 0) {
          const { provider } = ModelNameParser.parseProviderModel(config.value);
          if (provider) {
            // Build connection_config update
            const connectionConfig: Record<string, any> = {};
            
            if (config.extraConfig.voice_id) {
              connectionConfig.default_voice_id = config.extraConfig.voice_id;
            }
            if (config.extraConfig.avatar_id) {
              connectionConfig.default_avatar_id = config.extraConfig.avatar_id;
            }

            if (Object.keys(connectionConfig).length > 0) {
              await api.patch(`/api/settings/providers/${provider}/config`, {
                connection_config: connectionConfig
              });
            }

            // Handle voice settings separately if present
            if (config.extraConfig.stability !== undefined || config.extraConfig.similarity_boost !== undefined) {
              await api.patch(`/api/settings/providers/${provider}/config`, {
                voice_settings: {
                  stability: config.extraConfig.stability,
                  similarity_boost: config.extraConfig.similarity_boost,
                }
              });
            }
          }
        }
      }

      // Invalidate queries
      await queryClient.invalidateQueries({ queryKey: ['default-models', ecosystemId] });
      await queryClient.invalidateQueries({ queryKey: ['settings', ecosystemId] });

      // Clear staged changes
      setStagedChanges({});
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);

    } catch (error: any) {
      console.error('Failed to save model configuration:', error);
      setSaveError(error.response?.data?.detail || error.message || 'Failed to save');
    } finally {
      setSaving(false);
    }
  };

  const handlePushToAgents = (capability: string) => {
    setPushCapability(capability);
    setPushMode('agents');
    setPushDialogOpen(true);
  };

  const handlePushToEcosystems = (capability: string) => {
    setPushCapability(capability);
    setPushMode('ecosystems');
    setPushDialogOpen(true);
  };

  const handlePushToAllAgents = (capability: string) => {
    setPushCapability(capability);
    setPushMode('all_agents');
    setPushDialogOpen(true);
  };

  const handlePushToPlatformEcosystems = (capability: string) => {
    setPushCapability(capability);
    setPushMode('platform_ecosystems');
    setPushDialogOpen(true);
  };

  const handlePushToPlatformAgents = (capability: string) => {
    setPushCapability(capability);
    setPushMode('platform_agents');
    setPushDialogOpen(true);
  };

  const getCurrentValue = (capability: string): string => {
    return stagedChanges[capability]?.value || capabilityModels[capability] || '';
  };

  const getExtraConfig = (capability: string): Record<string, any> => {
    return stagedChanges[capability]?.extraConfig || extraConfigs[capability] || {};
  };

  const currentPushValue = getCurrentValue(pushCapability);
  const { provider: pushProvider, model: pushModel } = ModelNameParser.parseProviderModel(currentPushValue);

  return (
    <Box>
      <DiscoveryPageHeader
        title="Model Configuration"
        description="Configure default models for different AI capabilities when no explicit model is specified."
        size="sm"
        marginBottom={3}
        actions={
          <Button
            variant="contained"
            startIcon={saving ? <CircularProgress size={20} color="inherit" /> : <SaveIcon />}
            onClick={handleSave}
            disabled={saving || loadingCapabilityModels || !hasUnsavedChanges}
            sx={{ minWidth: 120 }}
          >
            {saving ? 'Saving...' : 'Save'}
          </Button>
        }
      >
        {isSuperuser && isAdminEcosystem(ecosystemId) && (
          <Typography variant="caption" color="primary" sx={{ display: 'block', mt: 0.5 }}>
            As a superuser in the admin ecosystem, you can push models to all ecosystems.
          </Typography>
        )}
      </DiscoveryPageHeader>

      {/* Unsaved Changes Alert */}
      {hasUnsavedChanges && (
        <Alert severity="warning" sx={{ mb: 3 }}>
          You have unsaved changes. Click "Save" to persist your configuration.
        </Alert>
      )}

      {/* Success/Error Messages */}
      <Snackbar
        open={saveSuccess}
        autoHideDuration={3000}
        onClose={() => setSaveSuccess(false)}
        anchorOrigin={{ vertical: 'top', horizontal: 'center' }}
      >
        <Alert severity="success" onClose={() => setSaveSuccess(false)}>
          Model configuration saved successfully!
        </Alert>
      </Snackbar>

      <Snackbar
        open={!!saveError}
        autoHideDuration={6000}
        onClose={() => setSaveError(null)}
        anchorOrigin={{ vertical: 'top', horizontal: 'center' }}
      >
        <Alert severity="error" onClose={() => setSaveError(null)}>
          {saveError}
        </Alert>
      </Snackbar>

      {/* Loading State */}
      {loadingCapabilityModels ? (
        <Box display="flex" justifyContent="center" p={3}>
          <CircularProgress />
        </Box>
      ) : (
        <Box
          sx={{
            display: 'grid',
            gap: 3,
            gridTemplateColumns: {
              xs: '1fr',
              sm: 'repeat(2, 1fr)',
              md: 'repeat(3, 1fr)'
            },
          }}
        >
          {visibleCapabilities.map((capability) => (
            <ModelCapabilityCard
              key={capability}
              capability={capability}
              value={getCurrentValue(capability)}
              onChange={(value, extraConfig) => handleCapabilityChange(capability, value, extraConfig)}
              extraConfig={getExtraConfig(capability)}
              context="ecosystem"
              showPushToAgents={capability === 'text_generation'}
              showPushToEcosystems={isSuperuser && isAdminEcosystem(ecosystemId)}
              showPushToAllAgents={isSuperuser && isAdminEcosystem(ecosystemId)}
              showPushToPlatformEcosystems={isSuperuser && isAdminEcosystem(ecosystemId)}
              showPushToPlatformAgents={isSuperuser && isAdminEcosystem(ecosystemId)}
              onPushToAgents={() => handlePushToAgents(capability)}
              onPushToEcosystems={() => handlePushToEcosystems(capability)}
              onPushToAllAgents={() => handlePushToAllAgents(capability)}
              onPushToPlatformEcosystems={() => handlePushToPlatformEcosystems(capability)}
              onPushToPlatformAgents={() => handlePushToPlatformAgents(capability)}
              hasUnsavedChanges={!!stagedChanges[capability]}
              isSuperuser={isSuperuser}
              currentEcosystemId={ecosystemId}
            />
          ))}
        </Box>
      )}

      {/* Push Model Dialog */}
      <PushModelDialog
        open={pushDialogOpen}
        onClose={() => setPushDialogOpen(false)}
        provider={pushProvider || ''}
        model={pushModel || ''}
        capability={pushCapability}
        mode={pushMode}
        isSuperuser={isSuperuser}
        currentEcosystemId={ecosystemId}
        onSuccess={() => {
          // Optionally refresh data after push
          queryClient.invalidateQueries({ queryKey: ['agents'] });
        }}
      />
    </Box>
  );
}
