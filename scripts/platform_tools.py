#!/usr/bin/env python3
"""
Platform Tools - External Agent Integration Helper

Helper script for Claude Code to interact with LaborForge through
the external agent API. Provides convenient functions for common
platform operations.

Usage:
    # From host (via docker exec):
    docker exec laborforge-dev-api-1 python scripts/platform_tools.py list-tools
    docker exec laborforge-dev-api-1 python scripts/platform_tools.py call <tool_name> [params_json]
    docker exec laborforge-dev-api-1 python scripts/platform_tools.py health
    docker exec laborforge-dev-api-1 python scripts/platform_tools.py test-vm

    # Or import in Python:
    from scripts.platform_tools import PlatformClient
    client = PlatformClient()
    result = await client.call_tool("health_quick", {})
"""

import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx


class PlatformClient:
    """Client for interacting with LaborForge via external agent API."""

    def __init__(
        self,
        base_url: str = "http://localhost:8000",
        token: Optional[str] = None,
        token_file: str = "config/local_agent_access.json",
    ):
        self.base_url = base_url
        self._token = token
        self._token_file = token_file

    @property
    def token(self) -> Optional[str]:
        """Get access token, loading from file if needed."""
        if self._token:
            return self._token

        # Try to load from file
        token_path = Path(self._token_file)
        if token_path.exists():
            try:
                data = json.loads(token_path.read_text())
                self._token = data.get("access_token")
                return self._token
            except Exception:
                pass

        return None

    def _headers(self) -> Dict[str, str]:
        """Get headers for API requests."""
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    async def list_tools(self, filter_pattern: Optional[str] = None) -> List[Dict]:
        """List available MCP tools."""
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.base_url}/api/external/tools/available",
                headers=self._headers(),
                timeout=30.0,
            )
            response.raise_for_status()
            data = response.json()

            tools = data.get("tools", [])
            if filter_pattern:
                pattern = filter_pattern.lower()
                tools = [t for t in tools if pattern in t["name"].lower()]

            return tools

    async def call_tool(
        self,
        tool_name: str,
        params: Optional[Dict[str, Any]] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Execute an MCP tool and return result."""
        async with httpx.AsyncClient() as client:
            payload = {
                "tool": tool_name,
                "params": params or {},
            }
            if context:
                payload["context"] = context

            response = await client.post(
                f"{self.base_url}/api/external/tools/execute",
                headers=self._headers(),
                json=payload,
                timeout=300.0,  # Long timeout for VM operations
            )
            response.raise_for_status()
            return response.json()

    async def health_check(self) -> Dict[str, Any]:
        """Check external agent integration health."""
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{self.base_url}/api/external/tools/health",
                headers=self._headers(),
                timeout=10.0,
            )
            response.raise_for_status()
            return response.json()

    def parse_tool_result(self, response: Dict) -> Any:
        """Parse the actual content from a tool response."""
        if not response.get("success"):
            return {"error": response.get("error", "Unknown error")}

        result = response.get("result", {})
        content = result.get("content", [])

        if content and len(content) > 0:
            text = content[0].get("text", "{}")
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {"raw_text": text}

        return result

    # Convenience methods for common operations

    async def quick_health(self) -> Dict:
        """Run quick platform health check."""
        response = await self.call_tool("health_quick", {})
        return self.parse_tool_result(response)

    async def list_vm_templates(self, category: Optional[str] = None) -> Dict:
        """List available VM templates."""
        params = {}
        if category:
            params["category"] = category
        response = await self.call_tool("list_vm_templates", params)
        return self.parse_tool_result(response)

    async def request_vm(
        self,
        name: str,
        template_id: str,
        purpose: Optional[str] = None,
    ) -> Dict:
        """Request a new VM."""
        response = await self.call_tool(
            "request_vm",
            {
                "name": name,
                "template_id": template_id,
                "purpose": purpose or "External agent test",
            },
        )
        return self.parse_tool_result(response)

    async def list_vms(self) -> Dict:
        """List running VMs."""
        response = await self.call_tool("list_vms", {})
        return self.parse_tool_result(response)

    async def terminate_vm(self, instance_id: str) -> Dict:
        """Terminate a VM."""
        response = await self.call_tool("terminate_vm", {"instance_id": instance_id})
        return self.parse_tool_result(response)

    async def system_triage(self) -> Dict:
        """Get system triage snapshot."""
        response = await self.call_tool("system_triage", {})
        return self.parse_tool_result(response)


async def main():
    """CLI entry point."""
    client = PlatformClient()

    if len(sys.argv) < 2:
        print("Usage: python platform_tools.py <command> [args...]")
        print()
        print("Commands:")
        print("  list-tools [pattern]   List available MCP tools")
        print("  call <tool> [params]   Execute an MCP tool")
        print("  health                 Check integration health")
        print("  quick-health           Run platform health check")
        print("  triage                 Get system triage")
        print("  list-templates         List VM templates")
        print("  list-vms               List running VMs")
        print("  request-vm <name> <template>  Request a VM")
        print("  terminate-vm <id>      Terminate a VM")
        print("  test-vm                Quick VM provisioning test")
        sys.exit(1)

    command = sys.argv[1]

    try:
        if command == "list-tools":
            pattern = sys.argv[2] if len(sys.argv) > 2 else None
            tools = await client.list_tools(pattern)
            print(f"Found {len(tools)} tools:")
            for t in tools[:50]:  # Limit output
                print(f"  - {t['name']}: {t.get('description', '')[:60]}")
            if len(tools) > 50:
                print(f"  ... and {len(tools) - 50} more")

        elif command == "call":
            if len(sys.argv) < 3:
                print("Usage: call <tool_name> [params_json]")
                sys.exit(1)
            tool_name = sys.argv[2]
            params = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
            result = await client.call_tool(tool_name, params)
            print(json.dumps(result, indent=2))

        elif command == "health":
            result = await client.health_check()
            print(json.dumps(result, indent=2))

        elif command == "quick-health":
            result = await client.quick_health()
            print(json.dumps(result, indent=2))

        elif command == "triage":
            result = await client.system_triage()
            print(json.dumps(result, indent=2))

        elif command == "list-templates":
            result = await client.list_vm_templates()
            print(json.dumps(result, indent=2))

        elif command == "list-vms":
            result = await client.list_vms()
            print(json.dumps(result, indent=2))

        elif command == "request-vm":
            if len(sys.argv) < 4:
                print("Usage: request-vm <name> <template_id>")
                sys.exit(1)
            result = await client.request_vm(sys.argv[2], sys.argv[3])
            print(json.dumps(result, indent=2))

        elif command == "terminate-vm":
            if len(sys.argv) < 3:
                print("Usage: terminate-vm <instance_id>")
                sys.exit(1)
            result = await client.terminate_vm(sys.argv[2])
            print(json.dumps(result, indent=2))

        elif command == "test-vm":
            print("Running VM provisioning test...")
            print()

            # List templates
            print("1. Listing VM templates...")
            templates = await client.list_vm_templates()
            if templates.get("status") == "success":
                print(f"   Found {len(templates.get('templates', []))} templates")
            else:
                print(f"   Error: {templates.get('error')}")
                sys.exit(1)

            # Request a VM
            print("2. Requesting test VM (testing-minimal)...")
            vm = await client.request_vm("platform-tools-test", "testing-minimal")
            if vm.get("status") == "success":
                instance_id = vm["vm"]["instance_id"]
                print(f"   Created VM: {instance_id}")
            else:
                print(f"   Error: {vm.get('error')}")
                sys.exit(1)

            # List VMs
            print("3. Listing VMs...")
            vms = await client.list_vms()
            if vms.get("status") == "success":
                print(f"   Found {vms.get('count', 0)} VMs")
            else:
                print(f"   Error: {vms.get('error')}")

            # Terminate VM
            print(f"4. Terminating VM {instance_id}...")
            result = await client.terminate_vm(instance_id)
            if result.get("status") == "success":
                print("   VM terminated successfully")
            else:
                print(f"   Error: {result.get('error')}")

            print()
            print("VM provisioning test completed!")

        else:
            print(f"Unknown command: {command}")
            sys.exit(1)

    except httpx.HTTPStatusError as e:
        print(f"HTTP Error: {e.response.status_code} - {e.response.text}")
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
