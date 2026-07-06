import React, { useState } from 'react'
import {
  Avatar,
  Box,
  Card,
  CardContent,
  FormControl,
  FormControlLabel,
  Grid,
  InputLabel,
  MenuItem,
  Paper,
  Radio,
  RadioGroup,
  Select,
  Typography
} from '@mui/material'
import { TypingPlaceholderFactory, type TypingIndicatorStyle } from '../chat/TypingPlaceholderVariants'


interface TypingIndicatorSelectorProps {
  value: TypingIndicatorStyle;
  onChange: (value: TypingIndicatorStyle) => void;
  label?: string;
  showPreview?: boolean;
  agentName?: string;
}

const typingIndicatorOptions = [
  {
    value: 'dots_bubble' as TypingIndicatorStyle,
    label: 'Dots Bubble',
    description: 'Classic bouncing dots animation'
  },
  {
    value: 'pulsing_circle' as TypingIndicatorStyle,
    label: 'Pulsing Circle',
    description: 'Single pulsing circle animation'
  },
  {
    value: 'wave_dots' as TypingIndicatorStyle,
    label: 'Wave Dots',
    description: 'Five dots with wave animation'
  },
  {
    value: 'simple_text' as TypingIndicatorStyle,
    label: 'Simple Text',
    description: 'Plain "typing..." text with pulse'
  },
  {
    value: 'dots_typing' as TypingIndicatorStyle,
    label: 'Dots Typing',
    description: 'Simple dots with opacity animation'
  },
  {
    value: 'pulse' as TypingIndicatorStyle,
    label: 'Pulse',
    description: 'Single pulsing dot (legacy)'
  },
  {
    value: 'none' as TypingIndicatorStyle,
    label: 'None',
    description: 'No typing indicator'
  }
];

export default function TypingIndicatorSelector({
  value,
  onChange,
  label = 'Typing Indicator Style',
  showPreview = true,
  agentName = 'Assistant'
}: TypingIndicatorSelectorProps) {
  return (
    <Box>
      <Typography component="h3" variant="h6" gutterBottom>
        {label}
      </Typography>
      
      {showPreview && (
        <Paper 
          elevation={0}
          variant="outlined"
          sx={{ 
            p: 2, 
            mb: 2, 
            bgcolor: 'background.default'
          }}
        >
          <Typography variant="subtitle2" color="text.secondary" gutterBottom>
            Preview (within message bubble):
          </Typography>
          <Box sx={{ 
            display: 'flex', 
            justifyContent: 'flex-start', 
            mb: 2 
          }}>
            <Avatar sx={{ width: 28, height: 28, mr: 1 }}>
              {(agentName || 'A').substring(0, 1)}
            </Avatar>
            <Paper elevation={0} sx={{
              px: 1.5,
              py: 1,
              borderRadius: 2,
              bgcolor: 'background.paper',
              border: 1,
              borderColor: 'divider'
            }}>
              <TypingPlaceholderFactory style={value} agentName={agentName} />
            </Paper>
          </Box>
        </Paper>
      )}

      <FormControl fullWidth>
        <InputLabel>{label}</InputLabel>
        <Select
          value={value}
          onChange={(e) => onChange(e.target.value as TypingIndicatorStyle)}
          label={label}
        >
          {typingIndicatorOptions.map((option) => (
            <MenuItem key={option.value} value={option.value}>
              <Box>
                <Typography variant="body1">{option.label}</Typography>
                <Typography variant="caption" color="text.secondary">
                  {option.description}
                </Typography>
              </Box>
            </MenuItem>
          ))}
        </Select>
      </FormControl>

      {showPreview && (
        <Box sx={{ mt: 2 }}>
          <Typography variant="subtitle2" color="text.secondary" gutterBottom>
            All Available Styles:
          </Typography>
          <Grid container spacing={1}>
            {typingIndicatorOptions.map((option) => (
              <Grid item xs={6} key={option.value}>
                <Card 
                  elevation={0}
                  variant="outlined" 
                  sx={{ 
                    p: 1, 
                    cursor: 'pointer',
                    bgcolor: value === option.value ? 'primary.light' : 'background.paper',
                    borderColor: value === option.value ? 'primary.main' : 'divider',
                    '&:hover': {
                      bgcolor: value === option.value ? 'primary.light' : 'action.hover'
                    }
                  }}
                  onClick={() => onChange(option.value)}
                >
                  <CardContent sx={{ p: 1, '&:last-child': { pb: 1 } }}>
                    <Typography variant="caption" color="text.secondary">
                      {option.label}
                    </Typography>
                    <Box sx={{ transform: 'scale(0.8)', transformOrigin: 'top left' }}>
                      <Paper elevation={0} sx={{
                        px: 1,
                        py: 0.5,
                        borderRadius: 1,
                        bgcolor: 'background.paper',
                        border: 1,
                        borderColor: 'divider',
                        display: 'inline-block'
                      }}>
                        <TypingPlaceholderFactory style={option.value} agentName="A" />
                      </Paper>
                    </Box>
                  </CardContent>
                </Card>
              </Grid>
            ))}
          </Grid>
        </Box>
      )}
    </Box>
  );
}
