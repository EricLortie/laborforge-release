import React from 'react'
import {
  Box,
  Button,
  CircularProgress,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'


/**
 * Card button configuration
 */
export interface CardButton {
  label: string;
  icon?: React.ReactNode;
  onClick: (event?: React.MouseEvent<HTMLButtonElement>) => void;
  variant?: 'contained' | 'outlined' | 'text';
  color?: 'primary' | 'secondary' | 'error' | 'warning' | 'info' | 'success';
  disabled?: boolean;
  loading?: boolean;
  startIcon?: React.ReactNode;
  endIcon?: React.ReactNode;
  /** If true, button only shows icon (useful for compact layouts) */
  iconOnly?: boolean;
}

/**
 * CardButtonLayout component props
 */
export interface CardButtonLayoutProps {
  /** Array of button configurations */
  buttons: CardButton[];
  /** Layout orientation (horizontal by default) */
  orientation?: 'horizontal' | 'vertical';
  /** Whether buttons should have equal width (true by default) */
  equalWidth?: boolean;
  /** Spacing between buttons (default: 1 = 8px) */
  spacing?: number;
  /** @deprecated No longer used - all buttons use horizontal icon-beside-text style */
  squareButtons?: boolean;
  /** 
   * Compact mode - renders buttons in a simple horizontal row
   * - true: Always use compact mode (single row)
   * - false: Never use compact mode (use grid layout for 3+ buttons)
   * - 'auto': Automatically choose based on button count and screen size
   *   - 1-2 buttons: compact
   *   - 3+ buttons on mobile: compact
   *   - 3+ buttons on desktop: grid
   */
  compact?: boolean | 'auto';
}

/**
 * Reusable card button layout component
 * 
 * Provides consistent horizontal button layouts for card components.
 * All buttons use icon-beside-text style for readability.
 * 
 * **Compact Mode** (1-2 buttons, or mobile, or compact=true):
 * - Single horizontal row, buttons flex to fill space
 * - Best for 1-2 action buttons
 * 
 * **Grid Mode** (3+ buttons on desktop):
 * - 3 buttons: 3 columns
 * - 4 buttons: 2×2 grid  
 * - 5 buttons: 2×2 grid + 1 spanning bottom button
 * - 6 buttons: 3×2 grid
 * - 7+ buttons: 3 columns, auto-rows
 * 
 * All buttons are 40px height with clean horizontal styling.
 * 
 * @example
 * ```tsx
 * // Auto-compact: will use compact for 1-2 buttons
 * <CardButtonLayout
 *   compact="auto"
 *   buttons={[
 *     { label: 'View', icon: <ViewIcon />, onClick: handleView },
 *     { label: 'Edit', icon: <EditIcon />, onClick: handleEdit }
 *   ]}
 * />
 * 
 * // Force grid mode for 4 buttons
 * <CardButtonLayout
 *   compact={false}
 *   buttons={[
 *     { label: 'View Chunks', icon: <ArticleIcon />, onClick: handleChunks },
 *     { label: 'View', icon: <ViewIcon />, onClick: handleView },
 *     { label: 'Del Vector', icon: <DeleteIcon />, onClick: handleDelete, color: 'error' },
 *     { label: 'Del All', icon: <DeleteIcon />, onClick: handleDeleteAll, color: 'error' }
 *   ]}
 * />
 * ```
 */
export function CardButtonLayout({ 
  buttons, 
  orientation = 'horizontal',
  equalWidth = true,
  spacing = 1,
  squareButtons = false,
  compact = 'auto'
}: CardButtonLayoutProps) {
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'));
  const isTablet = useMediaQuery(theme.breakpoints.down('md'));
  
  // Determine if we should use compact mode
  const shouldUseCompact = (): boolean => {
    if (compact === true) return true;
    if (compact === false) return false;
    
    // Auto mode logic
    const buttonCount = buttons.length;
    
    // 1-2 buttons: always compact
    if (buttonCount <= 2) return true;
    
    // On mobile: always compact (horizontal scroll is bad for grids)
    if (isMobile) return true;
    
    // On tablet with 3 buttons: compact
    if (isTablet && buttonCount === 3) return true;
    
    // Otherwise: use grid/square layout
    return false;
  };
  
  const useCompactLayout = shouldUseCompact();

  // Calculate grid layout based on button count (for non-compact mode)
  const getGridLayout = () => {
    const count = buttons.length;
    
    if (count === 1) return { columns: 1, rows: 1 };
    if (count === 2) return { columns: 2, rows: 1 };
    if (count === 3) return { columns: 3, rows: 1 };
    if (count === 4) return { columns: 2, rows: 2 };
    if (count === 5) return { columns: 2, rows: 3 }; // 2+2+1
    if (count === 6) return { columns: 3, rows: 2 };
    
    // For 7+, use 3 columns
    return { 
      columns: 3, 
      rows: Math.ceil(count / 3) 
    };
  };

  // ============================================
  // COMPACT LAYOUT - Simple horizontal row
  // ============================================
  if (useCompactLayout) {
    return (
      <Box
        sx={{
          display: 'flex',
          gap: spacing,
          width: '100%',
          flexWrap: 'nowrap'
        }}
      >
        {buttons.map((button, index) => (
          <Button
            key={index}
            variant={button.variant || 'contained'}
            color={button.color || 'primary'}
            onClick={button.onClick}
            disabled={button.disabled || button.loading}
            startIcon={
              button.loading 
                ? <CircularProgress size={16} color="inherit" /> 
                : (!button.iconOnly ? (button.startIcon || button.icon) : undefined)
            }
            endIcon={button.endIcon}
            sx={{
              flex: button.iconOnly ? '0 0 auto' : 1,
              minWidth: button.iconOnly ? 40 : 'auto',
              px: button.iconOnly ? 1 : 2,
              py: 0.75,
              textTransform: 'none',
              fontWeight: 500,
              fontSize: '0.8rem',
              whiteSpace: 'nowrap',
              '& .MuiButton-startIcon': {
                marginRight: button.iconOnly ? 0 : 0.5,
                '& svg': { fontSize: 18 }
              }
            }}
          >
            {button.iconOnly ? button.icon : button.label}
          </Button>
        ))}
      </Box>
    );
  }

  // ============================================
  // VERTICAL LAYOUT - Single column stack
  // ============================================
  if (orientation === 'vertical') {
    return (
      <Box
        sx={{
          display: 'flex',
          flexDirection: 'column',
          gap: spacing,
          width: '100%'
        }}
      >
        {buttons.map((button, index) => (
          <Button
            key={index}
            variant={button.variant || 'contained'}
            color={button.color || 'primary'}
            onClick={button.onClick}
            disabled={button.disabled || button.loading}
            startIcon={
              button.loading 
                ? <CircularProgress size={16} color="inherit" /> 
                : (button.startIcon || button.icon)
            }
            endIcon={button.endIcon}
            fullWidth={equalWidth}
            sx={{
              minHeight: 40,
              py: 0.75,
              px: 1.5,
              textTransform: 'none',
              fontWeight: 500,
              fontSize: '0.8rem',
              '& .MuiButton-startIcon': {
                marginRight: 0.5,
                '& svg': { fontSize: 18 }
              }
            }}
          >
            {button.label}
          </Button>
        ))}
      </Box>
    );
  }

  // ============================================
  // GRID LAYOUT - For 3+ buttons on larger screens
  // Uses horizontal icon-beside-text buttons in a grid
  // ============================================
  const { columns } = getGridLayout();

  return (
    <Box
      sx={{
        display: 'grid',
        gridTemplateColumns: `repeat(${columns}, 1fr)`,
        gap: spacing,
        width: '100%'
      }}
    >
      {buttons.map((button, index) => {
        // 5 buttons: last button spans 2 columns
        const isLastOfFive = buttons.length === 5 && index === 4;
        
        return (
          <Button
            key={index}
            variant={button.variant || 'contained'}
            color={button.color || 'primary'}
            onClick={button.onClick}
            disabled={button.disabled || button.loading}
            startIcon={
              button.loading 
                ? <CircularProgress size={16} color="inherit" /> 
                : (button.startIcon || button.icon)
            }
            endIcon={button.endIcon}
            fullWidth={equalWidth}
            sx={{
              gridColumn: isLastOfFive ? 'span 2' : 'span 1',
              // Clean horizontal button style
              minHeight: 40,
              py: 0.75,
              px: 1.5,
              textTransform: 'none',
              fontWeight: 500,
              fontSize: '0.8rem',
              whiteSpace: 'nowrap',
              justifyContent: 'center',
              '& .MuiButton-startIcon': {
                marginRight: 0.5,
                '& svg': { fontSize: 18 }
              }
            }}
          >
            {button.label}
          </Button>
        );
      })}
    </Box>
  );
}

export default CardButtonLayout;
