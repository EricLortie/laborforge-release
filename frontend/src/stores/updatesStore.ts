import { create } from 'zustand'

/**
 * Zustand store for the "Updates" overlay — the context-aware panel that merges
 * operational notices with the user's notifications, scoped by level.
 *
 * UI/client state only (open/close); the panel's data lives in React Query via
 * `useNotices` / `useCrossEcosystemNotifications`. Exposed via `getState()` so
 * non-React call sites (nav action binding, top bar) can open it without a hook —
 * mirrors `globalSearchStore`.
 */
interface UpdatesState {
  isOpen: boolean
  open: () => void
  close: () => void
  toggle: () => void
}

export const useUpdatesStore = create<UpdatesState>((set) => ({
  isOpen: false,
  open: () => set({ isOpen: true }),
  close: () => set({ isOpen: false }),
  toggle: () => set((state) => ({ isOpen: !state.isOpen })),
}))
