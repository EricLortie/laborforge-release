import React from 'react'
import {
  Box,
  Card,
  CardContent,
  IconButton,
  Typography
} from '@mui/material'
import { CardHeader, CardSection } from '../card'
import { GameChip, GameTooltip } from '../game'
import { keyboardClickable } from '../../utils/a11y'

interface InfoCardProps {
  title: string;
  subtitle?: string;
  icon?: React.ReactNode;
  actions?: React.ReactNode;
  children?: React.ReactNode;
  height?: string | number;
  onClick?: () => void;
  variant?: 'elevation' | 'outlined';
  badges?: Array<{
    label: string;
    color?: 'primary' | 'secondary' | 'success' | 'warning' | 'error' | 'info' | 'default';
    variant?: 'filled' | 'outlined';
  }>;
  sx?: any;
}

/**
 * Reusable info card component with consistent styling
 * Used across the app for displaying information in card format
 * 
 * Updated to use CardHeader and CardSection from the card component library
 * for consistency with the POS system aesthetic.
 */
export const InfoCard: React.FC<InfoCardProps> = ({ 
  title, 
  subtitle, 
  icon, 
  actions, 
  children, 
  height = '100%',
  onClick,
  variant = 'elevation',
  badges = [],
  sx = {}
}) => (
  <Card 
    sx={{ 
      height, 
      display: 'flex', 
      flexDirection: 'column',
      cursor: onClick ? 'pointer' : 'default',
      transition: 'all 0.2s ease-in-out',
      '&:hover': onClick ? {
        transform: 'translateY(-2px)',
        boxShadow: 3
      } : {},
      ...sx
    }}
    variant={variant}
    onClick={onClick}
    {...(onClick ? keyboardClickable(onClick) : {})}
    aria-label={onClick ? title : undefined}
  >
    <CardContent sx={{ flexGrow: 1, pb: 1 }}>
      {/* Header with optional badges */}
      {(icon || badges.length > 0 || actions) && (
        <CardHeader
          leadingIcon={icon}
          leftBadges={badges}
          rightBadges={actions ? [] : undefined}
        />
      )}
      
      {/* Custom actions (legacy support) */}
      {actions && !badges.length && !icon && (
        <Box display="flex" justifyContent="flex-end" mb={1}>
          <Box display="flex" gap={0.5}>
            {actions}
          </Box>
        </Box>
      )}
      
      {/* Title */}
      <Typography variant="h6" component="h3" noWrap gutterBottom>
        {title}
      </Typography>
      
      {/* Subtitle */}
      {subtitle && (
        <Typography variant="body2" color="text.secondary" noWrap mb={1}>
          {subtitle}
        </Typography>
      )}
      
      {/* Content */}
      <CardSection>
        {children}
      </CardSection>
    </CardContent>
  </Card>
);

/**
 * Info card specifically for displaying metrics/statistics
 * Optimized for dashboard and analytics views
 */
export const MetricCard: React.FC<InfoCardProps & {
  value: string | number;
  trend?: 'up' | 'down' | 'stable';
  trendValue?: number;
  color?: 'primary' | 'secondary' | 'success' | 'warning' | 'error' | 'info';
}> = ({ 
  title, 
  value, 
  subtitle, 
  icon, 
  trend, 
  trendValue,
  color = 'primary',
  ...props 
}) => {
  // Create badges for trend if provided
  const trendBadges = trend ? [{
    label: trend === 'up' ? '↗' : trend === 'down' ? '↘' : '→',
    color: (trend === 'up' ? 'success' : trend === 'down' ? 'error' : 'default') as const,
    variant: 'outlined' as const
  }] : [];

  return (
    <InfoCard
      title={title}
      subtitle={subtitle}
      icon={icon}
      badges={trendBadges}
      {...props}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <Typography variant="h4" color={`${color}.main`}>
          {value}
        </Typography>
        {trendValue !== undefined && (
          <Typography variant="caption" color="text.secondary">
            {trendValue > 0 ? '+' : ''}{trendValue}%
          </Typography>
        )}
      </Box>
    </InfoCard>
  );
}; 