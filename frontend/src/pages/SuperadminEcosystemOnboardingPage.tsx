import React, { useEffect, useMemo, useState } from 'react'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Divider,
  FormControl,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Step,
  StepLabel,
  Stepper,
  TextField,
  Typography
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { api, getJobsCatalog, getProviderModels, getProviders } from '../api'
import type { JobTemplateRead } from '../types/jobs'


type ProviderMap = Record<string, any>;

interface DraftResponse {
  id: number;
  status: string;
  payload: Record<string, any>;
  activated_ecosystem_id?: number | null;
}

interface ValidateResponse {
  is_ready: boolean;
  issues: Array<{ code: string; message: string; field_path?: string | null }>;
}

const STEPS = ['Ecosystem', 'LLM', 'Primary Agent', 'Review'];

function generateSlug(name: string) {
  return name
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-|-$/g, '');
}

function formatApiDetail(detail: unknown, fallback: string): string {
  if (!detail) return fallback
  if (typeof detail === 'string') return detail
  if (typeof detail === 'object' && detail !== null && 'message' in detail) {
    const message = (detail as { message?: unknown }).message
    if (typeof message === 'string') return message
  }
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (typeof item === 'string') return item
        if (item && typeof item === 'object' && 'msg' in item) {
          const loc = Array.isArray((item as { loc?: unknown }).loc)
            ? (item as { loc: unknown[] }).loc.join('.')
            : ''
          const msg = String((item as { msg?: unknown }).msg ?? 'Validation error')
          return loc ? `${loc}: ${msg}` : msg
        }
        try {
          return JSON.stringify(item)
        } catch {
          return String(item)
        }
      })
      .join('; ')
  }
  try {
    return JSON.stringify(detail)
  } catch {
    return fallback
  }
}

export default function SuperadminEcosystemOnboardingPage() {
  const navigate = useNavigate();

  const [activeStep, setActiveStep] = useState(0);
  const [draft, setDraft] = useState<DraftResponse | null>(null);
  const [saving, setSaving] = useState(false);
  const [loadingProviders, setLoadingProviders] = useState(false);
  const [providers, setProviders] = useState<ProviderMap>({});
  const [loadingModels, setLoadingModels] = useState(false);
  const [models, setModels] = useState<any[]>([]);
  const [validating, setValidating] = useState(false);
  const [validation, setValidation] = useState<ValidateResponse | null>(null);
  const [activating, setActivating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Optional: Job stack selection for primary agent
  const [loadingJobs, setLoadingJobs] = useState(false);
  const [jobsCatalog, setJobsCatalog] = useState<JobTemplateRead[]>([]);
  const [primaryAgentJobTemplateIds, setPrimaryAgentJobTemplateIds] = useState<number[]>([]);

  // Step 1: Ecosystem
  const [ecoName, setEcoName] = useState('');
  const [ecoSlug, setEcoSlug] = useState('');
  const [ecoDescription, setEcoDescription] = useState('');
  const [ecoContactEmail, setEcoContactEmail] = useState('');
  const [ecoWebsiteUrl, setEcoWebsiteUrl] = useState('');
  const [ecoLogoUrl, setEcoLogoUrl] = useState('');

  // Step 2: LLM
  const [llmProvider, setLlmProvider] = useState('');
  const [llmApiKey, setLlmApiKey] = useState('');
  const [llmCustomEndpoint, setLlmCustomEndpoint] = useState('');
  const [llmTextModel, setLlmTextModel] = useState('');

  // Step 3: Primary agent
  const [agentName, setAgentName] = useState('');
  const [agentSlug, setAgentSlug] = useState('');
  const [agentInstructions, setAgentInstructions] = useState('');
  const [agentPersona, setAgentPersona] = useState('');

  // Provider list is large; keep Tier1 minimal: only show providers that look like LLM/chat
  const llmProviders = useMemo(() => {
    const entries = Object.entries(providers || {});
    return entries
      .filter(([_, p]) => {
        const providerType = p?.provider_info?.provider_type;
        const caps = p?.provider_info?.capabilities || {};
        // Heuristic: treat as LLM if provider_type is not voice/video/storage and it exposes text generation capability.
        const looksLikeLlm = providerType !== 'voice' && providerType !== 'video' && providerType !== 'storage';
        const hasTextCap = Boolean(caps.text_generation || caps.chat || caps.llm || caps.completions);
        return looksLikeLlm && (hasTextCap || providerType === 'proxy' || providerType === 'cloud');
      })
      .map(([name, p]) => ({
        name,
        displayName: p?.provider_info?.display_name || name,
      }))
      .sort((a, b) => a.displayName.localeCompare(b.displayName));
  }, [providers]);

  useEffect(() => {
    const loadProviders = async () => {
      setLoadingProviders(true);
      try {
        const res = await getProviders();
        setProviders(res.data || {});
      } catch (e: any) {
        setError('Failed to load providers.');
      } finally {
        setLoadingProviders(false);
      }
    };
    loadProviders();
  }, []);

  useEffect(() => {
    const loadJobs = async () => {
      setLoadingJobs(true);
      try {
        const res = await getJobsCatalog();
        setJobsCatalog(res.data || []);
      } catch (e: any) {
        // Non-blocking; jobs are optional
      } finally {
        setLoadingJobs(false);
      }
    };
    loadJobs();
  }, []);

  useEffect(() => {
    if (!ecoSlug && ecoName) setEcoSlug(generateSlug(ecoName));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ecoName]);

  const ensureDraft = async (): Promise<DraftResponse> => {
    if (draft) return draft;

    const res = await api.post<DraftResponse>('/api/onboarding/ecosystems/draft', {
      ecosystem: {
        name: ecoName,
        slug: ecoSlug,
        description: ecoDescription || undefined,
        contact_email: ecoContactEmail || undefined,
        website_url: ecoWebsiteUrl || undefined,
        logo_url: ecoLogoUrl || undefined,
      },
      jobs: {
        primary_agent_job_template_ids: [],
      },
    });
    setDraft(res.data);
    return res.data;
  };

  const patchDraft = async (patch: Record<string, any>) => {
    const d = await ensureDraft();
    const res = await api.patch<DraftResponse>(`/api/onboarding/ecosystems/draft/${d.id}`, patch);
    setDraft(res.data);
  };

  const handleNext = async () => {
    setError(null);
    setValidation(null);
    setSaving(true);
    try {
      if (activeStep === 0) {
        if (!ecoName.trim() || !ecoSlug.trim()) {
          setError('Ecosystem name and slug are required.');
          return;
        }
        await ensureDraft();
      }

      if (activeStep === 1) {
        if (!llmProvider) {
          setError('Select an LLM provider.');
          return;
        }
        if (!llmApiKey.trim()) {
          setError('Enter an API key (stored securely).');
          return;
        }
        if (!llmTextModel) {
          setError('Select a text generation model.');
          return;
        }
        await patchDraft({
          llm: {
            provider: llmProvider,
            api_key: llmApiKey,
            custom_endpoint: llmCustomEndpoint || undefined,
            text_generation_model: llmTextModel,
          },
        });
        setLlmApiKey(''); // clear after save
      }

      if (activeStep === 2) {
        if (!agentName.trim() || !agentInstructions.trim()) {
          setError('Primary agent name and instructions are required.');
          return;
        }
        await patchDraft({
          primary_agent: {
            name: agentName,
            slug: agentSlug || undefined,
            instructions: agentInstructions,
            persona: agentPersona || undefined,
            enabled: true,
          },
          jobs: {
            primary_agent_job_template_ids: primaryAgentJobTemplateIds,
          },
        });
      }

      setActiveStep((s) => s + 1);
    } catch (e: any) {
      setError(formatApiDetail(e?.response?.data?.detail, 'Failed to save step.'));
    } finally {
      setSaving(false);
    }
  };

  const handleBack = () => {
    setError(null);
    setValidation(null);
    setActiveStep((s) => Math.max(0, s - 1));
  };

  const loadModelsForProvider = async (providerName: string) => {
    setLoadingModels(true);
    setModels([]);
    setLlmTextModel('');
    try {
      const res = await getProviderModels(providerName);
      const list = res.data?.models || [];
      setModels(list);
    } catch (e: any) {
      setError('Failed to load models for selected provider.');
    } finally {
      setLoadingModels(false);
    }
  };

  const handleValidate = async () => {
    if (!draft) return;
    setValidating(true);
    setValidation(null);
    try {
      const res = await api.post<ValidateResponse>(`/api/onboarding/ecosystems/draft/${draft.id}/validate`);
      setValidation(res.data);
    } catch (e: any) {
      setError('Validation failed.');
    } finally {
      setValidating(false);
    }
  };

  const handleActivate = async () => {
    if (!draft) return;
    setActivating(true);
    setError(null);
    try {
      const res = await api.post(`/api/onboarding/ecosystems/draft/${draft.id}/activate`);
      const ecosystemSlug = res.data?.ecosystem_slug;
      if (ecosystemSlug) {
        navigate(`/ecosystem/${ecosystemSlug}/dashboard`, { replace: true });
      } else {
        navigate('/my/ecosystems', { replace: true });
      }
    } catch (e: any) {
      setError(formatApiDetail(e?.response?.data?.detail, 'Activation failed.'));
    } finally {
      setActivating(false);
    }
  };

  const renderStepContent = () => {
    if (activeStep === 0) {
      return (
        <Box sx={{ display: 'grid', gap: 2 }}>
          <TextField
            label="Ecosystem name"
            value={ecoName}
            onChange={(e) => setEcoName(e.target.value)}
            fullWidth
            required
          />
          <TextField
            label="Ecosystem slug"
            value={ecoSlug}
            onChange={(e) => setEcoSlug(e.target.value)}
            fullWidth
            required
            helperText="Used in URLs (e.g., /ecosystem/<slug>/...)"
          />
          <TextField
            label="Description"
            value={ecoDescription}
            onChange={(e) => setEcoDescription(e.target.value)}
            fullWidth
            multiline
            minRows={3}
          />
          <Divider />
          <TextField
            label="Contact email (optional)"
            value={ecoContactEmail}
            onChange={(e) => setEcoContactEmail(e.target.value)}
            fullWidth
          />
          <TextField
            label="Website URL (optional)"
            value={ecoWebsiteUrl}
            onChange={(e) => setEcoWebsiteUrl(e.target.value)}
            fullWidth
          />
          <TextField
            label="Logo URL (optional)"
            value={ecoLogoUrl}
            onChange={(e) => setEcoLogoUrl(e.target.value)}
            fullWidth
          />
        </Box>
      );
    }

    if (activeStep === 1) {
      return (
        <Box sx={{ display: 'grid', gap: 2 }}>
          {loadingProviders ? (
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <CircularProgress size={20} />
              <Typography variant="body2">Loading providers…</Typography>
            </Box>
          ) : (
            <FormControl fullWidth>
              <InputLabel id="llm-provider-label">LLM provider</InputLabel>
              <Select
                labelId="llm-provider-label"
                label="LLM provider"
                value={llmProvider}
                onChange={async (e) => {
                  const next = e.target.value as string;
                  setLlmProvider(next);
                  await loadModelsForProvider(next);
                }}
              >
                {llmProviders.map((p) => (
                  <MenuItem key={p.name} value={p.name}>
                    {p.displayName}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
          )}

          <TextField
            label="API key"
            value={llmApiKey}
            onChange={(e) => setLlmApiKey(e.target.value)}
            fullWidth
            required
            type="password"
            helperText="Stored via the secrets system; never shown again."
          />

          <TextField
            label="Custom endpoint (optional)"
            value={llmCustomEndpoint}
            onChange={(e) => setLlmCustomEndpoint(e.target.value)}
            fullWidth
            helperText="Only required for proxies or self-hosted endpoints."
          />

          <FormControl fullWidth disabled={!llmProvider || loadingModels}>
            <InputLabel id="llm-model-label">Text generation model</InputLabel>
            <Select
              labelId="llm-model-label"
              label="Text generation model"
              value={llmTextModel}
              onChange={(e) => setLlmTextModel(e.target.value as string)}
            >
              {loadingModels ? (
                <MenuItem value="">
                  <em>Loading…</em>
                </MenuItem>
              ) : (
                models.map((m: any) => (
                  <MenuItem key={m.name || m.id} value={m.name || m.id}>
                    {m.display_name || m.name || m.id}
                  </MenuItem>
                ))
              )}
            </Select>
          </FormControl>

          <Alert severity="info">
            Tier 1 only requires an LLM for chat. File storage, vector DB, and email can be added later.
          </Alert>
        </Box>
      );
    }

    if (activeStep === 2) {
      return (
        <Box sx={{ display: 'grid', gap: 2 }}>
          <TextField
            label="Primary agent name"
            value={agentName}
            onChange={(e) => setAgentName(e.target.value)}
            fullWidth
            required
          />
          <TextField
            label="Primary agent slug (optional)"
            value={agentSlug}
            onChange={(e) => setAgentSlug(e.target.value)}
            fullWidth
            helperText="If empty, we’ll generate one safely."
          />
          <TextField
            label="Persona (optional)"
            value={agentPersona}
            onChange={(e) => setAgentPersona(e.target.value)}
            fullWidth
          />
          <TextField
            label="Instructions"
            value={agentInstructions}
            onChange={(e) => setAgentInstructions(e.target.value)}
            fullWidth
            required
            multiline
            minRows={10}
            helperText="This becomes the agent’s core instruction set."
          />

          <Divider />

          <FormControl fullWidth disabled={loadingJobs}>
            <InputLabel id="primary-agent-jobs-label">Primary agent jobs (optional)</InputLabel>
            <Select
              labelId="primary-agent-jobs-label"
              label="Primary agent jobs (optional)"
              multiple
              value={primaryAgentJobTemplateIds as any}
              onChange={(e) => {
                const v = e.target.value as unknown as number[];
                setPrimaryAgentJobTemplateIds(Array.isArray(v) ? v : []);
              }}
              renderValue={(selected) => {
                const ids = selected as unknown as number[];
                const names = ids
                  .map((id) => jobsCatalog.find((j) => j.id === id)?.display_name || `#${id}`)
                  .join(', ');
                return names || 'None';
              }}
            >
              {jobsCatalog
                .filter((j) => j.visibility === 'system')
                .map((job) => (
                  <MenuItem key={job.id} value={job.id}>
                    {job.display_name}
                  </MenuItem>
                ))}
            </Select>
            <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5 }}>
              If none are selected, activation falls back to a minimal runnable chat job stack.
            </Typography>
          </FormControl>
        </Box>
      );
    }

    // Review
    return (
      <Box sx={{ display: 'grid', gap: 2 }}>
        <Typography variant="h6">Review</Typography>
        <Typography variant="body2" color="text.secondary">
          Validate readiness, then activate to create the ecosystem + primary agent + tenant-owned LLM credentials.
        </Typography>

        <Paper variant="outlined" sx={{ p: 2 }}>
          <Typography variant="subtitle2">Ecosystem</Typography>
          <Typography variant="body2">Name: {ecoName || '-'}</Typography>
          <Typography variant="body2">Slug: {ecoSlug || '-'}</Typography>
        </Paper>

        <Paper variant="outlined" sx={{ p: 2 }}>
          <Typography variant="subtitle2">LLM</Typography>
          <Typography variant="body2">Provider: {llmProvider || '-'}</Typography>
          <Typography variant="body2">Model: {llmTextModel || '-'}</Typography>
        </Paper>

        <Paper variant="outlined" sx={{ p: 2 }}>
          <Typography variant="subtitle2">Primary Agent</Typography>
          <Typography variant="body2">Name: {agentName || '-'}</Typography>
          <Typography variant="body2">Slug: {agentSlug || '(auto)'} </Typography>
          <Typography variant="body2">
            Jobs: {primaryAgentJobTemplateIds.length ? primaryAgentJobTemplateIds.length : 'None (default)'}
          </Typography>
        </Paper>

        <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
          <Button variant="outlined" onClick={handleValidate} disabled={!draft || validating}>
            {validating ? <CircularProgress size={18} /> : 'Validate'}
          </Button>
          <Button
            variant="contained"
            onClick={handleActivate}
            disabled={!draft || activating || (validation?.is_ready === false)}
          >
            {activating ? <CircularProgress size={18} /> : 'Activate'}
          </Button>
        </Box>

        {validation && (
          validation.is_ready ? (
            <Alert severity="success">Draft is ready to activate.</Alert>
          ) : (
            <Alert severity="error">
              Not ready:
              <ul>
                {validation.issues.map((i) => (
                  <li key={i.code}>
                    {i.message}{i.field_path ? ` (${i.field_path})` : ''}
                  </li>
                ))}
              </ul>
            </Alert>
          )
        )}
      </Box>
    );
  };

  return (
    <Box sx={{ p: 2 }}>
      <Box sx={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 2, mb: 2 }}>
        <Typography variant="h4">New Ecosystem Onboarding (Tier 1)</Typography>
        <Button variant="text" onClick={() => navigate('/my/ecosystems')}>
          Back to ecosystems
        </Button>
      </Box>

      {error && <Alert severity="error" sx={{ mb: 2 }}>{error}</Alert>}

      <Paper sx={{ p: 2 }}>
        <Stepper activeStep={activeStep} alternativeLabel>
          {STEPS.map((label) => (
            <Step key={label}>
              <StepLabel>{label}</StepLabel>
            </Step>
          ))}
        </Stepper>

        <Box sx={{ mt: 3 }}>
          {renderStepContent()}
        </Box>

        <Box sx={{ display: 'flex', justifyContent: 'space-between', mt: 3 }}>
          <Button onClick={handleBack} disabled={activeStep === 0 || saving || validating || activating}>
            Back
          </Button>

          {activeStep < STEPS.length - 1 ? (
            <Button variant="contained" onClick={handleNext} disabled={saving || validating || activating}>
              {saving ? <CircularProgress size={18} /> : 'Next'}
            </Button>
          ) : (
            <Button variant="outlined" onClick={() => setActiveStep(0)} disabled={saving || validating || activating}>
              Start over
            </Button>
          )}
        </Box>
      </Paper>
    </Box>
  );
}



