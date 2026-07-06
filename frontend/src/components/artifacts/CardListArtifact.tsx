import React from 'react'
import {
  Box,
  Button,
  Card,
  CardActions,
  CardContent,
  Grid,
  Paper,
  Typography
} from '@mui/material'
import { Artifact } from '../../types/artifacts'
import { ResponsiveImage } from '../common/ResponsiveImage'
import { GameChip } from '../game'
/**
 * Card List Artifact Component
 * 
 * Renders a grid or list of cards with optional actions.
 * Follows Material-UI Card patterns used in LaborForge.
 */

interface CardListArtifactProps {
  artifact: Artifact
}

export const CardListArtifact: React.FC<CardListArtifactProps> = ({ artifact }) => {
  const { title, description, data } = artifact
  const { cards, layout = 'grid', columns = 3 } = data

  return (
    <Paper elevation={2} sx={{ mt: 2, overflow: 'hidden' }}>
      {/* Header */}
      <Box sx={{ p: 2, pb: 1 }}>
        <Typography variant="h6" component="div">
          {title}
        </Typography>
        {description && (
          <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
            {description}
          </Typography>
        )}
      </Box>

      {/* Cards */}
      <Box sx={{ p: 2 }}>
        {layout === 'grid' ? (
          <Grid container spacing={2}>
            {cards.map((card: any, index: number) => (
              <Grid item xs={12} sm={12 / Math.min(columns, 3)} md={12 / columns} key={index}>
                <CardItem card={card} />
              </Grid>
            ))}
          </Grid>
        ) : (
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
            {cards.map((card: any, index: number) => (
              <CardItem key={index} card={card} />
            ))}
          </Box>
        )}
      </Box>

      {/* Footer */}
      <Box sx={{ p: 1, px: 2, borderTop: 1, borderColor: 'divider' }}>
        <Typography variant="caption" color="text.secondary">
          {cards.length} {cards.length === 1 ? 'card' : 'cards'}
        </Typography>
      </Box>
    </Paper>
  )
}

const CardItem: React.FC<{ card: any }> = ({ card }) => {
  return (
    <Card variant="outlined">
      {card.image && (
        <Box sx={{ height: 140, position: 'relative', bgcolor: 'grey.100' }}>
          <ResponsiveImage
            src={card.image}
            alt={card.title}
            defaultSize="small"
            srcSetSizes={['small', 'medium', 'large', 'xl']}
            sizes="(max-width: 600px) 100vw, 360px"
            boxProps={{
              sx: { width: '100%', height: '100%', objectFit: 'cover', display: 'block' },
            }}
            onError={(e: any) => {
              e.currentTarget.style.display = 'none'
            }}
          />
        </Box>
      )}
      <CardContent>
        <Typography variant="h6" component="div" gutterBottom>
          {card.title}
        </Typography>
        {card.subtitle && (
          <Typography variant="body2" color="text.secondary" gutterBottom>
            {card.subtitle}
          </Typography>
        )}
        <Typography variant="body2">
          {card.content}
        </Typography>
        {card.metadata && Object.keys(card.metadata).length > 0 && (
          <Box sx={{ mt: 1, display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>
            {Object.entries(card.metadata).map(([key, value]) => (
              <GameChip key={key} label={`${key}: ${value}`} size="small" variant="outlined" />
            ))}
          </Box>
        )}
      </CardContent>
      {card.actions && card.actions.length > 0 && (
        <CardActions>
          {card.actions.map((action: any, index: number) => (
            <Button key={index} size="small">
              {action.label}
            </Button>
          ))}
        </CardActions>
      )}
    </Card>
  )
}

export default CardListArtifact

