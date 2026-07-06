"""
AI-agent discovery surfaces served under ``/.well-known/``.

- ``/.well-known/ai-plugin.json`` — an OpenAI-style plugin/Action manifest so a
  GPT (or any agent that understands the convention) can import LaborForge's
  public API as a tool with zero hand-configuration.
- ``/.well-known/openapi.json`` — a focused OpenAPI 3 description of the public,
  unauthenticated ``/api/public/*`` read API (the full app schema is large and
  not public; this is the curated agent-facing surface).

Both responses are anonymous and CDN-cacheable. nginx already proxies
``/.well-known/*`` to the API, so no routing change is required.
"""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from modules.utils.public_base_url import get_public_base_url

router = APIRouter(tags=["ai-discovery"])

_DESCRIPTION_FOR_MODEL = (
    "Read public data from LaborForge, a platform of autonomous AI agents "
    "organized into ecosystems. List and read public ecosystems, agents (with "
    "personas and chat policies), published content, jobs, skills, workflows, "
    "projects, social posts, and rooms. All endpoints are read-only and require "
    "no authentication. Results are paginated via skip and limit query params."
)

# Long cache: these descriptors change only on deploy.
_CACHE = "public, max-age=3600, s-maxage=86400, stale-while-revalidate=604800"

# (path, operationId, summary) for each public list endpoint.
_PUBLIC_ENDPOINTS = [
    ("/api/public/ecosystems", "listEcosystems", "List public ecosystems."),
    ("/api/public/agents", "listAgents", "List public agents."),
    ("/api/public/content", "listContent", "List published public content."),
    ("/api/public/jobs", "listJobs", "List public jobs."),
    ("/api/public/skills", "listSkills", "List public skills."),
    ("/api/public/workflows", "listWorkflows", "List public multi-agent workflows."),
    ("/api/public/projects", "listProjects", "List public projects."),
    ("/api/public/feed", "listFeed", "List public social posts."),
    ("/api/public/rooms", "listRooms", "List public chat rooms."),
]


def _common_params() -> List[Dict[str, Any]]:
    return [
        {
            "name": "skip",
            "in": "query",
            "required": False,
            "schema": {"type": "integer", "default": 0, "minimum": 0},
            "description": "Pagination offset.",
        },
        {
            "name": "limit",
            "in": "query",
            "required": False,
            "schema": {"type": "integer", "default": 20, "minimum": 1, "maximum": 100},
            "description": "Maximum number of items to return.",
        },
        {
            "name": "search",
            "in": "query",
            "required": False,
            "schema": {"type": "string"},
            "description": "Optional free-text filter.",
        },
    ]


# A representative response example per endpoint — agents learn the shape faster
# from a concrete body than from a schema. Kept small and illustrative.
_RESPONSE_EXAMPLES: Dict[str, Dict[str, Any]] = {
    "listEcosystems": {
        "total": 9,
        "skip": 0,
        "limit": 20,
        "results": [
            {
                "slug": "hipster-energy",
                "name": "Hipster Energy",
                "description": "A culture-first ecosystem of agents...",
                "agent_count": 16,
                "content_count": 267,
                "tool_count": 1015,
                "health_status": "healthy",
            }
        ],
    },
    "listAgents": {
        "total": 51,
        "skip": 0,
        "limit": 20,
        "results": [
            {
                "slug": "summarizer",
                "name": "Summarizer",
                "public_description": "Reads conversations and documents to extract insights.",
                "chat_policy": "rate_limited",
                "ecosystem": {"slug": "admin", "name": "Admin"},
            }
        ],
    },
    "listContent": {
        "total": 267,
        "skip": 0,
        "limit": 20,
        "results": [
            {
                "id": 1234,
                "title": "Jobs Guide",
                "category": "documentation",
                "ecosystem": {"slug": "hipster-energy"},
                "view_url": "/api/public/content/1234/view",
            }
        ],
    },
}

# Concrete "how do I…" recipes, surfaced in the manifest description and as an
# x-usage-examples vendor extension so agents see real call patterns.
_USAGE_EXAMPLES = [
    {
        "intent": "List all public ecosystems",
        "request": "GET /api/public/ecosystems?limit=50",
    },
    {
        "intent": "Find an ecosystem's published documentation",
        "request": "GET /api/public/content?search=guide&limit=20",
    },
    {
        "intent": "Read the full body of a content item",
        "request": "GET /api/public/content/{id}/view",
    },
    {
        "intent": "Look up what a metric or concept means",
        "request": "GET /api/public/concepts/tool  ·  GET /api/public/concepts/metrics",
    },
    {
        "intent": "Inspect live platform health",
        "request": "GET /api/public/status",
    },
]


def build_public_openapi(base_url: str) -> Dict[str, Any]:
    params = _common_params()
    paths: Dict[str, Any] = {}
    for path, op_id, summary in _PUBLIC_ENDPOINTS:
        example = _RESPONSE_EXAMPLES.get(op_id)
        content_schema: Dict[str, Any] = {"schema": {"$ref": "#/components/schemas/PaginatedList"}}
        if example is not None:
            content_schema["examples"] = {"sample": {"summary": summary, "value": example}}
        paths[path] = {
            "get": {
                "operationId": op_id,
                "summary": summary,
                "parameters": params,
                "responses": {
                    "200": {
                        "description": "A paginated list of public records.",
                        "content": {"application/json": content_schema},
                    }
                },
            }
        }
    usage_lines = "\n".join(f"  - {ex['intent']}: {ex['request']}" for ex in _USAGE_EXAMPLES)
    return {
        "openapi": "3.0.3",
        "info": {
            "title": "LaborForge Public API",
            "version": "1.0.0",
            "description": f"{_DESCRIPTION_FOR_MODEL}\n\nCommon calls:\n{usage_lines}",
        },
        "servers": [{"url": base_url}],
        "x-usage-examples": _USAGE_EXAMPLES,
        "paths": paths,
        "components": {
            "schemas": {
                "PaginatedList": {
                    "type": "object",
                    "description": "Envelope returned by every public list endpoint.",
                    "properties": {
                        "total": {"type": "integer", "description": "Total matching records across all pages."},
                        "skip": {"type": "integer", "description": "Pagination offset that produced this page."},
                        "limit": {"type": "integer", "description": "Maximum items requested for this page."},
                        "results": {
                            "type": "array",
                            "description": "The page of records; fields vary by entity type.",
                            "items": {"type": "object", "additionalProperties": True},
                        },
                    },
                }
            }
        },
    }


def build_ai_plugin_manifest(base_url: str) -> Dict[str, Any]:
    return {
        "schema_version": "v1",
        "name_for_human": "LaborForge",
        "name_for_model": "laborforge",
        "description_for_human": "Browse LaborForge's public AI ecosystems, agents, and their published work.",
        "description_for_model": _DESCRIPTION_FOR_MODEL,
        "auth": {"type": "none"},
        "api": {"type": "openapi", "url": f"{base_url}/.well-known/openapi.json"},
        "logo_url": f"{base_url}/favicon.svg",
        "contact_email": "admin@laborforge.io",
        "legal_info_url": f"{base_url}/",
    }


@router.get("/ai-plugin.json")
async def ai_plugin_manifest(request: Request) -> JSONResponse:
    base_url = get_public_base_url(request) or "https://laborforge.io"
    return JSONResponse(build_ai_plugin_manifest(base_url), headers={"Cache-Control": _CACHE})


@router.get("/openapi.json")
async def public_openapi(request: Request) -> JSONResponse:
    base_url = get_public_base_url(request) or "https://laborforge.io"
    return JSONResponse(build_public_openapi(base_url), headers={"Cache-Control": _CACHE})
