import { describe, it, expect } from 'vitest'
import {
  accumulateArtifacts,
  reorderPinnedFirst,
  clearUnpinned,
} from './contextualArtifacts'

const a = (id: string) => ({ artifact_id: id })
const NONE = new Set<string>()

describe('accumulateArtifacts', () => {
  it('accumulates across turns instead of replacing', () => {
    const turn1 = accumulateArtifacts([a('1'), a('2')], [], NONE)
    const turn2 = accumulateArtifacts([a('3')], turn1, NONE)
    expect(turn2.map((x) => x.artifact_id)).toEqual(['3', '1', '2'])
  })

  it('dedupes by artifact_id, newest copy wins position', () => {
    const existing = [a('1'), a('2')]
    const merged = accumulateArtifacts([a('2')], existing, NONE)
    // '2' reappears; it moves to the front (newest) and is not duplicated
    expect(merged.map((x) => x.artifact_id)).toEqual(['2', '1'])
    expect(merged.length).toBe(2)
  })

  it('caps unpinned to max, newest kept', () => {
    const existing = [a('1'), a('2'), a('3')]
    const merged = accumulateArtifacts([a('4'), a('5')], existing, NONE, 3)
    expect(merged.map((x) => x.artifact_id)).toEqual(['4', '5', '1'])
  })

  it('never evicts pinned and renders them first (max is a hard total ceiling)', () => {
    const pinned = new Set(['old'])
    const existing = [a('old'), a('x'), a('y')]
    // Push 3 fresh with max 3 — pinned 'old' survives and takes priority; the
    // ceiling is a hard total, so pinned consume from it (1 pinned + 2 newest).
    const merged = accumulateArtifacts([a('n1'), a('n2'), a('n3')], existing, pinned, 3)
    expect(merged.map((x) => x.artifact_id)).toEqual(['old', 'n1', 'n2'])
    expect(merged.length).toBe(3)
  })
})

describe('reorderPinnedFirst', () => {
  it('moves pinned to front preserving intra-group order', () => {
    const list = [a('1'), a('2'), a('3'), a('4')]
    const out = reorderPinnedFirst(list, new Set(['2', '4']))
    expect(out.map((x) => x.artifact_id)).toEqual(['2', '4', '1', '3'])
  })

  it('returns input unchanged when nothing pinned', () => {
    const list = [a('1'), a('2')]
    expect(reorderPinnedFirst(list, NONE)).toBe(list)
  })
})

describe('clearUnpinned', () => {
  it('keeps only pinned artifacts', () => {
    const list = [a('1'), a('2'), a('3')]
    expect(clearUnpinned(list, new Set(['2'])).map((x) => x.artifact_id)).toEqual(['2'])
  })

  it('empties fully when nothing pinned', () => {
    expect(clearUnpinned([a('1'), a('2')], NONE)).toEqual([])
  })
})
