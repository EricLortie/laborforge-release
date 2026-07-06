# Agent UI Control & Navigation Plan

## Overview

Enable internal LaborForge agents to control the UI during voice conversations, including:
1. Navigate between pages
2. Use WebMCP tools based on current page context
3. Receive real-time page state updates

This creates a "co-browsing" experience where the agent guides the user through the platform.

---

## Architecture

### Component Flow

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              FRONTEND                                        │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  ┌──────────────────┐    ┌──────────────────┐    ┌──────────────────────┐   │
│  │  Voice Provider  │    │  UIControlBridge │    │   WebMCPBridge       │   │
│  │  (LiveKit/WS)    │◄───┤  (New Component) │───►│   (Existing)         │   │
│  └────────┬─────────┘    └────────┬─────────┘    └──────────────────────┘   │
│           │                       │                                          │
│           │ onAgentCommand()      │ executeNavigation()                      │
│           │                       │ executePageTool()                        │
│           ▼                       ▼                                          │
│  ┌──────────────────┐    ┌──────────────────┐                               │
│  │  VoiceService    │    │  React Router    │                               │
│  │  (receives cmds) │    │  navigate()      │                               │
│  └──────────────────┘    └──────────────────┘                               │
│                                                                              │
└──────────────────────────────────────────────────────────────────────────────┘
                                    │
                    WebSocket / Tool Results
                                    │
┌──────────────────────────────────────────────────────────────────────────────┐
│                              BACKEND                                          │
├──────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  ┌──────────────────┐    ┌──────────────────┐    ┌──────────────────────┐   │
│  │  Voice Handler   │    │  UI Control      │    │  WebMCP Gateway      │   │
│  │  (existing)      │◄───┤  MCP Server      │───►│  MCP Server          │   │
│  └──────────────────┘    │  (NEW)           │    │  (existing)          │   │
│                          └──────────────────┘    └──────────────────────┘   │
│                                                                              │
│  ┌──────────────────────────────────────────────────────────────────────────┐│
│  │                    UnifiedPromptBuilder                                  ││
│  │  + _build_page_context()      ← NEW: Inject current page + tools         ││
│  │  + _build_ui_control_tools()  ← NEW: Navigation tool guidance            ││
│  └──────────────────────────────────────────────────────────────────────────┘│
│                                                                              │
└──────────────────────────────────────────────────────────────────────────────┘
```

---

## Phase 1: UI Control MCP Server

### New Server: `modules/mcp_servers/ui_control/server.py`

```python
"""
UI Control MCP Server

Provides tools for agents to control the frontend UI during conversations.
Commands are sent via tool results and executed by the frontend UIControlBridge.
"""

from modules.mcp_servers._framework.base_server import BaseMCPServer
from modules.mcp_servers._framework.decorators import mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

class UIControlServer(BaseMCPServer):
    """Server for agent-driven UI control."""

    SERVER_NAME = "ui-control"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Control frontend UI during voice conversations"

    @mcp_tool(
        name="navigate_to_page",
        description=(
            "Navigate the user's browser to a specific page. Use this to guide "
            "users through the platform during voice conversations. The user will "
            "see the page change in real-time."
        ),
        confirmation_required=True,
        estimated_duration=DurationEstimate.INSTANT
    )
    async def _navigate_to_page(
        self,
        path: str,
        reason: str = None,
        ecosystem_id: int = None,
    ) -> dict:
        """
        Navigate to a page.

        Args:
            path: The URL path to navigate to (e.g., "/discover/ecosystem/admin")
            reason: Why navigating (shown to user, e.g., "Let me show you the admin ecosystem")

        Returns:
            UI command for frontend execution
        """
        return {
            "_ui_command": True,
            "command": "navigate",
            "path": path,
            "reason": reason,
            "announce": f"Navigating to {path}" if not reason else reason
        }

    @mcp_tool(
        name="scroll_to_section",
        description="Scroll the page to a specific section or element.",
        estimated_duration=DurationEstimate.INSTANT
    )
    async def _scroll_to_section(
        self,
        section_id: str = None,
        section_name: str = None,
        ecosystem_id: int = None,
    ) -> dict:
        """Scroll to a page section."""
        return {
            "_ui_command": True,
            "command": "scroll",
            "section_id": section_id,
            "section_name": section_name
        }

    @mcp_tool(
        name="highlight_element",
        description=(
            "Highlight an element on the page to draw the user's attention. "
            "Useful for pointing out specific features during explanations."
        ),
        estimated_duration=DurationEstimate.INSTANT
    )
    async def _highlight_element(
        self,
        selector: str = None,
        element_type: str = None,  # "agent-card", "ecosystem-card", "button", etc.
        element_id: str = None,
        duration_ms: int = 3000,
        ecosystem_id: int = None,
    ) -> dict:
        """Highlight a UI element."""
        return {
            "_ui_command": True,
            "command": "highlight",
            "selector": selector,
            "element_type": element_type,
            "element_id": element_id,
            "duration_ms": duration_ms
        }

    @mcp_tool(
        name="open_modal",
        description="Open a modal or dialog to show detailed information.",
        estimated_duration=DurationEstimate.INSTANT
    )
    async def _open_modal(
        self,
        modal_type: str,  # "agent-detail", "ecosystem-detail", "content-preview"
        entity_id: str = None,
        entity_slug: str = None,
        ecosystem_id: int = None,
    ) -> dict:
        """Open a modal."""
        return {
            "_ui_command": True,
            "command": "open_modal",
            "modal_type": modal_type,
            "entity_id": entity_id,
            "entity_slug": entity_slug
        }

    @mcp_tool(
        name="get_current_page_state",
        description=(
            "Get information about the current page the user is viewing. "
            "Returns page path, available actions, and visible elements."
        ),
        read_only=True,
        estimated_duration=DurationEstimate.INSTANT
    )
    async def _get_current_page_state(
        self,
        ecosystem_id: int = None,
    ) -> dict:
        """
        Request current page state from frontend.

        Note: This returns a request marker. The actual page state
        is injected by the frontend UIControlBridge before the agent
        sees the tool result.
        """
        return {
            "_ui_command": True,
            "command": "get_page_state",
            "_requires_frontend_response": True
        }

    @mcp_tool(
        name="execute_page_action",
        description=(
            "Execute an action available on the current page. Actions are "
            "discovered via get_current_page_state. Examples: 'search', "
            "'filter', 'sort', 'select_tab'."
        ),
        confirmation_required=True,
        estimated_duration=DurationEstimate.FAST
    )
    async def _execute_page_action(
        self,
        action: str,
        parameters: dict = None,
        ecosystem_id: int = None,
    ) -> dict:
        """Execute a page action."""
        return {
            "_ui_command": True,
            "command": "execute_action",
            "action": action,
            "parameters": parameters or {}
        }
```

---

## Phase 2: Frontend UIControlBridge

### New Component: `frontend/src/webmcp/UIControlBridge.ts`

```typescript
/**
 * UIControlBridge - Handles agent UI control commands
 *
 * Listens for _ui_command markers in tool results and executes
 * corresponding UI actions (navigation, scrolling, highlighting).
 */

import { useNavigate } from 'react-router-dom'

export interface UICommand {
  _ui_command: true
  command: 'navigate' | 'scroll' | 'highlight' | 'open_modal' | 'get_page_state' | 'execute_action'
  [key: string]: any
}

export interface PageState {
  path: string
  pageType: string  // 'discover', 'ecosystem-detail', 'agent-detail', etc.
  ecosystemSlug?: string
  availableActions: string[]
  webmcpTools: string[]  // Tools registered for this page
  visibleElements: {
    type: string
    id?: string
    slug?: string
    name?: string
  }[]
}

export class UIControlBridge {
  private static instance: UIControlBridge
  private navigate: ((path: string) => void) | null = null
  private currentPageState: PageState | null = null
  private onPageStateRequest: (() => PageState) | null = null
  private highlightTimeout: number | null = null

  private constructor() {}

  static getInstance(): UIControlBridge {
    if (!this.instance) {
      this.instance = new UIControlBridge()
    }
    return this.instance
  }

  /**
   * Set the React Router navigate function
   */
  setNavigate(navigate: (path: string) => void): void {
    this.navigate = navigate
  }

  /**
   * Set callback to get current page state
   */
  setPageStateProvider(provider: () => PageState): void {
    this.onPageStateRequest = provider
  }

  /**
   * Update current page state (called by useUIControl hook)
   */
  updatePageState(state: PageState): void {
    this.currentPageState = state
  }

  /**
   * Check if a tool result contains a UI command
   */
  isUICommand(result: any): result is UICommand {
    return result && result._ui_command === true
  }

  /**
   * Execute a UI command from agent tool result
   */
  async executeCommand(command: UICommand): Promise<any> {
    switch (command.command) {
      case 'navigate':
        return this.handleNavigate(command)
      case 'scroll':
        return this.handleScroll(command)
      case 'highlight':
        return this.handleHighlight(command)
      case 'open_modal':
        return this.handleOpenModal(command)
      case 'get_page_state':
        return this.handleGetPageState()
      case 'execute_action':
        return this.handleExecuteAction(command)
      default:
        console.warn('[UIControl] Unknown command:', command.command)
        return { error: 'Unknown command' }
    }
  }

  private handleNavigate(command: UICommand): any {
    if (!this.navigate) {
      return { error: 'Navigation not available' }
    }

    const { path, reason, announce } = command

    // Announce navigation if voice is active
    if (announce) {
      this.announceAction(announce)
    }

    this.navigate(path)

    return {
      success: true,
      navigated_to: path,
      reason
    }
  }

  private handleScroll(command: UICommand): any {
    const { section_id, section_name } = command

    const element = section_id
      ? document.getElementById(section_id)
      : section_name
        ? document.querySelector(`[data-section="${section_name}"]`)
        : null

    if (element) {
      element.scrollIntoView({ behavior: 'smooth', block: 'center' })
      return { success: true, scrolled_to: section_id || section_name }
    }

    return { error: 'Section not found' }
  }

  private handleHighlight(command: UICommand): any {
    const { selector, element_type, element_id, duration_ms } = command

    // Clear previous highlight
    if (this.highlightTimeout) {
      clearTimeout(this.highlightTimeout)
      document.querySelectorAll('.agent-highlight').forEach(el => {
        el.classList.remove('agent-highlight')
      })
    }

    // Find element
    let element: Element | null = null
    if (selector) {
      element = document.querySelector(selector)
    } else if (element_type && element_id) {
      element = document.querySelector(`[data-${element_type}-id="${element_id}"]`)
    }

    if (element) {
      element.classList.add('agent-highlight')
      element.scrollIntoView({ behavior: 'smooth', block: 'center' })

      this.highlightTimeout = window.setTimeout(() => {
        element?.classList.remove('agent-highlight')
      }, duration_ms || 3000)

      return { success: true, highlighted: true }
    }

    return { error: 'Element not found' }
  }

  private handleOpenModal(command: UICommand): any {
    const { modal_type, entity_id, entity_slug } = command

    // Dispatch custom event for modal handling
    const event = new CustomEvent('agent-open-modal', {
      detail: { modal_type, entity_id, entity_slug }
    })
    window.dispatchEvent(event)

    return { success: true, modal_opened: modal_type }
  }

  private handleGetPageState(): PageState {
    if (this.onPageStateRequest) {
      return this.onPageStateRequest()
    }
    return this.currentPageState || {
      path: window.location.pathname,
      pageType: 'unknown',
      availableActions: [],
      webmcpTools: [],
      visibleElements: []
    }
  }

  private handleExecuteAction(command: UICommand): any {
    const { action, parameters } = command

    // Dispatch custom event for action execution
    const event = new CustomEvent('agent-execute-action', {
      detail: { action, parameters }
    })
    window.dispatchEvent(event)

    return { success: true, action_executed: action }
  }

  private announceAction(text: string): void {
    // For screen readers and voice feedback
    const announcement = document.createElement('div')
    announcement.setAttribute('role', 'status')
    announcement.setAttribute('aria-live', 'polite')
    announcement.className = 'sr-only'
    announcement.textContent = text
    document.body.appendChild(announcement)
    setTimeout(() => announcement.remove(), 1000)
  }
}

export const getUIControlBridge = () => UIControlBridge.getInstance()
```

---

## Phase 3: React Hook for Page Control

### New Hook: `frontend/src/webmcp/useUIControl.ts`

```typescript
/**
 * React hook for UI control integration
 *
 * Provides page state to agents and handles UI commands.
 * Use alongside useWebMCP for full agent-driven navigation.
 */

import { useEffect, useCallback, useRef } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { UIControlBridge, PageState } from './UIControlBridge'
import { WebMCPBridge } from './WebMCPBridge'

interface UseUIControlOptions {
  pageType: string
  ecosystemSlug?: string
  availableActions?: string[]
  visibleElements?: PageState['visibleElements']
}

export function useUIControl(options: UseUIControlOptions): void {
  const location = useLocation()
  const navigate = useNavigate()
  const bridgeRef = useRef<UIControlBridge | null>(null)
  const webmcpRef = useRef<WebMCPBridge | null>(null)

  // Initialize bridges
  useEffect(() => {
    bridgeRef.current = UIControlBridge.getInstance()
    bridgeRef.current.setNavigate(navigate)

    if ('modelContext' in navigator) {
      webmcpRef.current = WebMCPBridge.getInstance()
    }
  }, [navigate])

  // Update page state when options change
  useEffect(() => {
    if (!bridgeRef.current) return

    const pageState: PageState = {
      path: location.pathname,
      pageType: options.pageType,
      ecosystemSlug: options.ecosystemSlug,
      availableActions: options.availableActions || [],
      webmcpTools: webmcpRef.current?.getToolNames() || [],
      visibleElements: options.visibleElements || []
    }

    bridgeRef.current.updatePageState(pageState)

    // Set up page state provider
    bridgeRef.current.setPageStateProvider(() => pageState)
  }, [
    location.pathname,
    options.pageType,
    options.ecosystemSlug,
    options.availableActions,
    options.visibleElements
  ])
}

/**
 * Hook to process tool results for UI commands
 * Use in voice/chat components that receive tool results
 */
export function useUICommandProcessor() {
  const bridge = UIControlBridge.getInstance()

  const processToolResult = useCallback(async (result: any): Promise<any> => {
    if (bridge.isUICommand(result)) {
      return await bridge.executeCommand(result)
    }
    return result
  }, [bridge])

  return { processToolResult }
}
```

---

## Phase 4: Voice Service Integration

### Modify: `frontend/src/services/voiceService.ts`

Add UI command processing to voice message handling:

```typescript
// In handleMessage() or where tool results are processed:

import { getUIControlBridge } from '../webmcp/UIControlBridge'

// When processing agent response with tool usage:
if (data.tool_usage_details) {
  const uiControlBridge = getUIControlBridge()

  for (const tool of data.tool_usage_details) {
    if (tool.result && uiControlBridge.isUICommand(tool.result)) {
      // Execute UI command
      const uiResult = await uiControlBridge.executeCommand(tool.result)

      // Update tool result with UI execution status
      tool.ui_execution = uiResult
    }
  }
}
```

---

## Phase 5: Prompt Integration

### Add to UnifiedPromptBuilder

```python
# In unified_prompt_builder.py

def _build_ui_control_context(self) -> str:
    """Build UI control guidance for voice conversations."""

    # Only include for voice conversations
    modality = self.context.get("modality")
    if modality not in ("voice", "video"):
        return ""

    page_context = self.context.get("page_context", {})
    if not page_context:
        return ""

    page_type = page_context.get("page_type", "unknown")
    webmcp_tools = page_context.get("webmcp_tools", [])
    available_actions = page_context.get("available_actions", [])

    sections = [
        "## UI Control (Voice Session)",
        "",
        f"The user is currently viewing: **{page_context.get('path', 'unknown')}** ({page_type})",
        "",
    ]

    if webmcp_tools:
        sections.extend([
            "### Page Tools Available",
            "You can use these tools that work with the current page:",
            "",
            *[f"- `{tool}`" for tool in webmcp_tools[:10]],
            "",
        ])

    if available_actions:
        sections.extend([
            "### Available Page Actions",
            "The user can perform these actions on this page:",
            "",
            *[f"- {action}" for action in available_actions],
            "",
        ])

    sections.extend([
        "### Navigation Commands",
        "You can guide the user through the platform:",
        "",
        "- Use `navigate_to_page` to show them different pages",
        "- Use `highlight_element` to point out specific features",
        "- Use `scroll_to_section` to focus on content",
        "- Use `get_current_page_state` to see what's on screen",
        "",
        "When navigating, explain what you're showing and why.",
        'Example: "Let me show you the ecosystems page..." [navigate]',
    ])

    return "\n".join(sections)
```

---

## Phase 6: Page State Messaging

### Frontend sends page state with messages

```typescript
// In voice message sending or conversation context:

interface MessageWithPageContext {
  content: string
  page_context?: {
    path: string
    page_type: string
    ecosystem_slug?: string
    webmcp_tools: string[]
    available_actions: string[]
    visible_elements: {
      type: string
      id?: string
      name?: string
    }[]
  }
}

// When sending voice transcription:
const pageState = getUIControlBridge().getCurrentPageState()

await sendMessage({
  content: transcribedText,
  page_context: pageState
})
```

---

## Implementation Order

| Phase | Component | Priority | Dependencies |
|-------|-----------|----------|--------------|
| 1 | UI Control MCP Server | High | None |
| 2 | UIControlBridge (frontend) | High | Phase 1 |
| 3 | useUIControl hook | High | Phase 2 |
| 4 | Voice service integration | High | Phase 2, 3 |
| 5 | Prompt builder integration | Medium | Phase 1 |
| 6 | Page state messaging | Medium | Phase 3 |
| 7 | CSS for highlights | Low | Phase 2 |
| 8 | Modal event handlers | Low | Phase 2 |

---

## CSS for Agent Highlights

```css
/* frontend/src/styles/agent-ui-control.css */

.agent-highlight {
  animation: agent-pulse 1.5s ease-in-out infinite;
  box-shadow: 0 0 0 4px var(--primary-color, #2196f3) !important;
  position: relative;
  z-index: 1000;
}

@keyframes agent-pulse {
  0%, 100% {
    box-shadow: 0 0 0 4px var(--primary-color, #2196f3);
  }
  50% {
    box-shadow: 0 0 0 8px rgba(33, 150, 243, 0.4);
  }
}

/* Screen reader only announcements */
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}
```

---

## Security Considerations

1. **Navigation whitelist**: Only allow navigation to public/authorized paths
2. **Rate limiting**: Limit UI commands per conversation (e.g., 10/minute)
3. **User confirmation**: Require confirmation for navigation in some contexts
4. **Audit logging**: Log all UI control commands for review
5. **Disable option**: Allow users to disable agent UI control

---

## Example Conversation Flow

```
User: "Show me what ecosystems are available"

Agent: [Internally calls get_current_page_state]
       [Sees user is on /discover/agents]
       [Calls navigate_to_page("/discover", "Let me take you to the ecosystems page")]

UI: Navigates to /discover

Agent: "Here's our ecosystem discovery page. You can see we have several
        ecosystems available. Let me highlight the Admin ecosystem for you."
       [Calls highlight_element(element_type="ecosystem-card", element_id="admin")]

UI: Highlights the Admin ecosystem card with pulsing border

Agent: "This is the Admin ecosystem - it contains all our system agents.
        Would you like me to open it so you can see the agents inside?"

User: "Yes please"

Agent: [Calls navigate_to_page("/discover/ecosystem/admin", "Opening the Admin ecosystem")]

UI: Navigates to /discover/ecosystem/admin

Agent: "Here you can see all 10 agents in the Admin ecosystem.
        There's the Admin Agent, Curator, Memory Manager, and more.
        Would you like to know more about any specific agent?"
```

---

## Future Enhancements

1. **Bidirectional state sync**: Agent sees UI state changes in real-time
2. **Form filling**: Agent can fill out forms on behalf of user
3. **Multi-step wizards**: Agent guides through complex workflows
4. **Visual feedback**: Agent can see screenshots of current page
5. **Collaborative editing**: Agent can edit content with user oversight
