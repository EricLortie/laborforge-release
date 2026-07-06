import React from 'react'
import AudioIcon from '@mui/icons-material/AudioFile'
import { Box, Typography } from '@mui/material'
import { AuthenticatedSectionCard } from '../authenticated'
import { DiscoveryPageHeader } from '../common'


/**
 * AudioTab - Audio content management
 *
 * Placeholder for ecosystem audio management. Will be expanded to include:
 * - Audio file uploads
 * - Podcast management
 * - Voice recordings
 * - Agent-generated audio (TTS)
 * - Transcription services
 */
export default function AudioTab() {
  return (
    <Box sx={{ p: 3 }}>
      <DiscoveryPageHeader
        title="Audio Library"
        description="Manage audio content for your ecosystem."
        icon={<AudioIcon />}
      />

      <AuthenticatedSectionCard
        title="Audio"
        description="Audio content management coming soon."
      >
        <Box sx={{ p: 4, textAlign: 'center' }}>
          <AudioIcon sx={{ fontSize: 64, color: 'text.secondary', mb: 2 }} />
          <Typography variant="h6" color="text.secondary" gutterBottom>
            Audio Management Coming Soon
          </Typography>
          <Typography variant="body2" color="text.secondary">
            This feature will allow you to upload, organize, and manage audio content
            including podcasts, voice recordings, and agent-generated speech.
          </Typography>
        </Box>
      </AuthenticatedSectionCard>
    </Box>
  );
}
