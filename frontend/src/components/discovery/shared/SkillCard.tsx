import React from 'react'
import type { DiscoverSkill } from '../../../api/discover'
import type { PublicSkill } from '../../../types/skills'
import { PublicSkillCard, type PublicSkillCardProps } from '../PublicSkillCard'

export type SkillCardProps = Omit<PublicSkillCardProps, 'variant'> & {
  skill: PublicSkill | DiscoverSkill
}

/**
 * @deprecated Use `PublicSkillCard` with `variant="compact"` directly.
 */
export function SkillCard({ skill, onClick, layoutMode, compact }: SkillCardProps) {
  return (
    <PublicSkillCard
      skill={skill}
      onClick={onClick}
      variant="compact"
      layoutMode={layoutMode}
      compact={compact}
    />
  )
}

export default SkillCard
