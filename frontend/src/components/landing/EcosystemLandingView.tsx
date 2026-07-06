import React from 'react'
import { Box } from '@mui/material'

import { SectionRenderer } from '../../lib/pages/SectionRenderer'
import type { PageComposition } from '../../lib/pages/types'
import type { SectionContext, SectionData } from '../../lib/pages/context'

/**
 * Renders an ecosystem's custom landing composition as its in-app view page
 * (the `view_mode === 'landing'` alternative to the standard GameTheme tabbed
 * view). See `docs/architecture/DYNAMIC_PAGES.md`.
 *
 * Phase-2 scope: the section context carries no live feed data, so data-bound
 * sections (carousels/stats) render their intro only. Ecosystem-scoped feeds for
 * those sections is the tracked `scope` follow-up; static sections (hero,
 * statement, cta, use-cases, architecture, rich) render fully — which is what
 * the seeded ecosystem landings use today.
 */

function emptySectionData(): SectionData {
  return {
    publicStats: null,
    showCostMetrics: false,
    systemEcosystems: [],
    featuredEcosystems: [],
    myEcoIds: [],
    publicAgents: [],
    platformContent: [],
    nonPlatformContent: [],
    publicRooms: [],
    publicRoomsPending: false,
    publicRoomsError: false,
    publicJobs: [],
    publicSkills: [],
    orbitingAgents: [],
    voiceChatAvailable: false,
  }
}

export interface EcosystemLandingViewProps {
  composition: PageComposition
  isAuthenticated: boolean
  onNavigate: (to: string) => void
}

export function EcosystemLandingView({
  composition,
  isAuthenticated,
  onNavigate,
}: EcosystemLandingViewProps) {
  const ctx: SectionContext = {
    isAuthenticated,
    navigate: onNavigate,
    data: emptySectionData(),
  }

  return (
    <Box>
      <SectionRenderer composition={composition} ctx={ctx} />

      {/* The hero band animates against these keyframes; define them here so
          they work outside the apex LandingPage too. */}
      <style>{`
        @keyframes gridShift {
          0% { background-position: 30px 30px; }
          100% { background-position: 90px 90px; }
        }
        @keyframes float {
          0%, 100% { transform: translateY(0) scale(1); }
          50% { transform: translateY(-20px) scale(1.05); }
        }
        @keyframes pulse {
          0%, 100% { transform: scale(1); opacity: 1; }
          50% { transform: scale(1.05); opacity: 0.9; }
        }
        @keyframes orbitPulse {
          0%, 100% { transform: translate(-50%, -50%) scale(1); }
          50% { transform: translate(-50%, -50%) scale(1.1); }
        }
      `}</style>
    </Box>
  )
}

export default EcosystemLandingView
