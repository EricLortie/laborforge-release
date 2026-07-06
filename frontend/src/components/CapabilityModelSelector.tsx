import React, { useEffect, useMemo, useState } from 'react'
import SearchIcon from '@mui/icons-material/Search'
import SortIcon from '@mui/icons-material/Sort'
import CheckIcon from '@mui/icons-material/Check'
import CloseIcon from '@mui/icons-material/Close'
import EditIcon from '@mui/icons-material/Edit'
import {
  Alert,
  Box,
  CircularProgress,
  FormControl,
  IconButton,
  InputAdornment,
  InputLabel,
  ListSubheader,
  MenuItem,
  Paper,
  Select,
  TextField,
  Typography
} from '@mui/material'
import { api } from '../api'
import { ModelNameParser } from '../utils/modelNameParser'
import { LoadingIndicator } from './loading/LoadingIndicator'
import { GameChip, GameTooltip } from './game'

interface CapabilityModelSelectorProps {
  capability: string
  value: string
  onChange: (value: string) => void
  label?: string
  placeholder?: string
  disabled?: boolean
  fullWidth?: boolean
  size?: 'small' | 'medium'
  showProvider?: boolean
  forcedProvider?: string
  forcedProviderInfo?: {
    display_name?: string
    type?: 'cloud' | 'open_source' | 'hybrid'
    is_active?: boolean
  }
  prefetchedModels?: Array<Record<string, any>>
}

interface Provider {
  name: string
  display_name: string
  type: 'cloud' | 'open_source' | 'hybrid'
  is_active: boolean
}

interface ModelPricing {
  input_per_1m?: number | null
  output_per_1m?: number | null
  currency?: string
}

interface Model {
  name: string
  display_name: string
  capabilities: string[]
  provider: string
  // Pricing information
  pricing?: ModelPricing | null
  // Technical specifications
  context_length?: number | null
  // Capability flags
  supports_function_calling?: boolean
  supports_vision?: boolean
  supports_streaming?: boolean
  // Status flags
  is_deprecated?: boolean
  is_beta?: boolean
  // Performance metrics
  avg_latency_ms?: number | null
  // Model classification
  model_size?: string | null
  underlying_vendor?: string | null
}

interface CapabilityInfo {
  name: string
  description: string
  providers: Provider[]
}

export default function CapabilityModelSelector({
  capability,
  value,
  onChange,
  label = 'Model',
  placeholder = 'Select a model...',
  disabled = false,
  fullWidth = true,
  size = 'medium',
  showProvider = true,
  forcedProvider,
  forcedProviderInfo,
  prefetchedModels
}: CapabilityModelSelectorProps) {
  const [capabilityInfo, setCapabilityInfo] = useState<CapabilityInfo | null>(null)
  const [providers, setProviders] = useState<Provider[]>([])
  const [selectedProvider, setSelectedProvider] = useState<string>(forcedProvider || '')
  const [models, setModels] = useState<Model[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [modelSearchTerm, setModelSearchTerm] = useState<string>('')
  const [sortBy, setSortBy] = useState<string>('name')

  // Filter models based on search term
  const filteredModels = useMemo(() => {
    if (!modelSearchTerm.trim()) {
      return models
    }
    const searchLower = modelSearchTerm.toLowerCase()
    return models.filter(model => 
      model.name.toLowerCase().includes(searchLower) ||
      model.display_name.toLowerCase().includes(searchLower)
    )
  }, [models, modelSearchTerm])

  // Load capability info and providers
  useEffect(() => {
    const loadCapabilityInfo = async () => {
      try {
        setLoading(true)
        setError(null)
        
        let finalProviders: any[] = []
        
        if (forcedProvider) {
          const providerDetails = forcedProviderInfo || {
            name: forcedProvider,
            display_name: forcedProvider.charAt(0).toUpperCase() + forcedProvider.slice(1),
            type: 'cloud',
            is_active: true
          }

          finalProviders = [{
            name: forcedProvider,
            display_name: providerDetails.display_name || providerDetails.name,
            type: providerDetails.type || 'cloud',
            is_active: providerDetails.is_active ?? true,
            capabilities: {},
            config: providerDetails
          }]
        } else {
          try {
            const response = await api.get(`/api/settings/capabilities/${capability}/providers`)
            const capabilityProviders = response.data.providers || []
            
            console.log(`CapabilityModelSelector: Loading providers for capability: ${capability}`)
            console.log(`CapabilityModelSelector: Capability providers:`, capabilityProviders)
            
            finalProviders = capabilityProviders.map((provider: any) => ({
              name: provider.name,
              display_name: provider.display_name || provider.name.charAt(0).toUpperCase() + provider.name.slice(1),
              type: provider.type || 'cloud',
              is_active: provider.is_active || false,
              capabilities: provider.capabilities || {},
              config: provider
            }))
          } catch (capabilityError) {
            console.warn(`Capability-specific endpoint failed for ${capability}, falling back to basic provider list:`, capabilityError)
            
            const response = await api.get('/api/settings/providers')
            const allProviders = response.data || {}
            
            const providersWithCapabilities = Object.entries(allProviders).map(([name, info]: [string, any]) => ({
              name,
              display_name: info.display_name || name.charAt(0).toUpperCase() + name.slice(1),
              type: info.provider_type || 'cloud',
              is_active: info.is_enabled || false,
              capabilities: info.capabilities || {},
              config: info
            }))
            
            finalProviders = providersWithCapabilities.filter((provider) => {
              console.log(`CapabilityModelSelector: Provider ${provider.name} capabilities:`, provider.capabilities)
              console.log(`CapabilityModelSelector: Provider ${provider.name} full info:`, provider)

              if (capability === 'text_generation') {
                const isAudioOnly = provider.name === 'elevenlabs' ||
                  provider.name === 'deepgram' ||
                  provider.name === 'azure_speech' ||
                  provider.name === 'aws_polly'

                console.log(`CapabilityModelSelector: ${provider.name} text generation check:`, {
                  isAudioOnly,
                  capabilities: provider.capabilities,
                  providerName: provider.name
                })

                return !isAudioOnly
              } else if (capability === 'embedding') {
                return provider.capabilities?.supports_embeddings ||
                  provider.capabilities?.embeddings ||
                  provider.config?.default_embedding_model ||
                  false
              } else if (capability === 'image_generation') {
                // Image generation: creating images from text
                const hasImageGen = provider.capabilities?.supports_image_generation ||
                  provider.capabilities?.image_generation ||
                  provider.capabilities?.text_to_image ||
                  false

                console.log(`CapabilityModelSelector: ${provider.name} image generation check:`, { hasImageGen, capabilities: provider.capabilities })

                return hasImageGen
              } else if (capability === 'image_analysis') {
                // Image analysis: understanding/analyzing images (vision)
                const hasVision = provider.capabilities?.supports_vision ||
                  provider.capabilities?.vision ||
                  provider.capabilities?.image_analysis ||
                  false

                const hasVisionModels = provider.config?.default_vision_model ||
                  false

                console.log(`CapabilityModelSelector: ${provider.name} vision check:`, { hasVision, hasVisionModels, capabilities: provider.capabilities })

                return hasVision || hasVisionModels
              } else if (capability === 'audio_generation' || capability === 'audio_transcription') {
                const hasAudio = provider.capabilities?.supports_audio ||
                  provider.capabilities?.audio ||
                  provider.capabilities?.supports_tts ||
                  provider.capabilities?.supports_stt ||
                  provider.capabilities?.text_to_speech ||
                  provider.capabilities?.speech_to_text ||
                  provider.capabilities?.audio_generation ||
                  provider.capabilities?.audio_transcription ||
                  provider.name === 'elevenlabs' ||
                  provider.name === 'deepgram' ||
                  provider.name === 'azure_speech' ||
                  provider.name === 'aws_polly'

                console.log(`CapabilityModelSelector: ${provider.name} audio check:`, { hasAudio, capabilities: provider.capabilities })

                return hasAudio
              } else if (capability === 'video_generation' || capability === 'video_analysis') {
                return provider.capabilities?.supports_video || provider.capabilities?.video || false
              } else if (capability === 'multimodal') {
                const hasVision = provider.capabilities?.supports_vision || provider.capabilities?.vision || false
                const hasAudio = provider.capabilities?.supports_audio || provider.capabilities?.audio || false
                return hasVision || hasAudio
              }

              return true
            })
          }
        }
        
        console.log(`CapabilityModelSelector: Final providers for ${capability}:`, finalProviders)
        
        // Filter to only show providers with API keys configured (is_active = true)
        const activeProviders = finalProviders.filter(p => p.is_active === true)
        
        // Sort providers alphabetically by display_name
        const sortedProviders = activeProviders.sort((a, b) => {
          const nameA = (a.display_name || a.name || '').toLowerCase()
          const nameB = (b.display_name || b.name || '').toLowerCase()
          return nameA.localeCompare(nameB)
        })
        
        console.log(`CapabilityModelSelector: Filtered to ${sortedProviders.length} active providers (from ${finalProviders.length} total)`)
        
        setCapabilityInfo({
          name: capability.replace('_', ' ').replace(/\b\w/g, l => l.toUpperCase()),
          description: `Providers supporting ${capability.replace('_', ' ')}`,
          providers: sortedProviders
        })
        setProviders(sortedProviders)
        
        if (value && value.includes(':')) {
          const parts = value.split(':');
          const provider = parts[0];
          setSelectedProvider(provider)
        } else if (forcedProvider) {
          setSelectedProvider(forcedProvider)
        }
      } catch (err: any) {
        console.error(`Failed to load capability info for ${capability}:`, err)
        setError(err.message || 'Failed to load capability information')
      } finally {
        setLoading(false)
      }
    }

    loadCapabilityInfo()
  }, [capability, forcedProvider, forcedProviderInfo, value])

  // Load models when provider changes - USE THE WORKING ENDPOINT
  useEffect(() => {
    const loadModels = async () => {
      if (!selectedProvider) {
        setModels([])
        return
      }

      if (prefetchedModels && prefetchedModels.length) {
        const processedModels: Model[] = prefetchedModels.map((model: any) => ({
          name: model.name,
          display_name: model.display_name || model.name,
          capabilities: model.capabilities || [],
          provider: selectedProvider,
          pricing: model.pricing,
          context_length: model.context_length,
          supports_function_calling: model.supports_function_calling,
          supports_vision: model.supports_vision,
          is_deprecated: model.is_deprecated,
          is_beta: model.is_beta,
          avg_latency_ms: model.avg_latency_ms,
          model_size: model.model_size,
          underlying_vendor: model.underlying_vendor,
        }))
        setModels(processedModels)
        return
      }

      try {
        setLoading(true)
        setError(null)
        
        // Use the capability-specific endpoint with sort parameter
        const response = await api.get(`/api/settings/capabilities/${capability}/providers/${selectedProvider}/models`, {
          params: { sort_by: sortBy }
        })
        // Backend may return a non-fatal error string in a 200 response (common when a provider
        // can't enumerate models in the current ecosystem). Don't fail silently.
        const backendError = response?.data?.error
        if (backendError) {
          console.error(`[CapabilityModelSelector] Backend returned error for ${capability}/${selectedProvider}:`, backendError)
          setModels([])
          setError(String(backendError))
          return
        }

        const modelListRaw = response?.data?.models
        if (modelListRaw != null && !Array.isArray(modelListRaw)) {
          console.error(`[CapabilityModelSelector] Unexpected models payload for ${capability}/${selectedProvider}:`, response.data)
          setModels([])
          setError('Unexpected response from server while listing models')
          return
        }

        const modelList = (modelListRaw || []) as any[]
        
        console.log(`CapabilityModelSelector: Models for ${capability} from ${selectedProvider}:`, modelList)
        
        // Process models and preserve all enriched fields
        const processedModels: Model[] = modelList.map((model: any) => ({
          name: model.name,
          display_name: model.display_name || model.name,
          capabilities: model.capabilities || [],
          provider: selectedProvider,
          // Pricing data
          pricing: model.pricing,
          // Technical specs
          context_length: model.context_length,
          // Capability flags
          supports_function_calling: model.supports_function_calling,
          supports_vision: model.supports_vision,
          supports_streaming: model.supports_streaming,
          // Status flags
          is_deprecated: model.is_deprecated,
          is_beta: model.is_beta,
          // Performance
          avg_latency_ms: model.avg_latency_ms,
          // Classification
          model_size: model.model_size,
          underlying_vendor: model.underlying_vendor,
        }))
        
        // Server already sorts, but fallback to client sort if needed
        setModels(processedModels)
      } catch (err: any) {
        console.error(`Failed to load models for ${selectedProvider}:`, err)
        const apiDetail = err?.response?.data?.detail
        setError(String(apiDetail || err.message || 'Failed to load models'))
        setModels([])
      } finally {
        setLoading(false)
      }
    }

    loadModels()
  }, [selectedProvider, capability, prefetchedModels, sortBy])

  // Handle provider change
  const handleProviderChange = (e: any) => {
    const providerName = e.target.value
    
    // Validate that providerName is actually a provider, not a model
    if (providerName.includes(':')) {
      console.error('Invalid provider name (contains model): ', providerName)
      return
    }
    
    setSelectedProvider(providerName)
    onChange('') // Clear model selection when provider changes
  }

  // Handle model change
  const handleModelChange = (e: any) => {
    const modelValue = e.target.value
    console.log('[CapabilityModelSelector] handleModelChange called')
    console.log('[CapabilityModelSelector] modelValue from dropdown =', modelValue)
    console.log('[CapabilityModelSelector] selectedProvider =', selectedProvider)
    if (modelValue && selectedProvider) {
      // Use centralized ModelNameParser for consistent composition
      const fullValue = ModelNameParser.normalizeForStorage(selectedProvider, modelValue)
      console.log('[CapabilityModelSelector] Composed fullValue =', fullValue)
      console.log('[CapabilityModelSelector] Calling onChange with', fullValue)
      onChange(fullValue)
    } else {
      onChange('')
    }
  }

  // Extract current provider and model from value using centralized parser
  const currentProvider = useMemo(() => {
    if (forcedProvider) {
      return forcedProvider
    }
    
    // Use centralized ModelNameParser for consistent parsing
    const parsed = ModelNameParser.parseProviderModel(value)
    
    // Use parsed provider if available, otherwise fall back to selectedProvider
    const provider = parsed.provider || selectedProvider
    
    // Validate provider name
    if (provider && !ModelNameParser.validateProviderName(provider)) {
      console.error(`[CapabilityModelSelector] Invalid provider name detected: "${provider}"`)
      return ''
    }
    
    return provider
  }, [value, selectedProvider, forcedProvider])

  const currentModel = useMemo(() => {
    // Use centralized ModelNameParser for consistent parsing
    const parsed = ModelNameParser.parseProviderModel(value)
    return parsed.model || ''
  }, [value])

  // Get provider type color
  const getProviderTypeColor = (type: string) => {
    switch (type) {
      case 'cloud':
        return 'primary'
      case 'open_source':
        return 'success'
      case 'hybrid':
        return 'warning'
      default:
        return 'default'
    }
  }

  if (loading && !capabilityInfo) {
    return (
      <Box display="flex" justifyContent="center" p={2}>
        <CircularProgress size={24} />
      </Box>
    )
  }

  if (error) {
    return (
      <Alert severity="error" sx={{ mb: 2 }}>
        {error}
      </Alert>
    )
  }

  return (
    <Box>
      <Box sx={{ 
        display: 'flex', 
        gap: 3, // Increased gap between form controls
        flexDirection: 'column', // Stack vertically instead of horizontally
        alignItems: 'stretch'
      }}>
        {showProvider && (
          <FormControl sx={{ 
            width: '100%', // Full width for vertical layout
            flexShrink: 0,
            minHeight: '72px' // Consistent height for empty/populated dropdowns
          }}>
            <Select
              value={providers.length ? currentProvider : ''}
              onChange={handleProviderChange}
              size={size}
              disabled={disabled || !!forcedProvider}
              displayEmpty
              renderValue={(value) => value || 'Select provider...'}
              MenuProps={{
                PaperProps: {
                  style: {
                    maxHeight: 300
                  }
                }
              }}
              sx={{
                minHeight: '56px', // Consistent height
                '& .MuiSelect-select': {
                  display: 'flex',
                  alignItems: 'center',
                  minHeight: '24px' // Ensure content doesn't get cut off
                }
              }}
            >
              {providers.map((provider) => (
                <MenuItem key={provider.name} value={provider.name}>
                  <Box sx={{ 
                    display: 'flex', 
                    flexDirection: 'column',
                    alignItems: 'flex-start',
                    minHeight: 'fit-content',
                    width: '100%'
                  }}>
                    <Typography variant="body2" sx={{ lineHeight: 1.2, mb: 0.5 }}>
                      {provider.display_name}
                    </Typography>
                    <GameChip 
                      label={provider.type} 
                      size="small" 
                      color={getProviderTypeColor(provider.type)}
                      variant="outlined"
                      sx={{ fontSize: '0.7rem', height: 20 }}
                    />
                  </Box>
                </MenuItem>
              ))}
            </Select>
          </FormControl>
        )}

        {/* Sort control - only show when provider is selected */}
        {selectedProvider && (
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <SortIcon fontSize="small" color="action" />
            <FormControl size="small" sx={{ minWidth: 150 }}>
              <Select
                value={sortBy}
                onChange={(e) => setSortBy(e.target.value)}
                disabled={disabled || loading}
                displayEmpty
                sx={{ fontSize: '0.875rem' }}
              >
                <MenuItem value="name">Sort by Name</MenuItem>
                <MenuItem value="cost_asc">Cost (Low to High)</MenuItem>
                <MenuItem value="cost_desc">Cost (High to Low)</MenuItem>
                <MenuItem value="context_desc">Context (Largest)</MenuItem>
              </Select>
            </FormControl>
          </Box>
        )}

        {loading ? (
          // Show spinner in place of model dropdown during loading
          <Box 
            sx={{ 
              width: '100%',
              minHeight: '72px', // Match the height of the Select component
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              border: '1px solid',
              borderColor: 'divider',
              borderRadius: 1,
              backgroundColor: 'background.paper'
            }}
          >
            <LoadingIndicator variant="inline" message="Loading models..." size={20} />
          </Box>
        ) : (
          <FormControl sx={{ 
            width: '100%', // Full width for vertical layout
            flex: 'none',
            minHeight: '72px' // Consistent height for empty/populated dropdowns
          }}>
            <Select
              value={models.length ? currentModel : ''}
              onChange={handleModelChange}
              disabled={disabled || !selectedProvider}
              size={size}
              displayEmpty
              renderValue={(value) => value || 'Select model...'}
              onClose={() => setModelSearchTerm('')}
              MenuProps={{
                PaperProps: {
                  style: {
                    maxHeight: 400
                  }
                },
                autoFocus: false,
              }}
              sx={{
                minHeight: '56px', // Consistent height
                '& .MuiSelect-select': {
                  display: 'flex',
                  alignItems: 'center',
                  minHeight: '24px' // Ensure content doesn't get cut off
                }
              }}
            >
              {/* Search field - sticky at top */}
              <ListSubheader sx={{ 
                bgcolor: 'background.paper', 
                p: 1,
                lineHeight: 'normal',
              }}>
                <TextField
                  size="small"
                  autoFocus
                  placeholder="Search models..."
                  fullWidth
                  value={modelSearchTerm}
                  onChange={(e) => setModelSearchTerm(e.target.value)}
                  onKeyDown={(e) => {
                    // Prevent MUI Select from handling these keys
                    if (e.key !== 'Escape') {
                      e.stopPropagation()
                    }
                  }}
                  InputProps={{
                    startAdornment: (
                      <InputAdornment position="start">
                        <SearchIcon fontSize="small" color="action" />
                      </InputAdornment>
                    ),
                  }}
                  sx={{
                    '& .MuiOutlinedInput-root': {
                      bgcolor: 'background.default',
                    }
                  }}
                />
                {models.length > 0 && (
                  <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5, display: 'block' }}>
                    {filteredModels.length} of {models.length} models
                  </Typography>
                )}
              </ListSubheader>

              {/* Empty-state when there are simply no models */}
              {models.length === 0 && !modelSearchTerm && selectedProvider ? (
                <MenuItem disabled>
                  <Typography variant="body2" color="text.secondary">
                    No models returned for this provider/capability
                  </Typography>
                </MenuItem>
              ) : null}
              
              {filteredModels.length === 0 && modelSearchTerm ? (
                <MenuItem disabled>
                  <Typography variant="body2" color="text.secondary">
                    No models match "{modelSearchTerm}"
                  </Typography>
                </MenuItem>
              ) : (
                filteredModels.map((model) => (
                  <MenuItem key={model.name} value={model.name}>
                    <Box sx={{ 
                      display: 'flex', 
                      justifyContent: 'space-between',
                      alignItems: 'flex-start',
                      minHeight: 'fit-content',
                      width: '100%',
                      gap: 2
                    }}>
                      {/* Left side: Name and badges */}
                      <Box sx={{ flex: 1, minWidth: 0 }}>
                        <Typography variant="body2" sx={{ lineHeight: 1.2, mb: 0.5 }}>
                          {model.display_name}
                        </Typography>
                        {/* Capability and status badges */}
                        <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>
                          {showProvider && (
                            <Typography variant="caption" color="text.secondary" sx={{ lineHeight: 1.2, mr: 0.5 }}>
                              {model.provider}
                            </Typography>
                          )}
                          {model.supports_function_calling && (
                            <GameChip label="Tools" size="small" color="primary" variant="outlined" sx={{ height: 18, fontSize: '0.65rem' }} />
                          )}
                          {model.supports_vision && (
                            <GameChip label="Vision" size="small" color="secondary" variant="outlined" sx={{ height: 18, fontSize: '0.65rem' }} />
                          )}
                          {model.is_deprecated && (
                            <GameChip label="Deprecated" size="small" color="warning" variant="filled" sx={{ height: 18, fontSize: '0.65rem' }} />
                          )}
                          {model.is_beta && (
                            <GameChip label="Beta" size="small" color="info" variant="outlined" sx={{ height: 18, fontSize: '0.65rem' }} />
                          )}
                        </Box>
                      </Box>
                      {/* Right side: Pricing and context */}
                      <Box sx={{ textAlign: 'right', flexShrink: 0, minWidth: 80 }}>
                        {model.pricing?.input_per_1m != null && (
                          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', lineHeight: 1.3 }}>
                            ${model.pricing.input_per_1m < 0.01 
                              ? model.pricing.input_per_1m.toFixed(4) 
                              : model.pricing.input_per_1m.toFixed(2)}/1M
                          </Typography>
                        )}
                        {model.context_length != null && (
                          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', lineHeight: 1.3 }}>
                            {model.context_length >= 1000000 
                              ? `${(model.context_length / 1000000).toFixed(1)}M ctx`
                              : model.context_length >= 1000 
                                ? `${Math.round(model.context_length / 1000)}K ctx`
                                : `${model.context_length} ctx`}
                          </Typography>
                        )}
                      </Box>
                    </Box>
                  </MenuItem>
                ))
              )}
            </Select>
          </FormControl>
        )}
      </Box>

    </Box>
  )
} 