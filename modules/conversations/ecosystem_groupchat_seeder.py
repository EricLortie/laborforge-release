"""
Ecosystem Group Chat Seeder

Creates an "All Agents Group Chat" for each ecosystem during database seeding.
This gives users immediate access to multi-agent conversations with all their agents.

Uses LangGraph with checkpointing for functional multi-agent orchestration.
"""

import logging
import uuid
from typing import Optional, List, Dict
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import Conversation, Message, ConversationParticipant, Agent, Ecosystem

logger = logging.getLogger(__name__)


class EcosystemGroupChatSeeder:
    """
    Seeds each ecosystem with a group chat containing all its agents.
    
    Creates production-ready multi-agent conversations with:
    - Full data structure (Conversation, ConversationParticipant records)
    - Orchestrator agent from ecosystem 1
    - All ecosystem agents as participants
    - Initial welcome message from orchestrator
    """
    
    def __init__(self, db: Session):
        self.db = db
    
    def seed_all_ecosystem_groupchats(self) -> Dict[str, any]:
        """
        Seed group chats for all ecosystems.
        
        Returns:
            Dict with seeding results
        """
        results = {
            "total_ecosystems": 0,
            "conversations_created": 0,
            "skipped": 0,
            "errors": []
        }
        
        try:
            # Get all ecosystems
            ecosystems = self.db.query(Ecosystem).all()
            results["total_ecosystems"] = len(ecosystems)
            
            logger.info(f"Seeding group chats for {len(ecosystems)} ecosystems")
            
            for ecosystem in ecosystems:
                try:
                    conversation_id = self._seed_ecosystem_groupchat(ecosystem)
                    if conversation_id:
                        results["conversations_created"] += 1
                        logger.info(
                            f"Created group chat for ecosystem '{ecosystem.name}' "
                            f"(conversation_id: {conversation_id})"
                        )
                    else:
                        results["skipped"] += 1
                except Exception as e:
                    logger.error(f"Failed to seed group chat for ecosystem {ecosystem.name}: {e}")
                    results["errors"].append(f"{ecosystem.name}: {str(e)}")
                    continue
            
            logger.info(
                f"Ecosystem group chat seeding complete: "
                f"{results['conversations_created']} created, "
                f"{results['skipped']} skipped, "
                f"{len(results['errors'])} errors"
            )
            
            return results
            
        except Exception as e:
            logger.error(f"Error during ecosystem group chat seeding: {e}")
            results["errors"].append(str(e))
            return results
    
    def _seed_ecosystem_groupchat(self, ecosystem: Ecosystem) -> Optional[int]:
        """
        Create a group chat for a specific ecosystem with all active agents.
        Includes both regular agents and system agents for full functionality.
        
        Args:
            ecosystem: Ecosystem to create group chat for
        
        Returns:
            Conversation ID if created, None if skipped
        """
        # Get agents for this ecosystem group chat.
        #
        # Goals:
        # - For regular ecosystems: include all enabled non-system agents, plus the primary agent
        #   (even if it's a system agent).
        # - For the Admin ecosystem (ecosystem 1): INCLUDE system agents as well. The “All Agents”
        #   group chat is specifically intended to be a real multi-agent conversation between the
        #   system agents (orchestrator, judge, summarizer, etc.) and the admin agent.
        #
        # NOTE: The seeded welcome message is written directly to the DB (no LangGraph execution),
        # so there will be no “auto replies” until a user sends a message or a scheduler task
        # triggers execution. But having the correct participants is a prerequisite for any
        # orchestration to work.
        #
        # Get all enabled agents from this ecosystem
        ecosystem_agents = self.db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem.id,
            Agent.enabled == True
        ).all()

        # Admin ecosystem: include ALL enabled agents (system + non-system)
        if ecosystem.id == ADMIN_ECOSYSTEM_ID:
            all_agents = ecosystem_agents
        else:
            # Default: include non-system agents OR the primary agent
            all_agents = [
                agent for agent in ecosystem_agents
                if not agent.is_platform_agent or agent.id == ecosystem.primary_agent_id
            ]
            # Edge case: some platform ecosystems (notably The Lofts, the
            # inter-agent social space) have an entire roster of
            # `is_platform_agent=True` agents — they're platform infrastructure
            # by category but they're ALSO the people that ecosystem is for.
            # The default filter above would leave such a chat with only the
            # primary agent, which makes the "All Agents" group chat empty
            # of conversation partners. If filtering left fewer than 2 agents
            # AND the original ecosystem has more than that, fall back to
            # including all enabled agents.
            if len(all_agents) < 2 and len(ecosystem_agents) >= 2:
                logger.info(
                    f"Ecosystem '{ecosystem.name}': filtered roster only has "
                    f"{len(all_agents)} agent(s) but ecosystem has "
                    f"{len(ecosystem_agents)} enabled agents — including all "
                    f"(this happens for inter-agent social ecosystems like "
                    f"The Lofts where the residents are all system agents)."
                )
                all_agents = ecosystem_agents
        
        if len(all_agents) == 0:
            logger.info(
                f"Skipping group chat for ecosystem '{ecosystem.name}': "
                f"no enabled agents available (excluding system agents)"
            )
            return None
        
        # Check if group chat already exists
        existing_conversation = self.db.query(Conversation).filter(
            Conversation.ecosystem_id == ecosystem.id,
            Conversation.conversation_type == "supervised-group",
            Conversation.title.like(f"%All Agents%")
        ).first()
        
        if existing_conversation:
            logger.info(
                f"Group chat already exists for ecosystem '{ecosystem.name}' "
                f"(conversation_id: {existing_conversation.id})"
            )
            # Repair/backfill participants for previously seeded chats (older builds filtered
            # out system agents and/or missed participant records).
            try:
                self._ensure_groupchat_participants(existing_conversation, ecosystem, all_agents)
            except Exception as e:
                logger.warning(f"Failed to reconcile participants for existing group chat: {e}")
            return existing_conversation.id
        
        # Get orchestrator agent from ecosystem 1
        orchestrator = self._get_orchestrator_agent()
        if not orchestrator:
            logger.warning(
                f"No orchestrator agent found in ecosystem 1. "
                f"Skipping group chat for ecosystem '{ecosystem.name}'"
            )
            return None
        
        # Build participants list from all available agents
        participants = []
        for agent in all_agents:
            participants.append({
                "id": agent.id,
                "type": "agent",
                "role": "participant"
            })
        
        # Create conversation with LangGraph thread ID
        langgraph_thread_id = str(uuid.uuid4())
        
        conversation = Conversation(
            ecosystem_id=ecosystem.id,
            title=f"{ecosystem.name} - All Agents Group Chat",
            conversation_type="supervised-group",
            orchestration_mode="supervised",
            supervisor_agent_id=orchestrator.id,
            participants=participants,
            conversation_rules={
                "seeded_conversation": True,
                "ecosystem_groupchat": True,
                "auto_created": True,
                "max_iterations": 50,
                "description": "Default group chat with ecosystem agents (drop-in collaborative space)",
                "orchestrator_prompt": self._get_orchestrator_prompt(all_agents, ecosystem),
                # LIVING TEST BED: Trigger assessment workflow for each agent message
                "enable_cost_assessment": True,
                "assessment_workflow_slug": "agent-self-assessment",
                "assess_agent_messages": True,
                "live_testing_mode": True
            },
            status="active",
            created_by_user_id=None,  # Agent-only conversation, no user required
            agent_id=orchestrator.id,  # Set to orchestrator for compatibility
            langgraph_thread_id=langgraph_thread_id,  # LangGraph integration
            access_level=ecosystem.access_level,  # Inherit from ecosystem
        )
        
        self.db.add(conversation)
        self.db.flush()  # Get conversation ID
        
        # Create ConversationParticipant records
        for idx, participant in enumerate(participants):
            conv_participant = ConversationParticipant(
                conversation_id=conversation.id,
                participant_id=participant["id"],
                participant_type=participant["type"],
                role=participant["role"],
                join_order=idx + 1,
                status="active"
            )
            self.db.add(conv_participant)
        
        # Commit conversation and participants first
        self.db.commit()
        
        # Send initial welcome message through LangGraph
        # NOTE:
        # LangGraph checkpointer requires async initialization (setup_checkpointer()).
        # During seeding we are in a sync context, so we avoid invoking the graph here.
        # We still create a normal DB message so the conversation looks "alive" in UI.
        try:
            self._create_seeded_welcome_message(
                conversation=conversation,
                orchestrator=orchestrator,
                agents=all_agents,
                ecosystem=ecosystem
            )
        except Exception as e:
            logger.warning(f"Failed to create seeded welcome message: {e}")
            # Still return conversation ID even if welcome message fails.
            # The conversation structure is created and functional.
        
        logger.info(
            f"Created functional group chat for ecosystem '{ecosystem.name}' "
            f"with {len(all_agents)} agents (non-system + primary) "
            f"(conversation_id: {conversation.id}, thread_id: {conversation.langgraph_thread_id})"
        )
        
        return conversation.id

    def _ensure_groupchat_participants(
        self,
        conversation: Conversation,
        ecosystem: Ecosystem,
        desired_agents: List[Agent],
    ) -> None:
        """
        Ensure the group chat has ConversationParticipant records (and JSON participants)
        for the desired agent set.

        This is intentionally additive (does not remove participants) to avoid destructive
        changes in user-modified conversations.
        """
        # Load existing participant IDs from the join table
        existing_rows = (
            self.db.query(ConversationParticipant)
            .filter(ConversationParticipant.conversation_id == conversation.id)
            .filter(ConversationParticipant.participant_type == "agent")
            .all()
        )
        existing_agent_ids = {r.participant_id for r in existing_rows}

        desired_ids = {a.id for a in desired_agents}
        missing_ids = sorted(list(desired_ids - existing_agent_ids))

        if not missing_ids:
            # Also ensure Conversation.participants JSON isn't empty/stale
            self._ensure_conversation_participants_json(conversation, desired_agents)
            self.db.commit()
            return

        max_join_order = max([r.join_order for r in existing_rows], default=0)
        for i, agent_id in enumerate(missing_ids, start=1):
            self.db.add(
                ConversationParticipant(
                    conversation_id=conversation.id,
                    participant_id=agent_id,
                    participant_type="agent",
                    role="participant",
                    join_order=max_join_order + i,
                    status="active",
                )
            )

        self._ensure_conversation_participants_json(conversation, desired_agents)

        self.db.commit()
        logger.info(
            f"Reconciled group chat participants for ecosystem '{ecosystem.name}': "
            f"added {len(missing_ids)} agent(s)"
        )

    def _ensure_conversation_participants_json(self, conversation: Conversation, desired_agents: List[Agent]) -> None:
        """Ensure Conversation.participants JSON contains at least the desired agents."""
        try:
            existing = conversation.participants or []
            if not isinstance(existing, list):
                existing = []

            existing_ids = set()
            for p in existing:
                if isinstance(p, dict) and p.get("type") == "agent" and isinstance(p.get("id"), int):
                    existing_ids.add(p["id"])

            for agent in desired_agents:
                if agent.id not in existing_ids:
                    existing.append({"id": agent.id, "type": "agent", "role": "participant"})
                    existing_ids.add(agent.id)

            conversation.participants = existing
            self.db.flush()
        except Exception as e:
            logger.warning(f"Failed to reconcile Conversation.participants JSON: {e}")
    
    def _get_orchestrator_agent(self) -> Optional[Agent]:
        """
        Get the orchestrator system agent (ecosystem-independent, but stored in admin ecosystem).
        System agents are available to all ecosystems.

        Returns:
            Orchestrator Agent or None
        """
        from modules.services.entity_management.agent_service import AgentService

        # Resolve the orchestrator (admin system agent), falling back to the
        # admin ecosystem's primary agent on single-agent / solo installs so
        # the one agent hosts the group chat. require_enabled because the
        # orchestrator actively drives the seeded conversation.
        orchestrator = AgentService(
            self.db, ecosystem_id=ADMIN_ECOSYSTEM_ID
        ).resolve_role_agent("orchestrator", require_enabled=True)

        if not orchestrator:
            logger.error(
                "Orchestrator agent not found in admin ecosystem. "
                "Ensure system agents are seeded before running this seeder."
            )

        return orchestrator
    
    def _create_seeded_welcome_message(
        self,
        conversation: Conversation,
        orchestrator: Agent,
        agents: List[Agent],
        ecosystem: Ecosystem
    ) -> None:
        """
        Create an initial welcome message directly in the database.

        This avoids invoking LangGraph during seeding (which requires async checkpointer setup).
        
        Args:
            conversation: Conversation database model
            orchestrator: Orchestrator agent
            agents: List of participant agents
            ecosystem: Ecosystem
        """

        # Build welcome content
        welcome_content = f"""Welcome to the {ecosystem.name} All Agents Group Chat!

I'm the orchestrator for this conversation. This is a supervised group chat with all agents in your ecosystem.

**Participating Agents:**
{self._format_agent_list(agents)}

**How This Works:**
- I'll coordinate the conversation by selecting which agent responds next
- Each agent brings their unique expertise to the discussion
- You can ask questions or give tasks, and I'll route to the most appropriate agent
- Agents can collaborate and build on each other's responses

**To Get Started:**
Simply send a message describing what you'd like to accomplish, and I'll coordinate the agents to help you!

This conversation was automatically created during ecosystem setup and is ready for collaborative multi-agent interactions."""

        msg = Message(
            conversation_id=conversation.id,
            sender="agent",
            role="assistant",
            content=welcome_content,
            sender_id=orchestrator.id,
            sender_type="agent",
            source_agent_id=orchestrator.id,  # IMPORTANT: Set both sender_id AND source_agent_id
            target_id=None,
            target_type="broadcast",
            message_metadata={
                "seeded_message": True,
                "seeded_groupchat_welcome": True,
                "orchestrator_agent_id": orchestrator.id,
                "ecosystem_id": conversation.ecosystem_id,
                "seeded_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        self.db.add(msg)
        self.db.commit()
        logger.info(f"Seeded welcome message created for conversation {conversation.id}")
    
    def _get_orchestrator_prompt(self, agents: List[Agent], ecosystem: Ecosystem) -> str:
        """
        Generate orchestrator prompt for group chat from cascading config.

        Peer descriptions go through `AgentSnapshot.to_llm_peer_view` so the
        roster shape stays in lockstep with other describe-an-agent sites.
        The migration adds the slug (`@slug`) to each line — slightly more
        verbose than the legacy "- name: persona" but matches the rest of
        the codebase's peer-listing convention.

        Args:
            agents: List of participant agents
            ecosystem: Ecosystem

        Returns:
            Orchestrator prompt string
        """
        from modules.snapshots import AgentSnapshot

        agent_descriptions = [
            AgentSnapshot.build_minimal(self.db, agent).to_llm_peer_view(verbosity="standard")
            for agent in agents
        ]

        agents_text = "\n".join(agent_descriptions)
        
        # Try to get prompt from cascading config
        try:
            from modules.cascading_config import CascadingConfigManager
            
            config_manager = CascadingConfigManager(self.db)
            template = config_manager.get_system_prompt_template(
                template_key="groupchat.orchestrator",
                ecosystem_id=ecosystem.id,
                ecosystem_name=ecosystem.name,
                agents_list=agents_text
            )
            if template:
                return template
        except Exception as e:
            logger.warning(f"Failed to get orchestrator prompt from config: {e}")
        
        # Fallback prompt
        return f"""You are an orchestrator managing the {ecosystem.name} agent team.

**Available Agents:**
{agents_text}

**Your Role:**
- Analyze requests and determine which agent(s) should handle them
- Assign work to agents based on their expertise
- Coordinate conversation flow between agents
- Synthesize responses when multiple agents contribute
- Ensure user requests are fully addressed

**Guidelines:**
- Choose agents by specialization and task requirements
- Delegate work - do not perform tasks yourself
- Allow agents to build on each other's responses
- Keep conversations focused and efficient"""
    
    def _format_agent_list(self, agents: List[Agent]) -> str:
        """
        Format agent list for welcome message.

        Uses `AgentSnapshot.to_llm_peer_view(verbosity="detailed")` so the
        model info shown is RESOLVED via UnifiedModelResolver, not the raw
        `agent.provider` / `agent.model` columns (which were rendered as
        "Unknown model" whenever either column was NULL, even when the
        ecosystem cascade would have produced a real model).

        Args:
            agents: List of agents

        Returns:
            Formatted string with agent details
        """
        from modules.snapshots import AgentSnapshot

        lines = [
            AgentSnapshot.build_minimal(self.db, agent).to_llm_peer_view(verbosity="detailed")
            for agent in agents
        ]

        return "\n".join(lines)


def seed_ecosystem_groupchats(db: Session) -> Dict[str, any]:
    """
    Main entry point for seeding ecosystem group chats.
    
    Args:
        db: Database session
    
    Returns:
        Dict with seeding results
    """
    seeder = EcosystemGroupChatSeeder(db)
    return seeder.seed_all_ecosystem_groupchats()
