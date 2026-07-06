/**
 * RadialMenu — backward-compatible re-export.
 *
 * The implementation moved to the GameTheme primitive
 * `components/game/GameRadialMenu` (token-native, with persistent touch labels).
 * Existing imports of `RadialMenu` / `RadialMenuOption` keep working via this
 * shim; new code should import `GameRadialMenu` from `components/game`.
 */
export {
  GameRadialMenu,
  GameRadialMenu as RadialMenu,
  default,
} from '../game/GameRadialMenu'
export type {
  RadialMenuOption,
  RadialMenuProps,
  GameRadialMenuLabelMode,
} from '../game/GameRadialMenu'
