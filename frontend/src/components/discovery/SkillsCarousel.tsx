import React from 'react'
import { DiscoveryCarousel } from './DiscoveryCarousel'
import type { PublicSkill } from '../../types/skills'
import { PublicSkillCard } from './PublicSkillCard'

/**
 * SkillsCarousel
 *
 * Horizontal scrollable carousel for displaying public skills.
 * Follows the same pattern as ContentCarousel and EcosystemCarousel.
 */

interface SkillsCarouselProps {
  title: string
  subtitle?: string
  skills: PublicSkill[]
  /** When true, displays cards in a grid layout instead of a scrollable carousel */
  gridLayout?: boolean
  /** Enable premium visual effects for landing page usage */
  premium?: boolean
}

export function SkillsCarousel({
  title,
  subtitle,
  skills,
  gridLayout = false,
  premium = false,
}: SkillsCarouselProps) {
  return (
    <DiscoveryCarousel
      title={title}
      subtitle={subtitle}
      items={skills}
      gridLayout={gridLayout}
      cardSize="narrow"
      getItemKey={(skill) => skill.id}
      renderCard={(skill) => <PublicSkillCard skill={skill} premium={premium} />}
    />
  )
}

export default SkillsCarousel
