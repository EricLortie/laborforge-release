"""
Shared Pydantic models for the Local Coding Agent legacy and current API
surfaces.

Two router files — ``modules/api/claude_code.py`` (legacy
``/api/claude-code/*``) and ``modules/api/local_coding_agent.py`` (current
``/api/local-coding-agent/*``) — historically each defined their own
``BootstrapRequest``, ``BootstrapResponse``, ``StatusResponse``,
``TestToolRequest`` and ``TestToolResponse``. The schemas were byte-
identical apart from docstring wording. They share these definitions now.

Note: ``modules/api/local_agents.py`` (the generalized
``/api/local-agents/*`` router that supports multiple agent_type values)
intentionally keeps its own richer Pydantic models. They have extra fields
(`agent_type`, `categories`, `storage`, `admin_access`) that don't fit
the simpler bootstrap shape used by the two single-agent routers.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from pydantic import BaseModel


class BootstrapRequest(BaseModel):
    """Request to bootstrap Local Coding Agent registration."""

    force: bool = False


class BootstrapResponse(BaseModel):
    """Response from bootstrap operation."""

    success: bool
    message: Optional[str] = None
    agent_id: Optional[int] = None
    agent_slug: Optional[str] = None
    token_created: Optional[bool] = None
    error: Optional[str] = None


class StatusResponse(BaseModel):
    """Local Coding Agent registration status."""

    registered: bool
    agent: Optional[Dict[str, Any]] = None
    access: Optional[Dict[str, Any]] = None
    token: Optional[Dict[str, Any]] = None
    config_path: Optional[str] = None
    message: Optional[str] = None


class TestToolRequest(BaseModel):
    """Request to test a platform tool."""

    tool_name: str
    params: Optional[Dict[str, Any]] = None


class TestToolResponse(BaseModel):
    """Response from tool test."""

    success: bool
    tool: str
    result: Optional[Any] = None
    error: Optional[str] = None
    execution_time_ms: Optional[int] = None
