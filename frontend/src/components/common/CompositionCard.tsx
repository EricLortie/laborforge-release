/**
 * CompositionCard — displays CycloneDX SBOM composition at a glance.
 *
 * Three modes:
 *   variant="public"    — counts + signature %, no vulnerabilities (discover page)
 *   variant="platform"  — all-ecosystem rollup (status page)
 *   variant="admin"     — full detail with vulnerabilities (ecosystem admin)
 */

import React from 'react'
import {
  Box,
  Divider,
  LinearProgress,
  Stack,
  Typography
} from '@mui/material'
import ShieldIcon from '@mui/icons-material/Shield'
import WidgetsIcon from '@mui/icons-material/Widgets'
import WarningIcon from '@mui/icons-material/Warning'
import { GameCard, GameChip, GameTooltip } from '../game'

// ─── Types ──────────────────────────────────────────────────────────

interface ComponentCounts {
  application?: number  // agents
  library?: number      // skills + jobs
  framework?: number    // workflows
  [key: string]: number | undefined
}

interface EcosystemDetail {
  slug: string
  name: string
  components: number
  services: number
}

interface VulnerabilitySeverities {
  high?: number
  medium?: number
  low?: number
  [key: string]: number | undefined
}

export interface CompositionData {
  // Shared fields
  total_components: number
  total_services: number
  component_types?: ComponentCounts
  signature_coverage_pct: number
  format?: string

  // Platform mode
  ecosystems?: number
  ecosystems_detail?: EcosystemDetail[]

  // Ecosystem mode
  ecosystem_slug?: string
  ecosystem_name?: string

  // Admin mode (authenticated)
  total_vulnerabilities?: number
  vulnerability_severities?: VulnerabilitySeverities
  total_dependencies?: number
  signed_components?: number
  unsigned_components?: number
}

interface CompositionCardProps {
  data: CompositionData | null | undefined
  variant: 'public' | 'platform' | 'admin'
  loading?: boolean
}

// ─── Component ──────────────────────────────────────────────────────

export default function CompositionCard({ data, variant, loading }: CompositionCardProps) {
  if (loading) {
    return (
      <GameCard variant="default" size="lg" sx={{ p: 2 }}>
        <Stack spacing={1}>
          <Typography variant="subtitle1" sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)', fontWeight: 600 }}>
            Composition
          </Typography>
          <LinearProgress sx={{ borderRadius: 1 }} />
        </Stack>
      </GameCard>
    )
  }

  if (!data) return null

  // Public discover: skip a tall empty card when SBOM has nothing to show yet.
  if (variant === 'public') {
    const tc = data.total_components ?? 0
    const ts = data.total_services ?? 0
    if (tc === 0 && ts === 0) {
      return null
    }
  }

  const types = data.component_types || {}
  const agents = types.application || 0
  const skillsJobs = types.library || 0
  const workflows = types.framework || 0
  const sigPct = data.signature_coverage_pct ?? 0
  const MAX_PLATFORM_ECOSYSTEM_ROWS = 12
  const platformEcosystemRows = React.useMemo(() => {
    if (variant !== 'platform' || !data.ecosystems_detail?.length) {
      return []
    }

    return [...data.ecosystems_detail]
      .sort((a, b) => {
        if (b.components !== a.components) {
          return b.components - a.components
        }
        if (b.services !== a.services) {
          return b.services - a.services
        }
        return a.name.localeCompare(b.name)
      })
      .slice(0, MAX_PLATFORM_ECOSYSTEM_ROWS)
  }, [data.ecosystems_detail, variant])
  const hiddenPlatformEcosystemCount =
    variant === 'platform' && data.ecosystems_detail
      ? Math.max(0, data.ecosystems_detail.length - platformEcosystemRows.length)
      : 0

  return (
    <GameCard variant="default" size="lg" sx={{ p: 2 }} data-agent-section="composition">
      <Stack spacing={1.5}>
        {/* Header */}
        <Stack direction="row" spacing={1} alignItems="center">
          <WidgetsIcon sx={{ fontSize: 18, color: 'var(--game-primary)' }} />
          <Typography
            variant="subtitle1"
            sx={{
              fontFamily: 'var(--game-font-heading)',
              color: 'var(--game-text-primary)',
              fontWeight: 600,
            }}
          >
            {variant === 'platform' ? 'Platform Composition' : 'Composition'}
          </Typography>
          {data.format && (
            <GameChip
              label={data.format}
              size="small"
              sx={{
                fontSize: '0.65rem',
                height: 20,
                bgcolor: 'var(--game-surface-elevated)',
                color: 'var(--game-text-muted)',
                border: '1px solid var(--game-border-subtle)',
              }}
            />
          )}
        </Stack>

        <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />

        {/* Component counts */}
        <Stack direction="row" spacing={2} flexWrap="wrap" useFlexGap>
          <StatBox label="Agents" value={agents} />
          <StatBox label="Skills & Jobs" value={skillsJobs} />
          <StatBox label="Workflows" value={workflows} />
          <StatBox label="MCP Services" value={data.total_services} />
          {variant === 'platform' && data.ecosystems != null && (
            <StatBox label="Ecosystems" value={data.ecosystems} />
          )}
        </Stack>

        <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />

        {/* Signature coverage */}
        <Stack spacing={0.5}>
          <Stack direction="row" alignItems="center" justifyContent="space-between">
            <Stack direction="row" spacing={0.5} alignItems="center">
              <ShieldIcon sx={{ fontSize: 14, color: sigPct >= 90 ? 'var(--game-success)' : 'var(--game-warning)' }} />
              <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)' }}>
                Signature Coverage
              </Typography>
            </Stack>
            <Typography
              variant="caption"
              sx={{
                fontWeight: 600,
                color: sigPct >= 90 ? 'var(--game-success)' : sigPct >= 50 ? 'var(--game-warning)' : 'var(--game-error)',
              }}
            >
              {sigPct}%
            </Typography>
          </Stack>
          <LinearProgress
            variant="determinate"
            value={sigPct}
            sx={{
              height: 4,
              borderRadius: 2,
              bgcolor: 'var(--game-surface-elevated)',
              '& .MuiLinearProgress-bar': {
                bgcolor: sigPct >= 90 ? 'var(--game-success)' : sigPct >= 50 ? 'var(--game-warning)' : 'var(--game-error)',
                borderRadius: 2,
              },
            }}
          />
        </Stack>

        {/* Vulnerabilities (admin mode only) */}
        {variant === 'admin' && data.total_vulnerabilities != null && (
          <>
            <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />
            <Stack direction="row" spacing={1} alignItems="center">
              <WarningIcon
                sx={{
                  fontSize: 14,
                  color: data.total_vulnerabilities > 0 ? 'var(--game-warning)' : 'var(--game-success)',
                }}
              />
              <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)' }}>
                {data.total_vulnerabilities === 0
                  ? 'No active vulnerabilities'
                  : `${data.total_vulnerabilities} active ${data.total_vulnerabilities === 1 ? 'vulnerability' : 'vulnerabilities'}`}
              </Typography>
              {data.vulnerability_severities && Object.entries(data.vulnerability_severities).map(([sev, count]) => (
                <GameChip
                  key={sev}
                  label={`${count} ${sev}`}
                  size="small"
                  sx={{
                    fontSize: '0.6rem',
                    height: 18,
                    bgcolor: sev === 'high' ? 'error.dark' : sev === 'medium' ? 'warning.dark' : 'info.dark',
                    color: 'white',
                  }}
                />
              ))}
            </Stack>
            {data.total_dependencies != null && (
              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                {data.total_dependencies} tracked dependencies across {data.total_components} components
              </Typography>
            )}
          </>
        )}

        {/* Per-ecosystem breakdown (platform mode) */}
        {variant === 'platform' && data.ecosystems_detail && data.ecosystems_detail.length > 0 && (
          <>
            <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />
            <Stack direction="row" justifyContent="space-between" alignItems="center" spacing={1}>
              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                Per-ecosystem breakdown (top {platformEcosystemRows.length})
              </Typography>
              {hiddenPlatformEcosystemCount > 0 && (
                <GameChip
                  size="small"
                  label={`+${hiddenPlatformEcosystemCount} more`}
                  sx={{
                    fontSize: '0.65rem',
                    height: 20,
                    bgcolor: 'var(--game-surface-elevated)',
                    color: 'var(--game-text-muted)',
                    border: '1px solid var(--game-border-subtle)',
                  }}
                />
              )}
            </Stack>
            <Stack spacing={0.5}>
              {platformEcosystemRows.map((eco) => (
                <Stack key={eco.slug} direction="row" justifyContent="space-between" alignItems="center">
                  <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)' }}>
                    {eco.name}
                  </Typography>
                  <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', fontFamily: 'monospace' }}>
                    {eco.components} comp · {eco.services} svc
                  </Typography>
                </Stack>
              ))}
            </Stack>
            {hiddenPlatformEcosystemCount > 0 && (
              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                Showing the highest-volume ecosystems to keep this card scannable at platform scale.
              </Typography>
            )}
          </>
        )}
      </Stack>
    </GameCard>
  )
}

// ─── Helpers ────────────────────────────────────────────────────────

function StatBox({ label, value }: { label: string; value: number }) {
  return (
    <GameTooltip title={label} placement="top">
      <Box sx={{ minWidth: 60 }}>
        <Typography
          variant="h6"
          sx={{
            fontFamily: 'var(--game-font-heading)',
            color: 'var(--game-text-primary)',
            fontWeight: 700,
            lineHeight: 1.2,
          }}
        >
          {value.toLocaleString()}
        </Typography>
        <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', fontSize: '0.65rem' }}>
          {label}
        </Typography>
      </Box>
    </GameTooltip>
  )
}
