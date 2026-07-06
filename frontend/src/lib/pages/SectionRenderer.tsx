/**
 * Walk a PageComposition and render each section through the registry.
 *
 * Unknown section types fail soft (skipped, with a dev warning) so a
 * descriptor authored against a newer schema doesn't blank the whole page on
 * an older client — the same fail-soft posture the shortcode renderer takes.
 */

import React from 'react'

import { SECTION_REGISTRY } from './sectionRegistry'
import type { PageComposition } from './types'
import type { SectionContext } from './context'

export interface SectionRendererProps {
  composition: PageComposition
  ctx: SectionContext
}

export function SectionRenderer({ composition, ctx }: SectionRendererProps) {
  return (
    <>
      {composition.sections.map((section, i) => {
        const binding = SECTION_REGISTRY[section.type]
        const key = section.id ?? `${section.type}-${i}`
        if (!binding) {
          if (import.meta.env?.DEV) {
            // eslint-disable-next-line no-console
            console.warn(`[SectionRenderer] unknown section type: ${section.type}`)
          }
          return null
        }
        return <React.Fragment key={key}>{binding(section, ctx)}</React.Fragment>
      })}
    </>
  )
}

export default SectionRenderer
