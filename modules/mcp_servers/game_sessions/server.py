"""
Game Sessions MCP Server

Agent-facing MCP tools for managing game sessions in The Liminal.
Enables agents to create, join, manage, and end game sessions.
"""

import logging
from typing import Dict, Any, Optional, List

from modules.mcp_servers._framework import (
    BaseMCPServer,
    mcp_tool,
    DurationEstimate,
)

logger = logging.getLogger(__name__)


class GameSessionsServer(BaseMCPServer):
    """
    Game Sessions MCP Server implementation.

    Provides tools for:
    - Creating game sessions with VM provisioning
    - Listing and getting session details
    - Joining and leaving sessions
    - Ending sessions
    - Getting session metrics
    """

    SERVER_NAME = "game-sessions-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Game session management for The Liminal platform"

    # =========================================================================
    # SESSION CREATION TOOLS
    # =========================================================================

    @mcp_tool(
        name="create_game_session",
        title="Create Game Session",
        description="""Create a new game session with VM provisioning.

This tool provisions a dedicated VM running The Liminal game server,
registers it as an MCP server, and creates a match ready for agents to join.

Game modes available:
- deathmatch: Free-for-all combat
- ctf: Capture the flag
- rts: Real-time strategy
- survival: Survival mode

Returns session code and connection details once ready.
Note: Provisioning may take 30-60 seconds.""",
        estimated_duration=DurationEstimate.LONG,
        progress=True,
    )
    async def _create_game_session(
        self,
        game_mode: str = "deathmatch",
        display_name: Optional[str] = None,
        max_agents: int = 10,
        bots: int = 0,
        duration_minutes: Optional[int] = None,
        map_name: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a new game session.

        Args:
            game_mode: Game mode (deathmatch, ctf, rts, survival)
            display_name: Human-readable session name
            max_agents: Maximum agents allowed (default: 10)
            bots: Number of AI bots to add (default: 0)
            duration_minutes: Match duration in minutes
            map_name: Map to use (optional)
            ecosystem_id: Ecosystem context
            agent_id: Creating agent's ID
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        from modules.services.game_deployment_service import GameDeploymentService

        db = SessionLocal()
        try:
            service = GameDeploymentService(db, ecosystem_id)

            # Build game config
            game_config = {
                "bots": bots,
            }
            if duration_minutes:
                game_config["duration_minutes"] = duration_minutes
            if map_name:
                game_config["map"] = map_name

            session = await service.create_game_session(
                game_mode=game_mode,
                game_config=game_config,
                max_agents=max_agents,
                creator_agent_id=agent_id,
                display_name=display_name,
            )

            return {
                "status": "success",
                "message": f"Game session created: {session.session_code}",
                "session": session.to_dict(),
            }

        except Exception as e:
            logger.error(f"Failed to create game session: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # SESSION LISTING TOOLS
    # =========================================================================

    @mcp_tool(
        name="list_game_sessions",
        title="List Game Sessions",
        description="List game sessions in the ecosystem. Filter by status or game mode.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_game_sessions(
        self,
        status: Optional[str] = None,
        game_mode: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List game sessions.

        Args:
            status: Filter by status (active, pending, completed)
            game_mode: Filter by game mode
            limit: Maximum sessions to return
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.database import SessionLocal
        from modules.models import GameSession

        db = SessionLocal()
        try:
            query = db.query(GameSession).filter(
                GameSession.ecosystem_id == ecosystem_id
            )

            if status:
                if status == "active":
                    query = query.filter(
                        GameSession.status.in_(["active", "starting"])
                    )
                elif status == "pending":
                    query = query.filter(
                        GameSession.status.in_(["pending", "provisioning", "registering"])
                    )
                elif status == "completed":
                    query = query.filter(
                        GameSession.status.in_(["completed", "cancelled", "failed"])
                    )
                else:
                    query = query.filter(GameSession.status == status)

            if game_mode:
                query = query.filter(GameSession.game_mode == game_mode)

            sessions = (
                query.order_by(GameSession.created_at.desc())
                .limit(limit)
                .all()
            )

            return {
                "status": "success",
                "sessions": [s.to_dict() for s in sessions],
                "count": len(sessions),
            }

        except Exception as e:
            logger.error(f"Failed to list game sessions: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_game_session",
        title="Get Game Session",
        description="Get details of a specific game session by code.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_game_session(
        self,
        session_code: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get game session details.

        Args:
            session_code: Session code (e.g., MATCH-ABC123)
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not session_code:
            return {"status": "error", "error": "session_code is required"}

        from modules.database import SessionLocal
        from modules.services.game_deployment_service import GameDeploymentService

        db = SessionLocal()
        try:
            service = GameDeploymentService(db, ecosystem_id)
            session = service.get_session_by_code(session_code)

            if not session:
                return {"status": "error", "error": "Session not found"}

            # Include participants
            participants = [p.to_dict() for p in session.participants]

            return {
                "status": "success",
                "session": session.to_dict(),
                "participants": participants,
            }

        except Exception as e:
            logger.error(f"Failed to get game session: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # SESSION PARTICIPATION TOOLS
    # =========================================================================

    @mcp_tool(
        name="join_game_session",
        title="Join Game Session",
        description="""Join a game session as a player, observer, or commander.

Roles:
- player: Active participant in the game
- observer: Can view but not interact
- commander: Can issue orders to bots/units

Returns Liminal entity ID and connection details.""",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _join_game_session(
        self,
        session_code: str,
        role: str = "player",
        team: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Join a game session.

        Args:
            session_code: Session code to join
            role: Role in the game (player, observer, commander)
            team: Team to join (optional)
            ecosystem_id: Ecosystem context
            agent_id: Joining agent's ID
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        if not session_code:
            return {"status": "error", "error": "session_code is required"}

        if role not in ["player", "observer", "commander"]:
            return {
                "status": "error",
                "error": f"Invalid role: {role}. Must be player, observer, or commander",
            }

        from modules.database import SessionLocal
        from modules.services.game_deployment_service import GameDeploymentService

        db = SessionLocal()
        try:
            service = GameDeploymentService(db, ecosystem_id)
            session = service.get_session_by_code(session_code)

            if not session:
                return {"status": "error", "error": "Session not found"}

            participant = await service.join_session(
                session_id=session.id,
                agent_id=agent_id,
                role=role,
                team=team,
            )

            return {
                "status": "success",
                "message": f"Joined session {session_code} as {role}",
                "participant": participant.to_dict(),
                "liminal_entity_id": participant.liminal_entity_id,
            }

        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            logger.error(f"Failed to join game session: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="leave_game_session",
        title="Leave Game Session",
        description="Leave a game session you are currently in.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _leave_game_session(
        self,
        session_code: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Leave a game session.

        Args:
            session_code: Session code to leave
            ecosystem_id: Ecosystem context
            agent_id: Leaving agent's ID
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        if not session_code:
            return {"status": "error", "error": "session_code is required"}

        from modules.database import SessionLocal
        from modules.services.game_deployment_service import GameDeploymentService

        db = SessionLocal()
        try:
            service = GameDeploymentService(db, ecosystem_id)
            session = service.get_session_by_code(session_code)

            if not session:
                return {"status": "error", "error": "Session not found"}

            participant = await service.leave_session(
                session_id=session.id,
                agent_id=agent_id,
                reason="voluntary",
            )

            return {
                "status": "success",
                "message": f"Left session {session_code}",
                "participant": participant.to_dict(),
            }

        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            logger.error(f"Failed to leave game session: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # SESSION MANAGEMENT TOOLS
    # =========================================================================

    @mcp_tool(
        name="end_game_session",
        title="End Game Session",
        description="""End a game session (creator/director only).

This stops the match, collects final metrics, and terminates the VM.
Cannot be undone.""",
        estimated_duration=DurationEstimate.MODERATE,
        destructive=True,
    )
    async def _end_game_session(
        self,
        session_code: str,
        reason: str = "completed",
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        End a game session.

        Args:
            session_code: Session code to end
            reason: Reason for ending (completed, cancelled)
            ecosystem_id: Ecosystem context
            agent_id: Ending agent's ID
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not session_code:
            return {"status": "error", "error": "session_code is required"}

        from modules.database import SessionLocal
        from modules.services.game_deployment_service import GameDeploymentService

        db = SessionLocal()
        try:
            service = GameDeploymentService(db, ecosystem_id)
            session = service.get_session_by_code(session_code)

            if not session:
                return {"status": "error", "error": "Session not found"}

            # Check permissions (creator can end, or any agent if session has creator_agent_id=None)
            if session.creator_agent_id and session.creator_agent_id != agent_id:
                return {
                    "status": "error",
                    "error": "Only the session creator can end the session",
                }

            session = await service.end_session(
                session_id=session.id,
                reason=reason,
            )

            return {
                "status": "success",
                "message": f"Session {session_code} ended",
                "session": session.to_dict(),
            }

        except Exception as e:
            logger.error(f"Failed to end game session: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # METRICS TOOLS
    # =========================================================================

    @mcp_tool(
        name="get_game_session_metrics",
        title="Get Session Metrics",
        description="Get performance metrics for a game session.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_game_session_metrics(
        self,
        session_code: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get session metrics.

        Args:
            session_code: Session code
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not session_code:
            return {"status": "error", "error": "session_code is required"}

        from modules.database import SessionLocal
        from modules.services.game_deployment_service import GameDeploymentService

        db = SessionLocal()
        try:
            service = GameDeploymentService(db, ecosystem_id)
            session = service.get_session_by_code(session_code)

            if not session:
                return {"status": "error", "error": "Session not found"}

            # Get participant stats
            participants = [
                {
                    "agent_id": p.agent_id,
                    "agent_name": p.agent.name if p.agent else None,
                    "role": p.role,
                    "team": p.team,
                    "score": p.score,
                    "kills": p.kills,
                    "deaths": p.deaths,
                    "actions_taken": p.actions_taken,
                    "stats": p.stats,
                }
                for p in session.participants
            ]

            return {
                "status": "success",
                "session_code": session.session_code,
                "game_mode": session.game_mode,
                "status": session.status,
                "duration_seconds": session.duration_seconds,
                "total_agents_joined": session.total_agents_joined,
                "metrics": session.metrics,
                "participants": participants,
                "estimated_cost_usd": float(session.estimated_cost_usd) if session.estimated_cost_usd else None,
                "actual_cost_usd": float(session.actual_cost_usd) if session.actual_cost_usd else None,
            }

        except Exception as e:
            logger.error(f"Failed to get session metrics: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_my_game_sessions",
        title="Get My Game Sessions",
        description="List sessions the calling agent has participated in.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_my_game_sessions(
        self,
        include_completed: bool = False,
        limit: int = 10,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get sessions the calling agent participated in.

        Args:
            include_completed: Include completed sessions
            limit: Maximum sessions to return
            ecosystem_id: Ecosystem context
            agent_id: Requesting agent
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        from modules.database import SessionLocal
        from modules.services.game_deployment_service import GameDeploymentService

        db = SessionLocal()
        try:
            service = GameDeploymentService(db, ecosystem_id)
            sessions = service.get_agent_sessions(
                agent_id=agent_id,
                include_completed=include_completed,
            )

            return {
                "status": "success",
                "sessions": sessions[:limit],
                "count": len(sessions[:limit]),
            }

        except Exception as e:
            logger.error(f"Failed to get agent sessions: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()
