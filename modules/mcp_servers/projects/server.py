"""
Projects MCP Server - Core Implementation

Project management tools for AI agents interacting with
Linear, Jira, GitHub Issues, and other providers.
"""

import logging
from typing import Any, Dict, Optional, List
from datetime import datetime, timezone

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool

logger = logging.getLogger(__name__)


class ProjectsServer(BaseMCPServer):
    """
    Projects MCP Server implementation.

    Provides tools for:
    - Listing projects and issues
    - Creating, updating, and deleting issues
    - Managing issue status, assignees, and labels
    - Adding comments to issues
    """

    SERVER_NAME = "projects-mcp-server"
    SERVER_VERSION = "1.0.0"

    async def _get_project_client(
        self,
        ecosystem_id: int,
        db,
        provider_name: Optional[str] = None,
        agent_id: Optional[int] = None,
    ):
        """Get a project client for the ecosystem or agent."""
        from modules.project_providers.factory import (
            get_project_client,
            get_default_project_client,
            get_project_client_for_agent,
            get_internal_project_client,
        )

        # If agent_id provided, try to use agent bindings
        if agent_id:
            client = get_project_client_for_agent(
                agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                db=db,
                provider_name=provider_name,
            )
            if client:
                return client

        # Fall back to ecosystem-level
        if provider_name:
            if provider_name == "internal":
                return get_internal_project_client(
                    ecosystem_id=ecosystem_id,
                    db=db,
                    agent_id=agent_id,
                )
            return get_project_client(
                provider_name=provider_name,
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )
        else:
            client = get_default_project_client(
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )
            if client:
                return client

            # Keep project tools operational even when no explicit provider row exists.
            # Internal provider is local-first and requires no OAuth bootstrap.
            logger.info(
                "No default project provider configured for ecosystem %s; falling back to internal provider",
                ecosystem_id,
            )
            return get_internal_project_client(
                ecosystem_id=ecosystem_id,
                db=db,
                agent_id=agent_id,
            )

    # ========================================================================
    # PROJECT TOOLS
    # ========================================================================

    @mcp_tool(
        name="list_projects",
        description="List all accessible projects"
    )
    async def _list_projects(
        self,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """List all accessible projects."""
        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            client = await self._get_project_client(ecosystem_id, db, provider_name, agent_id)
            projects = await client.list_projects()

            return {
                "success": True,
                "projects": [
                    {
                        "id": project.id,
                        "name": project.name,
                        "key": project.key,
                        "provider": project.provider,
                        "description": project.description,
                        "url": project.url,
                        "is_archived": project.is_archived,
                    }
                    for project in projects
                ],
                "count": len(projects),
            }
        except Exception as e:
            logger.error(f"Error listing projects: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="create_project",
        description="Create a new internal project for issue tracking"
    )
    async def _create_project(
        self,
        name: str,
        key: str,
        description: Optional[str] = None,
        visibility: str = "ecosystem",
        icon: Optional[str] = None,
        color: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Create a new project."""
        if not name or not key:
            return {"success": False, "error": "name and key are required"}

        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        # Validate key format (alphanumeric, 2-10 chars)
        import re
        if not re.match(r'^[A-Za-z][A-Za-z0-9]{1,9}$', key):
            return {
                "success": False,
                "error": "key must be 2-10 alphanumeric characters starting with a letter"
            }

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            from modules.project_providers.base import CreateProjectRequest

            request = CreateProjectRequest(
                name=name,
                key=key.upper(),
                description=description,
                visibility=visibility,
                icon=icon,
                color=color,
            )

            client = await self._get_project_client(ecosystem_id, db, None, agent_id)
            project = await client.create_project(request)

            logger.info(f"Created project '{name}' ({key}) in ecosystem {ecosystem_id}")

            return {
                "success": True,
                "project": {
                    "id": project.id,
                    "name": project.name,
                    "key": project.key,
                    "description": project.description,
                    "visibility": project.metadata.get("visibility", "ecosystem"),
                },
                "message": f"Project '{name}' created successfully with key {project.key}",
            }
        except ValueError as e:
            return {"success": False, "error": str(e)}
        except Exception as e:
            logger.error(f"Error creating project: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_project",
        description="Get details of a specific project"
    )
    async def _get_project(
        self,
        project_id: str,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get details of a specific project."""
        if not project_id:
            return {"success": False, "error": "project_id is required"}

        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            client = await self._get_project_client(ecosystem_id, db, provider_name, agent_id)
            project = await client.get_project(project_id)

            if not project:
                return {"success": False, "error": "Project not found"}

            return {
                "success": True,
                "project": {
                    "id": project.id,
                    "name": project.name,
                    "key": project.key,
                    "provider": project.provider,
                    "description": project.description,
                    "url": project.url,
                    "is_archived": project.is_archived,
                },
            }
        except Exception as e:
            logger.error(f"Error getting project {project_id}: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_issues",
        description="List issues with optional filtering by project, status, priority, assignees, or search query"
    )
    async def _list_issues(
        self,
        project_id: Optional[str] = None,
        status: Optional[List[str]] = None,
        priority: Optional[List[str]] = None,
        assignee_ids: Optional[List[str]] = None,
        query: Optional[str] = None,
        limit: int = 50,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """List issues with optional filtering."""
        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            from modules.project_providers.base import IssueFilter, IssueStatus, IssuePriority

            # Build filter
            issue_filter = None
            if project_id or status or priority or assignee_ids or query:
                issue_filter = IssueFilter(
                    project_id=project_id,
                    status=[IssueStatus(s) for s in status] if status else None,
                    priority=[IssuePriority(p) for p in priority] if priority else None,
                    assignee_ids=assignee_ids,
                    query=query,
                )

            client = await self._get_project_client(ecosystem_id, db, provider_name, agent_id)
            issues = await client.list_issues(
                filter=issue_filter,
                limit=limit,
            )

            return {
                "success": True,
                "issues": [
                    {
                        "id": issue.id,
                        "identifier": issue.identifier,
                        "title": issue.title,
                        "description": issue.description[:200] + "..." if issue.description and len(issue.description) > 200 else issue.description,
                        "project_id": issue.project_id,
                        "status": issue.status.value if hasattr(issue.status, 'value') else str(issue.status),
                        "priority": issue.priority.value if hasattr(issue.priority, 'value') else str(issue.priority),
                        "issue_type": issue.issue_type.value if hasattr(issue.issue_type, 'value') else str(issue.issue_type),
                        "assignees": [{"id": a.id, "name": a.name} for a in issue.assignees],
                        "labels": [{"id": l.id, "name": l.name, "color": l.color} for l in issue.labels],
                        "due_date": issue.due_date.isoformat() if issue.due_date else None,
                        "url": issue.url,
                    }
                    for issue in issues
                ],
                "count": len(issues),
            }
        except Exception as e:
            logger.error(f"Error listing issues: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="search_issues",
        description=(
            "Search issues by free-text query across the configured project "
            "provider. Use this BEFORE proposing to create a new issue: if an "
            "existing open issue covers the same problem, prefer linking to it. "
            "Returns up to ``limit`` matches, open-status by default."
        ),
    )
    async def _search_issues(
        self,
        query: str,
        project_id: Optional[str] = None,
        include_closed: bool = False,
        limit: int = 5,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Search existing issues for duplicate detection.

        Thin wrapper over ``list_issues(query=...)`` that makes dedup intent
        explicit in the tool name and scopes to open issues unless
        ``include_closed`` is True. Designed to be the first tool an intake
        agent calls before proposing a new ticket.
        """
        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}
        query = (query or "").strip()
        if not query:
            return {"success": False, "error": "query is required"}

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            from modules.project_providers.base import IssueFilter, IssueStatus

            status_filter: Optional[List[IssueStatus]] = None
            if not include_closed:
                # Open-ish statuses only. Provider adapters map to their own
                # terminology; we include the canonical "open" set here.
                status_filter = [
                    IssueStatus.BACKLOG,
                    IssueStatus.TODO,
                    IssueStatus.IN_PROGRESS,
                ] if hasattr(IssueStatus, "BACKLOG") else None

            issue_filter = IssueFilter(
                project_id=project_id,
                status=status_filter,
                query=query,
            )

            client = await self._get_project_client(ecosystem_id, db, provider_name, agent_id)
            issues = await client.list_issues(filter=issue_filter, limit=max(1, min(limit, 25)))

            return {
                "success": True,
                "query": query,
                "count": len(issues),
                "issues": [
                    {
                        "id": issue.id,
                        "identifier": issue.identifier,
                        "title": issue.title,
                        "description": (
                            (issue.description[:200] + "...")
                            if issue.description and len(issue.description) > 200
                            else issue.description
                        ),
                        "project_id": issue.project_id,
                        "status": issue.status.value if hasattr(issue.status, "value") else str(issue.status),
                        "url": issue.url,
                    }
                    for issue in issues
                ],
            }
        except Exception as e:
            logger.error(f"Error searching issues: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_issue",
        description="Get details of a specific issue"
    )
    async def _get_issue(
        self,
        issue_id: str,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get details of a specific issue."""
        if not issue_id:
            return {"success": False, "error": "issue_id is required"}

        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            client = await self._get_project_client(ecosystem_id, db, provider_name, agent_id)
            issue = await client.get_issue(issue_id)

            if not issue:
                return {"success": False, "error": "Issue not found"}

            return {
                "success": True,
                "issue": {
                    "id": issue.id,
                    "identifier": issue.identifier,
                    "title": issue.title,
                    "description": issue.description,
                    "project_id": issue.project_id,
                    "provider": issue.provider,
                    "status": issue.status.value if hasattr(issue.status, 'value') else str(issue.status),
                    "priority": issue.priority.value if hasattr(issue.priority, 'value') else str(issue.priority),
                    "issue_type": issue.issue_type.value if hasattr(issue.issue_type, 'value') else str(issue.issue_type),
                    "assignees": [
                        {"id": a.id, "name": a.name, "email": a.email}
                        for a in issue.assignees
                    ],
                    "labels": [
                        {"id": l.id, "name": l.name, "color": l.color}
                        for l in issue.labels
                    ],
                    "parent_id": issue.parent_id,
                    "due_date": issue.due_date.isoformat() if issue.due_date else None,
                    "estimate": issue.estimate,
                    "url": issue.url,
                    "created_at": issue.created_at.isoformat() if issue.created_at else None,
                    "updated_at": issue.updated_at.isoformat() if issue.updated_at else None,
                },
            }
        except Exception as e:
            logger.error(f"Error getting issue {issue_id}: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="create_issue",
        description="Create a new issue in a project"
    )
    async def _create_issue(
        self,
        project_id: str,
        title: str,
        description: Optional[str] = None,
        priority: Optional[str] = None,
        issue_type: str = "task",
        assignee_ids: Optional[List[str]] = None,
        label_ids: Optional[List[str]] = None,
        parent_id: Optional[str] = None,
        due_date: Optional[str] = None,
        estimate: Optional[float] = None,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Create a new issue."""
        if not project_id or not title:
            return {"success": False, "error": "project_id and title are required"}

        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            from modules.project_providers.base import CreateIssueRequest, IssuePriority, IssueType

            # Parse due date if provided
            due = datetime.fromisoformat(due_date.replace("Z", "+00:00")) if due_date else None

            request = CreateIssueRequest(
                title=title,
                project_id=project_id,
                description=description,
                priority=IssuePriority(priority) if priority else None,
                issue_type=IssueType(issue_type) if issue_type else IssueType.TASK,
                assignee_ids=assignee_ids or [],
                label_ids=label_ids or [],
                parent_id=parent_id,
                due_date=due,
                estimate=estimate,
            )

            client = await self._get_project_client(ecosystem_id, db, provider_name, agent_id)
            issue = await client.create_issue(request)

            logger.info(f"Created issue '{title}' in project {project_id}")

            return {
                "success": True,
                "issue": {
                    "id": issue.id,
                    "identifier": issue.identifier,
                    "title": issue.title,
                    "status": issue.status.value if hasattr(issue.status, 'value') else str(issue.status),
                    "url": issue.url,
                },
                "message": f"Issue '{title}' created successfully",
            }
        except Exception as e:
            logger.error(f"Error creating issue: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="update_issue",
        description="Update an existing issue"
    )
    async def _update_issue(
        self,
        issue_id: str,
        title: Optional[str] = None,
        description: Optional[str] = None,
        priority: Optional[str] = None,
        due_date: Optional[str] = None,
        estimate: Optional[float] = None,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Update an existing issue."""
        if not issue_id:
            return {"success": False, "error": "issue_id is required"}

        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            from modules.project_providers.base import UpdateIssueRequest, IssuePriority

            # Parse due date if provided
            due = datetime.fromisoformat(due_date.replace("Z", "+00:00")) if due_date else None

            request = UpdateIssueRequest(
                title=title,
                description=description,
                priority=IssuePriority(priority) if priority else None,
                due_date=due,
                estimate=estimate,
            )

            client = await self._get_project_client(ecosystem_id, db, provider_name, agent_id)
            issue = await client.update_issue(issue_id, request)

            logger.info(f"Updated issue {issue_id}")

            return {
                "success": True,
                "issue": {
                    "id": issue.id,
                    "identifier": issue.identifier,
                    "title": issue.title,
                    "status": issue.status.value if hasattr(issue.status, 'value') else str(issue.status),
                    "url": issue.url,
                },
                "message": "Issue updated successfully",
            }
        except Exception as e:
            logger.error(f"Error updating issue {issue_id}: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="delete_issue",
        description="Delete (archive) an issue"
    )
    async def _delete_issue(
        self,
        issue_id: str,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Delete (archive) an issue."""
        if not issue_id:
            return {"success": False, "error": "issue_id is required"}

        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            client = await self._get_project_client(ecosystem_id, db, provider_name, agent_id)
            success = await client.delete_issue(issue_id)

            if success:
                logger.info(f"Deleted issue {issue_id}")
                return {"success": True, "message": "Issue deleted successfully"}
            else:
                return {"success": False, "error": "Failed to delete issue"}
        except Exception as e:
            logger.error(f"Error deleting issue {issue_id}: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="transition_issue",
        description="Transition an issue to a new status (backlog, todo, in_progress, in_review, done, cancelled)"
    )
    async def _transition_issue(
        self,
        issue_id: str,
        status: str,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Transition an issue to a new status."""
        if not issue_id or not status:
            return {"success": False, "error": "issue_id and status are required"}

        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            from modules.project_providers.base import IssueStatus

            client = await self._get_project_client(ecosystem_id, db, provider_name, agent_id)
            issue = await client.transition_issue(issue_id, IssueStatus(status))

            logger.info(f"Transitioned issue {issue_id} to {status}")

            return {
                "success": True,
                "issue": {
                    "id": issue.id,
                    "identifier": issue.identifier,
                    "title": issue.title,
                    "status": issue.status.value if hasattr(issue.status, 'value') else str(issue.status),
                    "url": issue.url,
                },
                "message": f"Issue transitioned to {status}",
            }
        except Exception as e:
            logger.error(f"Error transitioning issue {issue_id}: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_statuses",
        description="List available statuses for a project"
    )
    async def _list_statuses(
        self,
        project_id: str,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """List available statuses for a project."""
        if not project_id:
            return {"success": False, "error": "project_id is required"}

        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            client = await self._get_project_client(ecosystem_id, db, provider_name, agent_id)
            statuses = await client.list_available_statuses(project_id)

            return {
                "success": True,
                "statuses": statuses,
                "count": len(statuses),
            }
        except Exception as e:
            logger.error(f"Error listing statuses: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_comments",
        description="List comments on an issue"
    )
    async def _list_comments(
        self,
        issue_id: str,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """List comments on an issue."""
        if not issue_id:
            return {"success": False, "error": "issue_id is required"}

        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            client = await self._get_project_client(ecosystem_id, db, provider_name, agent_id)
            comments = await client.list_comments(issue_id)

            return {
                "success": True,
                "comments": [
                    {
                        "id": comment.id,
                        "body": comment.body,
                        "author_name": comment.author_name,
                        "created_at": comment.created_at.isoformat() if comment.created_at else None,
                    }
                    for comment in comments
                ],
                "count": len(comments),
            }
        except Exception as e:
            logger.error(f"Error listing comments: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="add_issue_comment",
        description="Add a comment to a project issue. Used for issue tracking discussions."
    )
    async def _add_issue_comment(
        self,
        issue_id: str,
        body: str,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Add a comment to an issue."""
        if not issue_id or not body:
            return {"success": False, "error": "issue_id and body are required"}

        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            client = await self._get_project_client(ecosystem_id, db, provider_name, agent_id)
            comment = await client.add_comment(issue_id, body)

            logger.info(f"Added comment to issue {issue_id}")

            return {
                "success": True,
                "comment": {
                    "id": comment.id,
                    "body": comment.body,
                    "author_name": comment.author_name,
                    "created_at": comment.created_at.isoformat() if comment.created_at else None,
                },
                "message": "Comment added successfully",
            }
        except Exception as e:
            logger.error(f"Error adding comment: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="assign_issue",
        description="Assign users to an issue"
    )
    async def _assign_issue(
        self,
        issue_id: str,
        assignee_ids: List[str],
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Assign users to an issue."""
        if not issue_id or not assignee_ids:
            return {"success": False, "error": "issue_id and assignee_ids are required"}

        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            client = await self._get_project_client(ecosystem_id, db, provider_name, agent_id)
            issue = await client.assign_issue(issue_id, assignee_ids)

            logger.info(f"Assigned issue {issue_id} to {assignee_ids}")

            return {
                "success": True,
                "issue": {
                    "id": issue.id,
                    "identifier": issue.identifier,
                    "assignees": [{"id": a.id, "name": a.name} for a in issue.assignees],
                },
                "message": "Issue assigned successfully",
            }
        except Exception as e:
            logger.error(f"Error assigning issue: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="unassign_issue",
        description="Unassign users from an issue"
    )
    async def _unassign_issue(
        self,
        issue_id: str,
        assignee_ids: Optional[List[str]] = None,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Unassign users from an issue."""
        if not issue_id:
            return {"success": False, "error": "issue_id is required"}

        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            client = await self._get_project_client(ecosystem_id, db, provider_name, agent_id)
            issue = await client.unassign_issue(issue_id, assignee_ids)

            logger.info(f"Unassigned issue {issue_id}")

            return {
                "success": True,
                "issue": {
                    "id": issue.id,
                    "identifier": issue.identifier,
                    "assignees": [{"id": a.id, "name": a.name} for a in issue.assignees],
                },
                "message": "Issue unassigned successfully",
            }
        except Exception as e:
            logger.error(f"Error unassigning issue: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_team_members",
        description="List team members who can be assigned to issues"
    )
    async def _list_team_members(
        self,
        project_id: Optional[str] = None,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """List team members who can be assigned to issues."""
        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            client = await self._get_project_client(ecosystem_id, db, provider_name, agent_id)
            members = await client.list_team_members(project_id)

            return {
                "success": True,
                "team_members": [
                    {
                        "id": member.id,
                        "name": member.name,
                        "email": member.email,
                        "avatar_url": member.avatar_url,
                    }
                    for member in members
                ],
                "count": len(members),
            }
        except Exception as e:
            logger.error(f"Error listing team members: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="add_labels",
        description="Add labels to an issue"
    )
    async def _add_labels(
        self,
        issue_id: str,
        label_ids: List[str],
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Add labels to an issue."""
        if not issue_id or not label_ids:
            return {"success": False, "error": "issue_id and label_ids are required"}

        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            client = await self._get_project_client(ecosystem_id, db, provider_name, agent_id)
            issue = await client.add_labels(issue_id, label_ids)

            logger.info(f"Added labels to issue {issue_id}")

            return {
                "success": True,
                "issue": {
                    "id": issue.id,
                    "identifier": issue.identifier,
                    "labels": [{"id": l.id, "name": l.name, "color": l.color} for l in issue.labels],
                },
                "message": "Labels added successfully",
            }
        except Exception as e:
            logger.error(f"Error adding labels: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="remove_labels",
        description="Remove labels from an issue"
    )
    async def _remove_labels(
        self,
        issue_id: str,
        label_ids: List[str],
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Remove labels from an issue."""
        if not issue_id or not label_ids:
            return {"success": False, "error": "issue_id and label_ids are required"}

        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            client = await self._get_project_client(ecosystem_id, db, provider_name, agent_id)
            issue = await client.remove_labels(issue_id, label_ids)

            logger.info(f"Removed labels from issue {issue_id}")

            return {
                "success": True,
                "issue": {
                    "id": issue.id,
                    "identifier": issue.identifier,
                    "labels": [{"id": l.id, "name": l.name, "color": l.color} for l in issue.labels],
                },
                "message": "Labels removed successfully",
            }
        except Exception as e:
            logger.error(f"Error removing labels: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_labels",
        description="List available labels for a project"
    )
    async def _list_labels(
        self,
        project_id: Optional[str] = None,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """List available labels."""
        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            client = await self._get_project_client(ecosystem_id, db, provider_name, agent_id)
            labels = await client.list_labels(project_id)

            return {
                "success": True,
                "labels": [
                    {
                        "id": label.id,
                        "name": label.name,
                        "color": label.color,
                        "description": label.description,
                    }
                    for label in labels
                ],
                "count": len(labels),
            }
        except Exception as e:
            logger.error(f"Error listing labels: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="create_label",
        description="Create a new label for a project. Labels can be applied to issues for categorization."
    )
    async def _create_label(
        self,
        project_id: str,
        name: str,
        color: Optional[str] = None,
        description: Optional[str] = None,
        provider_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Create a new label for a project."""
        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        if not project_id or not name:
            return {"success": False, "error": "project_id and name are required"}

        from modules.database import SessionLocal
        db = SessionLocal()

        try:
            client = await self._get_project_client(ecosystem_id, db, provider_name, agent_id)
            label = await client.create_label(
                project_id=project_id,
                name=name,
                color=color,
                description=description
            )

            logger.info(f"Created label '{name}' in project {project_id}")

            return {
                "success": True,
                "label": {
                    "id": label.id,
                    "name": label.name,
                    "color": label.color,
                    "description": label.description,
                },
                "message": f"Label '{name}' created successfully",
            }
        except Exception as e:
            logger.error(f"Error creating label: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_project_providers",
        description="List configured project providers for the ecosystem"
    )
    async def _list_project_providers(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """List configured project providers for the ecosystem."""
        if not ecosystem_id:
            return {"success": False, "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        from modules.models import ProjectProvider

        db = SessionLocal()

        try:
            providers = db.query(ProjectProvider).filter(
                ProjectProvider.ecosystem_id == ecosystem_id,
                ProjectProvider.is_active == True,
            ).all()

            return {
                "success": True,
                "providers": [
                    {
                        "id": p.id,
                        "provider_name": p.provider_name,
                        "is_default": p.is_default,
                        "oauth_status": p.oauth_status,
                        "capabilities": p.capabilities or {},
                    }
                    for p in providers
                ],
                "count": len(providers),
            }
        except Exception as e:
            logger.error(f"Error listing project providers: {e}")
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="projects_health_check",
        description="Check the health status of the Projects MCP Server"
    )
    async def _health_check(self) -> Dict[str, Any]:
        """Check the health status of the Projects MCP Server."""
        from modules.database import SessionLocal
        from datetime import datetime

        db = SessionLocal()
        try:
            from sqlalchemy import text
            db.execute(text("SELECT 1"))

            return {
                "status": "healthy",
                "service": "projects-mcp-server",
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
        except Exception as e:
            return {
                "status": "unhealthy",
                "service": "projects-mcp-server",
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
        finally:
            db.close()
