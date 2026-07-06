"""
Game Deployment Service

Orchestrates the full lifecycle of game sessions:
1. VM provisioning with liminal-game template
2. Dynamic MCP server registration
3. Match creation in Liminal engine
4. Agent session management
5. Cleanup and cost tracking
"""

import logging
import secrets
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any, List

from sqlalchemy.orm import Session

from modules.models import (
    GameSession,
    GameSessionParticipant,
    VMInstance,
    MCPServerInstance,
    MCPServerDefinition,
    Agent,
    Ecosystem,
)
from modules.mcp.client_manager import MCPClientManager

logger = logging.getLogger(__name__)


class GameDeploymentService:
    """
    Manages game session lifecycle from VM provisioning to cleanup.

    Flow:
    1. create_game_session() - Provisions VM, registers MCP, creates match
    2. join_session() - Connects agent to game session
    3. end_session() - Ends match, collects metrics, terminates VM
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id

    async def create_game_session(
        self,
        game_mode: str = "deathmatch",
        game_config: Optional[Dict] = None,
        max_agents: int = 10,
        creator_agent_id: Optional[int] = None,
        display_name: Optional[str] = None,
    ) -> GameSession:
        """
        Create a new game session with VM allocation.

        1. Creates GameSession record (pending)
        2. Provisions VM with liminal-game-server template
        3. Registers dynamic MCP server instance
        4. Creates match in Liminal engine
        5. Returns session ready for agents to join
        """
        # Generate session code
        session_code = f"MATCH-{secrets.token_hex(6).upper()}"

        # Create session record
        session = GameSession(
            session_code=session_code,
            display_name=display_name or f"{game_mode.title()} Match",
            ecosystem_id=self.ecosystem_id,
            creator_agent_id=creator_agent_id,
            game_mode=game_mode,
            game_config=game_config or {},
            max_agents=max_agents,
            status="pending",
        )
        self.db.add(session)
        self.db.commit()

        try:
            # Phase 1: Provision VM
            session.status = "provisioning"
            self.db.commit()

            vm = await self._provision_game_vm(session)
            session.vm_instance_id = vm.id
            session.provisioned_at = datetime.now(timezone.utc)
            self.db.commit()

            # Phase 2: Register MCP server
            session.status = "registering"
            self.db.commit()

            mcp_instance = await self._register_game_mcp(session, vm)
            session.mcp_instance_id = mcp_instance.id
            self.db.commit()

            # Phase 3: Create match in Liminal
            session.status = "starting"
            self.db.commit()

            liminal_match_id = await self._create_liminal_match(session, mcp_instance)
            session.liminal_match_id = liminal_match_id
            session.status = "active"
            session.started_at = datetime.now(timezone.utc)
            self.db.commit()

            logger.info(
                f"Game session {session_code} ready: "
                f"VM={vm.instance_id}, Match={liminal_match_id}"
            )
            return session

        except Exception as e:
            session.status = "failed"
            self.db.commit()
            logger.error(f"Failed to create game session: {e}")
            raise

    async def _provision_game_vm(self, session: GameSession) -> VMInstance:
        """Provision a VM with the liminal-game-server template."""
        from modules.services.vm_provisioning_service import VMProvisioningService

        vm_service = VMProvisioningService(self.db, self.ecosystem_id)

        vm_request = await vm_service.request_vm(
            name=f"liminal-{session.session_code.lower()}",
            template_id="liminal-game-server",
            purpose=f"Game session {session.session_code}",
            ttl_hours=4,
            secrets={
                "LIMINAL_AUTH_SECRET": self._generate_session_secret(),
            },
            metadata={
                "game_session_id": session.id,
                "game_mode": session.game_mode,
            },
        )

        # Wait for VM to be ready (polling)
        vm = await vm_service.wait_for_ready(vm_request.id, timeout_seconds=300)
        return vm

    async def _register_game_mcp(
        self,
        session: GameSession,
        vm: VMInstance,
    ) -> MCPServerInstance:
        """Register dynamic MCP server instance pointing to VM."""
        # Find liminal-game definition
        definition = (
            self.db.query(MCPServerDefinition)
            .filter(MCPServerDefinition.name == "liminal-game")
            .first()
        )

        if not definition:
            raise ValueError("liminal-game MCP definition not found. Run seed_game_infrastructure.")

        # Get VM IP address
        vm_ip = vm.public_ip or vm.private_ip
        if not vm_ip:
            raise ValueError(f"VM {vm.id} has no IP address")

        # Convergence: route through MCPInstanceService.
        # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
        from modules.services.entity_management import MCPInstanceService

        mcp_service = MCPInstanceService(db=self.db)
        instance_result = mcp_service.upsert_by_instance_name(
            instance_name=f"liminal-game-{session.session_code}",
            definition_id=definition.id,
            ecosystem_id=self.ecosystem_id,
            fields={
                "connection_config": {
                    "url": f"http://{vm_ip}:5000",
                    "transport": "http",
                    "timeout": 30,
                },
                "secrets": {
                    "LIMINAL_AUTH_SECRET": vm.provider_metadata.get("LIMINAL_AUTH_SECRET", ""),
                },
                # The VM is already up at this call site (we just read
                # its IP); the instance row reflects that with status
                # "running" rather than the service's default "pending".
                "status": "running",
                "is_active": True,
            },
        )
        if not instance_result.success or instance_result.entity is None:
            raise RuntimeError(
                f"MCPInstanceService.upsert_by_instance_name failed: "
                f"{instance_result.error}"
            )
        instance = instance_result.entity

        # Trigger tool discovery
        try:
            client_manager = MCPClientManager()
            await client_manager.discover_tools(instance.id)
        except Exception as e:
            logger.warning(f"Tool discovery failed for session MCP: {e}")

        return instance

    async def _create_liminal_match(
        self,
        session: GameSession,
        mcp_instance: MCPServerInstance,
    ) -> str:
        """Create match in Liminal engine via MCP."""
        client_manager = MCPClientManager()

        # Call CreateMatch tool on the Liminal MCP server
        result = await client_manager.call_tool(
            server_id=mcp_instance.id,
            tool_name="CreateMatch",
            arguments={
                "gameMode": session.game_mode,
                "config": session.game_config,
                "maxPlayers": session.max_agents,
            },
            ecosystem_id=self.ecosystem_id,
        )

        if result.get("status") == "error":
            raise ValueError(f"Failed to create match: {result.get('error')}")

        return result.get("matchId") or result.get("match_id")

    def _generate_session_secret(self) -> str:
        """Generate a unique JWT secret for this session."""
        return secrets.token_urlsafe(32)

    async def join_session(
        self,
        session_id: int,
        agent_id: int,
        role: str = "player",
        team: Optional[str] = None,
    ) -> GameSessionParticipant:
        """Join an agent to a game session."""
        session = (
            self.db.query(GameSession)
            .filter(
                GameSession.id == session_id,
                GameSession.ecosystem_id == self.ecosystem_id,
            )
            .first()
        )

        if not session:
            raise ValueError("Session not found")

        if session.status != "active":
            raise ValueError(f"Session is {session.status}, cannot join")

        # Check capacity
        current_count = (
            self.db.query(GameSessionParticipant)
            .filter(
                GameSessionParticipant.session_id == session_id,
                GameSessionParticipant.left_at.is_(None),
            )
            .count()
        )

        if current_count >= session.max_agents:
            raise ValueError("Session is full")

        # Check if agent already in session
        existing = (
            self.db.query(GameSessionParticipant)
            .filter(
                GameSessionParticipant.session_id == session_id,
                GameSessionParticipant.agent_id == agent_id,
                GameSessionParticipant.left_at.is_(None),
            )
            .first()
        )

        if existing:
            raise ValueError("Agent already in session")

        # Connect agent to Liminal
        client_manager = MCPClientManager()
        result = await client_manager.call_tool(
            server_id=session.mcp_instance_id,
            tool_name="JoinMatch",
            arguments={
                "matchId": session.liminal_match_id,
                "agentId": str(agent_id),
                "role": role,
                "team": team,
            },
            ecosystem_id=self.ecosystem_id,
        )

        if result.get("status") == "error":
            raise ValueError(f"Failed to join match: {result.get('error')}")

        # Create participant record
        participant = GameSessionParticipant(
            session_id=session_id,
            agent_id=agent_id,
            liminal_entity_id=result.get("entityId") or result.get("entity_id"),
            role=role,
            team=team,
        )
        self.db.add(participant)
        session.total_agents_joined += 1
        self.db.commit()

        return participant

    async def leave_session(
        self,
        session_id: int,
        agent_id: int,
        reason: str = "voluntary",
    ) -> GameSessionParticipant:
        """Remove an agent from a game session."""
        participant = (
            self.db.query(GameSessionParticipant)
            .filter(
                GameSessionParticipant.session_id == session_id,
                GameSessionParticipant.agent_id == agent_id,
                GameSessionParticipant.left_at.is_(None),
            )
            .first()
        )

        if not participant:
            raise ValueError("Participant not found")

        session = (
            self.db.query(GameSession)
            .filter(GameSession.id == session_id)
            .first()
        )

        # Disconnect from Liminal
        if session and session.mcp_instance_id and session.liminal_match_id:
            try:
                client_manager = MCPClientManager()
                await client_manager.call_tool(
                    server_id=session.mcp_instance_id,
                    tool_name="LeaveMatch",
                    arguments={
                        "matchId": session.liminal_match_id,
                        "entityId": participant.liminal_entity_id,
                    },
                    ecosystem_id=self.ecosystem_id,
                )
            except Exception as e:
                logger.warning(f"Failed to disconnect from Liminal: {e}")

        participant.left_at = datetime.now(timezone.utc)
        participant.disconnect_reason = reason
        self.db.commit()

        return participant

    async def end_session(
        self,
        session_id: int,
        reason: str = "completed",
    ) -> GameSession:
        """End a game session and clean up resources."""
        session = (
            self.db.query(GameSession)
            .filter(
                GameSession.id == session_id,
                GameSession.ecosystem_id == self.ecosystem_id,
            )
            .first()
        )

        if not session:
            raise ValueError("Session not found")

        if session.status in ["completed", "cancelled", "failed"]:
            return session  # Already ended

        session.status = "ending"
        self.db.commit()

        try:
            # Phase 1: End match in Liminal
            if session.mcp_instance_id and session.liminal_match_id:
                await self._end_liminal_match(session)

            # Phase 2: Collect metrics
            await self._collect_session_metrics(session)

            # Phase 3: Mark all participants as left
            self._mark_participants_left(session)

            # Phase 4: Terminate VM
            if session.vm_instance_id:
                await self._terminate_vm(session)

            # Phase 5: Disable MCP instance
            if session.mcp_instance_id:
                mcp_instance = (
                    self.db.query(MCPServerInstance)
                    .filter(MCPServerInstance.id == session.mcp_instance_id)
                    .first()
                )
                if mcp_instance:
                    mcp_instance.enabled = False
                    mcp_instance.status = "stopped"

            # Finalize
            session.status = "completed" if reason == "completed" else reason
            session.ended_at = datetime.now(timezone.utc)
            if session.started_at:
                session.duration_seconds = int(
                    (session.ended_at - session.started_at).total_seconds()
                )

            self.db.commit()
            logger.info(f"Game session {session.session_code} ended: {reason}")
            return session

        except Exception as e:
            session.status = "failed"
            self.db.commit()
            logger.error(f"Failed to end game session: {e}")
            raise

    async def _end_liminal_match(self, session: GameSession):
        """Stop match in Liminal engine."""
        try:
            client_manager = MCPClientManager()
            await client_manager.call_tool(
                server_id=session.mcp_instance_id,
                tool_name="StopSimulation",
                arguments={"matchId": session.liminal_match_id},
                ecosystem_id=self.ecosystem_id,
            )
        except Exception as e:
            logger.warning(f"Failed to stop Liminal match: {e}")

    async def _collect_session_metrics(self, session: GameSession):
        """Collect game metrics before cleanup."""
        if not session.mcp_instance_id:
            return

        try:
            client_manager = MCPClientManager()
            result = await client_manager.call_tool(
                server_id=session.mcp_instance_id,
                tool_name="GetMatchStats",
                arguments={"matchId": session.liminal_match_id},
                ecosystem_id=self.ecosystem_id,
            )
            session.metrics = result.get("stats", {})
        except Exception as e:
            logger.warning(f"Failed to collect metrics: {e}")

    def _mark_participants_left(self, session: GameSession):
        """Mark all active participants as left."""
        now = datetime.now(timezone.utc)
        (
            self.db.query(GameSessionParticipant)
            .filter(
                GameSessionParticipant.session_id == session.id,
                GameSessionParticipant.left_at.is_(None),
            )
            .update(
                {
                    GameSessionParticipant.left_at: now,
                    GameSessionParticipant.disconnect_reason: "session_ended",
                }
            )
        )

    async def _terminate_vm(self, session: GameSession):
        """Terminate the session's VM."""
        from modules.services.vm_provisioning_service import VMProvisioningService

        try:
            vm_service = VMProvisioningService(self.db, self.ecosystem_id)
            await vm_service.terminate_vm(session.vm_instance_id)
        except Exception as e:
            logger.warning(f"Failed to terminate VM: {e}")

    def list_active_sessions(self) -> List[GameSession]:
        """List active game sessions for ecosystem."""
        return (
            self.db.query(GameSession)
            .filter(
                GameSession.ecosystem_id == self.ecosystem_id,
                GameSession.status.in_(
                    ["pending", "provisioning", "registering", "starting", "active"]
                ),
            )
            .order_by(GameSession.created_at.desc())
            .all()
        )

    def get_session(self, session_id: int) -> Optional[GameSession]:
        """Get session by ID."""
        return (
            self.db.query(GameSession)
            .filter(
                GameSession.id == session_id,
                GameSession.ecosystem_id == self.ecosystem_id,
            )
            .first()
        )

    def get_session_by_code(self, session_code: str) -> Optional[GameSession]:
        """Get session by code."""
        return (
            self.db.query(GameSession)
            .filter(
                GameSession.session_code == session_code,
                GameSession.ecosystem_id == self.ecosystem_id,
            )
            .first()
        )

    def get_agent_sessions(
        self,
        agent_id: int,
        include_completed: bool = False,
    ) -> List[Dict[str, Any]]:
        """Get sessions an agent has participated in."""
        query = (
            self.db.query(GameSessionParticipant)
            .join(GameSession)
            .filter(
                GameSessionParticipant.agent_id == agent_id,
                GameSession.ecosystem_id == self.ecosystem_id,
            )
        )

        if not include_completed:
            query = query.filter(
                GameSession.status.in_(["active", "starting"])
            )

        participants = query.order_by(GameSessionParticipant.joined_at.desc()).all()

        return [
            {
                **p.to_dict(),
                "session": p.session.to_dict() if p.session else None,
            }
            for p in participants
        ]
