import React from 'react'
import NodesIcon from '@mui/icons-material/AccountTree'
import PrivateIcon from '@mui/icons-material/Lock'
import UseIcon from '@mui/icons-material/PlayArrow'
import PublicIcon from '@mui/icons-material/Public'
import PreviewIcon from '@mui/icons-material/Visibility'
import {
  Box,
  Card,
  CardActions,
  CardContent,
  IconButton,
  Typography,
  alpha
} from '@mui/material'
import type { TemplateListItem } from '../../../types/workflows'
import { GameChip, GameTooltip } from '../../game'
/**
 * Template Card Component
 *
 * Displays a workflow template with preview information and action buttons.
 */

// Category colors matching backend
const CATEGORY_COLORS: Record<string, string> = {
  automation: '#9c27b0',
  analysis: '#2196f3',
  content: '#4caf50',
  integration: '#ff9800',
  monitoring: '#f44336',
  communication: '#00bcd4',
  data: '#795548',
  system: '#607d8b',
};

interface TemplateCardProps {
  template: TemplateListItem;
  onUse: (template: TemplateListItem) => void;
  onPreview?: (template: TemplateListItem) => void;
}

export function TemplateCard({ template, onUse, onPreview }: TemplateCardProps) {
  const categoryColor = CATEGORY_COLORS[template.template_category || 'system'] || '#607d8b';

  return (
    <Card
      sx={{
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
        borderLeft: `4px solid ${categoryColor}`,
        transition: 'all 0.2s ease',
        '&:hover': {
          transform: 'translateY(-2px)',
          boxShadow: (theme) => `0 8px 24px ${alpha(categoryColor, 0.25)}`,
        },
      }}
    >
      <CardContent sx={{ flexGrow: 1, pb: 1 }}>
        {/* Header */}
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', mb: 1 }}>
          <Typography variant="h6" component="h3" noWrap sx={{ fontWeight: 600, flex: 1 }}>
            {template.name}
          </Typography>
          <GameTooltip title={template.is_public ? 'Public template' : 'Private template'}>
            {template.is_public ? (
              <PublicIcon fontSize="small" color="action" />
            ) : (
              <PrivateIcon fontSize="small" color="action" />
            )}
          </GameTooltip>
        </Box>

        {/* Category & Node count chips */}
        <Box sx={{ display: 'flex', gap: 0.5, mb: 1.5, flexWrap: 'wrap' }}>
          {template.template_category && (
            <GameChip
              label={template.template_category}
              size="small"
              sx={{
                bgcolor: alpha(categoryColor, 0.15),
                color: categoryColor,
                fontWeight: 500,
                textTransform: 'capitalize',
              }}
            />
          )}
          <GameChip
            icon={<NodesIcon sx={{ fontSize: 14 }} />}
            label={`${template.node_count} nodes`}
            size="small"
            variant="outlined"
          />
          {template.is_own && (
            <GameChip label="Your template" size="small" color="primary" variant="outlined" />
          )}
        </Box>

        {/* Description */}
        <Typography
          variant="body2"
          color="text.secondary"
          sx={{
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            display: '-webkit-box',
            WebkitLineClamp: 3,
            WebkitBoxOrient: 'vertical',
            minHeight: '3.6em',
          }}
        >
          {template.template_description || template.description || 'No description available'}
        </Typography>
      </CardContent>

      <CardActions sx={{ justifyContent: 'flex-end', pt: 0 }}>
        {onPreview && (
          <GameTooltip title="Preview template">
            <IconButton size="small" onClick={() => onPreview(template)}>
              <PreviewIcon fontSize="small" />
            </IconButton>
          </GameTooltip>
        )}
        <GameTooltip title="Use this template">
          <IconButton
            size="small"
            color="primary"
            onClick={() => onUse(template)}
            sx={{
              bgcolor: alpha(categoryColor, 0.1),
              '&:hover': { bgcolor: alpha(categoryColor, 0.2) },
            }}
          >
            <UseIcon fontSize="small" />
          </IconButton>
        </GameTooltip>
      </CardActions>
    </Card>
  );
}

export default TemplateCard;
