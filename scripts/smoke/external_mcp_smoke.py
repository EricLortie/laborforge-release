"""
External MCP smoke test for LaborForge.

Runs a compact but high-signal suite against /api/external/tools:
- health + tool inventory
- cross-category representative tool calls
- workflow trigger + polling
- collaboration regression checks (argument sanitization path)

Usage (host):
  python scripts/smoke/external_mcp_smoke.py

Optional env vars:
  LABORFORGE_BASE_URL=http://localhost:17000
  LABORFORGE_AGENT_TOKEN=lf_ext_...
  LABORFORGE_AGENT_ID=53
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, asdict
from typing import Any, Dict, Optional, List


DEFAULT_BASE_URL = "http://localhost:17000"
DEFAULT_TOKEN_FILE = "config/local_agent_access.json"


@dataclass
class CheckResult:
    name: str
    ok: bool
    details: Dict[str, Any]


class ExternalMcpSmoke:
    def __init__(self, base_url: str, token: str):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        self.results: List[CheckResult] = []

    def _request(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            method=method,
            headers=self.headers,
        )
        try:
            with urllib.request.urlopen(req, timeout=180) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8")
            try:
                return json.loads(body)
            except Exception:
                return {"success": False, "error": {"code": "HTTP_ERROR", "message": body}}

    def _execute_tool(
        self, tool: str, params: Optional[Dict[str, Any]] = None, context: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"tool": tool, "params": params or {}}
        if context is not None:
            payload["context"] = context

        # Retry transient MCP connection startup failures after container recreate.
        for attempt in range(3):
            raw = self._request("POST", "/api/external/tools/execute", payload)
            error = raw.get("error", {}) if isinstance(raw, dict) else {}
            message = error.get("message", "") if isinstance(error, dict) else ""
            if (
                raw.get("success") is False
                and "Connection error for MCP server" in message
                and attempt < 2
            ):
                time.sleep(2)
                continue
            return raw
        return raw

    @staticmethod
    def _extract_tool_result(raw: Dict[str, Any]) -> Any:
        payload = raw.get("result") if isinstance(raw, dict) else None
        if isinstance(payload, dict) and isinstance(payload.get("content"), list) and payload["content"]:
            text = payload["content"][0].get("text", "")
            try:
                return json.loads(text)
            except Exception:
                return {"text": text}
        return payload

    def _record(self, name: str, ok: bool, **details: Any) -> None:
        self.results.append(CheckResult(name=name, ok=ok, details=details))

    def run(self) -> int:
        # 1) health / available
        health = self._request("GET", "/api/external/tools/health")
        self._record(
            "external_health",
            bool(health.get("status") == "authenticated"),
            status=health.get("status"),
            agent_id=health.get("agent_id"),
        )

        available = self._request("GET", "/api/external/tools/available")
        tools = available.get("tools", []) if isinstance(available, dict) else []
        self._record("external_available_tools", len(tools) >= 100, count=len(tools))

        # 2) representative cross-category tools
        representative_calls = [
            ("health_quick", {}),
            ("system_triage", {}),
            ("mcp_list_ecosystem_servers", {}),
            ("mcp_get_registry_stats", {}),
            ("list_available_workflows", {}),
            ("get_trending_content", {"limit": 5}),
            ("rag_search_content", {"query": "report", "limit": 3}),
            ("list_available_agents", {}),
        ]
        for tool, params in representative_calls:
            raw = self._execute_tool(tool, params)
            parsed = self._extract_tool_result(raw)
            self._record(
                f"tool_{tool}",
                bool(raw.get("success") is True),
                parsed_preview=str(parsed)[:240],
                error=raw.get("error"),
            )

        # 3) collaboration regression path: must not return invocation TypeError
        send_raw = self._execute_tool("send_message_to_agent", {"agent_id": 9, "message": "smoke-regression-check"})
        send_parsed = self._extract_tool_result(send_raw)
        send_text = json.dumps(send_raw)
        self._record(
            "collaboration_send_message_invocation_path",
            "multiple values for keyword argument 'agent_id'" not in send_text,
            parsed=send_parsed,
            error=send_raw.get("error"),
        )

        invoke_raw = self._execute_tool(
            "invoke_agent",
            {
                "target_agent_id": 9,
                "message": "smoke-regression-check",
                "timeout_seconds": 20,
                "conversation_id": 123,
            },
        )
        invoke_parsed = self._extract_tool_result(invoke_raw)
        invoke_text = json.dumps(invoke_raw)
        self._record(
            "collaboration_invoke_invocation_path",
            "unexpected keyword argument 'conversation_id'" not in invoke_text,
            parsed=invoke_parsed,
            error=invoke_raw.get("error"),
        )

        # 4) workflow trigger + poll
        trigger_raw = self._execute_tool(
            "trigger_workflow",
            {
                "workflow_slug": "activity-report",
                "input_data": {
                    "report_type": "daily",
                    "include_llm_highlights": False,
                    "save_as_content": True,
                },
                "wait_for_completion": False,
            },
        )
        trigger_parsed = self._extract_tool_result(trigger_raw)
        execution_id = trigger_parsed.get("execution_id") if isinstance(trigger_parsed, dict) else None
        self._record(
            "workflow_trigger_activity_report",
            bool(trigger_raw.get("success") is True and execution_id),
            parsed=trigger_parsed,
            error=trigger_raw.get("error"),
        )

        if execution_id:
            terminal_status = None
            status_payload = None
            for _ in range(30):
                time.sleep(2)
                status_raw = self._execute_tool("get_workflow_execution_status", {"execution_id": execution_id})
                status_payload = self._extract_tool_result(status_raw)
                if isinstance(status_payload, dict):
                    terminal_status = (status_payload.get("execution") or {}).get("execution_status")
                    if terminal_status in {"completed", "failed", "cancelled", "paused"}:
                        break
            self._record(
                "workflow_activity_report_terminal",
                terminal_status == "completed",
                execution_id=execution_id,
                terminal_status=terminal_status,
                status_payload=status_payload,
            )

        # Print structured report
        output = {
            "base_url": self.base_url,
            "results": [asdict(item) for item in self.results],
            "passed": sum(1 for item in self.results if item.ok),
            "failed": sum(1 for item in self.results if not item.ok),
        }
        print(json.dumps(output, indent=2))
        return 0 if output["failed"] == 0 else 1


def _load_token() -> str:
    token = os.getenv("LABORFORGE_AGENT_TOKEN")
    if token:
        return token
    with open(DEFAULT_TOKEN_FILE, "r", encoding="utf-8") as file:
        data = json.load(file)
    return data["access_token"]


if __name__ == "__main__":
    base_url = os.getenv("LABORFORGE_BASE_URL", DEFAULT_BASE_URL)
    token = _load_token()
    raise SystemExit(ExternalMcpSmoke(base_url=base_url, token=token).run())
