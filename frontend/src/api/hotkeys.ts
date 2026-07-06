import { api } from './index'

/**
 * Hotkey bindings API client.
 *
 * Mirrors the envelope returned by `GET/PUT /api/hotkeys/config`
 * (see `modules/api/hotkeys.py`). The shared `api` axios instance injects the
 * `X-Ecosystem-ID` header so the backend resolves tenant context automatically.
 *
 * Cascade (resolved server-side for layers 1-3; user layer applied client-side):
 *   platform default -> admin ecosystem -> tenant ecosystem -> user
 * See docs/architecture/HOTKEY_BINDINGS.md.
 */

export type HotkeyScope = 'global' | string

/** Discrete press vs press-and-hold (push-to-talk). */
export type HotkeyTrigger = 'press' | 'hold'

/**
 * An input binding maps an action to one or more device triggers. It is
 * device-agnostic: `keys` (keyboard) and/or `gamepad` (Phase 2) — one action,
 * multiple devices, no parallel schema. The keyboard dispatcher only consumes
 * `keys`; the gamepad driver (Phase 2) consumes `gamepad`.
 */
export interface HotkeyBinding {
  /** Action id; must exist in the frontend Action Registry. */
  action: string
  /** Normalized key combo, e.g. "mod+k". `mod` = Cmd on macOS / Ctrl elsewhere. */
  keys?: string | null
  /** Gamepad trigger token, e.g. "button:a", "button:lb" (Phase 2 driver). */
  gamepad?: string | null
  /** Discrete press (default) or press-and-hold. */
  trigger?: HotkeyTrigger
  /** "global" or a page-id for page-scoped bindings. */
  scope: HotkeyScope
  enabled: boolean
}

export interface HotkeyBindingsConfig {
  enabled: boolean
  bindings: HotkeyBinding[]
}

export interface HotkeyConfigResponse {
  config: HotkeyBindingsConfig
  /** Where the ecosystem config resolved from: 'ecosystem' | 'admin' | 'defaults'. */
  source: string
  ecosystem_id: number
  /** True if the resolved config is inherited from the admin ecosystem. */
  is_inherited: boolean
  /** The caller's personal bindings (layer 4), applied on top client-side. */
  user_overrides: HotkeyBinding[]
}

/** Resolve the cascaded hotkey config + the caller's personal overrides. */
export async function getHotkeysConfig(): Promise<HotkeyConfigResponse> {
  const { data } = await api.get<HotkeyConfigResponse>('/api/hotkeys/config')
  return data
}

/** Write the TENANT-level bindings (layer 3) for the current ecosystem. */
export async function updateHotkeysConfig(
  config: HotkeyBindingsConfig,
): Promise<HotkeyConfigResponse> {
  const { data } = await api.put<HotkeyConfigResponse>('/api/hotkeys/config', config)
  return data
}
