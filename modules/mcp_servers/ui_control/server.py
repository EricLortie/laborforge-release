"""
UI Control MCP Server

Provides tools for agents to control the frontend UI during conversations.
Commands are sent via tool results and executed by the frontend UIControlBridge.

This enables "co-browsing" experiences where agents can guide users through
the platform during voice/video conversations.
"""

import logging
import posixpath
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


# Navigation path whitelist for security
ALLOWED_PATH_PATTERNS = [
    r"^/$",
    r"^/discover(?:/.*)?$",
    r"^/share(?:/.*)?$",
    r"^/login(?:/.*)?$",
    r"^/my(?:/.*)?$",
    r"^/status$",
    r"^/dashboard$",
    r"^/ecosystem/[^/?#]+(?:/.*)?$",
]


class UIControlServer(BaseMCPServer):
    """
    MCP Server for agent-driven UI control.

    Provides tools that return UI commands to be executed by the frontend
    UIControlBridge. Used primarily during voice/video conversations to
    create guided navigation experiences.

    Security:
    - Navigation is restricted to whitelisted paths
    - Commands require user consent via confirmationRequired annotations
    - Rate limiting prevents command spam
    """

    SERVER_NAME = "ui-control"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Control frontend UI during voice conversations"

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """Initialize the UI Control server."""
        super().__init__(config)
        logger.info(f"UIControlServer initialized: {self.SERVER_NAME} v{self.SERVER_VERSION}")

    def _normalize_and_validate_path(self, path: str) -> Optional[str]:
        """
        Normalize and validate that a navigation path is allowed.

        Security measure to prevent navigation to arbitrary URLs.
        """
        if not path:
            return None

        parts = urlsplit(path)
        if parts.scheme or parts.netloc:
            return None
        if not parts.path.startswith("/"):
            return None
        if ".." in parts.path.split("/"):
            return None

        normalized_path = posixpath.normpath(parts.path)
        if not normalized_path.startswith("/"):
            return None

        candidate = normalized_path
        if parts.query:
            candidate = f"{candidate}?{parts.query}"
        if parts.fragment:
            candidate = f"{candidate}#{parts.fragment}"

        import re
        allowed = any(re.match(pattern, normalized_path) for pattern in ALLOWED_PATH_PATTERNS)
        return candidate if allowed else None

    @mcp_tool(
        name="navigate_to_page",
        title="Navigate to Page",
        description=(
            "Navigate the user's browser to a specific page. Use this to guide "
            "users through the platform during voice conversations. The user will "
            "see the page change in real-time. Only navigate when it helps the "
            "conversation - always explain what you're showing and why."
        ),
        confirmation_required=True,
        estimated_duration=DurationEstimate.INSTANT,
    )
    async def _navigate_to_page(
        self,
        path: str,
        reason: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Navigate to a page.

        Args:
            path: The URL path to navigate to (e.g., "/discover/ecosystem/admin")
            reason: Why navigating (shown to user, e.g., "Let me show you the admin ecosystem")

        Returns:
            UI command for frontend execution
        """
        # Validate path
        normalized_path = self._normalize_and_validate_path(path)
        if not normalized_path:
            return {
                "status": "error",
                "error": f"Navigation to '{path}' is not allowed",
                "allowed_patterns": ALLOWED_PATH_PATTERNS,
            }

        return {
            "_ui_command": True,
            "command": "navigate",
            "path": normalized_path,
            "reason": reason,
            "announce": reason or f"Navigating to {normalized_path}",
        }

    @mcp_tool(
        name="scroll_to_section",
        title="Scroll to Section",
        description="Scroll the page to a specific section or element by ID or name.",
        estimated_duration=DurationEstimate.INSTANT,
    )
    async def _scroll_to_section(
        self,
        section_id: Optional[str] = None,
        section_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Scroll to a page section.

        Args:
            section_id: HTML element ID to scroll to
            section_name: Data-section attribute value to scroll to
        """
        if not section_id and not section_name:
            return {
                "status": "error",
                "error": "Either section_id or section_name must be provided",
            }

        return {
            "_ui_command": True,
            "command": "scroll",
            "section_id": section_id,
            "section_name": section_name,
        }

    @mcp_tool(
        name="highlight_element",
        title="Highlight Element",
        description=(
            "Highlight an element on the page to draw the user's attention. "
            "Useful for pointing out specific features, cards, or buttons "
            "during explanations. The highlight pulses for visibility."
        ),
        estimated_duration=DurationEstimate.INSTANT,
    )
    async def _highlight_element(
        self,
        selector: Optional[str] = None,
        element_type: Optional[str] = None,
        element_id: Optional[str] = None,
        duration_ms: int = 3000,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Highlight a UI element.

        Args:
            selector: CSS selector for the element
            element_type: Type of element (e.g., "agent-card", "ecosystem-card", "button")
            element_id: ID of the specific element (used with element_type)
            duration_ms: How long to show highlight (default 3000ms)
        """
        if not selector and not (element_type and element_id):
            return {
                "status": "error",
                "error": "Either selector OR (element_type AND element_id) must be provided",
            }

        return {
            "_ui_command": True,
            "command": "highlight",
            "selector": selector,
            "element_type": element_type,
            "element_id": element_id,
            "duration_ms": min(duration_ms, 10000),  # Cap at 10 seconds
        }

    @mcp_tool(
        name="open_modal",
        title="Open Modal",
        description="Open a modal or dialog to show detailed information about an entity.",
        estimated_duration=DurationEstimate.INSTANT,
    )
    async def _open_modal(
        self,
        modal_type: str,
        entity_id: Optional[str] = None,
        entity_slug: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Open a modal dialog.

        Args:
            modal_type: Type of modal ("agent-detail", "ecosystem-detail", "content-preview")
            entity_id: ID of the entity to display
            entity_slug: Slug of the entity to display
        """
        valid_modal_types = [
            "agent-detail",
            "ecosystem-detail",
            "content-preview",
            "room-detail",
            "user-profile",
        ]

        if modal_type not in valid_modal_types:
            return {
                "status": "error",
                "error": f"Invalid modal_type. Must be one of: {valid_modal_types}",
            }

        if not entity_id and not entity_slug:
            return {
                "status": "error",
                "error": "Either entity_id or entity_slug must be provided",
            }

        return {
            "_ui_command": True,
            "command": "open_modal",
            "modal_type": modal_type,
            "entity_id": entity_id,
            "entity_slug": entity_slug,
        }

    @mcp_tool(
        name="close_modal",
        title="Close Modal",
        description="Close any open modal dialogs.",
        estimated_duration=DurationEstimate.INSTANT,
    )
    async def _close_modal(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Close the currently open modal."""
        return {
            "_ui_command": True,
            "command": "close_modal",
        }

    @mcp_tool(
        name="open_custom_field_form",
        title="Open Custom Field Form",
        description=(
            "Open an interactive form to capture custom field data for an entity. "
            "Use this when you want to guide users to fill in metadata about "
            "conversations, agents, or content. The form is generated dynamically "
            "based on the entity type's custom field definitions."
        ),
        confirmation_required=False,
        estimated_duration=DurationEstimate.INSTANT,
    )
    async def _open_custom_field_form(
        self,
        entity_type: str,
        entity_id: Optional[int] = None,
        context_message: Optional[str] = None,
        title: Optional[str] = None,
        field_names: Optional[List[str]] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Open a custom field form modal.

        Args:
            entity_type: Type of entity (conversation, agent, social_post, etc.)
            entity_id: Optional ID of entity to pre-populate current values
            context_message: Message explaining why this form is being shown
            title: Custom title for the form
            field_names: Optional list of specific fields to show (default: all writable)
            ecosystem_id: Ecosystem context

        Returns:
            UI command to open the custom field form
        """
        valid_entity_types = [
            "conversation", "agent", "social_post", "social_room",
            "content", "user_profile", "task", "workflow", "campaign"
        ]

        if entity_type not in valid_entity_types:
            return {
                "status": "error",
                "error": f"Invalid entity_type. Must be one of: {valid_entity_types}",
            }

        return {
            "_ui_command": True,
            "command": "open_custom_field_form",
            "entity_type": entity_type,
            "entity_id": entity_id,
            "context_message": context_message,
            "title": title,
            "field_names": field_names,
            "ecosystem_id": ecosystem_id,
        }

    @mcp_tool(
        name="get_current_page_state",
        title="Get Page State",
        description=(
            "Get information about the current page the user is viewing. "
            "Returns page path, page type, available actions, and visible elements. "
            "Use this to understand what the user is looking at before deciding "
            "whether to navigate or highlight elements."
        ),
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.INSTANT,
    )
    async def _get_current_page_state(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Request current page state from frontend.

        Note: This returns a request marker. The actual page state
        is injected by the frontend UIControlBridge before the agent
        sees the tool result.
        """
        return {
            "_ui_command": True,
            "command": "get_page_state",
            "_requires_frontend_response": True,
        }

    @mcp_tool(
        name="execute_page_action",
        title="Execute Page Action",
        description=(
            "Execute an action available on the current page. Actions are "
            "discovered via get_current_page_state. Examples: 'search', "
            "'filter', 'sort', 'select_tab', 'toggle_view'."
        ),
        confirmation_required=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _execute_page_action(
        self,
        action: str,
        parameters: Optional[Dict[str, Any]] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Execute a page action.

        Args:
            action: Name of the action to execute
            parameters: Action-specific parameters
        """
        valid_actions = [
            "search",
            "filter",
            "sort",
            "select_tab",
            "toggle_view",
            "expand",
            "collapse",
            "refresh",
            "clear_filters",
        ]

        if action not in valid_actions:
            return {
                "status": "error",
                "error": f"Unknown action '{action}'. Valid actions: {valid_actions}",
            }

        return {
            "_ui_command": True,
            "command": "execute_action",
            "action": action,
            "parameters": parameters or {},
        }

    @mcp_tool(
        name="show_toast",
        title="Show Toast Notification",
        description=(
            "Show a brief toast notification to the user. Use for quick "
            "confirmations or status updates that don't require interaction."
        ),
        estimated_duration=DurationEstimate.INSTANT,
    )
    async def _show_toast(
        self,
        message: str,
        severity: str = "info",
        duration_ms: int = 4000,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Show a toast notification.

        Args:
            message: Message to display
            severity: Toast type ("info", "success", "warning", "error")
            duration_ms: How long to show toast (default 4000ms)
        """
        valid_severities = ["info", "success", "warning", "error"]
        if severity not in valid_severities:
            severity = "info"

        return {
            "_ui_command": True,
            "command": "toast",
            "message": message,
            "severity": severity,
            "duration_ms": min(duration_ms, 10000),  # Cap at 10 seconds
        }

    @mcp_tool(
        name="toggle_sidebar",
        title="Toggle Sidebar",
        description="Toggle the sidebar open or closed.",
        estimated_duration=DurationEstimate.INSTANT,
    )
    async def _toggle_sidebar(
        self,
        open: Optional[bool] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Toggle sidebar visibility.

        Args:
            open: If True, open sidebar. If False, close. If None, toggle.
        """
        return {
            "_ui_command": True,
            "command": "toggle_sidebar",
            "open": open,
        }

    @mcp_tool(
        name="capture_screenshot",
        title="Capture Screenshot",
        description=(
            "Capture a screenshot of the current page the user is viewing. "
            "Returns the screenshot as base64-encoded PNG. Use this to see "
            "exactly what the user sees, which can help with troubleshooting "
            "or understanding their context. The screenshot is captured by "
            "the frontend and returned to the agent."
        ),
        read_only=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _capture_screenshot(
        self,
        full_page: bool = False,
        selector: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Capture a screenshot of the current page.

        Args:
            full_page: If True, capture entire scrollable page. Default captures viewport.
            selector: Optional CSS selector to capture specific element only.

        Returns:
            UI command requesting screenshot from frontend.
            The frontend UIControlBridge will capture and return the image.
        """
        return {
            "_ui_command": True,
            "command": "capture_screenshot",
            "full_page": full_page,
            "selector": selector,
            "_requires_frontend_response": True,
        }

    @mcp_tool(
        name="get_page_accessibility_tree",
        title="Get Accessibility Tree",
        description=(
            "Get the accessibility tree of the current page. This provides a "
            "structured representation of the page content that's optimized "
            "for AI understanding. Includes element roles, names, and relationships."
        ),
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_accessibility_tree(
        self,
        include_hidden: bool = False,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get accessibility tree of current page.

        Args:
            include_hidden: Include hidden elements in the tree.

        Returns:
            UI command requesting accessibility tree from frontend.
        """
        return {
            "_ui_command": True,
            "command": "get_accessibility_tree",
            "include_hidden": include_hidden,
            "_requires_frontend_response": True,
        }
