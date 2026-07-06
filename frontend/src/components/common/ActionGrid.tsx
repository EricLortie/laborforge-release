import React, { cloneElement, isValidElement } from 'react'
import {
  Box,
  Button,
  Grid,
  Typography
} from '@mui/material'

import { GameTooltip } from '../game'
export interface ActionItem {
  key: string;
  label: string;
  onClick?: () => void;
  color?: 'inherit' | 'primary' | 'secondary' | 'success' | 'error' | 'info' | 'warning';
  variant?: 'text' | 'outlined' | 'contained';
  icon?: React.ReactNode;
  disabled?: boolean;
  tooltip?: string;
}

export interface ActionGridProps {
  actions: ActionItem[];
  xsColumns?: 1 | 2 | 3 | 4 | 6 | 12; // per-row at extra-small
  smColumns?: 1 | 2 | 3 | 4 | 6 | 12; // per-row at small
  mdColumns?: 1 | 2 | 3 | 4 | 6 | 12; // per-row at medium
  lgColumns?: 1 | 2 | 3 | 4 | 6 | 12; // per-row at large
  /** Breakpoint at/above which actions collapse into a single row */
  oneRowAt?: 'sm' | 'md' | 'lg' | 'xl';
  spacing?: number | { xs?: number; sm?: number; md?: number; lg?: number; xl?: number };
  buttonSize?: 'small' | 'medium' | 'large';
}

/**
 * ActionGrid renders a grid of full-width buttons suitable for the bottom of cards.
 * Defaults to 2-per-row on small screens and 4-per-row on medium+ screens.
 */
export const ActionGrid: React.FC<ActionGridProps> = ({
  actions,
  xsColumns = 2,
  smColumns = 2,
  mdColumns = 4,
  lgColumns = 4,
  oneRowAt = 'md',
  spacing = { xs: 0.5, sm: 1 },
  buttonSize = 'medium',
}) => {
  const num = Math.max(1, actions.length);
  const order: Record<'sm'|'md'|'lg'|'xl', number> = { sm: 1, md: 2, lg: 3, xl: 4 };
  const oneRowFrom = order[oneRowAt];

  const calcSpan = (cols: number) => Math.max(1, Math.min(12, Math.floor(12 / cols)));
  const xsSpan = calcSpan(xsColumns);
  const smSpan = calcSpan(smColumns);
  const mdSpan = (2 >= oneRowFrom) ? calcSpan(num) : calcSpan(mdColumns);
  const lgSpan = (3 >= oneRowFrom) ? calcSpan(num) : calcSpan(lgColumns);

  return (
    <Grid container spacing={spacing as any}>
      {actions.map((action) => {
        const isDelete = action.color === 'error';
        const sxStyles = {
          m: 0,
          bgcolor: 'transparent',
          color: 'text.primary',
          px: { xs: 1, sm: 1.25 },
          py: { xs: 1, sm: 1 },
          minHeight: { xs: 48, sm: 52 },
          borderRadius: 1,
          textTransform: 'none',
          justifyContent: 'center',
          alignItems: 'center',
          '&:hover': { bgcolor: 'action.hover' },
          '&:focus-visible': { outline: '2px solid', outlineColor: 'primary.main', outlineOffset: 2 },
          '&.Mui-disabled': { opacity: 0.5 },
        } as const;

        const renderIcon = () => {
          const baseSx = { fontSize: { xs: 22, sm: 24, md: 28 }, color: isDelete ? 'error.main' : 'text.secondary' } as any;
          if (!action.icon) return null;
          return isValidElement(action.icon) ? cloneElement(action.icon as any, { sx: { ...baseSx, ...(action as any).icon?.props?.sx } }) : action.icon;
        };

        const btn = (
          <Button
            key={action.key}
            onClick={action.onClick}
            color={'inherit'}
            variant={'text'}
            disabled={action.disabled}
            fullWidth
            size={buttonSize}
            sx={sxStyles}
          >
            <Box display="flex" flexDirection="column" alignItems="center" width="100%">
              <Box display="flex" alignItems="center" justifyContent="center" sx={{ mb: 0.25 }}>
                {renderIcon()}
              </Box>
              <Typography variant="caption" color="text.secondary" sx={{ lineHeight: 1, fontWeight: 500, whiteSpace: 'nowrap' }}>
                {action.label}
              </Typography>
            </Box>
          </Button>
        );

        return (
          <Grid item key={action.key} xs={12} sm={smSpan} md={mdSpan} lg={lgSpan}>
            {action.tooltip ? (
              <GameTooltip title={action.tooltip} placement="top" arrow>
                <span>{btn}</span>
              </GameTooltip>
            ) : (
              btn
            )}
          </Grid>
        );
      })}
    </Grid>
  );
};

export default ActionGrid;

