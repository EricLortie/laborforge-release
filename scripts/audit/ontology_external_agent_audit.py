"""
Audit ontology data via the external-agent entrypoint (same path as IDE integrations).

Prereq: registered local coding agent token at config/local_agent_access.json
        (bootstrap inside API container if missing).

Run inside API container:
  docker exec laborforge-dev-api-1 python scripts/audit/ontology_external_agent_audit.py

Optional environment:
  LABORFORGE_API_URL   default http://127.0.0.1:8000
  LABORFORGE_TOKEN_FILE default config/local_agent_access.json (resolved under cwd, /app, or repo root)
  ONTOLOGY_AUDIT_ECOSYSTEM_IDS  comma-separated ids; default covers typical dev ecosystems
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_ECOSYSTEM_IDS: List[int] = [1, 2, 6, 7, 9, 3, 4, 5, 8]
API_BASE = os.getenv("LABORFORGE_API_URL", "http://127.0.0.1:8000").rstrip("/")
TOKEN_FILE = os.getenv("LABORFORGE_TOKEN_FILE", "config/local_agent_access.json")


def _resolve_token_path() -> Path:
    name = Path(TOKEN_FILE)
    if name.is_absolute() and name.exists():
        return name
    here = Path(__file__).resolve()
    candidates = [
        Path.cwd() / TOKEN_FILE,
        Path("/app") / TOKEN_FILE,
        here.parents[2] / TOKEN_FILE,
    ]
    for p in candidates:
        if p.exists():
            return p
    raise FileNotFoundError(
        f"No token file at {TOKEN_FILE}; tried {candidates}. "
        "Run bootstrap_local_coding_agent in the API container first."
    )


def _load_token() -> str:
    path = _resolve_token_path()
    data = json.loads(path.read_text(encoding="utf-8"))
    tok = data.get("access_token")
    if not tok:
        raise ValueError(f"No access_token in {path}")
    return tok


def _unwrap_tool_payload(raw: Any) -> Any:
    """MCP tools may return Anthropic-style {content: [{type: text, text: json}]}."""
    if not isinstance(raw, dict):
        return raw
    if "content" in raw and isinstance(raw.get("content"), list):
        parts: List[str] = []
        for c in raw["content"]:
            if isinstance(c, dict) and c.get("type") == "text" and c.get("text"):
                parts.append(c["text"])
        blob = "".join(parts).strip()
        if blob.startswith("{"):
            try:
                return json.loads(blob)
            except json.JSONDecodeError:
                return raw
    return raw


def _execute(token: str, tool: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    body = json.dumps({"tool": tool, "params": params or {}}).encode("utf-8")
    req = urllib.request.Request(
        f"{API_BASE}/api/external/tools/execute",
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return {"success": False, "http_status": e.code, "body": e.read().decode("utf-8", errors="replace")}


def _simplify_entity(e: Dict[str, Any]) -> Dict[str, Any]:
    desc = e.get("description") or ""
    if len(desc) > 220:
        desc = desc[:217] + "..."
    sc = e.get("source_context") or ""
    if len(sc) > 140:
        sc = sc[:137] + "..."
    return {
        "id": e.get("id"),
        "entity_type": e.get("entity_type"),
        "name": e.get("name"),
        "description": desc or None,
        "confidence": e.get("confidence"),
        "is_verified": e.get("is_verified"),
        "source_type": e.get("source_type"),
        "source_id": e.get("source_id"),
    }


def main() -> None:
    env_raw = os.getenv("ONTOLOGY_AUDIT_ECOSYSTEM_IDS", "").strip()
    eco_ids = [int(x) for x in env_raw.split(",") if x.strip()] if env_raw else DEFAULT_ECOSYSTEM_IDS

    token = _load_token()

    print("External-agent ontology audit (POST /api/external/tools/execute)")
    print(f"API: {API_BASE}")
    print()

    for eid in eco_ids:
        resp = _execute(token, "get_ontology_stats", {"ecosystem_id": eid})
        if not resp.get("success"):
            print(f"\n--- ecosystem_id={eid} stats FAILED ---")
            print(json.dumps(resp, indent=2)[:2500])
            continue

        result_blob = resp.get("result")
        stats = _unwrap_tool_payload(result_blob)
        print(f"\n--- ecosystem_id={eid} ---")
        if isinstance(stats, dict) and stats.get("success") is False:
            print("stats error:", stats)
            continue
        if isinstance(stats, dict):
            print(
                f"ecosystem_id={stats.get('ecosystem_id')} "
                f"ontology_version={stats.get('ontology_version')} "
                f"base_template={stats.get('base_template')} "
                f"entities={stats.get('total_entities')} "
                f"relationships={stats.get('total_relationships')}"
            )
            ebt = stats.get("entities_by_type")
            if ebt:
                print(f"entities_by_type: {ebt}")
            er = stats.get("entity_resolution")
            if er:
                print(f"entity_resolution: {er}")
        else:
            print(json.dumps(stats, indent=2)[:1200])

        sresp = _execute(token, "search_entities", {"ecosystem_id": eid, "limit": 6, "offset": 0})
        if not sresp.get("success"):
            print("search_entities failed:", json.dumps(sresp)[:600])
            continue
        raw_pl = sresp.get("result")
        payload = _unwrap_tool_payload(raw_pl)
        entities: List[Dict[str, Any]] = []
        if isinstance(payload, dict):
            entities = payload.get("entities") or []

        print("recent entity samples:")
        if not entities:
            print("  (none or unparsed)", json.dumps(payload, indent=2)[:800])
        else:
            for e in entities:
                print(" ", json.dumps(_simplify_entity(e), ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
