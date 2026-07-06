import React from 'react'
import LockIcon from '@mui/icons-material/Lock'
import { Box, alpha } from '@mui/material'
import { GameChip, GameTooltip } from '../../game'
import type { FieldLockConfig } from './FieldLockingLogic'
/**
 * Locked Field Wrapper
 * 
 * Wraps any field component to add lock visual indicators
 */

interface LockedFieldWrapperProps {
  lockConfig?: FieldLockConfig;
  children: React.ReactNode;
  fieldName: string;
}

export const LockedFieldWrapper: React.FC<LockedFieldWrapperProps> = ({
  lockConfig,
  children,
  fieldName,
}) => {
  const isLocked = lockConfig?.isLocked ?? false;

  if (!isLocked) {
    return <>{children}</>;
  }

  return (
    <Box sx={{ position: 'relative' }}>
      {/* Lock Badge */}
      <Box
        sx={{
          position: 'absolute',
          top: -8,
          right: -8,
          zIndex: 10,
        }}
      >
        <GameTooltip title={lockConfig.reason || 'Locked in system workflow'} arrow>
          <GameChip
            icon={<LockIcon sx={{ fontSize: '0.875rem' }} />}
            label="Locked"
            size="small"
            color="default"
            sx={{
              height: 20,
              fontSize: '0.7rem',
              fontWeight: 600,
              bgcolor: (theme) => alpha(theme.palette.warning.main, 0.1),
              color: 'warning.dark',
              border: 1,
              borderColor: (theme) => alpha(theme.palette.warning.main, 0.3),
              '& .MuiChip-icon': {
                color: 'warning.dark',
              },
            }}
          />
        </GameTooltip>
      </Box>

      {/* Locked Overlay Effect */}
      <Box
        sx={{
          position: 'relative',
          '&::after': {
            content: '""',
            position: 'absolute',
            top: 0,
            left: 0,
            right: 0,
            bottom: 0,
            bgcolor: (theme) => alpha(theme.palette.background.paper, 0.5),
            pointerEvents: 'none',
            borderRadius: 1,
          },
        }}
      >
        {children}
      </Box>
    </Box>
  );
};

