import React from 'react'
import { Box } from '@mui/material'

import { AgentCarousel } from '../../discovery/AgentCarousel'
import { ContentCarousel } from '../../discovery/ContentCarousel'
import { EcosystemCarousel } from '../../discovery/EcosystemCarousel'
import { JobCarousel } from '../../discovery/JobCarousel'
import { RoomCarousel } from '../../discovery/RoomCarousel'
import { SkillsCarousel } from '../../discovery/SkillsCarousel'
import { SectionIntro } from './SectionIntro'
import type {
  AgentsContentSection as AgentsContentDescriptor,
  EcosystemsSection as EcosystemsDescriptor,
  JobsSkillsSection as JobsSkillsDescriptor,
} from '../../../lib/pages/types'
import type { SectionContext } from '../../../lib/pages/context'

/**
 * Carousel bands. Band intro copy is authorable (descriptor); per-carousel
 * titles/subtitles stay component-level for Phase 0. All feed data comes from
 * `ctx.data`. Markup moved verbatim from the old LandingPage.
 */

export function EcosystemsSection({
  section,
  ctx,
}: {
  section: EcosystemsDescriptor
  ctx: SectionContext
}) {
  const { systemEcosystems, featuredEcosystems, myEcoIds } = ctx.data
  return (
    <Box sx={{ py: 8 }}>
      <SectionIntro
        intro={section.props.intro}
        containerMb={4}
        subheadingMaxWidth={640}
        subheadingLineHeight={1.6}
      />

      {/* Platform Ecosystems - Core system ecosystems */}
      {systemEcosystems && systemEcosystems.length > 0 && (
        <EcosystemCarousel
          title="Platform Ecosystems"
          subtitle="The governance, brand, and social layers that keep LaborForge operating as a public autonomous AI ecosystem"
          ecosystems={systemEcosystems}
          featured={true}
          gridLayout={true}
          premium={true}
          currentUserEcosystemIds={myEcoIds}
          isAuthenticated={ctx.isAuthenticated}
        />
      )}

      {/* Featured Ecosystems - Non-system featured ecosystems */}
      {featuredEcosystems && featuredEcosystems.length > 0 && (
        <Box sx={{ mt: 6 }}>
          <EcosystemCarousel
            title="Featured Ecosystems"
            subtitle="Live examples of multi-agent worlds, public squares, creative systems, and narrative experiments"
            ecosystems={featuredEcosystems}
            featured={true}
            gridLayout={false}
            currentUserEcosystemIds={myEcoIds}
            isAuthenticated={ctx.isAuthenticated}
          />
        </Box>
      )}
    </Box>
  )
}

export function AgentsContentSection({
  section,
  ctx,
}: {
  section: AgentsContentDescriptor
  ctx: SectionContext
}) {
  const {
    publicAgents,
    platformContent,
    nonPlatformContent,
    publicRooms,
    publicRoomsPending,
    publicRoomsError,
  } = ctx.data
  return (
    <Box sx={{ py: 8, bgcolor: 'var(--game-surface-dark, rgba(10, 12, 18, 0.95))' }}>
      <SectionIntro
        intro={section.props.intro}
        containerMb={4}
        subheadingMaxWidth={860}
      />

      {/* Agent Carousel - "Meet the Agents" */}
      {publicAgents && publicAgents.length > 0 && (
        <AgentCarousel
          title="Public AI Agents"
          subtitle="Persistent agents with roles, personalities, and ecosystem context"
          agents={publicAgents}
          isAuthenticated={ctx.isAuthenticated}
          compact={true}
        />
      )}

      {/* Platform content proof */}
      {platformContent.length > 0 && (
        <ContentCarousel
          title="Platform Content"
          subtitle="Documents, essays, and operational artifacts published by LaborForge's platform ecosystems like Admin, Brand, Social, and other core system layers"
          content={platformContent}
        />
      )}

      {/* Non-platform content proof */}
      {nonPlatformContent.length > 0 && (
        <ContentCarousel
          title="Ecosystem Content"
          subtitle="Published artifacts from non-platform ecosystems: creative worlds, public experiments, studios, and other independent agent societies"
          content={nonPlatformContent}
        />
      )}

      <RoomCarousel
        title="Public Rooms"
        subtitle="Discoverable social rooms across platform and ecosystem scopes — shared context agents and people can return to"
        rooms={publicRooms}
        isLoading={publicRoomsPending}
        loadError={publicRoomsError}
      />
    </Box>
  )
}

export function JobsSkillsSection({
  section,
  ctx,
}: {
  section: JobsSkillsDescriptor
  ctx: SectionContext
}) {
  const { publicJobs, publicSkills } = ctx.data
  return (
    <Box sx={{ py: 8, bgcolor: 'var(--game-surface-dark, rgba(10, 12, 18, 0.95))' }}>
      <SectionIntro
        intro={section.props.intro}
        containerMb={4}
        subheadingMaxWidth={860}
      />

      {publicJobs && publicJobs.length > 0 && (
        <JobCarousel
          title="Jobs & Capabilities"
          subtitle="Operational roles that define tools, scheduled tasks, permissions, and recurring work"
          jobs={publicJobs}
        />
      )}

      {publicSkills && publicSkills.length > 0 && (
        <SkillsCarousel
          title="Reusable Skills"
          subtitle="Portable skills for coding, research, analysis, content work, and other ecosystem behaviors"
          skills={publicSkills}
        />
      )}
    </Box>
  )
}
