import { useLocation, useNavigate } from 'react-router-dom'

import { useGlobalSearchStore } from '../stores/globalSearchStore'
import { useRegisterAction } from './useRegisterAction'

/**
 * Register the app-global hotkey actions (mounted once in the authenticated
 * Layout). These replace the former standalone keydown listeners; the actual
 * key combos (and gamepad triggers, Phase 2) come from the cascaded config,
 * dispatched by useHotkeys.
 */
export function useGlobalHotkeyActions(): void {
  const toggleSearch = useGlobalSearchStore((s) => s.toggle)
  const navigate = useNavigate()
  const location = useLocation()

  // Navigate relative to the current ecosystem, working under both path routing
  // (/ecosystem/:slug/...) and subdomain routing (/...).
  const go = (segment: string) => {
    const m = location.pathname.match(/^(\/ecosystem\/[^/]+)/)
    const base = m ? m[1] : ''
    navigate(`${base}/${segment}`)
  }

  useRegisterAction(
    {
      id: 'open-search',
      label: 'Open search',
      scope: 'global',
      defaultKeys: 'mod+k',
      // The spotlight is the intended escape hatch — open even from another input.
      allowInInput: true,
      run: () => toggleSearch(),
    },
    [toggleSearch],
  )

  useRegisterAction(
    {
      id: 'toggle-sidebar',
      label: 'Toggle sidebar',
      scope: 'global',
      defaultKeys: 'mod+b',
      run: () => window.dispatchEvent(new CustomEvent('agent-toggle-sidebar', { detail: { open: undefined } })),
    },
    [],
  )

  useRegisterAction(
    {
      id: 'open-chat',
      label: 'Open agent chat',
      scope: 'global',
      defaultKeys: 'mod+shift+c',
      run: () => go('chat'),
    },
    [location.pathname],
  )

  useRegisterAction(
    {
      id: 'open-content',
      label: 'Open ecosystem content',
      scope: 'global',
      defaultKeys: 'mod+shift+e',
      run: () => go('content'),
    },
    [location.pathname],
  )
}
