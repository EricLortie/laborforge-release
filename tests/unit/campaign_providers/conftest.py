"""
Campaign Provider Test Fixtures

Provides mocked HTTP/GraphQL clients and response fixtures for testing
campaign providers without external API calls.
"""

import pytest
from unittest.mock import MagicMock, AsyncMock, patch
from typing import Dict, Any, List
from datetime import datetime, date
import json


# ============================================================================
# GitHub Fixtures
# ============================================================================

# NOTE: The provider's ``_graphql`` helper already unwraps the GraphQL ``data``
# envelope before returning, so these fixtures model the *inner* data dict that
# the provider's parsing code actually receives (no top-level ``data`` key) and
# use GitHub GraphQL field names (e.g. milestone ``state`` is the uppercase enum
# OPEN/CLOSED, not the REST lowercase ``open``/``closed``).

@pytest.fixture
def github_project_response():
    """Sample GitHub Project v2 ``get_campaign`` response (node lookup)."""
    return {
        "node": {
            "id": "PVT_123",
            "title": "Test Project",
            "shortDescription": "A test project",
            "url": "https://github.com/users/test/projects/1",
            "number": 1,
            "closed": False,
            "createdAt": "2024-01-01T00:00:00Z",
            "updatedAt": "2024-01-15T00:00:00Z",
        }
    }


@pytest.fixture
def github_milestones_response():
    """Sample GitHub milestones (GraphQL repository.milestones) response."""
    return {
        "repository": {
            "milestones": {
                "nodes": [
                    {
                        "id": "MI_1",
                        "number": 1,
                        "title": "v1.0",
                        "description": "First release",
                        "state": "OPEN",
                        "dueOn": "2024-03-01T00:00:00Z",
                        "closedAt": None,
                        "createdAt": "2024-01-01T00:00:00Z",
                        "updatedAt": "2024-01-10T00:00:00Z",
                    },
                    {
                        "id": "MI_2",
                        "number": 2,
                        "title": "v1.1",
                        "description": "Bug fixes",
                        "state": "OPEN",
                        "dueOn": "2024-04-01T00:00:00Z",
                        "closedAt": None,
                        "createdAt": "2024-01-15T00:00:00Z",
                        "updatedAt": "2024-01-20T00:00:00Z",
                    },
                ]
            }
        }
    }


@pytest.fixture
def mock_github_graphql():
    """Mock GraphQL client for GitHub (returns unwrapped ``data`` dicts)."""
    async def mock_graphql(query, variables=None, **kwargs):
        if "projectsV2" in query:
            return {
                "organization": {
                    "projectsV2": {
                        "nodes": [
                            {
                                "id": "PVT_123",
                                "title": "Test Project",
                                "shortDescription": "A test project",
                                "url": "https://github.com/users/test/projects/1",
                                "number": 1,
                                "closed": False,
                                "createdAt": "2024-01-01T00:00:00Z",
                                "updatedAt": "2024-01-15T00:00:00Z",
                            }
                        ],
                        "pageInfo": {
                            "hasNextPage": False,
                            "endCursor": None,
                        },
                    }
                }
            }
        return {}

    return AsyncMock(side_effect=mock_graphql)


# ============================================================================
# Linear Fixtures
# ============================================================================

@pytest.fixture
def linear_project_response():
    """Sample Linear project response."""
    return {
        "data": {
            "projects": {
                "nodes": [
                    {
                        "id": "proj_123",
                        "name": "Test Project",
                        "description": "A test project",
                        "state": "started",
                        "progress": 0.5,
                        "startDate": "2024-01-01",
                        "targetDate": "2024-03-01",
                        "url": "https://linear.app/team/project/test-project",
                        "createdAt": "2024-01-01T00:00:00Z",
                        "updatedAt": "2024-01-15T00:00:00Z"
                    }
                ],
                "pageInfo": {
                    "hasNextPage": False,
                    "endCursor": None
                }
            }
        }
    }


@pytest.fixture
def linear_cycles_response():
    """Sample Linear cycles response."""
    return {
        "data": {
            "cycles": {
                "nodes": [
                    {
                        "id": "cycle_123",
                        "number": 1,
                        "name": "Sprint 1",
                        "description": "First sprint",
                        "startsAt": "2024-01-01T00:00:00Z",
                        "endsAt": "2024-01-14T00:00:00Z",
                        "completedAt": None,
                        "progress": 0.75
                    }
                ],
                "pageInfo": {
                    "hasNextPage": False,
                    "endCursor": None
                }
            }
        }
    }


@pytest.fixture
def mock_linear_graphql():
    """Mock GraphQL client for Linear."""
    async def mock_graphql(query, variables=None, **kwargs):
        if "projects" in query:
            return {
                "data": {
                    "projects": {
                        "nodes": [
                            {
                                "id": "proj_123",
                                "name": "Test Project",
                                "description": "A test project",
                                "state": "started",
                                "progress": 0.5,
                                "url": "https://linear.app/team/project/test"
                            }
                        ],
                        "pageInfo": {
                            "hasNextPage": False,
                            "endCursor": None
                        }
                    }
                }
            }
        elif "cycles" in query:
            return {
                "data": {
                    "cycles": {
                        "nodes": [
                            {
                                "id": "cycle_123",
                                "number": 1,
                                "name": "Sprint 1",
                                "startsAt": "2024-01-01T00:00:00Z",
                                "endsAt": "2024-01-14T00:00:00Z"
                            }
                        ],
                        "pageInfo": {
                            "hasNextPage": False,
                            "endCursor": None
                        }
                    }
                }
            }
        return {"data": {}}

    return AsyncMock(side_effect=mock_graphql)


# ============================================================================
# Jira Fixtures
# ============================================================================

@pytest.fixture
def jira_epic_response():
    """Sample Jira epic response."""
    return {
        "id": "10001",
        "key": "PROJ-1",
        "fields": {
            "summary": "Test Epic",
            "description": {"type": "doc", "content": []},
            "status": {"name": "In Progress"},
            "priority": {"name": "High"},
            "labels": ["backend", "api"],
            "duedate": "2024-03-01",
            "created": "2024-01-01T00:00:00.000+0000",
            "updated": "2024-01-15T00:00:00.000+0000"
        }
    }


@pytest.fixture
def jira_sprint_response():
    """Sample Jira sprint response."""
    return {
        "values": [
            {
                "id": 1,
                "name": "Sprint 1",
                "state": "active",
                "goal": "Complete core features",
                "startDate": "2024-01-01T00:00:00.000Z",
                "endDate": "2024-01-14T00:00:00.000Z",
                "activatedDate": "2024-01-01T00:00:00.000Z",
                "createdDate": "2023-12-15T00:00:00.000Z"
            }
        ],
        "maxResults": 50,
        "startAt": 0,
        "isLast": True
    }


@pytest.fixture
def mock_jira_http():
    """Mock HTTP client for Jira."""
    async def mock_request(method, url, **kwargs):
        if "/search" in url:
            return {
                "issues": [
                    {
                        "id": "10001",
                        "key": "PROJ-1",
                        "fields": {
                            "summary": "Test Epic",
                            "status": {"name": "In Progress"},
                            "created": "2024-01-01T00:00:00.000+0000"
                        }
                    }
                ],
                "total": 1,
                "maxResults": 50,
                "startAt": 0
            }
        elif "/sprint" in url:
            return {
                "values": [
                    {
                        "id": 1,
                        "name": "Sprint 1",
                        "state": "active",
                        "goal": "Complete core features"
                    }
                ],
                "isLast": True
            }
        return {}

    return AsyncMock(side_effect=mock_request)


# ============================================================================
# Asana Fixtures
# ============================================================================

@pytest.fixture
def asana_portfolio_response():
    """Sample Asana portfolio response."""
    return {
        "data": {
            "gid": "12345",
            "name": "Test Portfolio",
            "color": "light-green",
            "permalink_url": "https://app.asana.com/0/12345",
            "created_at": "2024-01-01T00:00:00.000Z",
            "public": True
        }
    }


@pytest.fixture
def asana_milestones_response():
    """Sample Asana milestones response."""
    return {
        "data": [
            {
                "gid": "54321",
                "name": "Phase 1 Complete",
                "notes": "All phase 1 deliverables",
                "due_on": "2024-02-01",
                "completed": False,
                "completed_at": None,
                "is_milestone": True,
                "created_at": "2024-01-01T00:00:00.000Z",
                "modified_at": "2024-01-10T00:00:00.000Z"
            }
        ]
    }


@pytest.fixture
def mock_asana_http():
    """Mock for ``provider._paginate_cursor`` — returns a flat list of items
    based on the URL path. The fixture is patched ON ``_paginate_cursor``
    (not on the underlying HTTP request method), so its signature mirrors
    that helper: ``(url, **kwargs) -> list[dict]``.
    """
    async def mock_paginate_cursor(url, **kwargs):
        if "/portfolios" in url:
            return [
                {
                    "gid": "12345",
                    "name": "Test Portfolio",
                    "color": "light-green",
                    "permalink_url": "https://app.asana.com/0/12345",
                }
            ]
        elif "/tasks" in url:
            return [
                {
                    "gid": "54321",
                    "name": "Milestone 1",
                    "is_milestone": True,
                    "completed": False,
                }
            ]
        return []

    return AsyncMock(side_effect=mock_paginate_cursor)


# ============================================================================
# Shared Fixtures
# ============================================================================

@pytest.fixture
def mock_db_session():
    """Mock database session."""
    session = MagicMock()
    session.query = MagicMock(return_value=MagicMock())
    session.add = MagicMock()
    session.commit = MagicMock()
    session.rollback = MagicMock()
    return session


@pytest.fixture
def mock_credentials():
    """Mock OAuth credentials."""
    return {
        "access_token": "test_access_token",
        "refresh_token": "test_refresh_token",
        "config": {
            "owner": "test_user",
            "repo": "test_repo"
        }
    }


@pytest.fixture
def sample_campaign_request():
    """Sample campaign creation request."""
    from modules.campaign_providers.base import CreateCampaignRequest, CampaignType

    return CreateCampaignRequest(
        name="Test Campaign",
        description="A test campaign",
        campaign_type=CampaignType.SPRINT,
        start_date=date(2024, 1, 1),
        target_end_date=date(2024, 3, 1)
    )


@pytest.fixture
def sample_phase_request():
    """Sample phase creation request."""
    from modules.campaign_providers.base import CreatePhaseRequest, GateType

    return CreatePhaseRequest(
        campaign_id="campaign_123",
        name="Phase 1",
        description="First phase",
        sequence_order=1,
        planned_start_date=date(2024, 1, 1),
        planned_end_date=date(2024, 1, 31),
        gate_type=GateType.MANUAL
    )
