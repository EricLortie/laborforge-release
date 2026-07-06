import { create } from 'zustand'

/**
 * Zustand store for the global (spotlight) search overlay.
 *
 * UI/client state only — search *results* live in React Query (see
 * `hooks/useGlobalSearch.ts`), matching the repo's server/client state split.
 * Exposed via `getState()` so non-React call sites (e.g. the sidebar menu item)
 * can open the palette without a hook.
 */
interface GlobalSearchState {
  isOpen: boolean
  query: string
  open: () => void
  close: () => void
  toggle: () => void
  setQuery: (query: string) => void
}

export const useGlobalSearchStore = create<GlobalSearchState>((set) => ({
  isOpen: false,
  query: '',
  open: () => set({ isOpen: true }),
  close: () => set({ isOpen: false }),
  toggle: () => set((state) => ({ isOpen: !state.isOpen })),
  setQuery: (query) => set({ query }),
}))
