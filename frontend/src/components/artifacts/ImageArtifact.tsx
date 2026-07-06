import React, { useState } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import ZoomInIcon from '@mui/icons-material/ZoomIn'
import {
  Backdrop,
  Box,
  Card,
  CardContent,
  IconButton,
  Modal,
  Stack,
  Typography,
  useTheme
} from '@mui/material'
import { isImageArtifact } from '../../types/artifacts'
import type { Artifact, ImageArtifact as ImageArtifactType } from '../../types/artifacts'
import { ResponsiveImage } from '../common/ResponsiveImage'
/**
 * Image Artifact Component
 *
 * Renders an image artifact (display_type="image") as a clickable preview with
 * a full-size modal view. This complements markdown image rendering and makes
 * structured image artifacts first-class in chat.
 */



interface ImageArtifactProps {
  artifact: Artifact
}

export const ImageArtifact: React.FC<ImageArtifactProps> = ({ artifact }) => {
  const theme = useTheme()
  const [open, setOpen] = useState(false)

  if (!isImageArtifact(artifact)) return null

  const img = artifact as ImageArtifactType
  const imageUrl = img.data?.image_url
  const altText = img.data?.alt_text || img.title || 'Generated image'
  const caption = img.data?.caption

  if (!imageUrl) {
    return (
      <Card sx={{ borderRadius: 2 }}>
        <CardContent>
          <Typography variant="subtitle2">{img.title || 'Image'}</Typography>
          <Typography variant="body2" color="text.secondary">
            Image URL missing from artifact data.
          </Typography>
        </CardContent>
      </Card>
    )
  }

  return (
    <>
      <Card sx={{ borderRadius: 2 }}>
        <CardContent sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
          {(img.title || img.description) && (
            <Box>
              {img.title && (
                <Typography variant="subtitle2" sx={{ fontWeight: 600 }}>
                  {img.title}
                </Typography>
              )}
              {img.description && (
                <Typography variant="body2" color="text.secondary">
                  {img.description}
                </Typography>
              )}
            </Box>
          )}

          <Box
            onClick={() => setOpen(true)}
            sx={{
              display: 'inline-block',
              position: 'relative',
              cursor: 'pointer',
              maxWidth: '520px',
              borderRadius: 2,
              overflow: 'hidden',
              border: `1px solid ${theme.palette.divider}`,
              transition: 'transform 0.2s, box-shadow 0.2s',
              '&:hover': {
                transform: 'scale(1.01)',
                boxShadow: theme.shadows[4],
                '& .zoom-indicator': { opacity: 1 }
              }
            }}
          >
            <ResponsiveImage
              src={imageUrl}
              alt={altText}
              defaultSize="medium"
              srcSetSizes={['small', 'medium', 'large', 'xl']}
              sizes="520px"
              boxProps={{
                sx: {
                  display: 'block',
                  width: '100%',
                  height: 'auto',
                },
              }}
              onError={(e: any) => {
                e.currentTarget.style.display = 'none'
              }}
            />

            <Stack
              className="zoom-indicator"
              direction="row"
              spacing={0.75}
              alignItems="center"
              sx={{
                position: 'absolute',
                bottom: 8,
                right: 8,
                bgcolor: 'rgba(0, 0, 0, 0.6)',
                color: 'white',
                borderRadius: 1,
                px: 1,
                py: 0.5,
                fontSize: '0.75rem',
                opacity: 0,
                transition: 'opacity 0.2s'
              }}
            >
              <ZoomInIcon sx={{ fontSize: 16 }} />
              <Box component="span">Click to expand</Box>
            </Stack>
          </Box>

          {(caption || altText) && (
            <Typography variant="caption" color="text.secondary">
              {caption || altText}
            </Typography>
          )}
        </CardContent>
      </Card>

      <Modal
        open={open}
        onClose={() => setOpen(false)}
        closeAfterTransition
        slots={{ backdrop: Backdrop }}
        slotProps={{ backdrop: { sx: { backgroundColor: 'rgba(0, 0, 0, 0.9)' } } }}
      >
        <Box
          sx={{
            position: 'absolute',
            top: '50%',
            left: '50%',
            transform: 'translate(-50%, -50%)',
            maxWidth: '95vw',
            maxHeight: '95vh',
            outline: 'none'
          }}
        >
          <IconButton
            onClick={() => setOpen(false)}
            sx={{
              position: 'absolute',
              top: -48,
              right: 0,
              color: 'white',
              bgcolor: 'rgba(255, 255, 255, 0.1)',
              '&:hover': { bgcolor: 'rgba(255, 255, 255, 0.2)' }
            }}
          >
            <CloseIcon />
          </IconButton>

          <ResponsiveImage
            src={imageUrl}
            alt={altText}
            defaultSize="full"
            srcSetSizes={['medium', 'large', 'xl']}
            sizes="95vw"
            boxProps={{
              onClick: () => setOpen(false),
              sx: {
                maxWidth: '95vw',
                maxHeight: '90vh',
                objectFit: 'contain',
                borderRadius: 1,
                cursor: 'pointer',
              },
            }}
            onError={(e: any) => {
              e.currentTarget.style.display = 'none'
            }}
          />

          {caption && (
            <Typography
              variant="caption"
              sx={{
                display: 'block',
                textAlign: 'center',
                color: 'rgba(255, 255, 255, 0.7)',
                mt: 1,
                maxWidth: '80vw',
                mx: 'auto'
              }}
            >
              {caption}
            </Typography>
          )}
        </Box>
      </Modal>
    </>
  )
}

export default ImageArtifact



