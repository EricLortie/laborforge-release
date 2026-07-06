import React from 'react'
import WireframeIcon from '@mui/icons-material/AccountTree'
import Live2DIcon from '@mui/icons-material/AutoAwesome'
import TextIcon from '@mui/icons-material/ChatBubbleOutline'
import VisualizerIcon from '@mui/icons-material/Equalizer'
import AvatarIcon from '@mui/icons-material/Face'
import PodcastIcon from '@mui/icons-material/Podcasts'
import {
  Box,
  ToggleButton,
  ToggleButtonGroup,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { GameTooltip } from '../game'
/**
 * Chat Mode Selector Component
 *
 * Toggle between chat modes:
 * - Text: Traditional text chat
 * - Voice: Voice input with text output
 * - Avatar: Voice with avatar + text
 * - Wireframe: Voice with 3D wireframe face visualization
 * - Visualizer: Voice with audio-reactive visualization
 * - Podcast: Voice with avatar + contextual artifacts sidebar
 * - Live2D: (hidden) Voice with Live2D avatar - requires Cubism 3/4 models
 */

export type ChatMode = 'text' | 'avatar' | 'live2d' | 'wireframe' | 'visualizer' | 'podcast';

interface ChatModeSelectorProps {
  currentMode: ChatMode;
  onModeChange: (mode: ChatMode) => void;
  avatarEnabled?: boolean;
  live2dEnabled?: boolean; // Enable Live2D avatar mode
  wireframeEnabled?: boolean;
  visualizerEnabled?: boolean; // Enable audio visualizer mode
  podcastEnabled?: boolean; // Enable podcast mode with contextual artifacts
  disabled?: boolean;
  size?: 'small' | 'medium' | 'large';
  hideText?: boolean; // Hide text button if controlled elsewhere
}

export default function ChatModeSelector({
  currentMode,
  onModeChange,
  avatarEnabled = false,
  live2dEnabled = false,
  wireframeEnabled = false,
  visualizerEnabled = false,
  podcastEnabled = false,
  disabled = false,
  size = 'medium',
  hideText = false
}: ChatModeSelectorProps) {
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'));

  const handleModeChange = (
    _event: React.MouseEvent<HTMLElement>,
    newMode: ChatMode | null
  ) => {
    if (newMode !== null) {
      onModeChange(newMode);
    }
  };

  const buttonSize = isMobile ? 'small' : size;

  // Determine which buttons to show
  const showText = !hideText;
  const showAvatar = avatarEnabled;
  // Live2D hidden until Cubism 3/4 models available - keep prop for future use
  const showLive2D = false; // live2dEnabled;
  const showWireframe = wireframeEnabled;
  const showVisualizer = visualizerEnabled;
  // Podcast mode is opt-in (e.g., internal chat). Public chat should not show it yet.
  const showPodcast = podcastEnabled;
  const hasVisibleButtons = showText || showAvatar || showWireframe || showVisualizer || showPodcast;

  // If text is hidden and current mode is text, set value to null (no button selected)
  // Otherwise use the current mode
  const effectiveValue = hideText && currentMode === 'text' ? null : currentMode;

  // If no buttons are available, don't render the component
  if (!hasVisibleButtons) {
    return null;
  }

  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
      <ToggleButtonGroup
        value={effectiveValue}
        exclusive
        onChange={handleModeChange}
        disabled={disabled}
        size={buttonSize}
        sx={{
          '& .MuiToggleButton-root': {
            px: isMobile ? 1.5 : 2.5,
            py: isMobile ? 0.5 : 1,
            borderRadius: 1,
            textTransform: 'none',
            fontWeight: 500,
            '&.Mui-selected': {
              bgcolor: 'primary.main',
              color: 'primary.contrastText',
              '&:hover': {
                bgcolor: 'primary.dark',
              },
            },
          },
        }}
      >
        {/* Text Mode - only show if not hidden */}
        {!hideText && (
          <GameTooltip title="Text Chat" placement="bottom">
            <ToggleButton value="text" aria-label="text chat mode">
              <TextIcon sx={{ mr: isMobile ? 0 : 1 }} fontSize="small" />
              {!isMobile && 'Text'}
            </ToggleButton>
          </GameTooltip>
        )}

        {/* Avatar Mode - only show if enabled */}
        {avatarEnabled && (
          <GameTooltip title="Voice Chat with Avatar" placement="bottom">
            <ToggleButton
              value="avatar"
              aria-label="avatar chat mode"
              disabled={disabled}
            >
              <AvatarIcon sx={{ mr: isMobile ? 0 : 1 }} fontSize="small" />
              {!isMobile && 'Avatar'}
            </ToggleButton>
          </GameTooltip>
        )}

        {/* Live2D Mode - hidden until Cubism 3/4 models are available
        {showLive2D && (
          <GameTooltip title="Voice Chat with Live2D Avatar" placement="bottom">
            <ToggleButton
              value="live2d"
              aria-label="live2d chat mode"
              disabled={disabled}
            >
              <Live2DIcon sx={{ mr: isMobile ? 0 : 1 }} fontSize="small" />
              {!isMobile && 'Live2D'}
            </ToggleButton>
          </GameTooltip>
        )}
        */}

        {/* Wireframe Mode - only show if enabled */}
        {wireframeEnabled && (
          <GameTooltip title="Voice Chat with Wireframe Face" placement="bottom">
            <ToggleButton
              value="wireframe"
              aria-label="wireframe chat mode"
              disabled={disabled}
            >
              <WireframeIcon sx={{ mr: isMobile ? 0 : 1 }} fontSize="small" />
              {!isMobile && 'Wireframe'}
            </ToggleButton>
          </GameTooltip>
        )}

        {/* Visualizer Mode - only show if enabled */}
        {showVisualizer && (
          <GameTooltip title="Voice Chat with Audio Visualizer" placement="bottom">
            <ToggleButton
              value="visualizer"
              aria-label="visualizer chat mode"
              disabled={disabled}
            >
              <VisualizerIcon sx={{ mr: isMobile ? 0 : 1 }} fontSize="small" />
              {!isMobile && 'Visualizer'}
            </ToggleButton>
          </GameTooltip>
        )}

        {/* Podcast Mode - opt-in (typically internal chat). */}
        {showPodcast && (
          <GameTooltip title="Podcast Mode: Voice chat with contextual artifacts" placement="bottom">
            <ToggleButton
              value="podcast"
              aria-label="podcast chat mode"
              disabled={disabled}
            >
              <PodcastIcon sx={{ mr: isMobile ? 0 : 1 }} fontSize="small" />
              {!isMobile && 'Podcast'}
            </ToggleButton>
          </GameTooltip>
        )}
      </ToggleButtonGroup>
    </Box>
  );
}

