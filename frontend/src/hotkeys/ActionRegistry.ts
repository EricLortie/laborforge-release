import type { HotkeyScope } from '../api/hotkeys'

/**
 * ActionRegistry — the shared vocabulary of named, runnable frontend actions.
 *
 * This is the keystone of the hotkey system. Three clients resolve against it:
 *   - useHotkeys (keyboard dispatch)
 *   - WebMCP's UIControlBridge.executeAction (agent-driven dispatch)
 *   - the ⌘K spotlight (commands surface — future)
 *
 * An action is *active* (dispatchable) only while it is registered. Page-scoped
 * actions register on mount and unregister on unmount, so component lifecycle is
 * the activation gate — there is no separate "is this page active?" check.
 *
 * Singleton, mirroring WebMCPBridge / UIControlBridge.
 */

export interface ActionDefinition {
  /** Stable action id, e.g. "open-search". Bindings reference this. */
  id: string
  /** Human label shown in the shortcuts editor + spotlight. */
  label: string
  /** "global" or a page-id; used for display and key-conflict tie-breaking. */
  scope: HotkeyScope
  /** Fallback combo if the cascade omits a binding for this action. */
  defaultKeys?: string
  /** Allow firing while a text input/textarea/contenteditable is focused (e.g. open-search). */
  allowInInput?: boolean
  /** The handler. Receives optional params (e.g. from a WebMCP execute_action). */
  run: (params?: Record<string, unknown>) => void
  /**
   * Press-and-hold handlers (push-to-talk). When a binding's trigger is 'hold',
   * the dispatcher calls onHoldStart on key-down and onHoldEnd on key-up instead
   * of `run`. Actions without these fall back to `run` on press.
   */
  onHoldStart?: () => void
  onHoldEnd?: () => void
}

type Listener = () => void

class ActionRegistry {
  private actions = new Map<string, ActionDefinition>()
  private listeners = new Set<Listener>()

  /** Register (or replace) an action. Returns an unregister function. */
  register(action: ActionDefinition): () => void {
    this.actions.set(action.id, action)
    this.notify()
    return () => this.unregister(action.id)
  }

  unregister(id: string): void {
    if (this.actions.delete(id)) this.notify()
  }

  get(id: string): ActionDefinition | undefined {
    return this.actions.get(id)
  }

  has(id: string): boolean {
    return this.actions.has(id)
  }

  /** All currently-registered actions. */
  list(): ActionDefinition[] {
    return Array.from(this.actions.values())
  }

  /** Run an action by id. Returns true if it was registered and ran. */
  run(id: string, params?: Record<string, unknown>): boolean {
    const action = this.actions.get(id)
    if (!action) return false
    action.run(params)
    return true
  }

  /** Subscribe to registry changes (for the settings UI / spotlight). */
  subscribe(listener: Listener): () => void {
    this.listeners.add(listener)
    return () => {
      this.listeners.delete(listener)
    }
  }

  private notify(): void {
    this.listeners.forEach((l) => l())
  }
}

/** Process-wide singleton. */
export const actionRegistry = new ActionRegistry()
