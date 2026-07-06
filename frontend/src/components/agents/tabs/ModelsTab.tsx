import React, { useEffect, useState } from 'react'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Box,
  CircularProgress,
  FormControl,
  FormHelperText,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Typography
} from '@mui/material'
import { ModelCapabilityValidationResponse, validateModelCapabilities } from '../../../api'
import type { AgentFormValues } from '../../../utils/agents'
import { ModelNameParser } from '../../../utils/modelNameParser'
import { ModelCapabilityCard } from '../../models'


interface ModelsTabProps {
  formData: AgentFormValues;
  onChange: (updates: Partial<AgentFormValues>) => void;
  hasError?: boolean;
}

export default function ModelsTab({ formData, onChange, hasError }: ModelsTabProps) {
  const [validationResult, setValidationResult] = useState<ModelCapabilityValidationResponse | null>(null);
  const [isValidating, setIsValidating] = useState(false);

  // Check if agent has tools configured
  const hasTools = (formData.tools && formData.tools.length > 0) || false;
  const toolCount = formData.tools?.length || 0;

  // Validate model capabilities when model or tools change
  useEffect(() => {
    const validateModel = async () => {
      const currentProvider = formData.provider || '';
      const currentModel = formData.model || '';
      
      if (!currentProvider || !currentModel) {
        setValidationResult(null);
        return;
      }

      // Only validate if agent has tools
      if (!hasTools) {
        setValidationResult(null);
        return;
      }

      setIsValidating(true);
      try {
        const response = await validateModelCapabilities({
          provider: currentProvider,
          model: currentModel,
          has_tools: hasTools,
          tool_count: toolCount,
        });
        setValidationResult(response.data);
      } catch (error) {
        console.error('Failed to validate model capabilities:', error);
        // Don't block UI on validation failure
        setValidationResult(null);
      } finally {
        setIsValidating(false);
      }
    };

    // Debounce validation
    const timeoutId = setTimeout(validateModel, 500);
    return () => clearTimeout(timeoutId);
  }, [formData.provider, formData.model, hasTools, toolCount]);

  // Build the current LLM value in provider:model format
  const getCurrentLLMValue = (): string => {
    const currentModel = formData.model || '';
    const currentProvider = formData.provider || '';
    if (!currentModel) return '';
    const modelStr = String(currentModel);
    if (currentProvider && currentModel) {
      return `${currentProvider}:${modelStr}`;
    }
    return modelStr;
  };

  // Build the current voice model value
  const getCurrentVoiceValue = (): string => {
    const v = formData.settings?.voice;
    const voiceModel = v?.model || '';
    const voiceProvider = v?.provider || '';
    if (!voiceModel) return '';
    const modelStr = String(voiceModel);
    if (voiceProvider && voiceModel) {
      return `${voiceProvider}:${modelStr}`;
    }
    return modelStr;
  };

  const handleLLMChange = (value: string) => {
    // Parse provider:model format
    const { provider, model } = ModelNameParser.parseProviderModel(value);
    // Clean model path prefixes
    const cleanModel = (model || '').replace(/^models\//, '').replace(/^\//, '');
    
    onChange({
      provider: provider || formData.provider || '',
      model: cleanModel || value
    });
  };

  const handleVoiceModelChange = (value: string, extraConfig?: Record<string, any>) => {
    // Parse provider:model format
    const { provider, model } = ModelNameParser.parseProviderModel(value);
    const cleanModel = (model || '').replace(/^models\//, '').replace(/^\//, '');

    const prevVoiceProvider = formData.settings?.voice?.provider || '';
    const nextVoiceProvider = provider || prevVoiceProvider || '';
    const providerChanged = !!prevVoiceProvider && prevVoiceProvider !== nextVoiceProvider;

    const dlgVoiceId = extraConfig && typeof extraConfig.voice_id === 'string' ? extraConfig.voice_id : undefined;
    const dlgVoiceName = extraConfig && typeof extraConfig.voice_name === 'string' ? extraConfig.voice_name : undefined;

    // Provider-keyed voices: persist a voice identity PER provider so a cloud
    // (ElevenLabs voice_id) and a local (Piper model) selection both survive, and
    // the active provider resolves to the right one. The flat fields are kept for
    // back-compat. See docs/architecture/MULTIPROVIDER_AGENT_VOICE.md.
    const existingProviders = (formData.settings?.voice?.providers && typeof formData.settings.voice.providers === 'object')
      ? formData.settings.voice.providers
      : {};
    const nextProviders = nextVoiceProvider
      ? {
          ...existingProviders,
          [nextVoiceProvider]: {
            provider: nextVoiceProvider,
            ...(cleanModel ? { model: cleanModel } : {}),
            ...(dlgVoiceId ? { voice_id: dlgVoiceId } : {}),
            ...(dlgVoiceName ? { voice_name: dlgVoiceName } : {}),
          },
        }
      : existingProviders;

    onChange({
      settings: {
        ...formData.settings,
        voice: {
          ...formData.settings?.voice,
          provider: nextVoiceProvider,
          model: cleanModel || value,
          providers: nextProviders,
          // If the provider changed, clear any existing voice id unless the dialog provided a new one.
          ...(providerChanged && !dlgVoiceId ? {
            voice_id: '',
            voice_name: '',
            voice_description: '',
            voice_category: '',
          } : {}),
          // Persist dynamic extra config coming from the model/provider selector dialog (source of truth)
          ...(dlgVoiceId ? {
            voice_id: dlgVoiceId,
            ...(dlgVoiceName ? { voice_name: dlgVoiceName } : {}),
            ...(extraConfig && typeof extraConfig.voice_description === 'string' ? { voice_description: extraConfig.voice_description } : {}),
            ...(extraConfig && typeof extraConfig.voice_category === 'string' ? { voice_category: extraConfig.voice_category } : {}),
          } : {}),
        }
      }
    });
  };

  return (
    <Box>
      {hasError && (
        <Alert severity="error" sx={{ mb: 3 }}>
          Please select a language model (Provider and Model are required)
        </Alert>
      )}

      {/* Model Capability Warning - shows when agent has tools but model doesn't support function calling */}
      {validationResult && !validationResult.is_valid && validationResult.missing_capabilities.includes('tools') && (
        <Alert 
          severity="warning" 
          icon={<WarningIcon />}
          sx={{ mb: 3 }}
        >
          <Typography variant="subtitle2" fontWeight="bold">
            Tool Compatibility Issue
          </Typography>
          <Typography variant="body2">
            This agent has {toolCount} tool{toolCount !== 1 ? 's' : ''} configured, but the selected model 
            ({formData.provider}/{formData.model}) may not support tool/function calling.
            This could cause runtime errors when the agent tries to use tools.
          </Typography>
          {validationResult.warnings.length > 0 && (
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
              {validationResult.warnings.join(' • ')}
            </Typography>
          )}
        </Alert>
      )}

      {/* Validation in progress indicator */}
      {isValidating && hasTools && (
        <Alert severity="info" icon={<CircularProgress size={16} />} sx={{ mb: 3 }}>
          Validating model capabilities...
        </Alert>
      )}

      {/* Language Model Section */}
      <Paper elevation={0} variant="outlined" sx={{ p: 3, mb: 3 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
          <Box sx={{ width: 4, height: 24, bgcolor: 'primary.main', borderRadius: 1 }} />
          <Typography variant="h6">
            Language Model (LLM)
          </Typography>
        </Box>
        
        <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
          Choose the AI model that powers your agent's responses. This overrides the ecosystem default.
        </Typography>

        <ModelCapabilityCard
          capability="text_generation"
          value={getCurrentLLMValue()}
          onChange={handleLLMChange}
          context="agent"
          showPushToAgents={false}
        />
      </Paper>

      {/* Response Format Section */}
      <Paper elevation={0} variant="outlined" sx={{ p: 3, mb: 3 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
          <Box sx={{ width: 4, height: 24, bgcolor: 'info.main', borderRadius: 1 }} />
          <Typography variant="h6">
            Response Format
          </Typography>
        </Box>

        <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
          Controls whether the agent returns structured JSON or natural language. Most agents should
          use <strong>Auto</strong> (the default). Set to <strong>JSON</strong> only for agents whose
          output is consumed programmatically (e.g. Curator).
        </Typography>

        <FormControl fullWidth size="small">
          <InputLabel>Response Format</InputLabel>
          <Select
            value={formData.response_format || 'auto'}
            label="Response Format"
            onChange={(e) => onChange({ response_format: e.target.value === 'auto' ? null : e.target.value })}
          >
            <MenuItem value="auto">Auto (default)</MenuItem>
            <MenuItem value="json">JSON &mdash; native schema enforcement when provider supports it</MenuItem>
            <MenuItem value="text">Text &mdash; always natural language, never JSON</MenuItem>
          </Select>
          <FormHelperText>
            JSON mode enforces a schema at the API layer for supported providers (OpenAI, Gemini, Anthropic).
            The ~460-token prose schema section is suppressed from the prompt when native enforcement is active.
          </FormHelperText>
        </FormControl>
      </Paper>

      {/* Voice Synthesis Section */}
      <Paper elevation={0} variant="outlined" sx={{ p: 3 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
          <Box sx={{ width: 4, height: 24, bgcolor: 'secondary.main', borderRadius: 1 }} />
          <Typography variant="h6">
            Voice Configuration
          </Typography>
        </Box>
        
        <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
          Give your agent a voice for audio responses (optional). The selected voice is
          saved per provider — pick an ElevenLabs voice for the cloud and a local
          (Piper) voice for offline mode; whichever provider is active speaks in its voice.
        </Typography>

        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
          {/* Voice Model — provider + voice selection happens inside this card's
              dialog (the voice picker fetches that provider's catalog, including
              local Piper voices for openai_compatible). handleVoiceModelChange
              persists the choice per provider under settings.voice.providers. */}
          <ModelCapabilityCard
            capability="audio_generation"
            value={getCurrentVoiceValue()}
            onChange={handleVoiceModelChange}
            extraConfig={{
              voice_id: formData.settings?.voice?.voice_id || ''
            }}
            context="agent"
            showPushToAgents={false}
          />
        </Box>
      </Paper>
    </Box>
  );
}
