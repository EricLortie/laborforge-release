import React, { useMemo, useState } from 'react'
import PaletteIcon from '@mui/icons-material/Palette'
import ShieldIcon from '@mui/icons-material/Shield'
import { Box, Container, Grid, MenuItem, Select, Typography } from '@mui/material'
import { GameBadge, GameButton, GameCard, GameChip, GameSearchFilterPanel, GameTextField } from '../components/game'
import { useGameThemePreset } from '../components/game/theme'
import { getContrastRatio } from '../components/game/theme'

const TEXT_TARGETS = [
  { key: '--game-text-primary', label: 'Primary text', min: 7 },
  { key: '--game-text-secondary', label: 'Secondary text', min: 4.5 },
  { key: '--game-text-muted', label: 'Muted text', min: 3 },
] as const

function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim()
}

function scoreColor(value: number, target: number): { label: string; color: 'success' | 'warning' | 'error' } {
  if (value >= target) return { label: 'Pass', color: 'success' }
  if (value >= target - 1) return { label: 'Near', color: 'warning' }
  return { label: 'Fail', color: 'error' }
}

export function ThemeQAPage() {
  const { currentPresetName, presetNames, setPreset } = useGameThemePreset()
  const [search, setSearch] = useState('')

  const checks = useMemo(() => {
    const background = cssVar('--game-surface-medium') || '#1a1b26'
    return TEXT_TARGETS.map((target) => {
      const value = cssVar(target.key) || '#ffffff'
      const ratio = getContrastRatio(value, background)
      const verdict = scoreColor(ratio, target.min)
      return { ...target, value, background, ratio, verdict }
    })
  }, [currentPresetName])

  return (
    <Container maxWidth="xl" sx={{ py: 3 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 3, gap: 2, flexWrap: 'wrap' }}>
        <Box>
          <Typography variant="h4" sx={{ fontFamily: 'var(--game-font-heading)', mb: 0.5 }}>
            Theme QA Lab
          </Typography>
          <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
            Internal theme diagnostics for token contrast, semantic lanes, and component rendering.
          </Typography>
        </Box>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <PaletteIcon sx={{ color: 'var(--game-primary)' }} />
          <Select
            size="small"
            value={currentPresetName}
            onChange={(e) => setPreset(String(e.target.value))}
            sx={{ minWidth: 220 }}
          >
            {presetNames.map((name) => (
              <MenuItem key={name} value={name}>
                {name}
              </MenuItem>
            ))}
          </Select>
        </Box>
      </Box>

      <Grid container spacing={3}>
        <Grid item xs={12} md={7}>
          <GameCard size="md" cornerAccents>
            <Typography variant="h6" sx={{ mb: 2 }}>Token Swatches</Typography>
            <Grid container spacing={1.5}>
              {[
                '--game-primary',
                '--game-secondary',
                '--game-success',
                '--game-warning',
                '--game-error',
                '--game-info',
                '--game-semantic-role',
                '--game-semantic-status',
                '--game-semantic-category',
              ].map((key) => (
                <Grid item xs={12} sm={6} md={4} key={key}>
                  <Box sx={{ p: 1.25, border: '1px solid var(--game-border-subtle)', borderRadius: 'var(--game-radius-sm)' }}>
                    <Box sx={{ height: 28, borderRadius: 1, mb: 1, bgcolor: key }} />
                    <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)', display: 'block' }}>
                      {key}
                    </Typography>
                    <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', fontFamily: 'monospace' }}>
                      {cssVar(key)}
                    </Typography>
                  </Box>
                </Grid>
              ))}
            </Grid>
          </GameCard>
        </Grid>

        <Grid item xs={12} md={5}>
          <GameCard size="md" cornerAccents>
            <Typography variant="h6" sx={{ mb: 2 }}>Contrast Checks</Typography>
            {checks.map((check) => (
              <Box key={check.key} sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', py: 0.75 }}>
                <Box>
                  <Typography variant="body2">{check.label}</Typography>
                  <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', fontFamily: 'monospace' }}>
                    ratio {check.ratio.toFixed(2)} / target {check.min}
                  </Typography>
                </Box>
                <GameChip
                  size="small"
                  icon={<ShieldIcon sx={{ fontSize: 14 }} />}
                  label={check.verdict.label}
                  color={check.verdict.color}
                  variant="outlined"
                />
              </Box>
            ))}
          </GameCard>
        </Grid>

        <Grid item xs={12}>
          <GameCard size="md" cornerAccents>
            <Typography variant="h6" sx={{ mb: 2 }}>Component Preview Matrix</Typography>
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, mb: 2 }}>
              <GameBadge variant="soft" severity="primary">Role</GameBadge>
              <GameBadge variant="soft" severity="success">Status</GameBadge>
              <GameBadge variant="soft" severity="warning">Category</GameBadge>
              <GameBadge variant="glow" severity="error">Alert</GameBadge>
            </Box>

            <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', mb: 2 }}>
              <GameButton variant="primary">Primary</GameButton>
              <GameButton variant="secondary">Secondary</GameButton>
              <GameButton variant="ghost">Ghost</GameButton>
              <GameButton variant="danger">Danger</GameButton>
            </Box>

            <GameSearchFilterPanel
              searchPlaceholder="Search theme controls..."
              searchValue={search}
              onSearchChange={setSearch}
              filters={[
                {
                  key: 'lane',
                  label: 'Semantic lane',
                  value: 'status',
                  options: [
                    { label: 'Status', value: 'status' },
                    { label: 'Role', value: 'role' },
                    { label: 'Category', value: 'category' },
                  ],
                  onChange: () => {},
                  width: { xs: 12, sm: 6, md: 4 },
                },
              ]}
              toggles={[
                { key: 'active', label: 'Active', active: true, onToggle: () => {} },
                { key: 'member', label: 'Member only', active: false, onToggle: () => {}, requiresAuth: true },
              ]}
              isAuthenticated
              sx={{ mb: 0 }}
            />

            <Box sx={{ mt: 2 }}>
              <GameTextField
                fullWidth
                label="Readability sample"
                value="Theme QA ready"
                onChange={() => {}}
              />
            </Box>
          </GameCard>
        </Grid>
      </Grid>
    </Container>
  )
}

export default ThemeQAPage
