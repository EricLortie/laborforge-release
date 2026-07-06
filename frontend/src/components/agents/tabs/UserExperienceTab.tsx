import React from 'react'
import PaletteIcon from '@mui/icons-material/Palette'
import {
  Alert,
  Box,
  FormControl,
  Grid,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Typography
} from '@mui/material'
import type { AgentFormValues } from '../../../utils/agents'
import { TypingIndicatorStyle } from '../../chat/TypingPlaceholderVariants'
import AvatarConfigSection from './AvatarConfigSection'


interface UserExperienceTabProps {
  formData: AgentFormValues;
  onChange: (updates: Partial<AgentFormValues>) => void;
}

export default function UserExperienceTab({ formData, onChange }: UserExperienceTabProps) {
  return (
    <Box>
      {/* Typing Indicator Section */}
      <Paper elevation={0} variant="outlined" sx={{ p: 3, mb: 3 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
          <Box sx={{ width: 4, height: 24, bgcolor: 'primary.main', borderRadius: 1 }} />
          <Typography variant="h6">
            Typing Indicator
          </Typography>
        </Box>
        
        <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
          Choose how users see the agent is thinking or typing
        </Typography>

        <Grid container spacing={3}>
          <Grid item xs={12} md={6}>
            <FormControl fullWidth>
              <InputLabel>Typing Indicator Style</InputLabel>
              <Select
                value={formData.settings?.typing_indicator?.style || 'dots_bubble'}
                onChange={(e) => onChange({
                  settings: {
                    ...formData.settings,
                    typing_indicator: {
                      ...formData.settings?.typing_indicator,
                      style: e.target.value as TypingIndicatorStyle
                    }
                  }
                })}
                label="Typing Indicator Style"
              >
                <MenuItem value="dots_bubble">
                  <Box>
                    <Typography variant="body2">Dots Bubble</Typography>
                    <Typography variant="caption" color="text.secondary">
                      Animated dots in a chat bubble
                    </Typography>
                  </Box>
                </MenuItem>
                <MenuItem value="pulsing_circle">
                  <Box>
                    <Typography variant="body2">Pulsing Circle</Typography>
                    <Typography variant="caption" color="text.secondary">
                      Single pulsing circle
                    </Typography>
                  </Box>
                </MenuItem>
                <MenuItem value="wave_dots">
                  <Box>
                    <Typography variant="body2">Wave Dots</Typography>
                    <Typography variant="caption" color="text.secondary">
                      Dots with wave motion
                    </Typography>
                  </Box>
                </MenuItem>
                <MenuItem value="simple_text">
                  <Box>
                    <Typography variant="body2">Simple Text</Typography>
                    <Typography variant="caption" color="text.secondary">
                      Plain text indicator
                    </Typography>
                  </Box>
                </MenuItem>
                <MenuItem value="dots_typing">
                  <Box>
                    <Typography variant="body2">Dots Typing</Typography>
                    <Typography variant="caption" color="text.secondary">
                      Typing dots animation
                    </Typography>
                  </Box>
                </MenuItem>
                <MenuItem value="pulse">
                  <Box>
                    <Typography variant="body2">Pulse</Typography>
                    <Typography variant="caption" color="text.secondary">
                      Pulsing animation
                    </Typography>
                  </Box>
                </MenuItem>
                <MenuItem value="none">
                  <Box>
                    <Typography variant="body2">None</Typography>
                    <Typography variant="caption" color="text.secondary">
                      No typing indicator
                    </Typography>
                  </Box>
                </MenuItem>
              </Select>
            </FormControl>
          </Grid>
        </Grid>
      </Paper>

      {/* Conversation Start Section */}
      <Paper elevation={0} variant="outlined" sx={{ p: 3, mb: 3 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
          <Box sx={{ width: 4, height: 24, bgcolor: 'primary.main', borderRadius: 1 }} />
          <Typography variant="h6">
            Conversation Start
          </Typography>
        </Box>

        <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
          How a new conversation with this agent opens
        </Typography>

        <Grid container spacing={3}>
          <Grid item xs={12} md={6}>
            <FormControl fullWidth>
              <InputLabel>Start Experience</InputLabel>
              <Select
                value={formData.settings?.start_experience || 'text'}
                onChange={(e) => onChange({
                  settings: {
                    ...formData.settings,
                    start_experience: e.target.value
                  }
                })}
                label="Start Experience"
              >
                <MenuItem value="text">
                  <Box>
                    <Typography variant="body2">Text composer</Typography>
                    <Typography variant="caption" color="text.secondary">
                      Open straight into the message box
                    </Typography>
                  </Box>
                </MenuItem>
                <MenuItem value="launchpad">
                  <Box>
                    <Typography variant="body2">Capability launchpad</Typography>
                    <Typography variant="caption" color="text.secondary">
                      Show big tiles for the agent's modalities first
                    </Typography>
                  </Box>
                </MenuItem>
              </Select>
            </FormControl>
          </Grid>
        </Grid>
      </Paper>

      {/* Avatar Configuration Section */}
      {formData.id ? (
        <AvatarConfigSection
          agentId={formData.id}
          onAvatarCreated={() => {
            // Refresh agent data if needed
            console.log('Avatar created/updated');
          }}
        />
      ) : (
        <Paper elevation={0} variant="outlined" sx={{ p: 3, mb: 3 }}>
          <Alert severity="info">
            Save the agent first to configure avatars.
          </Alert>
        </Paper>
      )}

      {/* Future UI Settings - Placeholder */}
      <Paper elevation={0} variant="outlined" sx={{ p: 3, bgcolor: 'action.hover' }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
          <Box sx={{ width: 4, height: 24, bgcolor: 'secondary.main', borderRadius: 1 }} />
          <Typography variant="h6" color="text.secondary">
            Additional UI Settings (Coming Soon)
          </Typography>
        </Box>
        
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          Future enhancements will include:
        </Typography>

        <Box component="ul" sx={{ pl: 3, color: 'text.secondary' }}>
          <li>
            <Typography variant="body2" color="text.secondary">
              Response style preferences (formal, casual, technical)
            </Typography>
          </li>
          <li>
            <Typography variant="body2" color="text.secondary">
              Custom greeting and farewell messages
            </Typography>
          </li>
          <li>
            <Typography variant="body2" color="text.secondary">
              UI theme and color customization
            </Typography>
          </li>
          <li>
            <Typography variant="body2" color="text.secondary">
              Chat bubble style configuration
            </Typography>
          </li>
          <li>
            <Typography variant="body2" color="text.secondary">
              Default streaming mode
            </Typography>
          </li>
        </Box>
      </Paper>
    </Box>
  );
}

