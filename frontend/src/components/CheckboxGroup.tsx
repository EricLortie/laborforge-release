import React from 'react'
import {
  Box,
  Checkbox,
  FormControl,
  FormControlLabel,
  FormGroup,
  FormLabel,
  Typography
} from '@mui/material'
// frontend/src/components/CheckboxGroup.tsx


export interface Option<K extends string> {
  key: K
  label: string
}

export interface CheckboxGroupProps<K extends string> {
  title: string
  categories: Array<{ label: string; options: Option<K>[] }>
  selected: K[]
  onToggle: (key: K) => void
}

export function CheckboxGroup<K extends string>({
  title,
  categories,
  selected,
  onToggle
}: CheckboxGroupProps<K>) {
  return (
    <FormControl component="fieldset" sx={{ my: 2, width: '100%' }}>
      <FormLabel component="legend">{title}</FormLabel>
      {categories.map((cat) => (
        <Box key={cat.label} sx={{ mt: 1 }}>
          <Typography variant="subtitle2" sx={{ mb: 1 }}>
            {cat.label}
          </Typography>
          <FormGroup row sx={{ flexWrap: 'wrap', gap: 1 }}>
            {cat.options.map((opt) => (
              <FormControlLabel
                key={opt.key}
                control={
                  <Checkbox
                    checked={selected.includes(opt.key)}
                    onChange={() => onToggle(opt.key)}
                  />
                }
                label={opt.label}
              />
            ))}
          </FormGroup>
        </Box>
      ))}
    </FormControl>
  )
}
