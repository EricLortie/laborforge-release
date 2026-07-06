import React, { useEffect, useState } from 'react'
import CheckCircle from '@mui/icons-material/CheckCircle'
import ErrorIcon from '@mui/icons-material/Error'
import Key from '@mui/icons-material/Key'
import Person from '@mui/icons-material/Person'
import RocketLaunch from '@mui/icons-material/RocketLaunch'
import Settings from '@mui/icons-material/Settings'
import Visibility from '@mui/icons-material/Visibility'
import VisibilityOff from '@mui/icons-material/VisibilityOff'
import {
  Alert,
  Box,
  CircularProgress,
  Collapse,
  Divider,
  FormControl,
  IconButton,
  InputAdornment,
  InputLabel,
  MenuItem,
  Select,
  Stack,
  TextField,
  Typography
} from '@mui/material'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { getBootstrapOperationStatus, listSetupProviderModels, startBootstrapPlatform, validateApiKey } from '../../api/setup'
import CapabilityModelSelector from '../../components/CapabilityModelSelector'
import { GameButton, GameCard, GameChip } from '../../components/game'
import { LLM_PROVIDERS, type BootstrapRequest, type PlatformSetupStatus } from '../../types/setup'
/**
 * Platform Setup Wizard
 *
 * Single-page setup form that appears when platform needs configuration.
 * Collects LLM provider credentials and basic identity info, then
 * bootstraps the platform.
 */

interface SetupWizardProps {
  /** Current setup status (optional, for showing current state) */
  setupStatus?: PlatformSetupStatus | null
  /** Optional preview mode (show wizard even when operational) */
  previewMode?: boolean
}

export default function SetupWizard({ setupStatus, previewMode = false }: SetupWizardProps) {
  const navigate = useNavigate()

  // Form state
  const [provider, setProvider] = useState<string>('openai')
  const [apiKey, setApiKey] = useState('')
  const [showApiKey, setShowApiKey] = useState(false)
  const [adminEmail, setAdminEmail] = useState('')
  const [adminName, setAdminName] = useState('')
  const [platformName, setPlatformName] = useState('LaborForge')
  const [purpose, setPurpose] = useState('')
  const [textModel, setTextModel] = useState('')
  const [availableModels, setAvailableModels] = useState<Array<Record<string, any>>>([])
  const [modelsLoading, setModelsLoading] = useState(false)
  const [modelLoadError, setModelLoadError] = useState<string | null>(null)

  // Validation state
  const [keyValidation, setKeyValidation] = useState<{ valid: boolean; error?: string } | null>(null)
  const [emailError, setEmailError] = useState<string | null>(null)
  const [operationId, setOperationId] = useState<string | null>(null)
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [startMessage, setStartMessage] = useState<string | null>(null)

  const startBootstrapMutation = useMutation({
    mutationFn: startBootstrapPlatform,
    onMutate: () => {
      setSubmitError(null)
      setStartMessage(null)
    },
    onSuccess: (data) => {
      if (!data.success || !data.operation_id) {
        setSubmitError(data.error || data.message || 'Setup failed to start.')
        return
      }
      setOperationId(data.operation_id)
      setStartMessage(data.message || 'Bootstrap started')
    },
    onError: (err: Error) => {
      setSubmitError(err.message || 'Setup failed to start.')
    },
  })

  const operationQuery = useQuery({
    queryKey: ['setup', 'bootstrap-op', operationId],
    queryFn: () => getBootstrapOperationStatus(operationId as string),
    enabled: Boolean(operationId),
    refetchInterval: (query) => {
      const status = query.state.data?.status
      return status === 'completed' || status === 'failed' ? false : 1200
    },
    staleTime: 0,
  })

  useEffect(() => {
    if (!operationQuery.data) return
    if (operationQuery.data.status === 'completed' && operationQuery.data.redirect_url) {
      navigate(operationQuery.data.redirect_url)
    } else if (operationQuery.data.status === 'failed') {
      setSubmitError(operationQuery.data.error || 'Setup failed. Please review step details.')
      setOperationId(null)
    }
  }, [operationQuery.data, navigate])

  // Validate API key on blur
  const handleApiKeyBlur = () => {
    if (apiKey) {
      const result = validateApiKey(provider, apiKey)
      setKeyValidation(result)
    } else {
      setKeyValidation(null)
    }
  }

  // Validate email
  const handleEmailBlur = () => {
    if (adminEmail && !adminEmail.includes('@')) {
      setEmailError('Please enter a valid email address')
    } else {
      setEmailError(null)
    }
  }

  // Handle provider change - reset key validation
  const handleProviderChange = (newProvider: string) => {
    setProvider(newProvider)
    setKeyValidation(null)
  }

  useEffect(() => {
    setAvailableModels([])
    setModelLoadError(null)
    setTextModel('')
  }, [provider])

  useEffect(() => {
    setAvailableModels([])
    setModelLoadError(null)
  }, [apiKey])

  // Check if form is valid
  const isFormValid = () => {
    if (!adminEmail || !adminEmail.includes('@')) return false
    if (provider !== 'ollama' && (!apiKey || apiKey.length < 10)) return false
    if (keyValidation && !keyValidation.valid) return false
    if (!textModel || !textModel.trim()) return false
    return true
  }

  const handleLoadModels = async () => {
    setModelLoadError(null)

    if (provider !== 'ollama') {
      const validation = validateApiKey(provider, apiKey)
      if (!validation.valid) {
        setModelLoadError(validation.error || 'API key is invalid')
        return
      }
    }

    setModelsLoading(true)
    try {
      const response = await listSetupProviderModels(provider, {
        api_key: provider === 'ollama' ? undefined : apiKey,
        capability: 'text_generation',
      }, { preview: previewMode })

      if (response.error) {
        setModelLoadError(response.error)
        setAvailableModels([])
        return
      }

      const models = response.models || []
      setAvailableModels(models)
      if (models.length === 0) {
        setModelLoadError('No models returned for this provider key')
      }
    } catch (err: any) {
      const detail = err?.response?.data?.detail
      setModelLoadError(detail || err.message || 'Failed to load models')
      setAvailableModels([])
    } finally {
      setModelsLoading(false)
    }
  }

  // Handle submit
  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()

    if (previewMode && setupStatus?.state === 'operational') {
      setSubmitError('Preview mode is read-only while the platform is operational.')
      return
    }

    if (!isFormValid()) return

    const request: BootstrapRequest = {
      platform_name: platformName || 'LaborForge',
      admin_email: adminEmail,
      admin_name: adminName || undefined,
      llm_provider: provider as BootstrapRequest['llm_provider'],
      api_key: provider === 'ollama' ? 'ollama-local' : apiKey,
      text_generation_model: textModel.trim(),
      purpose: purpose || undefined,
    }

    startBootstrapMutation.mutate(request)
  }

  const selectedProvider = LLM_PROVIDERS.find(p => p.value === provider)

  return (
    <Box
      sx={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        bgcolor: '#0a0a0f',
        p: 2,
      }}
    >
      <GameCard
        variant="elevated"
        glowIntensity="subtle"
        cornerAccents
        sx={{
          maxWidth: 620,
          width: '100%',
          p: 4,
        }}
      >
        {/* Header */}
        <Box sx={{ textAlign: 'center', mb: 4 }}>
          <RocketLaunch sx={{ fontSize: 48, color: 'primary.main', mb: 1 }} />
          <Typography variant="h4" fontWeight="bold" gutterBottom sx={{ fontFamily: 'var(--game-font-heading)' }}>
            Welcome to LaborForge
          </Typography>
          <Typography variant="body1" color="text.secondary">
            Launch your autonomous AI ecosystem stack
          </Typography>
        </Box>

        {/* Status indicator */}
        {setupStatus && (
          <Alert
            severity={setupStatus.state === 'operational' ? 'success' : 'info'}
            sx={{ mb: 3 }}
          >
            Platform state: <strong>{setupStatus.state.toUpperCase()}</strong>
            {setupStatus.recommendations[0] && (
              <Typography variant="body2" sx={{ mt: 0.5 }}>
                {setupStatus.recommendations[0]}
              </Typography>
            )}
          </Alert>
        )}
        {previewMode && (
          <Alert severity="info" sx={{ mb: 3 }}>
            Preview mode: wizard UI is visible for QA and theme review.
          </Alert>
        )}

        <form onSubmit={handleSubmit}>
          <Stack spacing={3}>
            {/* LLM Provider Section */}
            <Box>
              <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 2 }}>
                <Key fontSize="small" color="primary" />
                <Typography variant="subtitle1" fontWeight="medium">
                  LLM Provider
                </Typography>
                <GameChip label="Required" size="small" color="error" variant="outlined" />
              </Stack>

              <FormControl fullWidth sx={{ mb: 2 }}>
                <InputLabel>Provider</InputLabel>
                <Select
                  value={provider}
                  label="Provider"
                  onChange={(e) => handleProviderChange(e.target.value)}
                >
                  {LLM_PROVIDERS.map((p) => (
                    <MenuItem key={p.value} value={p.value}>
                      {p.label}
                    </MenuItem>
                  ))}
                </Select>
              </FormControl>

              {provider !== 'ollama' && (
                <TextField
                  fullWidth
                  label="API Key"
                  type={showApiKey ? 'text' : 'password'}
                  value={apiKey}
                  onChange={(e) => setApiKey(e.target.value)}
                  onBlur={handleApiKeyBlur}
                  placeholder={selectedProvider?.placeholder}
                  error={keyValidation?.valid === false}
                  helperText={keyValidation?.error}
                  InputProps={{
                    endAdornment: (
                      <InputAdornment position="end">
                        {keyValidation?.valid && (
                          <CheckCircle color="success" sx={{ mr: 1 }} />
                        )}
                        {keyValidation?.valid === false && (
                          <ErrorIcon color="error" sx={{ mr: 1 }} />
                        )}
                        <IconButton
                          onClick={() => setShowApiKey(!showApiKey)}
                          edge="end"
                          size="small"
                        >
                          {showApiKey ? <VisibilityOff /> : <Visibility />}
                        </IconButton>
                      </InputAdornment>
                    ),
                  }}
                />
              )}

              <Box sx={{ mt: 2 }}>
                <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 1 }}>
                  <Typography variant="subtitle2" fontWeight="medium">
                    Default Text Model
                  </Typography>
                  <GameChip label="Required" size="small" color="error" variant="outlined" />
                </Stack>

                <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 2 }}>
                  <GameButton
                    variant="ghost"
                    size="sm"
                    onClick={handleLoadModels}
                    disabled={modelsLoading || (provider !== 'ollama' && !apiKey)}
                  >
                    {modelsLoading ? 'Loading models...' : 'Load models'}
                  </GameButton>
                  {modelsLoading && <CircularProgress size={16} />}
                  <Typography variant="caption" color="text.secondary">
                    Pulls models from the selected provider
                  </Typography>
                </Stack>

                {modelLoadError && (
                  <Alert severity="warning" sx={{ mb: 2 }}>
                    {modelLoadError}
                  </Alert>
                )}

                {availableModels.length > 0 ? (
                  <CapabilityModelSelector
                    capability="text_generation"
                    value={textModel}
                    onChange={setTextModel}
                    showProvider={false}
                    forcedProvider={provider}
                    prefetchedModels={availableModels}
                    disabled={modelsLoading}
                    fullWidth
                  />
                ) : (
                  <TextField
                    fullWidth
                    label="Default Text Model"
                    value={textModel}
                    onChange={(e) => setTextModel(e.target.value)}
                    placeholder="model-name"
                    helperText="Model identifier for text generation"
                    required
                  />
                )}
              </Box>

              {provider === 'ollama' && (
                <Alert severity="info">
                  Ollama runs locally. Make sure Ollama is running on your machine.
                </Alert>
              )}
            </Box>

            <Divider />

            {/* Identity Section */}
            <Box>
              <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 2 }}>
                <Person fontSize="small" color="primary" />
                <Typography variant="subtitle1" fontWeight="medium">
                  Your Identity
                </Typography>
              </Stack>

              <TextField
                fullWidth
                label="Email"
                type="email"
                value={adminEmail}
                onChange={(e) => setAdminEmail(e.target.value)}
                onBlur={handleEmailBlur}
                error={!!emailError}
                helperText={emailError || 'This will be your admin login'}
                required
                sx={{ mb: 2 }}
              />

              <TextField
                fullWidth
                label="Your Name"
                value={adminName}
                onChange={(e) => setAdminName(e.target.value)}
                placeholder="Optional - helps personalize the experience"
              />
            </Box>

            <Divider />

            {/* Platform Section */}
            <Box>
              <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 2 }}>
                <Settings fontSize="small" color="primary" />
                <Typography variant="subtitle1" fontWeight="medium">
                  Platform
                </Typography>
                <GameChip label="Optional" size="small" variant="outlined" />
              </Stack>

              <TextField
                fullWidth
                label="Platform Name"
                value={platformName}
                onChange={(e) => setPlatformName(e.target.value)}
                placeholder="LaborForge"
                helperText="What to call your platform instance"
                sx={{ mb: 2 }}
              />

              <TextField
                fullWidth
                label="What are you building?"
                value={purpose}
                onChange={(e) => setPurpose(e.target.value)}
                placeholder="e.g., Customer support agents, research assistants..."
                multiline
                rows={2}
                helperText="This helps the Admin Agent give relevant suggestions"
              />
            </Box>

            {/* Operation progress */}
            <Collapse in={Boolean(operationId)}>
              <Alert severity="info">
                <Stack spacing={0.5}>
                  <Typography variant="body2">
                    {startMessage || 'Bootstrap running'}{' '}
                    {operationQuery.data?.progress != null ? `(${operationQuery.data.progress}%)` : ''}
                  </Typography>
                  {operationQuery.data?.current_step && (
                    <Typography variant="caption" color="text.secondary">
                      Current step: {operationQuery.data.current_step}
                    </Typography>
                  )}
                  {operationQuery.data?.steps?.length ? (
                    <Box component="ul" sx={{ pl: 2, mb: 0 }}>
                      {operationQuery.data.steps.slice(-4).map((step, idx) => (
                        <Typography component="li" variant="caption" key={`${step.step}-${idx}`}>
                          {step.step}: {step.success ? 'ok' : (step.error || step.message || 'in progress')}
                        </Typography>
                      ))}
                    </Box>
                  ) : null}
                </Stack>
              </Alert>
            </Collapse>

            {/* Error display */}
            <Collapse in={!!submitError}>
              <Alert severity="error">
                {submitError || 'Setup failed. Please try again.'}
              </Alert>
            </Collapse>

            {/* Submit button */}
            <GameButton
              type="submit"
              variant="primary"
              size="lg"
              fullWidth
              disabled={!isFormValid() || startBootstrapMutation.isPending || Boolean(operationId)}
              sx={{ py: 1.5 }}
            >
              {(startBootstrapMutation.isPending || Boolean(operationId)) ? (
                <>
                  <CircularProgress size={20} sx={{ mr: 1 }} color="inherit" />
                  {operationId ? 'Provisioning...' : 'Starting setup...'}
                </>
              ) : (
                'Start Platform'
              )}
            </GameButton>

            <Typography variant="caption" color="text.secondary" textAlign="center">
              This will configure your platform and create your admin account.
              Next, you'll chat with the Admin Agent to design ecosystems and agents.
            </Typography>
          </Stack>
        </form>
      </GameCard>
    </Box>
  )
}
