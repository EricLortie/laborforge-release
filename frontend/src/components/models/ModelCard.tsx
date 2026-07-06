import React from 'react'
import {
  Box,
  Button,
  Card,
  CardActionArea,
  CardActions,
  CardContent,
  Divider,
  Typography
} from '@mui/material'

import { GameChip } from '../game'
export interface ModelCardChip {
  label: string
  color?: 'default' | 'primary' | 'secondary' | 'error' | 'info' | 'success' | 'warning'
  variant?: 'filled' | 'outlined'
}

export interface ModelCardData {
  key: string
  title: string
  subtitle?: string
  badges?: ModelCardChip[]
  capabilities?: string[]
  ioTypes?: {
    input?: string[]
    output?: string[]
  }
  metaText?: string
  onClick?: () => void
  action?: {
    label: string
    onClick: () => void
  }
}

export function ModelCard({ data }: { data: ModelCardData }) {
  const content = (
    <CardContent>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 2 }}>
        <Box sx={{ minWidth: 0 }}>
          <Typography variant="subtitle1" sx={{ fontWeight: 700 }} noWrap>
            {data.title}
          </Typography>
          {data.subtitle && (
            <Typography variant="body2" color="text.secondary" noWrap>
              {data.subtitle}
            </Typography>
          )}
        </Box>
        {data.badges && data.badges.length > 0 && (
          <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
            {data.badges.map((b, idx) => (
              <GameChip
                key={`${data.key}-badge-${idx}`}
                label={b.label}
                size="small"
                color={b.color}
                variant={b.variant ?? 'filled'}
              />
            ))}
          </Box>
        )}
      </Box>

      {(data.capabilities && data.capabilities.length > 0) || data.ioTypes || data.metaText ? <Divider sx={{ my: 1.5 }} /> : null}

      {data.capabilities && data.capabilities.length > 0 && (
        <Box sx={{ mb: 1.25 }}>
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 0.75 }}>
            Capabilities
          </Typography>
          <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>
            {data.capabilities.slice(0, 12).map((c) => (
              <GameChip key={`${data.key}-cap-${c}`} label={c.replace(/_/g, ' ')} size="small" variant="outlined" />
            ))}
            {data.capabilities.length > 12 && <GameChip label={`+${data.capabilities.length - 12}`} size="small" variant="outlined" />}
          </Box>
        </Box>
      )}

      {(data.ioTypes?.input?.length || data.ioTypes?.output?.length) ? (
        <Box sx={{ mb: 1.25 }}>
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 0.5 }}>
            I/O types
          </Typography>
          <Typography variant="body2" sx={{ fontFamily: 'monospace' }}>
            Input: {(data.ioTypes?.input ?? []).join(', ') || '—'} | Output: {(data.ioTypes?.output ?? []).join(', ') || '—'}
          </Typography>
        </Box>
      ) : null}

      {data.metaText ? (
        <Typography variant="caption" color="text.secondary">
          {data.metaText}
        </Typography>
      ) : null}
    </CardContent>
  )

  return (
    <Card variant="outlined" sx={{ height: '100%' }}>
      {data.onClick ? <CardActionArea onClick={data.onClick}>{content}</CardActionArea> : content}
      {data.action ? (
        <CardActions>
          <Button
            size="small"
            variant="outlined"
            onClick={(e) => {
              e.stopPropagation()
              data.action?.onClick()
            }}
          >
            {data.action.label}
          </Button>
        </CardActions>
      ) : null}
    </Card>
  )
}

