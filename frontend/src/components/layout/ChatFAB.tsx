import React from 'react'
import ChatIcon from '@mui/icons-material/Chat'
import {
  Fab,
  Zoom,
  alpha,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { useLocation, useNavigate } from 'react-router-dom'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { useEcosystem } from '../EcosystemProvider'
/**
 * ChatFAB Component
 * 
 * Floating Action Button for mobile devices to quickly access chat
 * Positioned in bottom-right corner, above bottom navigation
 */



export const ChatFAB: React.FC = () => {
  const theme = useTheme();
  const navigate = useNavigate();
  const location = useLocation();
  const { slug } = useEcosystem();
  
  // Only show on mobile
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));
  
  // Hide on chat page (redundant) and on login/public pages
  const isOnChatPage = location.pathname.includes('/chat');
  const isOnPublicPage = location.pathname === '/' || 
                          location.pathname === '/login' || 
                          location.pathname === '/register';
  
  // Don't render if not mobile or on excluded pages
  const shouldShow = isMobile && !isOnChatPage && !isOnPublicPage && slug;

  const handleClick = () => {
    navigateWithIntent(navigate, `/ecosystem/${slug}/chat`);
  };

  return (
    <Zoom in={shouldShow} timeout={300} unmountOnExit>
      <Fab
        color="primary"
        aria-label="chat with agent"
        onClick={handleClick}
        sx={{
          position: 'fixed',
          bottom: 80, // Above bottom navigation (56px) + spacing
          right: 16,
          width: 56,
          height: 56,
          bgcolor: theme.palette.success.main,
          color: theme.palette.success.contrastText,
          boxShadow: `0 4px 16px ${alpha(theme.palette.success.main, 0.5)}`,
          transition: theme.transitions.create(['transform', 'box-shadow'], {
            duration: 200,
          }),
          '&:hover': {
            bgcolor: theme.palette.success.dark,
            transform: 'scale(1.1)',
            boxShadow: `0 6px 24px ${alpha(theme.palette.success.main, 0.7)}`,
          },
          '&:active': {
            transform: 'scale(1.05)',
          },
          // Add a subtle pulse animation
          '@keyframes pulse': {
            '0%': {
              boxShadow: `0 4px 16px ${alpha(theme.palette.success.main, 0.5)}`,
            },
            '50%': {
              boxShadow: `0 4px 20px ${alpha(theme.palette.success.main, 0.7)}`,
            },
            '100%': {
              boxShadow: `0 4px 16px ${alpha(theme.palette.success.main, 0.5)}`,
            },
          },
          animation: 'pulse 2s infinite',
          // Ensure FAB is above bottom nav
          zIndex: theme.zIndex.speedDial,
        }}
      >
        <ChatIcon sx={{ fontSize: 28 }} />
      </Fab>
    </Zoom>
  );
};

export default ChatFAB;

