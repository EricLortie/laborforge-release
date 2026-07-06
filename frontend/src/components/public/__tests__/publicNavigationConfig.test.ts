import { describe, expect, it } from 'vitest'
import {
  buildPublicNavSections,
  PUBLIC_NAV_SECTION_IDS,
  PUBLIC_MOBILE_DOCK_COUNT,
} from '../publicNavigationConfig'

/**
 * Contract for the shared public navigation tree (desktop sidebar + mobile
 * dock both render from it):
 *   - section ids stay in sync with PUBLIC_NAV_SECTION_IDS (stale-state heal)
 *   - every item is fully specified and routable
 *   - descriptions add information: never empty, never a restatement of the label
 *   - ids and paths are unique (paths are also the active-state anchors)
 */
describe('publicNavigationConfig', () => {
  const AGENTS_PATH = '/discover/agents'
  const sections = buildPublicNavSections(AGENTS_PATH)
  const allItems = sections.flatMap((section) =>
    section.items.map((item) => ({ section, item })),
  )

  it('exports section ids matching the built sections, in order', () => {
    expect(sections.map((s) => s.id)).toEqual(PUBLIC_NAV_SECTION_IDS)
  })

  it('gives every section a title, icon, color, path, and mobile dock key', () => {
    for (const section of sections) {
      expect(section.title.trim()).not.toBe('')
      expect(section.Icon).toBeTruthy()
      expect(section.color).toMatch(/^#[0-9a-f]{6}$/i)
      expect(section.path.startsWith('/')).toBe(true)
      expect(section.mobileDockKey.trim()).not.toBe('')
    }
  })

  it('keeps top-level labels short and simple', () => {
    for (const section of sections) {
      expect(section.title.length).toBeLessThanOrEqual(12)
      expect(section.title).not.toContain(' ')
    }
  })

  it('gives every item a label, routable path, and active matcher', () => {
    for (const { item } of allItems) {
      expect(item.label.trim()).not.toBe('')
      expect(item.path.startsWith('/')).toBe(true)
      expect(item.isActive(item.path)).toBe(true)
    }
  })

  it('requires every description to add information beyond the label', () => {
    for (const { section, item } of allItems) {
      const label = item.label.toLowerCase()
      const description = item.description.toLowerCase()
      expect(item.description.trim(), `${section.id}/${item.id}`).not.toBe('')
      expect(description, `${section.id}/${item.id} description restates label`).not.toBe(label)
    }
  })

  it('has unique item ids within each section and unique paths overall', () => {
    for (const section of sections) {
      const ids = section.items.map((item) => item.id)
      expect(new Set(ids).size).toBe(ids.length)
    }
    const paths = allItems.map(({ item }) => item.path)
    expect(new Set(paths).size).toBe(paths.length)
  })

  it('folds onto exactly PUBLIC_MOBILE_DOCK_COUNT mobile dock groups (chat-placement invariant)', () => {
    const dockKeys = [...new Set(sections.map((s) => s.mobileDockKey))]
    // Hard invariant: the mobile dock is 2 groups | Chat | 2 groups. EXACTLY
    // four — never fewer (Chat lands off-center) nor more (overflow). Extra
    // sections fold onto a shared dock key (Library -> 'explore'); they never
    // change this count.
    expect(dockKeys.length).toBe(PUBLIC_MOBILE_DOCK_COUNT)
    // Every dock key must be the id of a section that defines it (the dock
    // takes that section's label/icon).
    for (const key of dockKeys) {
      expect(sections.some((s) => s.id === key)).toBe(true)
    }
  })

  it('resolves the agents entry against the provided base path', () => {
    const agents = allItems.find(({ item }) => item.id === 'agents')
    expect(agents?.item.path).toBe(AGENTS_PATH)
  })
})
