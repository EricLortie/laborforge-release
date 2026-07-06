/**
 * Tests for the UIControlBridge command handlers.
 *
 * The bridge receives ``_ui_command`` markers from agent tool results and
 * dispatches to one of 12 handlers. We had per-hook tests (useUIControl.test.ts)
 * but no direct coverage for the dispatch / handler primitives. This file
 * fills that gap.
 *
 * Notes:
 *   - UIControlBridge is a singleton — the getInstance() pattern means state
 *     leaks across tests. Each test resets callbacks at the start.
 *   - html2canvas is dynamically imported in handleCaptureScreenshot; we
 *     don't exercise that path here.
 *
 * Run with: npm test
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { getUIControlBridge } from '../UIControlBridge'

function freshBridge() {
  // Singleton state leaks between tests. Re-set every callback to a fresh
  // mock so we get a clean view per test.
  const bridge = getUIControlBridge()
  const navigate = vi.fn()
  const showToast = vi.fn()
  const openModal = vi.fn()
  const closeModal = vi.fn()
  const toggleSidebar = vi.fn()
  const executeAction = vi.fn()
  bridge.setNavigate(navigate)
  bridge.setToastFunction(showToast)
  bridge.setModalFunctions(openModal, closeModal)
  bridge.setSidebarFunction(toggleSidebar)
  bridge.setActionExecutor(executeAction)
  return { bridge, navigate, showToast, openModal, closeModal, toggleSidebar, executeAction }
}

beforeEach(() => {
  document.body.innerHTML = ''
})

afterEach(() => {
  vi.restoreAllMocks()
})

// ---------------------------------------------------------------------------
// Marker detection
// ---------------------------------------------------------------------------

describe('UIControlBridge.isUICommand', () => {
  it('returns true for an object with _ui_command: true', () => {
    const { bridge } = freshBridge()
    expect(bridge.isUICommand({ _ui_command: true, command: 'toast' })).toBe(true)
  })

  it('returns false for plain objects, primitives, null, undefined', () => {
    const { bridge } = freshBridge()
    expect(bridge.isUICommand({ command: 'toast' })).toBe(false)
    expect(bridge.isUICommand('toast')).toBe(false)
    expect(bridge.isUICommand(null)).toBe(false)
    expect(bridge.isUICommand(undefined)).toBe(false)
    expect(bridge.isUICommand({ _ui_command: false })).toBe(false)
  })
})

// ---------------------------------------------------------------------------
// navigate
// ---------------------------------------------------------------------------

describe('navigate command', () => {
  it('calls the registered navigate function with the path', async () => {
    const { bridge, navigate } = freshBridge()
    const result = await bridge.executeCommand({
      _ui_command: true,
      command: 'navigate',
      path: '/discover/agents',
      reason: 'browsing',
    })
    expect(navigate).toHaveBeenCalledWith('/discover/agents')
    expect(result).toMatchObject({
      success: true,
      navigated_to: '/discover/agents',
      reason: 'browsing',
    })
  })

  it('rejects when path is missing or not a string', async () => {
    const { bridge } = freshBridge()
    const result = await bridge.executeCommand({
      _ui_command: true,
      command: 'navigate',
    } as any)
    expect(result.success).toBe(false)
    expect(result.error).toMatch(/path/i)
  })
})

// ---------------------------------------------------------------------------
// scroll
// ---------------------------------------------------------------------------

describe('scroll command', () => {
  it('scrolls to an element by id', async () => {
    const div = document.createElement('div')
    div.id = 'target'
    const scrollSpy = vi.fn()
    div.scrollIntoView = scrollSpy as any
    document.body.appendChild(div)

    const { bridge } = freshBridge()
    const result = await bridge.executeCommand({
      _ui_command: true,
      command: 'scroll',
      section_id: 'target',
    })
    expect(scrollSpy).toHaveBeenCalled()
    expect(result.success).toBe(true)
    expect(result.scrolled_to).toBe('target')
  })

  it('scrolls to an element by data-section attribute', async () => {
    const div = document.createElement('div')
    div.setAttribute('data-section', 'metrics')
    const scrollSpy = vi.fn()
    div.scrollIntoView = scrollSpy as any
    document.body.appendChild(div)

    const { bridge } = freshBridge()
    const result = await bridge.executeCommand({
      _ui_command: true,
      command: 'scroll',
      section_name: 'metrics',
    })
    expect(scrollSpy).toHaveBeenCalled()
    expect(result.scrolled_to).toBe('metrics')
  })

  it('reports section not found when neither lookup matches', async () => {
    const { bridge } = freshBridge()
    const result = await bridge.executeCommand({
      _ui_command: true,
      command: 'scroll',
      section_id: 'missing',
    })
    expect(result.success).toBe(false)
    expect(result.error).toMatch(/not found/i)
  })
})

// ---------------------------------------------------------------------------
// highlight
// ---------------------------------------------------------------------------

describe('highlight command', () => {
  it('adds the agent-highlight class and removes it after duration_ms', async () => {
    vi.useFakeTimers()
    try {
      const div = document.createElement('div')
      div.setAttribute('data-testid', 'agent-card-1')
      div.scrollIntoView = vi.fn() as any
      document.body.appendChild(div)

      const { bridge } = freshBridge()
      const result = await bridge.executeCommand({
        _ui_command: true,
        command: 'highlight',
        element_type: 'agent-card',
        element_id: '1',
        duration_ms: 500,
      })
      expect(result.success).toBe(true)
      expect(div.classList.contains('agent-highlight')).toBe(true)
      vi.advanceTimersByTime(600)
      expect(div.classList.contains('agent-highlight')).toBe(false)
    } finally {
      vi.useRealTimers()
    }
  })

  it('rejects when element is not found', async () => {
    const { bridge } = freshBridge()
    const result = await bridge.executeCommand({
      _ui_command: true,
      command: 'highlight',
      selector: '.nope',
    })
    expect(result.success).toBe(false)
    expect(result.error).toMatch(/not found/i)
  })
})

// ---------------------------------------------------------------------------
// open_modal / close_modal
// ---------------------------------------------------------------------------

describe('open_modal / close_modal commands', () => {
  it('invokes the registered openModal function when present', async () => {
    const { bridge, openModal } = freshBridge()
    const result = await bridge.executeCommand({
      _ui_command: true,
      command: 'open_modal',
      modal_type: 'agent_picker',
      entity_id: '42',
    })
    expect(openModal).toHaveBeenCalledWith('agent_picker', '42', undefined)
    expect(result.success).toBe(true)
    expect(result.modal_opened).toBe('agent_picker')
  })

  it('rejects when modal_type is missing', async () => {
    const { bridge } = freshBridge()
    const result = await bridge.executeCommand({
      _ui_command: true,
      command: 'open_modal',
    })
    expect(result.success).toBe(false)
    expect(result.error).toMatch(/modal_type/)
  })

  it('invokes closeModal', async () => {
    const { bridge, closeModal } = freshBridge()
    const result = await bridge.executeCommand({
      _ui_command: true,
      command: 'close_modal',
    })
    expect(closeModal).toHaveBeenCalled()
    expect(result.success).toBe(true)
  })
})

// ---------------------------------------------------------------------------
// open_custom_field_form (window event path)
// ---------------------------------------------------------------------------

describe('open_custom_field_form command', () => {
  it('dispatches agent-open-custom-field-form window event with full detail', async () => {
    const handler = vi.fn()
    window.addEventListener('agent-open-custom-field-form', handler as any)

    const { bridge } = freshBridge()
    const result = await bridge.executeCommand({
      _ui_command: true,
      command: 'open_custom_field_form',
      entity_type: 'task',
      entity_id: 9,
      title: 'Triage',
      context_message: 'Pick a priority',
      field_names: ['priority', 'note'],
      ecosystem_id: 1,
    })

    expect(handler).toHaveBeenCalledTimes(1)
    const ce = (handler.mock.calls[0][0] as CustomEvent).detail
    expect(ce).toEqual({
      entity_type: 'task',
      entity_id: 9,
      title: 'Triage',
      context_message: 'Pick a priority',
      field_names: ['priority', 'note'],
      ecosystem_id: 1,
    })
    expect(result.form_opened).toBe(true)

    window.removeEventListener('agent-open-custom-field-form', handler as any)
  })

  it('rejects when entity_type is missing', async () => {
    const { bridge } = freshBridge()
    const result = await bridge.executeCommand({
      _ui_command: true,
      command: 'open_custom_field_form',
    })
    expect(result.success).toBe(false)
    expect(result.error).toMatch(/entity_type/)
  })
})

// ---------------------------------------------------------------------------
// toast / toggle_sidebar / execute_action
// ---------------------------------------------------------------------------

describe('toast command', () => {
  it('forwards to showToast with severity and duration', async () => {
    const { bridge, showToast } = freshBridge()
    const result = await bridge.executeCommand({
      _ui_command: true,
      command: 'toast',
      message: 'Saved',
      severity: 'success',
      duration_ms: 2000,
    })
    expect(showToast).toHaveBeenCalledWith('Saved', 'success', 2000)
    expect(result.success).toBe(true)
  })

  it('defaults severity to info and duration to 4000', async () => {
    const { bridge, showToast } = freshBridge()
    await bridge.executeCommand({
      _ui_command: true,
      command: 'toast',
      message: 'hi',
    })
    expect(showToast).toHaveBeenCalledWith('hi', 'info', 4000)
  })

  it('rejects toast with no message', async () => {
    const { bridge } = freshBridge()
    const result = await bridge.executeCommand({
      _ui_command: true,
      command: 'toast',
    })
    expect(result.success).toBe(false)
    expect(result.error).toMatch(/message/)
  })
})

describe('toggle_sidebar command', () => {
  it('forwards an explicit open value', async () => {
    const { bridge, toggleSidebar } = freshBridge()
    await bridge.executeCommand({
      _ui_command: true,
      command: 'toggle_sidebar',
      open: true,
    })
    expect(toggleSidebar).toHaveBeenCalledWith(true)
  })

  it('forwards undefined when open is omitted (toggle semantics)', async () => {
    const { bridge, toggleSidebar } = freshBridge()
    await bridge.executeCommand({
      _ui_command: true,
      command: 'toggle_sidebar',
    })
    expect(toggleSidebar).toHaveBeenCalledWith(undefined)
  })
})

describe('execute_action command', () => {
  it('drives the registered executor when a path is set', async () => {
    const { bridge, executeAction } = freshBridge()
    await bridge.executeCommand({
      _ui_command: true,
      command: 'execute_action',
      action: 'archive',
      parameters: { id: 1 },
    })
    expect(executeAction).toHaveBeenCalledWith('archive', { id: 1 })
  })

  it('rejects when no action name is provided', async () => {
    const { bridge } = freshBridge()
    const result = await bridge.executeCommand({
      _ui_command: true,
      command: 'execute_action',
    })
    expect(result.success).toBe(false)
    expect(result.error).toMatch(/action/)
  })
})

// ---------------------------------------------------------------------------
// get_page_state
// ---------------------------------------------------------------------------

describe('get_page_state command', () => {
  it('returns the current page state', async () => {
    const { bridge } = freshBridge()
    bridge.updatePageState({
      path: '/discover',
      pageType: 'discover',
      availableActions: ['search'],
      webmcpTools: ['laborforge_search_ecosystems'],
      visibleElements: [],
    })
    const result = await bridge.executeCommand({
      _ui_command: true,
      command: 'get_page_state',
    })
    expect(result.success).toBe(true)
    expect(result.pageType).toBe('discover')
    expect(result.availableActions).toEqual(['search'])
  })
})

// ---------------------------------------------------------------------------
// unknown command
// ---------------------------------------------------------------------------

describe('unknown command', () => {
  it('returns a structured error rather than throwing', async () => {
    const { bridge } = freshBridge()
    const result = await bridge.executeCommand({
      _ui_command: true,
      command: 'totally_made_up' as any,
    })
    expect(result.success).toBe(false)
    expect(result.error).toMatch(/Unknown command/)
  })
})
