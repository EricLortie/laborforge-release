"""Tests for discovery agent role_title serialization."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from modules.mcp_servers.discovery.server import _agent_role_title


@pytest.mark.unit
def test_agent_role_title_from_persona() -> None:
    agent = SimpleNamespace(persona="Faith Scienceness bridges science and spirituality.")
    assert _agent_role_title(agent) == "Faith Scienceness bridges science and spirituality."


@pytest.mark.unit
def test_agent_role_title_truncates_long_persona() -> None:
    agent = SimpleNamespace(persona="x" * 200)
    title = _agent_role_title(agent)
    assert title is not None
    assert len(title) == 120
    assert title.endswith("...")


@pytest.mark.unit
def test_agent_role_title_missing_persona() -> None:
    agent = SimpleNamespace(persona=None)
    assert _agent_role_title(agent) is None

    agent_no_attr = SimpleNamespace()
    assert _agent_role_title(agent_no_attr) is None
