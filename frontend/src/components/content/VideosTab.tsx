import React from 'react'
import VideoIcon from '@mui/icons-material/VideoLibrary'
import { Box, Typography } from '@mui/material'
import { AuthenticatedSectionCard } from '../authenticated'
import { DiscoveryPageHeader } from '../common'


/**
 * VideosTab - Video content management
 *
 * Placeholder for ecosystem video management. Will be expanded to include:
 * - Video uploads
 * - YouTube/Vimeo embeds
 * - Video transcription
 * - Agent-generated video content
 */
export default function VideosTab() {
  return (
    <Box sx={{ p: 3 }}>
      <DiscoveryPageHeader
        title="Video Library"
        description="Manage video content for your ecosystem."
        icon={<VideoIcon />}
      />

      <AuthenticatedSectionCard
        title="Videos"
        description="Video content management coming soon."
      >
        <Box sx={{ p: 4, textAlign: 'center' }}>
          <VideoIcon sx={{ fontSize: 64, color: 'text.secondary', mb: 2 }} />
          <Typography variant="h6" color="text.secondary" gutterBottom>
            Video Management Coming Soon
          </Typography>
          <Typography variant="body2" color="text.secondary">
            This feature will allow you to upload, organize, and manage video content
            including YouTube embeds, transcriptions, and agent-generated videos.
          </Typography>
        </Box>
      </AuthenticatedSectionCard>
    </Box>
  );
}
