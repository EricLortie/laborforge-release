/**
 * Authenticated Composition Tab — full SBOM detail with vulnerabilities.
 * Accessible from ecosystem settings (requires membership or superuser).
 */

import React from 'react'
import { Box, Stack, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../api'
import { useEcosystem } from '../EcosystemProvider'
import CompositionCard from '../common/CompositionCard'
import { GameCard } from '../game'

export default function CompositionTab() {
  const { ecosystem } = useEcosystem()

  const { data: summaryData, isLoading } = useQuery({
    queryKey: ['ecosystem-sbom-summary', ecosystem?.id],
    queryFn: async () => {
      const res = await api.get(`/api/ecosystems/${ecosystem!.id}/sbom`, {
        params: { include_tools: false, redact: false },
      })
      const sbom = res.data
      // Extract summary-like fields from the full SBOM for the card
      const components = sbom.components || []
      const services = sbom.services || []
      const vulns = sbom.vulnerabilities || []
      const deps = sbom.dependencies || []

      const typeCounts: Record<string, number> = {}
      let signed = 0
      let unsigned = 0
      for (const c of components) {
        const t = c.type || 'unknown'
        typeCounts[t] = (typeCounts[t] || 0) + 1
        const props = Object.fromEntries(
          (c.properties || []).map((p: any) => [p.name, p.value])
        )
        if (props['laborforge:signature_status'] === 'signed') signed++
        else if (props['laborforge:signature_status'] === 'unsigned') unsigned++
      }

      const vulnSevs: Record<string, number> = {}
      for (const v of vulns) {
        for (const r of v.ratings || []) {
          const s = r.severity || 'unknown'
          vulnSevs[s] = (vulnSevs[s] || 0) + 1
        }
      }

      return {
        ecosystem_slug: ecosystem?.slug,
        ecosystem_name: ecosystem?.name,
        format: `${sbom.bomFormat} ${sbom.specVersion}`,
        total_components: components.length,
        total_services: services.length,
        component_types: typeCounts,
        signature_coverage_pct: components.length > 0
          ? Math.round((signed / components.length) * 1000) / 10
          : 0,
        signed_components: signed,
        unsigned_components: unsigned,
        total_vulnerabilities: vulns.length,
        vulnerability_severities: vulnSevs,
        total_dependencies: deps.reduce(
          (sum: number, d: any) => sum + (d.dependsOn?.length || 0),
          0
        ),
      }
    },
    enabled: !!ecosystem?.id,
    staleTime: 30000,
  })

  return (
    <Box data-agent-section="composition-settings">
      <Stack spacing={2}>
        <Typography component="h3" variant="h6" sx={{ color: 'var(--game-text-primary)' }}>
          Ecosystem Composition
        </Typography>
        <Typography variant="body2" sx={{ color: 'var(--game-text-muted)', mb: 1 }}>
          CycloneDX Software Bill of Materials — agents, skills, workflows, jobs, and MCP servers
          in this ecosystem, with dependency tracking and vulnerability flags.
        </Typography>

        <CompositionCard data={summaryData || null} variant="admin" loading={isLoading} />

        {summaryData && (
          <GameCard variant="default" size="sm" sx={{ p: 2 }}>
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
              Full SBOM available via API: <code>GET /api/ecosystems/{ecosystem?.id}/sbom</code>
              {' '}&mdash; pass <code>redact=true</code> to strip prompt content for external sharing.
            </Typography>
          </GameCard>
        )}
      </Stack>
    </Box>
  )
}
