import type { GameTab } from '../components/game/GameTabs'

type TabKey = string

/**
 * Build a GameTabs config from ordered keys and a lookup table.
 * Skips keys not present in `visible` when provided.
 */
export function buildGameTabsConfig(
  keys: readonly TabKey[],
  definitions: Record<TabKey, Omit<GameTab, 'value'>>,
  visible?: ReadonlySet<TabKey>,
): GameTab[] {
  return keys
    .filter((key) => !visible || visible.has(key))
    .map((key) => ({
      value: key,
      ...definitions[key],
    }))
}
