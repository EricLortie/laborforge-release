import React from 'react'
import { Box, Grid, Typography } from '@mui/material'
import { ModelCard, type ModelCardData } from './ModelCard'


export function ModelCardGrid({
  items,
  emptyMessage,
}: {
  items: ModelCardData[]
  emptyMessage?: string
}) {
  if (!items || items.length === 0) {
    return (
      <Box sx={{ py: 2 }}>
        <Typography variant="body2" color="text.secondary">
          {emptyMessage ?? 'No models found.'}
        </Typography>
      </Box>
    )
  }

  return (
    <Grid container spacing={2}>
      {items.map((item) => (
        <Grid item xs={12} md={6} lg={4} key={item.key}>
          <ModelCard data={item} />
        </Grid>
      ))}
    </Grid>
  )
}































