import React from 'react'
import CloseIcon from '@mui/icons-material/Close'
import DownloadIcon from '@mui/icons-material/Download'
import ZoomInIcon from '@mui/icons-material/ZoomIn'
import {
  Box,
  DialogContent,
  DialogTitle,
  IconButton,
  Typography,
  Zoom
} from '@mui/material'
import { GameDialog } from '../game'
import { ResponsiveImage } from './ResponsiveImage'


interface ImageModalProps {
  open: boolean;
  onClose: () => void;
  imageUrl: string;
  title?: string;
  alt?: string;
}

/**
 * Reusable modal component for displaying images in full size.
 * 
 * Features:
 * - Click outside or press ESC to close
 * - Download button
 * - Smooth zoom animation
 * - Responsive sizing
 * 
 * Usage:
 * ```tsx
 * const [modalOpen, setModalOpen] = useState(false);
 * <img src={imageUrl} onClick={() => setModalOpen(true)} style={{ cursor: 'pointer' }} />
 * <ImageModal
 *   open={modalOpen}
 *   onClose={() => setModalOpen(false)}
 *   imageUrl={imageUrl}
 *   title="My Image"
 * />
 * ```
 */
export default function ImageModal({ open, onClose, imageUrl, title, alt }: ImageModalProps) {
  const handleDownload = () => {
    // Create a temporary link and trigger download
    const link = document.createElement('a');
    link.href = imageUrl;
    link.download = title || 'image';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  return (
    <GameDialog compat
      open={open}
      onClose={onClose}
      maxWidth="lg"
      fullWidth
      TransitionComponent={Zoom}
      PaperProps={{
        sx: {
          bgcolor: 'rgba(0, 0, 0, 0.9)',
          backgroundImage: 'none',
        }
      }}
    >
      {title && (
        <DialogTitle sx={{ color: 'white', pb: 1 }}>
          <Box display="flex" justifyContent="space-between" alignItems="center">
            <Typography variant="h6">{title}</Typography>
            <Box>
              <IconButton
                onClick={handleDownload}
                sx={{ color: 'white', mr: 1 }}
                aria-label="Download image"
              >
                <DownloadIcon />
              </IconButton>
              <IconButton
                onClick={onClose}
                sx={{ color: 'white' }}
                aria-label="Close modal"
              >
                <CloseIcon />
              </IconButton>
            </Box>
          </Box>
        </DialogTitle>
      )}
      
      <DialogContent
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          p: 3,
          position: 'relative'
        }}
      >
        {/* Close button if no title */}
        {!title && (
          <IconButton
            onClick={onClose}
            sx={{
              position: 'absolute',
              top: 8,
              right: 8,
              color: 'white',
              bgcolor: 'rgba(0, 0, 0, 0.5)',
              '&:hover': {
                bgcolor: 'rgba(0, 0, 0, 0.7)'
              }
            }}
            aria-label="Close modal"
          >
            <CloseIcon />
          </IconButton>
        )}
        
        <ResponsiveImage
          src={imageUrl}
          alt={alt || title || 'Image'}
          defaultSize="full"
          srcSetSizes={['medium', 'large', 'xl']}
          sizes="95vw"
          boxProps={{
            sx: {
              maxWidth: '100%',
              maxHeight: '80vh',
              objectFit: 'contain',
              borderRadius: 1,
              cursor: 'zoom-out',
            },
            onClick: onClose as any,
          }}
        />
      </DialogContent>
    </GameDialog>
  );
}

