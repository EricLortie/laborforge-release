# Computer Use Integration Specification

This document details the integration of Anthropic's Computer Use API for visual automation capabilities.

## Overview

Computer Use enables agents to:
- **See** what's on screen via screenshots
- **Interact** with GUIs through mouse and keyboard
- **Navigate** complex interfaces that lack APIs
- **Debug** visual issues and UI problems
- **Automate** manual testing workflows

## Anthropic Computer Use API

### API Capabilities

The Computer Use API (beta) provides three main tool types:

```python
# 1. Computer Tool - Screenshots and input
{
    "type": "computer_20241022",
    "name": "computer",
    "display_width_px": 1920,
    "display_height_px": 1080,
    "display_number": 0,  # For multi-monitor
}

# 2. Text Editor Tool - File editing
{
    "type": "text_editor_20241022",
    "name": "str_replace_editor",
}

# 3. Bash Tool - Command execution
{
    "type": "bash_20241022",
    "name": "bash",
}
```

### Integration Pattern

```python
# Using anthropic SDK with computer use
import anthropic
import base64

client = anthropic.Anthropic()

# Take screenshot and encode
screenshot = take_screenshot()
image_data = base64.standard_b64encode(screenshot).decode("utf-8")

# Send to Claude with computer use enabled
response = client.messages.create(
    model="claude-sonnet-4-20250514",
    max_tokens=4096,
    tools=[
        {
            "type": "computer_20241022",
            "name": "computer",
            "display_width_px": 1920,
            "display_height_px": 1080,
        }
    ],
    messages=[
        {
            "role": "user",
            "content": [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": image_data,
                    },
                },
                {
                    "type": "text",
                    "text": "Click the 'Submit' button",
                },
            ],
        }
    ],
)

# Handle tool use response
for block in response.content:
    if block.type == "tool_use":
        if block.name == "computer":
            action = block.input.get("action")
            if action == "mouse_move":
                move_mouse(block.input["coordinate"])
            elif action == "left_click":
                click_mouse()
            elif action == "type":
                type_text(block.input["text"])
            elif action == "screenshot":
                # Take new screenshot and continue conversation
                pass
```

## LaborForge Integration Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                           Agent Request                                  │
│  "Find and click the error message to see the full stack trace"        │
└─────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                      Computer Use MCP Server                             │
│  - Maintains display session                                             │
│  - Routes to Anthropic API                                               │
│  - Executes returned actions                                             │
│  - Manages action loop                                                   │
└─────────────────────────────────────────────────────────────────────────┘
                                    │
              ┌─────────────────────┼─────────────────────┐
              ▼                     ▼                     ▼
    ┌─────────────────┐   ┌─────────────────┐   ┌─────────────────┐
    │  Screenshot     │   │   Input         │   │   Display       │
    │  Capture        │   │   Execution     │   │   Management    │
    │  - mss/PIL      │   │   - pyautogui   │   │   - Xvfb        │
    │  - region crop  │   │   - pynput      │   │   - VNC         │
    └─────────────────┘   └─────────────────┘   └─────────────────┘
```

## MCP Server Implementation

### Tool Definitions

```python
# modules/mcp_servers/computer_use/server.py

from typing import Optional, Tuple, List, Dict, Any
from pydantic import BaseModel, Field
import base64
import asyncio
from datetime import datetime

import anthropic
from PIL import Image
import mss
import pyautogui


class ScreenshotResult(BaseModel):
    """Result of a screenshot operation."""
    image_base64: str
    width: int
    height: int
    timestamp: str
    region: Optional[Tuple[int, int, int, int]] = None


class ClickResult(BaseModel):
    """Result of a click operation."""
    success: bool
    x: int
    y: int
    button: str
    screenshot_after: Optional[str] = None


class TypeResult(BaseModel):
    """Result of a type operation."""
    success: bool
    text_typed: str
    screenshot_after: Optional[str] = None


class ScreenAnalysis(BaseModel):
    """Result of screen analysis."""
    description: str
    elements_found: List[Dict[str, Any]]
    suggested_actions: List[str]


class ComputerUseMCPServer:
    """
    MCP Server for Computer Use capabilities.

    Enables agents to see and interact with graphical interfaces
    using Anthropic's Computer Use API.
    """

    def __init__(
        self,
        db_session,
        ecosystem_id: int,
        display_width: int = 1920,
        display_height: int = 1080,
    ):
        self.db = db_session
        self.ecosystem_id = ecosystem_id
        self.display_width = display_width
        self.display_height = display_height
        self.client = anthropic.Anthropic()
        self._screenshot_cache = None
        self._cache_time = None

    # =========================================================================
    # Core Operations
    # =========================================================================

    async def take_screenshot(
        self,
        region: Optional[Tuple[int, int, int, int]] = None,
        display: int = 0,
    ) -> ScreenshotResult:
        """
        Capture a screenshot of the display.

        Args:
            region: Optional (x, y, width, height) to capture specific region
            display: Display number for multi-monitor setups

        Returns:
            ScreenshotResult with base64 encoded image
        """
        with mss.mss() as sct:
            if region:
                monitor = {
                    "left": region[0],
                    "top": region[1],
                    "width": region[2],
                    "height": region[3],
                }
            else:
                monitor = sct.monitors[display + 1]  # 0 is "all monitors"

            screenshot = sct.grab(monitor)
            img = Image.frombytes("RGB", screenshot.size, screenshot.bgra, "raw", "BGRX")

            # Convert to base64
            import io
            buffer = io.BytesIO()
            img.save(buffer, format="PNG")
            image_base64 = base64.standard_b64encode(buffer.getvalue()).decode("utf-8")

            self._screenshot_cache = image_base64
            self._cache_time = datetime.utcnow()

            return ScreenshotResult(
                image_base64=image_base64,
                width=img.width,
                height=img.height,
                timestamp=datetime.utcnow().isoformat(),
                region=region,
            )

    async def click(
        self,
        x: int,
        y: int,
        button: str = "left",
        clicks: int = 1,
        take_screenshot_after: bool = True,
    ) -> ClickResult:
        """
        Click at screen coordinates.

        Args:
            x: X coordinate
            y: Y coordinate
            button: "left", "right", or "middle"
            clicks: Number of clicks (1 = single, 2 = double)
            take_screenshot_after: Whether to capture screen after click

        Returns:
            ClickResult with success status
        """
        try:
            pyautogui.click(x=x, y=y, button=button, clicks=clicks)

            screenshot_after = None
            if take_screenshot_after:
                await asyncio.sleep(0.5)  # Wait for UI to update
                result = await self.take_screenshot()
                screenshot_after = result.image_base64

            return ClickResult(
                success=True,
                x=x,
                y=y,
                button=button,
                screenshot_after=screenshot_after,
            )
        except Exception as e:
            return ClickResult(
                success=False,
                x=x,
                y=y,
                button=button,
            )

    async def type_text(
        self,
        text: str,
        interval: float = 0.05,
        take_screenshot_after: bool = True,
    ) -> TypeResult:
        """
        Type text at current cursor position.

        Args:
            text: Text to type
            interval: Delay between keystrokes
            take_screenshot_after: Whether to capture screen after typing

        Returns:
            TypeResult with success status
        """
        try:
            pyautogui.typewrite(text, interval=interval)

            screenshot_after = None
            if take_screenshot_after:
                await asyncio.sleep(0.3)
                result = await self.take_screenshot()
                screenshot_after = result.image_base64

            return TypeResult(
                success=True,
                text_typed=text,
                screenshot_after=screenshot_after,
            )
        except Exception as e:
            return TypeResult(
                success=False,
                text_typed=text,
            )

    async def press_key(
        self,
        key: str,
    ) -> Dict[str, Any]:
        """
        Press a keyboard key or combination.

        Args:
            key: Key name or combination (e.g., "enter", "ctrl+c", "alt+tab")

        Returns:
            Result with success status
        """
        try:
            if "+" in key:
                # Key combination
                keys = key.split("+")
                pyautogui.hotkey(*keys)
            else:
                pyautogui.press(key)

            return {"success": True, "key": key}
        except Exception as e:
            return {"success": False, "key": key, "error": str(e)}

    async def move_mouse(
        self,
        x: int,
        y: int,
        duration: float = 0.25,
    ) -> Dict[str, Any]:
        """
        Move mouse to coordinates.

        Args:
            x: X coordinate
            y: Y coordinate
            duration: Movement duration in seconds

        Returns:
            Result with success status
        """
        try:
            pyautogui.moveTo(x, y, duration=duration)
            return {"success": True, "x": x, "y": y}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def scroll(
        self,
        direction: str,
        amount: int = 3,
    ) -> Dict[str, Any]:
        """
        Scroll the display.

        Args:
            direction: "up", "down", "left", or "right"
            amount: Number of scroll units

        Returns:
            Result with success status
        """
        try:
            if direction == "up":
                pyautogui.scroll(amount)
            elif direction == "down":
                pyautogui.scroll(-amount)
            elif direction == "left":
                pyautogui.hscroll(-amount)
            elif direction == "right":
                pyautogui.hscroll(amount)

            return {"success": True, "direction": direction, "amount": amount}
        except Exception as e:
            return {"success": False, "error": str(e)}

    # =========================================================================
    # AI-Powered Operations
    # =========================================================================

    async def analyze_screen(
        self,
        question: str = "What is on the screen?",
        screenshot: Optional[str] = None,
    ) -> ScreenAnalysis:
        """
        Use Claude's vision to analyze screen content.

        Args:
            question: What to analyze about the screen
            screenshot: Optional base64 screenshot (takes new one if not provided)

        Returns:
            ScreenAnalysis with description and elements
        """
        if not screenshot:
            result = await self.take_screenshot()
            screenshot = result.image_base64

        response = self.client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=2048,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/png",
                                "data": screenshot,
                            },
                        },
                        {
                            "type": "text",
                            "text": f"""Analyze this screenshot and answer: {question}

Also provide:
1. A list of UI elements you can see (buttons, inputs, text, etc.)
2. Suggested actions that could be taken

Format your response as JSON:
{{
    "description": "...",
    "elements_found": [
        {{"type": "button", "text": "Submit", "approximate_location": "bottom-right"}},
        ...
    ],
    "suggested_actions": ["click Submit button", "scroll down", ...]
}}""",
                        },
                    ],
                }
            ],
        )

        # Parse response
        import json
        try:
            content = response.content[0].text
            # Extract JSON from response
            if "```json" in content:
                content = content.split("```json")[1].split("```")[0]
            elif "```" in content:
                content = content.split("```")[1].split("```")[0]

            data = json.loads(content)
            return ScreenAnalysis(**data)
        except (json.JSONDecodeError, IndexError, KeyError):
            return ScreenAnalysis(
                description=response.content[0].text,
                elements_found=[],
                suggested_actions=[],
            )

    async def find_and_click(
        self,
        target_description: str,
        max_attempts: int = 3,
    ) -> Dict[str, Any]:
        """
        Use vision to find a UI element and click it.

        Args:
            target_description: What to find (e.g., "the Save button", "the red X")
            max_attempts: Maximum attempts to find element

        Returns:
            Result with success status and actions taken
        """
        for attempt in range(max_attempts):
            # Take screenshot
            screenshot_result = await self.take_screenshot()

            # Ask Claude to find the element
            response = self.client.messages.create(
                model="claude-sonnet-4-20250514",
                max_tokens=1024,
                tools=[
                    {
                        "type": "computer_20241022",
                        "name": "computer",
                        "display_width_px": self.display_width,
                        "display_height_px": self.display_height,
                    }
                ],
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": "image/png",
                                    "data": screenshot_result.image_base64,
                                },
                            },
                            {
                                "type": "text",
                                "text": f"Find and click: {target_description}",
                            },
                        ],
                    }
                ],
            )

            # Execute returned actions
            for block in response.content:
                if block.type == "tool_use" and block.name == "computer":
                    action = block.input.get("action")

                    if action == "left_click":
                        coord = block.input.get("coordinate", [0, 0])
                        click_result = await self.click(
                            x=coord[0],
                            y=coord[1],
                        )
                        if click_result.success:
                            return {
                                "success": True,
                                "action": "clicked",
                                "target": target_description,
                                "coordinates": coord,
                                "attempt": attempt + 1,
                            }

                    elif action == "screenshot":
                        # Claude wants another screenshot, continue loop
                        continue

            await asyncio.sleep(0.5)

        return {
            "success": False,
            "action": "not_found",
            "target": target_description,
            "attempts": max_attempts,
        }

    async def fill_form(
        self,
        form_data: Dict[str, str],
        submit: bool = True,
    ) -> Dict[str, Any]:
        """
        Fill a form by identifying fields visually.

        Args:
            form_data: Dict of label -> value pairs
            submit: Whether to submit the form after filling

        Returns:
            Result with fields filled and success status
        """
        results = []

        for label, value in form_data.items():
            # Find and click the field
            find_result = await self.find_and_click(f"input field labeled '{label}'")

            if find_result["success"]:
                # Type the value
                type_result = await self.type_text(value)
                results.append({
                    "field": label,
                    "filled": type_result.success,
                })
            else:
                results.append({
                    "field": label,
                    "filled": False,
                    "error": "Field not found",
                })

            await asyncio.sleep(0.3)

        # Submit if requested
        submit_result = None
        if submit:
            submit_result = await self.find_and_click("submit button")

        return {
            "success": all(r["filled"] for r in results),
            "fields": results,
            "submitted": submit_result["success"] if submit_result else None,
        }

    async def wait_for_element(
        self,
        element_description: str,
        timeout_seconds: int = 30,
        poll_interval: float = 1.0,
    ) -> Dict[str, Any]:
        """
        Wait for a UI element to appear.

        Args:
            element_description: What to wait for
            timeout_seconds: Maximum wait time
            poll_interval: How often to check

        Returns:
            Result with success and timing
        """
        import time
        start_time = time.time()

        while time.time() - start_time < timeout_seconds:
            screenshot_result = await self.take_screenshot()

            analysis = await self.analyze_screen(
                question=f"Is this element visible: {element_description}? Answer yes or no.",
                screenshot=screenshot_result.image_base64,
            )

            if "yes" in analysis.description.lower():
                return {
                    "success": True,
                    "element": element_description,
                    "found_after_seconds": time.time() - start_time,
                }

            await asyncio.sleep(poll_interval)

        return {
            "success": False,
            "element": element_description,
            "timeout_seconds": timeout_seconds,
        }

    # =========================================================================
    # MCP Tool Definitions
    # =========================================================================

    async def tool_take_screenshot(
        self,
        region: Optional[List[int]] = None,
        display: int = 0,
    ) -> Dict[str, Any]:
        """
        Take a screenshot of the display.

        Args:
            region: Optional [x, y, width, height] for specific region
            display: Display number (0 = primary)

        Returns:
            Screenshot as base64 with dimensions
        """
        region_tuple = tuple(region) if region else None
        result = await self.take_screenshot(region=region_tuple, display=display)
        return result.model_dump()

    async def tool_click(
        self,
        x: int,
        y: int,
        button: str = "left",
        clicks: int = 1,
    ) -> Dict[str, Any]:
        """
        Click at screen coordinates.

        Args:
            x: X coordinate
            y: Y coordinate
            button: "left", "right", or "middle"
            clicks: Number of clicks

        Returns:
            Click result with screenshot
        """
        result = await self.click(x, y, button, clicks)
        return result.model_dump()

    async def tool_type_text(
        self,
        text: str,
    ) -> Dict[str, Any]:
        """
        Type text at current cursor position.

        Args:
            text: Text to type

        Returns:
            Type result with screenshot
        """
        result = await self.type_text(text)
        return result.model_dump()

    async def tool_press_key(
        self,
        key: str,
    ) -> Dict[str, Any]:
        """
        Press a keyboard key or combination.

        Args:
            key: Key name (e.g., "enter", "ctrl+c", "alt+tab")

        Returns:
            Result with success status
        """
        return await self.press_key(key)

    async def tool_analyze_screen(
        self,
        question: str = "What is on the screen?",
    ) -> Dict[str, Any]:
        """
        Analyze the current screen using vision.

        Args:
            question: What to analyze

        Returns:
            Analysis with elements and suggested actions
        """
        result = await self.analyze_screen(question)
        return result.model_dump()

    async def tool_find_and_click(
        self,
        target: str,
        max_attempts: int = 3,
    ) -> Dict[str, Any]:
        """
        Find a UI element and click it.

        Args:
            target: Description of what to find (e.g., "the Save button")
            max_attempts: Maximum search attempts

        Returns:
            Result with coordinates and success
        """
        return await self.find_and_click(target, max_attempts)

    async def tool_fill_form(
        self,
        fields: Dict[str, str],
        submit: bool = True,
    ) -> Dict[str, Any]:
        """
        Fill a form by finding fields visually.

        Args:
            fields: Dict of field label -> value
            submit: Whether to submit after filling

        Returns:
            Result with fields filled
        """
        return await self.fill_form(fields, submit)

    async def tool_wait_for_element(
        self,
        element: str,
        timeout: int = 30,
    ) -> Dict[str, Any]:
        """
        Wait for a UI element to appear.

        Args:
            element: Description of element to wait for
            timeout: Maximum wait time in seconds

        Returns:
            Result with timing
        """
        return await self.wait_for_element(element, timeout)
```

## Use Cases

### 1. Visual Debugging

```yaml
# Workflow: Debug UI Error

nodes:
  - id: screenshot
    type: MCPToolCallNode
    data:
      tool: take_screenshot

  - id: analyze
    type: MCPToolCallNode
    data:
      tool: analyze_screen
      arguments:
        question: "Are there any error messages, warnings, or failed states visible?"

  - id: report
    type: AgentCallNode
    data:
      agent_slug: debugger
      prompt_template: |
        Based on this screen analysis:
        {{state.analysis}}

        1. Identify the root cause
        2. Suggest fixes
        3. Recommend tests to prevent regression
```

### 2. Automated UI Testing

```yaml
# Workflow: Login Flow Test

nodes:
  - id: navigate
    type: MCPToolCallNode
    data:
      tool: execute_command
      arguments:
        command: "open http://localhost:3000/login"

  - id: wait_for_form
    type: MCPToolCallNode
    data:
      tool: wait_for_element
      arguments:
        element: "login form with email and password fields"
        timeout: 10

  - id: fill_credentials
    type: MCPToolCallNode
    data:
      tool: fill_form
      arguments:
        fields:
          Email: "test@example.com"
          Password: "testpass123"
        submit: true

  - id: verify_success
    type: MCPToolCallNode
    data:
      tool: wait_for_element
      arguments:
        element: "dashboard or welcome message"
        timeout: 5

  - id: report
    type: ConditionalNode
    data:
      condition: "{{state.verify_success.success}}"
      true_branch: pass
      false_branch: fail
```

### 3. Documentation Screenshots

```yaml
# Workflow: Generate Documentation Screenshots

nodes:
  - id: navigate_feature
    type: MCPToolCallNode
    data:
      tool: execute_command
      arguments:
        command: "open http://localhost:3000/{{state.feature_path}}"

  - id: wait_load
    type: MCPToolCallNode
    data:
      tool: wait_for_element
      arguments:
        element: "main content area fully loaded"

  - id: capture
    type: MCPToolCallNode
    data:
      tool: take_screenshot

  - id: annotate
    type: AgentCallNode
    data:
      agent_slug: documenter
      prompt_template: |
        Generate markdown documentation for this feature.
        Screenshot: {{state.capture.image_base64}}

        Include:
        - Feature description
        - Step-by-step usage guide
        - Tips and best practices
```

## Deployment Considerations

### Local Development
- Use native display (pyautogui works directly)
- Full resolution access
- Real-time interaction

### Docker/Headless
- Use Xvfb (X Virtual Framebuffer)
- VNC for remote viewing/debugging
- Lower resolution for performance

### Production/Cloud
- Dedicated display servers
- Rate limiting on screenshot frequency
- Cost management for Claude API calls

## Security Considerations

1. **Screenshot Privacy**: Screenshots may contain sensitive data
2. **Input Safety**: Validate coordinates are within bounds
3. **Rate Limiting**: Prevent runaway automation
4. **Audit Logging**: Record all actions for review
5. **Sandboxing**: Isolate automation from production systems
