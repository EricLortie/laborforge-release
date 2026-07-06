import React, { useEffect, useState } from 'react'
import PushIcon from '@mui/icons-material/CloudSync'
import EditIcon from '@mui/icons-material/Edit'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import EcosystemIcon from '@mui/icons-material/Public'
import AgentIcon from '@mui/icons-material/SmartToy'
import {
  Box,
  Button,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  FormControl,
  IconButton,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Slider,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { api, getProviderVoices, type VoiceInfo } from '../../api'
import { isAdminEcosystem } from '../../constants/ecosystems'
import { ModelNameParser } from '../../utils/modelNameParser'
import CapabilityModelSelector from '../CapabilityModelSelector'
import { LoadingIndicator } from '../loading/LoadingIndicator'
import { GameChip, GameDialog, GameMenu, GameTooltip } from '../game'
import LocalImageModelManager from './LocalImageModelManager'

// Capability display configuration
const CAPABILITY_CONFIG: Record<string, {
  label: string;
  description: string;
  chipLabel: string;
  chipColor: 'primary' | 'secondary' | 'success' | 'info' | 'warning' | 'error' | 'default';
}> = {
  text_generation: {
    label: 'Text Generation',
    description: 'Generate text content, responses, and creative writing',
    chipLabel: 'Core',
    chipColor: 'primary',
  },
  embedding: {
    label: 'Embedding',
    description: 'Convert text to vector embeddings for similarity search',
    chipLabel: 'Vector',
    chipColor: 'secondary',
  },
  image_generation: {
    label: 'Image Generation',
    description: 'Generate images from text descriptions',
    chipLabel: 'Visual',
    chipColor: 'success',
  },
  image_analysis: {
    label: 'Image Analysis',
    description: 'Analyze and understand image content',
    chipLabel: 'Vision',
    chipColor: 'info',
  },
  audio_generation: {
    label: 'Audio Generation',
    description: 'Generate speech from text (TTS)',
    chipLabel: 'Audio',
    chipColor: 'warning',
  },
  audio_transcription: {
    label: 'Audio Transcription',
    description: 'Convert speech to text (STT)',
    chipLabel: 'Speech',
    chipColor: 'warning',
  },
  video_generation: {
    label: 'Video Generation',
    description: 'Generate cinematic videos from text',
    chipLabel: 'Video',
    chipColor: 'error',
  },
  avatar_video_generation: {
    label: 'Avatar Video',
    description: 'Generate talking head videos with digital avatars',
    chipLabel: 'Video',
    chipColor: 'error',
  },
  video_analysis: {
    label: 'Video Analysis',
    description: 'Analyze and understand video content',
    chipLabel: 'Video',
    chipColor: 'error',
  },
  reasoning: {
    label: 'Reasoning',
    description: 'Advanced reasoning and problem-solving',
    chipLabel: 'Logic',
    chipColor: 'default',
  },
  code_generation: {
    label: 'Code Generation',
    description: 'Generate and analyze code',
    chipLabel: 'Dev',
    chipColor: 'primary',
  },
  multimodal: {
    label: 'Multimodal',
    description: 'Process multiple content types',
    chipLabel: 'Multi',
    chipColor: 'info',
  },
};

interface ExtraField {
  key: string;
  label: string;
  type: 'select' | 'slider' | 'text';
  options?: string[] | number[];
  options_endpoint?: string;
  min?: number;
  max?: number;
  step?: number;
  default?: any;
  required?: boolean;
  description?: string;
}

interface ModelCapabilityCardProps {
  capability: string;
  value: string;  // "provider:model" format
  onChange: (value: string, extraConfig?: Record<string, any>) => void;
  extraConfig?: Record<string, any>;  // voice_id, avatar_id, etc.
  context: 'ecosystem' | 'agent';
  disabled?: boolean;
  showPushToAgents?: boolean;
  showPushToEcosystems?: boolean;
  showPushToAllAgents?: boolean;
  showPushToPlatformEcosystems?: boolean;
  showPushToPlatformAgents?: boolean;
  onPushToAgents?: () => void;
  onPushToEcosystems?: () => void;
  onPushToAllAgents?: () => void;
  onPushToPlatformEcosystems?: () => void;
  onPushToPlatformAgents?: () => void;
  hasUnsavedChanges?: boolean;
  isSuperuser?: boolean;
  currentEcosystemId?: number;
}

// Enhanced Voice Selector - uses rich display with descriptions
function EnhancedVoiceSelector({
  voiceProvider,
  value,
  onChange,
  disabled = false,
}: {
  voiceProvider: string;
  value: string;
  onChange: (voiceId: string, voiceData?: VoiceInfo) => void;
  disabled?: boolean;
}) {
  const { data: voiceResponse, isLoading, error } = useQuery({
    queryKey: ['provider-voices', voiceProvider],
    queryFn: () => getProviderVoices(voiceProvider),
    enabled: !!voiceProvider,
    staleTime: 5 * 60 * 1000,
  });

  const voiceData = voiceResponse?.data;

  if (!voiceProvider) {
    return (
      <FormControl fullWidth>
        <InputLabel shrink>Voice</InputLabel>
        <Select value="" label="Voice" disabled displayEmpty>
          <MenuItem value="">Select a voice provider first</MenuItem>
        </Select>
        <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5 }}>
          Default voice for text-to-speech
        </Typography>
      </FormControl>
    );
  }

  if (isLoading) {
    return (
      <FormControl fullWidth>
        <InputLabel shrink>Voice</InputLabel>
        <Select value="" label="Voice" disabled displayEmpty>
          <MenuItem value="">
            <LoadingIndicator variant="inline" message="Loading voices..." size={16} />
          </MenuItem>
        </Select>
      </FormControl>
    );
  }

  if (error || !voiceData?.supports_voice) {
    return (
      <FormControl fullWidth>
        <InputLabel shrink>Voice</InputLabel>
        <Select value="" label="Voice" disabled displayEmpty>
          <MenuItem value="">
            {voiceData?.message || `Provider '${voiceProvider}' does not support voice`}
          </MenuItem>
        </Select>
      </FormControl>
    );
  }

  const voices = voiceData?.voices || [];
  const selectedVoice = voices.find((v: VoiceInfo) => v.voice_id === value);

  return (
    <FormControl fullWidth disabled={disabled}>
      <InputLabel shrink>Voice</InputLabel>
      <Select
        value={value || ''}
        onChange={(e) => {
          const selectedVoiceId = e.target.value;
          const voice = voices.find((v: VoiceInfo) => v.voice_id === selectedVoiceId);
          onChange(selectedVoiceId, voice);
        }}
        label="Voice"
        displayEmpty
        renderValue={(val) => {
          if (!val) return <Typography color="text.secondary">Select a voice...</Typography>;
          if (selectedVoice) {
            return (
              <Box sx={{ display: 'flex', flexDirection: 'column', py: 0.5 }}>
                <Typography variant="body2" fontWeight="medium">
                  {selectedVoice.name}
                </Typography>
                {selectedVoice.description && (
                  <Typography variant="caption" color="text.secondary" noWrap>
                    {selectedVoice.description}
                  </Typography>
                )}
              </Box>
            );
          }
          return val;
        }}
        MenuProps={{
          PaperProps: {
            style: { maxHeight: 400 }
          }
        }}
      >
        {voices.length === 0 ? (
          <MenuItem value="" disabled>No voices available</MenuItem>
        ) : (
          voices.map((voice: VoiceInfo) => (
            <MenuItem key={voice.voice_id} value={voice.voice_id}>
              <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-start', width: '100%' }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, width: '100%' }}>
                  <Typography variant="body2" sx={{ fontWeight: 'medium' }}>
                    {voice.name}
                  </Typography>
                  {voice.free_users_allowed && (
                    <GameChip label="Free" size="small" color="success" sx={{ height: 18, fontSize: '0.65rem' }} />
                  )}
                  {voice.category && (
                    <GameChip 
                      label={voice.category} 
                      size="small" 
                      variant="outlined"
                      sx={{ height: 18, fontSize: '0.65rem', ml: 'auto' }} 
                    />
                  )}
                </Box>
                {voice.description && (
                  <Typography variant="caption" color="text.secondary" sx={{ mt: 0.25 }}>
                    {voice.description}
                  </Typography>
                )}
              </Box>
            </MenuItem>
          ))
        )}
      </Select>
      <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5 }}>
        Default voice for text-to-speech
      </Typography>
    </FormControl>
  );
}

export default function ModelCapabilityCard({
  capability,
  value,
  onChange,
  extraConfig = {},
  context,
  disabled = false,
  showPushToAgents = false,
  showPushToEcosystems = false,
  showPushToAllAgents = false,
  showPushToPlatformEcosystems = false,
  showPushToPlatformAgents = false,
  onPushToAgents,
  onPushToEcosystems,
  onPushToAllAgents,
  onPushToPlatformEcosystems,
  onPushToPlatformAgents,
  hasUnsavedChanges = false,
  isSuperuser = false,
  currentEcosystemId,
}: ModelCapabilityCardProps) {
  const [dialogOpen, setDialogOpen] = useState(false);
  const [editValue, setEditValue] = useState(value);
  const [editExtraConfig, setEditExtraConfig] = useState<Record<string, any>>(extraConfig);
  const [extraFields, setExtraFields] = useState<ExtraField[]>([]);
  const [fieldOptions, setFieldOptions] = useState<Record<string, any[]>>({});
  const [loadingOptions, setLoadingOptions] = useState<Record<string, boolean>>({});
  const [pushMenuAnchor, setPushMenuAnchor] = useState<null | HTMLElement>(null);

  const config = CAPABILITY_CONFIG[capability] || {
    label: capability.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase()),
    description: '',
    chipLabel: 'Other',
    chipColor: 'default' as const,
  };

  const { provider, model } = ModelNameParser.parseProviderModel(value);

  // Determine if we should show push buttons
  const canPushToAgents = showPushToAgents && context === 'ecosystem' && capability === 'text_generation' && value;
  const canPushToEcosystems = showPushToEcosystems && context === 'ecosystem' && isSuperuser && isAdminEcosystem(currentEcosystemId) && value;
  const canPushToAllAgents =
    showPushToAllAgents && context === 'ecosystem' && isSuperuser && isAdminEcosystem(currentEcosystemId) && capability === 'text_generation' && value;
  const canPushToPlatformEcosystems =
    showPushToPlatformEcosystems && context === 'ecosystem' && isSuperuser && isAdminEcosystem(currentEcosystemId) && value;
  const canPushToPlatformAgents =
    showPushToPlatformAgents && context === 'ecosystem' && isSuperuser && isAdminEcosystem(currentEcosystemId) && capability === 'text_generation' && value;
  const hasPushOptions =
    canPushToAgents || canPushToEcosystems || canPushToAllAgents || canPushToPlatformEcosystems || canPushToPlatformAgents;

  // Fetch capability metadata when dialog opens
  useEffect(() => {
    if (dialogOpen) {
      fetchCapabilityMetadata();
    }
  }, [dialogOpen, capability]);

  // Fetch options when provider changes
  useEffect(() => {
    if (dialogOpen && editValue) {
      const { provider: editProvider } = ModelNameParser.parseProviderModel(editValue);
      if (editProvider) {
        fetchCapabilityMetadata(editProvider);
      }
    }
  }, [editValue]);

  const fetchCapabilityMetadata = async (forProvider?: string) => {
    try {
      const providerToUse = forProvider || provider;
      const params = providerToUse ? `?provider=${providerToUse}` : '';
      const response = await api.get(`/api/settings/capabilities/${capability}/metadata${params}`);
      
      if (response.data.extra_fields) {
        setExtraFields(response.data.extra_fields);
        
        // Fetch options for select fields
        for (const field of response.data.extra_fields) {
          if (field.type === 'select' && field.options_endpoint) {
            fetchFieldOptions(field.key, field.options_endpoint);
          } else if (field.type === 'select' && field.options) {
            // Static options
            setFieldOptions(prev => ({
              ...prev,
              [field.key]: field.options.map((opt: any) => ({ id: opt, name: String(opt) }))
            }));
          }
        }
      }
    } catch (error) {
      console.error('Failed to fetch capability metadata:', error);
    }
  };

  const fetchFieldOptions = async (fieldKey: string, endpoint: string) => {
    setLoadingOptions(prev => ({ ...prev, [fieldKey]: true }));
    try {
      const response = await api.get(endpoint);
      // Handle different response formats
      const options = response.data.voices || response.data.avatars || response.data.options || [];
      setFieldOptions(prev => ({
        ...prev,
        [fieldKey]: options.map((opt: any) => ({
          id: opt.voice_id || opt.avatar_id || opt.id || opt,
          name: opt.name || opt.label || String(opt),
        }))
      }));
    } catch (error) {
      console.error(`Failed to fetch options for ${fieldKey}:`, error);
      setFieldOptions(prev => ({ ...prev, [fieldKey]: [] }));
    } finally {
      setLoadingOptions(prev => ({ ...prev, [fieldKey]: false }));
    }
  };

  const handleOpenDialog = () => {
    // Normalize value to string for the editor
    setEditValue(ModelNameParser.normalizeModelConfig(value));
    setEditExtraConfig({ ...extraConfig });
    setDialogOpen(true);
  };

  const handleCloseDialog = () => {
    setDialogOpen(false);
  };

  const handleApply = () => {
    onChange(editValue, editExtraConfig);
    setDialogOpen(false);
  };

  const handleExtraFieldChange = (key: string, newValue: any) => {
    setEditExtraConfig(prev => ({ ...prev, [key]: newValue }));
  };

  const handlePushMenuOpen = (event: React.MouseEvent<HTMLElement>) => {
    setPushMenuAnchor(event.currentTarget);
  };

  const handlePushMenuClose = () => {
    setPushMenuAnchor(null);
  };

  const handlePushToAgentsClick = () => {
    handlePushMenuClose();
    if (onPushToAgents) onPushToAgents();
  };

  const handlePushToEcosystemsClick = () => {
    handlePushMenuClose();
    if (onPushToEcosystems) onPushToEcosystems();
  };

  const renderExtraFieldControl = (field: ExtraField) => {
    const currentValue = editExtraConfig[field.key] ?? field.default ?? '';

    switch (field.type) {
      case 'select':
        const options = fieldOptions[field.key] || [];
        const isLoading = loadingOptions[field.key];
        
        return (
          <FormControl fullWidth size="small" key={field.key}>
            <InputLabel>{field.label}</InputLabel>
            <Select
              value={currentValue}
              onChange={(e) => handleExtraFieldChange(field.key, e.target.value)}
              label={field.label}
              disabled={disabled || isLoading}
            >
              {isLoading ? (
                <MenuItem disabled>
                  <CircularProgress size={16} sx={{ mr: 1 }} />
                  Loading...
                </MenuItem>
              ) : options.length === 0 ? (
                <MenuItem disabled>No options available</MenuItem>
              ) : (
                options.map((opt) => (
                  <MenuItem key={opt.id} value={opt.id}>
                    {opt.name}
                  </MenuItem>
                ))
              )}
            </Select>
            {field.description && (
              <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5 }}>
                {field.description}
              </Typography>
            )}
          </FormControl>
        );

      case 'slider':
        return (
          <Box key={field.key} sx={{ width: '100%' }}>
            <Typography variant="body2" color="text.secondary" gutterBottom>
              {field.label}: {currentValue}
            </Typography>
            <Slider
              value={typeof currentValue === 'number' ? currentValue : field.default || field.min || 0}
              onChange={(_, newValue) => handleExtraFieldChange(field.key, newValue)}
              min={field.min || 0}
              max={field.max || 1}
              step={field.step || 0.1}
              disabled={disabled}
              valueLabelDisplay="auto"
            />
            {field.description && (
              <Typography variant="caption" color="text.secondary">
                {field.description}
              </Typography>
            )}
          </Box>
        );

      default:
        return null;
    }
  };

  return (
    <>
      <Paper
        sx={{
          p: 3,
          height: 'fit-content',
          display: 'flex',
          flexDirection: 'column',
          position: 'relative',
          border: hasUnsavedChanges ? '2px solid' : '1px solid',
          borderColor: hasUnsavedChanges ? 'warning.main' : 'divider',
        }}
      >
        {/* Header */}
        <Box sx={{ display: 'flex', alignItems: 'center', mb: 2 }}>
          <Typography variant="h6" sx={{ flexGrow: 1 }}>
            {config.label}
          </Typography>
          <GameChip
            label={config.chipLabel}
            size="small"
            color={config.chipColor}
            variant="outlined"
          />
        </Box>

        {/* Description */}
        <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
          {config.description}
        </Typography>

        {/* Current Value Display */}
        <Box sx={{ mt: 'auto', pt: 1 }}>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
            Model
          </Typography>
          <Paper
            variant="outlined"
            sx={{
              p: 1.5,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              backgroundColor: 'background.paper',
              cursor: disabled ? 'default' : 'pointer',
              '&:hover': disabled ? {} : {
                borderColor: 'primary.main',
                backgroundColor: 'action.hover'
              }
            }}
            onClick={disabled ? undefined : handleOpenDialog}
          >
            <Box sx={{ flexGrow: 1, display: 'flex', flexDirection: 'column', gap: 0.5 }}>
              {(provider || model || value) ? (
                <>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
                    {provider && (
                      <GameChip label={provider} size="small" color="primary" variant="outlined" />
                    )}
                    <Typography variant="body2" color="text.primary">
                      {model || value}
                    </Typography>
                    {/* NOTE: a "+N fallbacks" chip used to live here referencing an
                        undefined `fallbackCount` — a guaranteed ReferenceError that
                        crashed the Models tab whenever a model was set. This card
                        receives no fallback data (props are value/extraConfig only),
                        so the chip was dead/broken UI; removed. Re-add with real
                        cascade-fallback data plumbed through if that display is wanted. */}
                  </Box>
                  {/* Show extra config values - enhanced display for voice */}
                  {(() => {
                    // For audio_generation, show voice_name instead of voice_id
                    if (capability === 'audio_generation' && extraConfig.voice_id) {
                      const voiceName = extraConfig.voice_name || extraConfig.voice_id;
                      return (
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                          <Typography variant="caption" color="text.secondary">
                            voice id:
                          </Typography>
                          <GameChip
                            label={voiceName}
                            size="small"
                            variant="outlined"
                            sx={{ height: 20, fontSize: '0.7rem' }}
                          />
                        </Box>
                      );
                    }
                    // Default display for other extra config
                    return Object.entries(extraConfig)
                      .filter(([key]) => !['voice_name', 'voice_description', 'voice_category'].includes(key))
                      .map(([key, val]) => val && (
                        <Box key={key} sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                          <Typography variant="caption" color="text.secondary">
                            {key.replace(/_/g, ' ')}:
                          </Typography>
                          <GameChip
                            label={String(val)}
                            size="small"
                            variant="outlined"
                            sx={{ height: 20, fontSize: '0.7rem' }}
                          />
                        </Box>
                      ));
                  })()}
                </>
              ) : (
                <Typography variant="body2" color="text.disabled">
                  Click to configure...
                </Typography>
              )}
            </Box>

            <GameTooltip title="Edit configuration">
              <IconButton size="small" disabled={disabled} onClick={(e) => { e.stopPropagation(); handleOpenDialog(); }}>
                <EditIcon fontSize="small" />
              </IconButton>
            </GameTooltip>
          </Paper>
        </Box>

        {/* Push Buttons (ecosystem only, superuser features) */}
        {hasPushOptions && (
          <Box sx={{ mt: 2 }}>
            {canPushToAgents && canPushToEcosystems ? (
              // Multiple push options - show dropdown menu
              <>
                <Button
                  size="small"
                  startIcon={<PushIcon />}
                  endIcon={<ExpandMoreIcon />}
                  onClick={handlePushMenuOpen}
                  disabled={disabled || !value}
                  variant="outlined"
                  fullWidth
                >
                  Push Model
                </Button>
                <GameMenu
                  anchorEl={pushMenuAnchor}
                  open={Boolean(pushMenuAnchor)}
                  onClose={handlePushMenuClose}
                  anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
                  transformOrigin={{ vertical: 'top', horizontal: 'center' }}
                >
                  <MenuItem onClick={handlePushToAgentsClick}>
                    <AgentIcon sx={{ mr: 1 }} fontSize="small" />
                    Push to All Agents (this ecosystem)
                  </MenuItem>
                  {canPushToAllAgents && (
                    <MenuItem
                      onClick={() => {
                        handlePushMenuClose()
                        onPushToAllAgents?.()
                      }}
                    >
                      <AgentIcon sx={{ mr: 1 }} fontSize="small" />
                      Push to All Agents (platform-wide)
                    </MenuItem>
                  )}
                  {canPushToPlatformAgents && (
                    <MenuItem
                      onClick={() => {
                        handlePushMenuClose()
                        onPushToPlatformAgents?.()
                      }}
                    >
                      <AgentIcon sx={{ mr: 1 }} fontSize="small" />
                      Push to Platform Agents (platform-wide)
                    </MenuItem>
                  )}
                  {canPushToPlatformEcosystems && (
                    <MenuItem
                      onClick={() => {
                        handlePushMenuClose()
                        onPushToPlatformEcosystems?.()
                      }}
                    >
                      <EcosystemIcon sx={{ mr: 1 }} fontSize="small" />
                      Push to System Ecosystems (platform-wide)
                    </MenuItem>
                  )}
                  <MenuItem onClick={handlePushToEcosystemsClick}>
                    <EcosystemIcon sx={{ mr: 1 }} fontSize="small" />
                    Push to All Ecosystems (platform-wide)
                  </MenuItem>
                </GameMenu>
              </>
            ) : canPushToAgents ? (
              // Only push to agents
              <Button
                size="small"
                startIcon={<PushIcon />}
                onClick={onPushToAgents}
                disabled={disabled || !value}
                variant="outlined"
                fullWidth
              >
                Push to All Agents
              </Button>
            ) : canPushToEcosystems ? (
              // Only push to ecosystems
              <Button
                size="small"
                startIcon={<EcosystemIcon />}
                onClick={onPushToEcosystems}
                disabled={disabled || !value}
                variant="outlined"
                color="warning"
                fullWidth
              >
                Push to All Ecosystems
              </Button>
            ) : null}
          </Box>
        )}
      </Paper>

      {/* Edit Dialog */}
      <GameDialog compat
        open={dialogOpen}
        onClose={handleCloseDialog}
        maxWidth="sm"
        fullWidth
      >
        <DialogTitle>
          Configure {config.label}
        </DialogTitle>
        <DialogContent>
          <Box sx={{ pt: 1, display: 'flex', flexDirection: 'column', gap: 3 }}>
            {/* Model Selector */}
            <CapabilityModelSelector
              capability={capability}
              value={editValue}
              onChange={setEditValue}
              label="Model"
              placeholder="Select a model..."
              showProvider={true}
              size="small"
            />

            {/* Local image model manager — browse installed + install (superuser, local-engine only) */}
            {capability === 'image_generation' && (
              <LocalImageModelManager
                currentValue={editValue}
                onSelect={setEditValue}
                isSuperuser={isSuperuser}
              />
            )}

            {/* Extra Fields - with special handling for voice */}
            {(extraFields.length > 0 || (capability === 'audio_generation' && editValue)) && (
              <>
                <Divider />
                <Typography variant="subtitle2" color="text.secondary">
                  Additional Configuration
                </Typography>
                
                {/* For audio_generation, use enhanced voice selector */}
                {capability === 'audio_generation' && editValue && (() => {
                  const { provider: editProvider } = ModelNameParser.parseProviderModel(editValue);
                  if (editProvider) {
                    return (
                      <EnhancedVoiceSelector
                        voiceProvider={editProvider}
                        value={editExtraConfig.voice_id || ''}
                        onChange={(voiceId, voiceData) => {
                          setEditExtraConfig(prev => ({
                            ...prev,
                            voice_id: voiceId,
                            voice_name: voiceData?.name || voiceId,
                            voice_description: voiceData?.description || '',
                            voice_category: voiceData?.category || ''
                          }));
                        }}
                        disabled={disabled}
                      />
                    );
                  }
                  return null;
                })()}
                
                {/* Render other extra fields (excluding voice_id for audio_generation) */}
                {extraFields
                  .filter(field => !(capability === 'audio_generation' && field.key === 'voice_id'))
                  .map(renderExtraFieldControl)}
              </>
            )}
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={handleCloseDialog}>Cancel</Button>
          <Button onClick={handleApply} variant="contained" color="primary">
            Apply
          </Button>
        </DialogActions>
      </GameDialog>
    </>
  );
}
