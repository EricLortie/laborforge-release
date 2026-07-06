import React from 'react'
import InfoIcon from '@mui/icons-material/Info'
import PsychologyIcon from '@mui/icons-material/Psychology'
import SettingsIcon from '@mui/icons-material/Settings'
import {
  Alert,
  Box,
  FormControl,
  FormControlLabel,
  Grid,
  IconButton,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Slider,
  Switch,
  TextField,
  Typography
} from '@mui/material'
import type { AgentFormValues } from '../../../utils/agents'
import type { AgentVoiceProfile } from '../../../types'
import EmailConfigSection from '../EmailConfigSection'
import { GameTooltip } from '../../game'

interface IdentityTabProps {
  formData: AgentFormValues;
  onChange: (updates: Partial<AgentFormValues>) => void;
  hasError?: boolean;
}

export default function IdentityTab({ formData, onChange, hasError }: IdentityTabProps) {
  const voiceProfile = ((formData.settings || {}).voice_profile || {}) as AgentVoiceProfile
  const voiceExample = voiceProfile.examples?.[0] || { user: '', assistant: '' }

  const handleTextChange = (field: keyof AgentFormValues) => (
    event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>
  ) => {
    onChange({ [field]: event.target.value });
  };

  const handleSwitchChange = (field: keyof AgentFormValues) => (
    event: React.ChangeEvent<HTMLInputElement>
  ) => {
    onChange({ [field]: event.target.checked });
  };

  const handleSelectChange = (field: keyof AgentFormValues) => (
    event: any
  ) => {
    onChange({ [field]: event.target.value });
  };

  const handleConfidenceChange = (event: Event, value: number | number[]) => {
    onChange({ confidence: (value as number) / 100 });
  };

  const splitList = (value: string) => value
    .split('\n')
    .map(item => item.trim())
    .filter(Boolean)

  const updateVoiceProfile = (updates: Partial<AgentVoiceProfile>) => {
    const nextProfile: AgentVoiceProfile = {
      ...voiceProfile,
      ...updates,
    }
    const nextSettings = { ...(formData.settings || {}) }
    if (hasVoiceProfileContent(nextProfile)) {
      nextSettings.voice_profile = nextProfile
    } else {
      delete nextSettings.voice_profile
    }
    onChange({
      settings: nextSettings,
    })
  }

  const updateVoiceTone = (key: string, value: string) => {
    updateVoiceProfile({
      tone: {
        ...(voiceProfile.tone || {}),
        [key]: value,
      },
    })
  }

  const updateVoiceDictionList = (key: 'prefer' | 'avoid', value: string) => {
    updateVoiceProfile({
      diction: {
        ...(voiceProfile.diction || {}),
        [key]: splitList(value),
      },
    })
  }

  const updateVoiceExample = (field: 'user' | 'assistant', value: string) => {
    const nextExample = { ...voiceExample, [field]: value }
    const examples = nextExample.user || nextExample.assistant ? [nextExample] : []
    updateVoiceProfile({ examples })
  }

  const hasVoiceProfileContent = (profile: AgentVoiceProfile) => Boolean(
    profile.archetype?.trim()
    || Object.values(profile.tone || {}).some(value => `${value || ''}`.trim())
    || Object.values(profile.rhythm || {}).some(value => `${value || ''}`.trim())
    || Object.values(profile.diction || {}).some(value => Array.isArray(value) ? value.length > 0 : `${value || ''}`.trim())
    || (profile.boundaries || []).length > 0
    || (profile.examples || []).some(example => example.user?.trim() || example.assistant?.trim())
    || profile.notes?.trim()
  )

  return (
    <Box>
      {hasError && (
        <Alert severity="error" sx={{ mb: 3 }}>
          Please fill in all required fields (Agent Name is required)
        </Alert>
      )}

      {/* Basic Information Section */}
      <Paper elevation={0} variant="outlined" sx={{ p: 3, mb: 3 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 3 }}>
          <Box sx={{ width: 4, height: 24, bgcolor: 'primary.main', borderRadius: 1 }} />
          <Typography variant="h6">
            Basic Information
          </Typography>
        </Box>

        <Grid container spacing={3}>
          <Grid item xs={12}>
            <TextField
              fullWidth
              label="Agent Name"
              value={formData.name || ''}
              onChange={handleTextChange('name')}
              required
              error={hasError && !formData.name?.trim()}
              helperText={hasError && !formData.name?.trim() ? 'Agent name is required' : 'A unique name for your agent'}
              placeholder="e.g., Customer Support Bot"
            />
          </Grid>

          <Grid item xs={12}>
            <TextField
              fullWidth
              label="Persona / Description"
              value={formData.persona || ''}
              onChange={handleTextChange('persona')}
              multiline
              rows={3}
              placeholder="Describe your agent's purpose and personality..."
              helperText="A brief description of what this agent does"
            />
          </Grid>
        </Grid>
      </Paper>

      {/* Personality & Instructions Section */}
      <Paper elevation={0} variant="outlined" sx={{ p: 3, mb: 3 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
          <Box sx={{ width: 4, height: 24, bgcolor: 'secondary.main', borderRadius: 1 }} />
          <Typography variant="h6">
            Personality & Instructions
          </Typography>
          <GameTooltip title="The system prompt defines how your agent behaves and responds">
            <IconButton size="small">
              <InfoIcon fontSize="small" />
            </IconButton>
          </GameTooltip>
        </Box>
        
        <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
          Define how your agent thinks, behaves, and responds to users
        </Typography>

        <TextField
          fullWidth
          label="System Instructions"
          value={formData.system_prompt || ''}
          onChange={handleTextChange('system_prompt')}
          multiline
          rows={8}
          placeholder="You are a helpful AI assistant that specializes in...&#10;&#10;Your primary responsibilities include:&#10;- Answering questions clearly and concisely&#10;- Using appropriate tools when needed&#10;- Maintaining a professional but friendly tone&#10;&#10;When unsure, ask clarifying questions before proceeding."
          helperText="Detailed instructions that shape how your agent responds"
        />
      </Paper>

      {/* Lexical Voice Profile Section */}
      <Paper elevation={0} variant="outlined" sx={{ p: 3, mb: 3 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
          <Box sx={{ width: 4, height: 24, bgcolor: 'success.main', borderRadius: 1 }} />
          <Typography variant="h6">
            Voice Profile
          </Typography>
          <GameTooltip title="Controls the agent's wording, pacing, and style. TTS voice selection stays in Models.">
            <IconButton size="small">
              <InfoIcon fontSize="small" />
            </IconButton>
          </GameTooltip>
        </Box>

        <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
          Define how this agent sounds across models without changing provider or audio voice settings.
        </Typography>

        <Grid container spacing={3}>
          <Grid item xs={12} md={6}>
            <TextField
              fullWidth
              label="Voice Archetype"
              value={voiceProfile.archetype || ''}
              onChange={(event) => updateVoiceProfile({ archetype: event.target.value })}
              placeholder="e.g., laconic_engineer, forensic_editorial"
              helperText="A short reusable label for this output style"
            />
          </Grid>

          <Grid item xs={12} md={6}>
            <TextField
              fullWidth
              label="Directness"
              value={voiceProfile.tone?.directness || ''}
              onChange={(event) => updateVoiceTone('directness', event.target.value)}
              placeholder="low, medium, high, or custom"
              helperText="How quickly the agent gets to the point"
            />
          </Grid>

          <Grid item xs={12} md={4}>
            <TextField
              fullWidth
              label="Warmth"
              value={voiceProfile.tone?.warmth || ''}
              onChange={(event) => updateVoiceTone('warmth', event.target.value)}
              placeholder="low, medium, high"
            />
          </Grid>

          <Grid item xs={12} md={4}>
            <TextField
              fullWidth
              label="Formality"
              value={voiceProfile.tone?.formality || ''}
              onChange={(event) => updateVoiceTone('formality', event.target.value)}
              placeholder="casual, neutral, formal"
            />
          </Grid>

          <Grid item xs={12} md={4}>
            <TextField
              fullWidth
              label="Verbosity"
              value={voiceProfile.tone?.verbosity || ''}
              onChange={(event) => updateVoiceTone('verbosity', event.target.value)}
              placeholder="brief, balanced, expansive"
            />
          </Grid>

          <Grid item xs={12} md={6}>
            <TextField
              fullWidth
              label="Preferred Phrases"
              value={(voiceProfile.diction?.prefer || []).join('\n')}
              onChange={(event) => updateVoiceDictionList('prefer', event.target.value)}
              multiline
              rows={4}
              placeholder={'Implemented\nFound it\nNext step'}
              helperText="One phrase per line"
            />
          </Grid>

          <Grid item xs={12} md={6}>
            <TextField
              fullWidth
              label="Avoided Phrases"
              value={(voiceProfile.diction?.avoid || []).join('\n')}
              onChange={(event) => updateVoiceDictionList('avoid', event.target.value)}
              multiline
              rows={4}
              placeholder={'Certainly\nAs an AI language model\nI would be happy to'}
              helperText="One phrase per line"
            />
          </Grid>

          <Grid item xs={12}>
            <TextField
              fullWidth
              label="Style Boundaries"
              value={(voiceProfile.boundaries || []).join('\n')}
              onChange={(event) => updateVoiceProfile({ boundaries: splitList(event.target.value) })}
              multiline
              rows={3}
              placeholder="Do not let style override accuracy, privacy, or user-requested format."
              helperText="One boundary per line"
            />
          </Grid>

          <Grid item xs={12} md={6}>
            <TextField
              fullWidth
              label="Example User Prompt"
              value={voiceExample.user || ''}
              onChange={(event) => updateVoiceExample('user', event.target.value)}
              multiline
              rows={3}
              placeholder="Can you check the bug?"
            />
          </Grid>

          <Grid item xs={12} md={6}>
            <TextField
              fullWidth
              label="Example Agent Response"
              value={voiceExample.assistant || ''}
              onChange={(event) => updateVoiceExample('assistant', event.target.value)}
              multiline
              rows={3}
              placeholder="Found it. Null guard fails before validation."
            />
          </Grid>

          <Grid item xs={12}>
            <Alert severity="info">
              This profile controls lexical style only. Synthetic voice provider, model, and voice ID are configured in the Models tab.
            </Alert>
          </Grid>
        </Grid>
      </Paper>

      {/* Memory & Context Section */}
      <Paper elevation={0} variant="outlined" sx={{ p: 3, mb: 3 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
          <Box sx={{ width: 4, height: 24, bgcolor: 'info.main', borderRadius: 1 }} />
          <Typography variant="h6">
            Memory & Context
          </Typography>
        </Box>
        
        <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
          Control how your agent remembers and uses conversation history
        </Typography>

        <Grid container spacing={3}>
          <Grid item xs={12} md={6}>
            <FormControl fullWidth>
              <InputLabel>Memory Scope</InputLabel>
              <Select
                value={formData.memory_scope || 'all'}
                onChange={handleSelectChange('memory_scope')}
                label="Memory Scope"
              >
                <MenuItem value="all">
                  <Box>
                    <Typography variant="body2">All Conversations</Typography>
                    <Typography variant="caption" color="text.secondary">
                      Access all past conversations across sessions
                    </Typography>
                  </Box>
                </MenuItem>
                <MenuItem value="session">
                  <Box>
                    <Typography variant="body2">Session Only</Typography>
                    <Typography variant="caption" color="text.secondary">
                      Remember only the current conversation
                    </Typography>
                  </Box>
                </MenuItem>
                <MenuItem value="none">
                  <Box>
                    <Typography variant="body2">No Memory</Typography>
                    <Typography variant="caption" color="text.secondary">
                      Each message is independent
                    </Typography>
                  </Box>
                </MenuItem>
              </Select>
            </FormControl>
          </Grid>
        </Grid>
      </Paper>

      {/* Email Configuration Section */}
      <EmailConfigSection
        email={formData.email}
        onChange={(email) => onChange({ email })}
        agentName={formData.name}
        disabled={false}
      />

      {/* Behavior Configuration Section */}
      <Paper elevation={0} variant="outlined" sx={{ p: 3 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 3 }}>
          <Box sx={{ width: 4, height: 24, bgcolor: 'warning.main', borderRadius: 1 }} />
          <Typography variant="h6">
            Behavior Configuration
          </Typography>
        </Box>

        <Grid container spacing={3}>
          <Grid item xs={12} md={6}>
            <FormControlLabel
              control={
                <Switch
                  checked={formData.enabled ?? true}
                  onChange={handleSwitchChange('enabled')}
                />
              }
              label={
                <Box>
                  <Typography variant="body2">Agent Enabled</Typography>
                  <Typography variant="caption" color="text.secondary">
                    Allow this agent to respond to requests
                  </Typography>
                </Box>
              }
            />
          </Grid>

          <Grid item xs={12} md={6}>
            <FormControlLabel
              control={
                <Switch
                  checked={formData.is_platform_agent ?? false}
                  onChange={handleSwitchChange('is_platform_agent')}
                />
              }
              label={
                <Box>
                  <Typography variant="body2">Platform Agent</Typography>
                  <Typography variant="caption" color="text.secondary">
                    Used for internal system operations
                  </Typography>
                </Box>
              }
            />
          </Grid>

          <Grid item xs={12}>
            <Typography variant="body2" gutterBottom>
              Confidence Threshold: {((formData.confidence || 0.8) * 100).toFixed(0)}%
            </Typography>
            <Typography variant="caption" color="text.secondary" display="block" sx={{ mb: 2 }}>
              Minimum confidence required for automated responses
            </Typography>
            <Box sx={{ px: 2 }}>
              <Slider
                value={(formData.confidence || 0.8) * 100}
                onChange={handleConfidenceChange}
                min={0}
                max={100}
                step={5}
                marks={[
                  { value: 0, label: '0%' },
                  { value: 50, label: '50%' },
                  { value: 80, label: '80%' },
                  { value: 100, label: '100%' },
                ]}
                valueLabelDisplay="auto"
                valueLabelFormat={(value) => `${value}%`}
              />
            </Box>
          </Grid>
        </Grid>
      </Paper>
    </Box>
  );
}

