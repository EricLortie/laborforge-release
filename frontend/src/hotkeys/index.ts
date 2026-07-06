/**
 * Hotkey system — configurable, cascading keyboard shortcuts.
 *
 * The ActionRegistry is the shared vocabulary; hotkeys, WebMCP's
 * UIControlBridge.executeAction, and the spotlight all resolve action ids
 * against it. See docs/architecture/HOTKEY_BINDINGS.md.
 */
export { actionRegistry, type ActionDefinition } from './ActionRegistry'
export { useHotkeys, useHotkeyConfigQuery, effectiveBindings } from './useHotkeys'
export { useRegisterAction } from './useRegisterAction'
export { useGlobalHotkeyActions } from './useGlobalHotkeyActions'
export { useVoiceHotkeyActions } from './useVoiceHotkeyActions'
export { useGamepad } from './useGamepad'
export { useSpatialNav } from './useSpatialNav'
export { spatialNav } from './spatialNav'
export { gamepadLabel } from './gamepad'
export { normalizeCombo, eventMatchesCombo, comboLabel, comboFromEvent, isMac } from './keys'
