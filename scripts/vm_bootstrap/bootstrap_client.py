#!/usr/bin/env python3
"""
LaborForge VM Bootstrap Client

This script runs inside VMs provisioned by LaborForge. It:
1. Validates the bootstrap token with the platform
2. Establishes a control session
3. Listens for commands (screenshots, mouse/keyboard actions)
4. Sends responses back to the platform

Usage:
    # Token via environment variable (recommended)
    export LABORFORGE_BOOTSTRAP_TOKEN="lf_vm_..."
    python bootstrap_client.py

    # Token via file
    python bootstrap_client.py --token-file /etc/laborforge/token

    # Token directly (for testing)
    python bootstrap_client.py --token "lf_vm_..."

Environment Variables:
    LABORFORGE_BOOTSTRAP_TOKEN - Bootstrap token
    LABORFORGE_API_URL - Platform API URL (default: http://host.docker.internal:8000)
    LABORFORGE_LOG_LEVEL - Logging level (default: INFO)
"""

import argparse
import asyncio
import base64
import json
import logging
import os
import platform
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, Optional

# Configure logging
logging.basicConfig(
    level=os.environ.get("LABORFORGE_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

# Platform connection settings
DEFAULT_API_URL = os.environ.get(
    "LABORFORGE_API_URL",
    "http://host.docker.internal:8000"
)
HEARTBEAT_INTERVAL = 30  # seconds
RECONNECT_DELAY = 5  # seconds


class BootstrapClient:
    """Client for connecting VMs to LaborForge platform."""

    def __init__(self, token: str, api_url: str = DEFAULT_API_URL):
        self.token = token
        self.api_url = api_url.rstrip("/")
        self.session_id: Optional[str] = None
        self.control_mode: Optional[str] = None
        self.running = True
        self.connected = False

    def get_system_info(self) -> Dict[str, Any]:
        """Gather system information."""
        info = {
            "hostname": socket.gethostname(),
            "os_type": platform.system().lower(),
            "platform": platform.platform(),
            "python_version": platform.python_version(),
        }

        # Try to get display info
        try:
            if platform.system() == "Linux":
                # Try xdpyinfo for X11
                result = subprocess.run(
                    ["xdpyinfo"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if result.returncode == 0:
                    for line in result.stdout.split("\n"):
                        if "dimensions:" in line:
                            # Parse "dimensions: 1920x1080 pixels"
                            parts = line.split()[1].split("x")
                            info["display_width"] = int(parts[0])
                            info["display_height"] = int(parts[1])
                            break
        except Exception:
            pass

        # Fallback display size
        if "display_width" not in info:
            info["display_width"] = 1920
            info["display_height"] = 1080

        return info

    async def connect(self) -> bool:
        """Connect to the platform using the bootstrap token."""
        try:
            import httpx

            system_info = self.get_system_info()
            logger.info(f"Connecting to {self.api_url}...")
            logger.info(f"System: {system_info['hostname']} ({system_info['os_type']})")

            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    f"{self.api_url}/api/vm/bootstrap/connect",
                    json={
                        "token": self.token,
                        "hostname": system_info["hostname"],
                        "os_type": system_info["os_type"],
                        "display_width": system_info.get("display_width"),
                        "display_height": system_info.get("display_height"),
                    },
                )

                if response.status_code == 401:
                    logger.error("Bootstrap token is invalid or expired")
                    return False

                if response.status_code != 200:
                    logger.error(f"Connection failed: {response.status_code} - {response.text}")
                    return False

                data = response.json()
                self.session_id = data.get("session_id")
                self.control_mode = data.get("control_mode")

                logger.info(f"Connected! Session ID: {self.session_id}")
                logger.info(f"Control mode: {self.control_mode}")
                self.connected = True
                return True

        except ImportError:
            logger.error("httpx not installed. Run: pip install httpx")
            return False
        except Exception as e:
            logger.error(f"Connection error: {e}")
            return False

    async def send_heartbeat(self) -> bool:
        """Send heartbeat to keep session alive."""
        if not self.session_id:
            return False

        try:
            import httpx

            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(
                    f"{self.api_url}/api/vm/control/{self.session_id}/heartbeat",
                )
                return response.status_code == 200
        except Exception as e:
            logger.warning(f"Heartbeat failed: {e}")
            return False

    async def take_screenshot(self) -> Optional[str]:
        """Take a screenshot and return as base64."""
        try:
            import subprocess
            import tempfile

            # Try different screenshot methods
            screenshot_data = None

            # Method 1: scrot (Linux)
            if platform.system() == "Linux":
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
                    temp_path = f.name

                try:
                    result = subprocess.run(
                        ["scrot", "-o", temp_path],
                        capture_output=True,
                        timeout=10,
                    )
                    if result.returncode == 0:
                        with open(temp_path, "rb") as f:
                            screenshot_data = base64.b64encode(f.read()).decode()
                finally:
                    if os.path.exists(temp_path):
                        os.unlink(temp_path)

            # Method 2: maim (Linux alternative)
            if not screenshot_data and platform.system() == "Linux":
                result = subprocess.run(
                    ["maim", "-"],
                    capture_output=True,
                    timeout=10,
                )
                if result.returncode == 0:
                    screenshot_data = base64.b64encode(result.stdout).decode()

            # Method 3: Use Python PIL/Pillow
            if not screenshot_data:
                try:
                    from PIL import ImageGrab
                    import io

                    screenshot = ImageGrab.grab()
                    buffer = io.BytesIO()
                    screenshot.save(buffer, format="PNG")
                    screenshot_data = base64.b64encode(buffer.getvalue()).decode()
                except ImportError:
                    pass

            return screenshot_data

        except Exception as e:
            logger.error(f"Screenshot failed: {e}")
            return None

    async def execute_action(self, action: Dict[str, Any]) -> Dict[str, Any]:
        """Execute a computer control action."""
        action_type = action.get("type")
        result = {"success": False, "error": None}

        try:
            if action_type == "screenshot":
                screenshot = await self.take_screenshot()
                if screenshot:
                    result["success"] = True
                    result["screenshot"] = screenshot
                else:
                    result["error"] = "Failed to capture screenshot"

            elif action_type in ("click", "double_click", "right_click"):
                x = action.get("x", 0)
                y = action.get("y", 0)
                button = "1" if action_type != "right_click" else "3"

                if platform.system() == "Linux":
                    # Use xdotool
                    clicks = "2" if action_type == "double_click" else "1"
                    subprocess.run(
                        ["xdotool", "mousemove", str(x), str(y), "click", "--repeat", clicks, button],
                        timeout=5,
                    )
                    result["success"] = True
                else:
                    result["error"] = f"Unsupported platform: {platform.system()}"

            elif action_type == "move":
                x = action.get("x", 0)
                y = action.get("y", 0)

                if platform.system() == "Linux":
                    subprocess.run(
                        ["xdotool", "mousemove", str(x), str(y)],
                        timeout=5,
                    )
                    result["success"] = True
                else:
                    result["error"] = f"Unsupported platform: {platform.system()}"

            elif action_type == "type":
                text = action.get("text", "")

                if platform.system() == "Linux":
                    subprocess.run(
                        ["xdotool", "type", "--clearmodifiers", text],
                        timeout=30,
                    )
                    result["success"] = True
                else:
                    result["error"] = f"Unsupported platform: {platform.system()}"

            elif action_type == "key":
                key = action.get("key", "")

                if platform.system() == "Linux":
                    subprocess.run(
                        ["xdotool", "key", "--clearmodifiers", key],
                        timeout=5,
                    )
                    result["success"] = True
                else:
                    result["error"] = f"Unsupported platform: {platform.system()}"

            elif action_type == "scroll":
                x = action.get("x", 0)
                y = action.get("y", 0)
                amount = action.get("amount", 3)
                direction = "up" if amount > 0 else "down"

                if platform.system() == "Linux":
                    button = "4" if direction == "up" else "5"
                    subprocess.run(
                        ["xdotool", "mousemove", str(x), str(y), "click", "--repeat", str(abs(amount)), button],
                        timeout=5,
                    )
                    result["success"] = True
                else:
                    result["error"] = f"Unsupported platform: {platform.system()}"

            else:
                result["error"] = f"Unknown action type: {action_type}"

        except subprocess.TimeoutExpired:
            result["error"] = "Action timed out"
        except FileNotFoundError as e:
            result["error"] = f"Required tool not found: {e}"
        except Exception as e:
            result["error"] = str(e)

        return result

    async def poll_for_commands(self):
        """Poll the platform for commands to execute."""
        try:
            import httpx

            async with httpx.AsyncClient(timeout=60.0) as client:
                while self.running and self.connected:
                    try:
                        # Long-poll for commands
                        response = await client.get(
                            f"{self.api_url}/api/vm/control/{self.session_id}/poll",
                            timeout=60.0,
                        )

                        if response.status_code == 204:
                            # No commands, continue polling
                            continue

                        if response.status_code != 200:
                            logger.warning(f"Poll returned {response.status_code}")
                            await asyncio.sleep(1)
                            continue

                        commands = response.json()
                        for cmd in commands.get("commands", []):
                            logger.info(f"Executing command: {cmd.get('type')}")
                            result = await self.execute_action(cmd)

                            # Send result back
                            await client.post(
                                f"{self.api_url}/api/vm/control/{self.session_id}/result",
                                json={
                                    "command_id": cmd.get("id"),
                                    **result,
                                },
                            )

                    except asyncio.TimeoutError:
                        # Normal timeout, continue polling
                        continue
                    except Exception as e:
                        logger.error(f"Poll error: {e}")
                        await asyncio.sleep(1)

        except Exception as e:
            logger.error(f"Poll loop error: {e}")
            self.connected = False

    async def heartbeat_loop(self):
        """Send periodic heartbeats."""
        while self.running and self.connected:
            await asyncio.sleep(HEARTBEAT_INTERVAL)
            if not await self.send_heartbeat():
                logger.warning("Heartbeat failed, will retry")

    async def run(self):
        """Main run loop."""
        logger.info("LaborForge VM Bootstrap Client starting...")

        # Connect
        if not await self.connect():
            logger.error("Failed to connect. Exiting.")
            return 1

        # Set up signal handlers
        def signal_handler(sig, frame):
            logger.info("Shutdown signal received")
            self.running = False

        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)

        # Run heartbeat and poll loops
        try:
            await asyncio.gather(
                self.heartbeat_loop(),
                self.poll_for_commands(),
            )
        except asyncio.CancelledError:
            pass

        logger.info("Bootstrap client shutting down")
        return 0


async def main():
    parser = argparse.ArgumentParser(
        description="LaborForge VM Bootstrap Client",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--token",
        help="Bootstrap token (prefer environment variable)",
    )
    parser.add_argument(
        "--token-file",
        help="Path to file containing bootstrap token",
    )
    parser.add_argument(
        "--api-url",
        default=DEFAULT_API_URL,
        help=f"Platform API URL (default: {DEFAULT_API_URL})",
    )

    args = parser.parse_args()

    # Get token from various sources
    token = None

    if args.token:
        token = args.token
    elif args.token_file:
        try:
            token = Path(args.token_file).read_text().strip()
        except Exception as e:
            logger.error(f"Failed to read token file: {e}")
            return 1
    else:
        token = os.environ.get("LABORFORGE_BOOTSTRAP_TOKEN")

    if not token:
        logger.error("No bootstrap token provided. Set LABORFORGE_BOOTSTRAP_TOKEN or use --token")
        return 1

    if not token.startswith("lf_vm_"):
        logger.error("Invalid token format. Token should start with 'lf_vm_'")
        return 1

    client = BootstrapClient(token, args.api_url)
    return await client.run()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
