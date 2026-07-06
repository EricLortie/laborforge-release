"""
Mention-Based Orchestrator Node for Multi-Agent Conversations

Implements trigger-based routing for @mention patterns in mixed-group conversations.
Agents respond when mentioned by name, bypassing LLM orchestrator for direct routing.
Integrates with quota system for rate limiting.
"""

import logging
from typing import Dict, Any, List
from datetime import datetime, timezone

from modules.workflows.nodes.base import WorkflowNode, NodeExecutionError
from modules.workflows.state import WorkflowState
from modules.services.mention_parser import MentionParser
from modules.models import Conversation, Agent
from modules.resource_management import QuotaManager
from modules.constants import ADMIN_ECOSYSTEM_ID, get_system_user

logger = logging.getLogger(__name__)


class MentionBasedOrchestratorNode(WorkflowNode):
    """
    Orchestrator that routes based on @mentions first, falls back to LLM.
    
    Flow:
    1. Check latest message for @mentions
    2. If @mentions found:
       - Route to mentioned agents (in order of mention)
       - Check each agent's quota
       - Skip agents without quota
    3. If no @mentions OR all mentioned agents lack quota:
       - Fall back to LLM-based orchestrator
    
    Config:
        conversation_type: Type of conversation (mixed-group, supervised-group, etc.)
        max_mentions_per_message: Max agents to invoke per message (default: 3)
        fallback_to_llm: Whether to use LLM if no mentions (default: True)
        output_key: Key for routing decision (default: "routing_decision")
    
    Output State:
        routing_decision: {
            action: "ROUTE" | "COMPLETE" | "FALLBACK",
            agent_id: int (if ROUTE),
            agent_ids: List[int] (if multiple mentions),
            reason: str,
            mention_based: bool,
            quota_blocked: List[int] (agent IDs blocked by quota)
        }
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, config, label)
        self.conversation_type = config.get("conversation_type", "mixed-group")
        self.max_mentions = config.get("max_mentions_per_message", 3)
        self.fallback_to_llm = config.get("fallback_to_llm", True)
        self.output_key = config.get("output_key", "routing_decision")
    
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        """Execute mention-based routing with quota enforcement."""
        from modules.database import SessionLocal
        
        db = SessionLocal()
        
        try:
            # Get conversation and ecosystem context
            conversation_id = state.state.get("conversation_id")
            ecosystem_id = state.state.get("ecosystem_id")
            messages = state.state.get("messages", [])
            participants = state.state.get("participants", [])
            iteration_count = state.state.get("iteration_count", 0)
            max_iterations = state.state.get("max_iterations", 20)
            
            if not conversation_id or not ecosystem_id:
                raise NodeExecutionError(
                    node_id=self.node_id,
                    message="Missing required context (conversation_id, ecosystem_id)"
                )
            
            # Get conversation
            conversation = db.query(Conversation).filter_by(id=conversation_id).first()
            if not conversation:
                raise NodeExecutionError(
                    node_id=self.node_id,
                    message=f"Conversation {conversation_id} not found"
                )
            
            # Check completion
            if iteration_count >= max_iterations:
                logger.info(
                    "[MentionOrchestrator] Conversation %s reached max iterations (%s), marking complete",
                    conversation_id,
                    max_iterations,
                )
                return {
                    "state": {
                        self.output_key: {
                            "action": "COMPLETE",
                            "reason": "Max iterations reached",
                            "mention_based": False
                        }
                    },
                    "logs": [f"Conversation complete (max iterations: {max_iterations})"]
                }
            
            # Get latest message
            if not messages:
                logger.warning("[MentionOrchestrator] No messages in conversation %s", conversation_id)
                return {
                    "state": {
                        self.output_key: {
                            "action": "COMPLETE",
                            "reason": "No messages to process",
                            "mention_based": False
                        }
                    },
                    "logs": ["No messages to process"]
                }
            
            latest_message_content = messages[-1].get("content", "") if isinstance(messages[-1], dict) else str(messages[-1])
            
            # Parse @mentions from latest message
            logger.info(
                "[MentionOrchestrator] Parsing @mentions from message: %s...",
                latest_message_content[:100],
            )
            
            mentions = MentionParser.parse_mentions(
                content=latest_message_content,
                current_ecosystem_id=ecosystem_id,
                db=db
            )
            
            if mentions:
                logger.info(
                    "[MentionOrchestrator] Found %s @mention(s): %s",
                    len(mentions),
                    MentionParser.format_mentions_for_display(mentions),
                )
                
                # Extract mentioned agent IDs (limit to max_mentions)
                mentioned_agent_ids = MentionParser.extract_mentioned_agent_ids(mentions)[:self.max_mentions]
                
                # Check quota for each mentioned agent
                quota_manager = QuotaManager(db)
                available_agents = []
                quota_blocked = []
                
                for agent_id in mentioned_agent_ids:
                    quota_check = await quota_manager.check_action_allowed(
                        agent_id=agent_id,
                        action_type="message",
                        context={"conversation_id": conversation_id},
                        estimated_cost=1
                    )
                    
                    if quota_check.allowed:
                        available_agents.append(agent_id)
                        logger.info("[MentionOrchestrator] Agent %s has quota available", agent_id)
                    else:
                        quota_blocked.append(agent_id)
                        logger.warning(
                            "[MentionOrchestrator] Agent %s blocked by quota: %s (retry in %ss)",
                            agent_id,
                            quota_check.reason,
                            quota_check.retry_after,
                        )
                
                # If we have available agents, route to first one
                if available_agents:
                    primary_agent_id = available_agents[0]
                    agent = db.query(Agent).filter_by(id=primary_agent_id).first()
                    
                    logger.info(
                        "[MentionOrchestrator] Routing to mentioned agent: %s (ID: %s)",
                        agent.name if agent else "unknown",
                        primary_agent_id,
                    )
                    
                    routing_decision = {
                        "action": "ROUTE",
                        "agent_id": primary_agent_id,
                        "agent_ids": available_agents,  # All available mentioned agents
                        "reason": f"Agent @{agent.slug} mentioned in message",
                        "mention_based": True,
                        "quota_blocked": quota_blocked,
                        "mention_count": len(mentions),
                        "available_count": len(available_agents)
                    }
                    
                    return {
                        "state": {
                            self.output_key: routing_decision,
                            "next_agent_id": primary_agent_id,
                            "iteration_count": iteration_count + 1
                        },
                        "logs": [
                            f"@Mention routing: {agent.name}",
                            f"Available: {len(available_agents)}, Blocked: {len(quota_blocked)}"
                        ]
                    }
                else:
                    logger.warning(
                        "[MentionOrchestrator] All mentioned agents blocked by quota. Blocked: %s",
                        quota_blocked,
                    )
                    
                    if self.fallback_to_llm:
                        logger.info("[MentionOrchestrator] Falling back to LLM orchestrator")
                        return await self._fallback_to_llm_orchestrator(
                            state, conversation, participants, messages, db, iteration_count,
                            reason="All mentioned agents blocked by quota"
                        )
                    else:
                        return {
                            "state": {
                                self.output_key: {
                                    "action": "COMPLETE",
                                    "reason": "All mentioned agents blocked by quota, no fallback",
                                    "mention_based": True,
                                    "quota_blocked": quota_blocked
                                }
                            },
                            "logs": [f"All {len(quota_blocked)} mentioned agents blocked by quota"]
                        }
            else:
                # No @mentions found
                logger.info("[MentionOrchestrator] No @mentions found in message")
                
                if self.fallback_to_llm:
                    logger.info("[MentionOrchestrator] Falling back to LLM orchestrator")
                    return await self._fallback_to_llm_orchestrator(
                        state, conversation, participants, messages, db, iteration_count,
                        reason="No @mentions in message"
                    )
                else:
                    return {
                        "state": {
                            self.output_key: {
                                "action": "COMPLETE",
                                "reason": "No @mentions and fallback disabled",
                                "mention_based": False
                            }
                        },
                        "logs": ["No @mentions found, no fallback configured"]
                    }
        
        except Exception as e:
            logger.error("[MentionOrchestrator] Error in mention-based routing: %s", e, exc_info=True)
            raise NodeExecutionError(
                node_id=self.node_id,
                message=f"Mention-based orchestration failed (conversation_id={conversation_id}): {str(e)}",
                original_error=e,
            ) from e
        
        finally:
            db.close()
    
    async def _fallback_to_llm_orchestrator(
        self,
        state: WorkflowState,
        conversation: Conversation,
        participants: List[Dict],
        messages: List,
        db,
        iteration_count: int,
        reason: str
    ) -> Dict[str, Any]:
        """
        Fall back to traditional LLM-based orchestrator.
        
        Uses the same logic as OrchestratorNode but called from mention orchestrator.
        """
        try:
            # Load conversation pattern
            from modules.conversations.config_loader import load_conversation_pattern
            from modules.conversations.prompt_resolver import OrchestrationPromptResolver
            from modules.cascading_config import CascadingConfigManager
            from modules.conversations.graph_executor import ConversationGraphExecutor
            from modules.providers.llm_priority import LLMPriority
            import uuid
            from modules.models import Message, User

            pattern_config = load_conversation_pattern(self.conversation_type)
            
            # Build conversation context.
            # See note in multi_agent.py: `conversation_context` (inner dict
            # key) is the orchestrator prompt-template variable; its value
            # comes from the `multi_agent_context` state key.
            conversation_context = {
                "conversation_type": self.conversation_type,
                "conversation_objective": state.state.get("conversation_objective", "Collaborate on task"),
                "conversation_context": state.state.get(
                    "multi_agent_context",
                    state.state.get("conversation_context", ""),  # legacy fallback
                ),
                "participant_list": self._format_participant_list(participants, db),
                "current_task": state.state.get("current_task", ""),
                "conversation_history": self._format_conversation_history(messages),
                "routing_guidelines": state.state.get("routing_guidelines", ""),
                "fallback_reason": reason  # Why we're using LLM
            }

            orchestration_config = (pattern_config.get("orchestration") or {}) if isinstance(pattern_config, dict) else {}
            system_agent_slug = orchestration_config.get("system_agent")

            ecosystem_override = CascadingConfigManager().get_setting(conversation.ecosystem_id, "system_agents.orchestrator")
            if isinstance(ecosystem_override, dict) and ecosystem_override.get("agent_slug"):
                system_agent_slug = ecosystem_override.get("agent_slug")

            if not system_agent_slug:
                raise ValueError("No orchestrator system_agent slug configured")

            orchestrator_agent = (
                db.query(Agent)
                .filter(Agent.slug == system_agent_slug, Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID, Agent.is_platform_agent == True, Agent.enabled == True)
                .first()
            )
            if not orchestrator_agent:
                raise ValueError(f"System orchestrator agent '{system_agent_slug}' not found in ecosystem 1")

            prompt_key = (pattern_config.get("prompts") or {}).get("orchestrator_system_prompt_key") or (pattern_config.get("prompts") or {}).get("supervisor_system_prompt_key")
            if not prompt_key:
                raise ValueError(f"Conversation pattern '{self.conversation_type}' missing orchestrator prompt key")

            resolved_instructions = OrchestrationPromptResolver(conversation.ecosystem_id).resolve_prompt(prompt_key, conversation_context)

            # Invoke orchestrator via canonical runtime (tools disabled).
            # Same valid-content guard as OrchestratorNode — empty
            # message context produces a useless "what's the objective?"
            # stub, so refuse early.
            start_time = datetime.now(timezone.utc)
            valid_messages = [
                m for m in messages[-5:]
                if isinstance(m, dict) and (m.get("content") or "").strip()
            ]
            if not valid_messages:
                logger.warning(
                    "[MentionOrchestrator] LLM fallback invoked with no "
                    "message content; returning no-op routing decision. "
                    "outer_conversation_id=%s fallback_reason=%s",
                    conversation.id, reason,
                )
                return {
                    "state": {
                        self.output_key: {
                            "action": "no_op",
                            "agent_id": None,
                            "mention_based": False,
                            "llm_fallback": True,
                            "fallback_reason": reason,
                            "reason": "empty_input",
                        },
                        "next_agent_id": None,
                        "iteration_count": iteration_count + 1,
                    },
                    "logs": [
                        f"LLM fallback no-op: empty input ({reason})",
                    ],
                }

            input_text = "\n".join(
                [
                    f"{m.get('role', 'user')}: {m.get('content', '')}"
                    for m in valid_messages
                ]
            )

            # Delegate to the canonical helper with persist_conversation=False
            # so the orchestrator's "thinking turn" doesn't leave an orphan
            # conversation row behind. Cost records re-anchor to the outer
            # workflow conversation via metadata["workflow_conversation_id"].
            from modules.workflows.nodes.multi_agent import (
                _run_canonical_agent_turn,
                ProviderUnavailableError,
            )
            try:
                result = await _run_canonical_agent_turn(
                    db=db,
                    agent_id=orchestrator_agent.id,
                    ecosystem_id=ADMIN_ECOSYSTEM_ID,
                    prompt_override=resolved_instructions,
                    user_message=input_text,
                    disable_tools=True,
                    metadata={
                        "node_id": getattr(self, "node_id", "mention_orchestrator"),
                        "conversation_type": self.conversation_type,
                        "workflow_conversation_id": conversation.id,
                        "fallback_reason": reason,
                        "source": "mention_orchestrator_llm_fallback",
                    },
                    persist_conversation=False,
                )
            except ProviderUnavailableError as e:
                logger.warning(
                    "[MentionOrchestrator] LLM fallback skipped: %s", e,
                )
                return {
                    "state": {
                        self.output_key: {
                            "action": "no_op",
                            "agent_id": None,
                            "mention_based": False,
                            "llm_fallback": True,
                            "fallback_reason": reason,
                            "reason": "provider_unavailable",
                        },
                        "next_agent_id": None,
                        "iteration_count": iteration_count + 1,
                    },
                    "logs": [
                        f"LLM fallback no-op: provider unavailable ({reason})",
                    ],
                }
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            
            # Parse routing decision
            routing_decision = self._parse_routing_decision(result, participants, db)
            routing_decision["mention_based"] = False
            routing_decision["llm_fallback"] = True
            routing_decision["fallback_reason"] = reason
            
            logger.info(
                "[MentionOrchestrator] LLM orchestrator decision: action=%s agent_id=%s reason=%s",
                routing_decision.get("action"),
                routing_decision.get("agent_id"),
                routing_decision.get("reason"),
            )
            
            return {
                "state": {
                    self.output_key: routing_decision,
                    "next_agent_id": routing_decision.get("agent_id"),
                    "iteration_count": iteration_count + 1
                },
                "logs": [
                    f"LLM fallback: {reason}",
                    f"Routed to agent {routing_decision.get('agent_id')} ({duration_ms}ms)"
                ]
            }
        
        except (ValueError, RuntimeError) as e:
            logger.error("[MentionOrchestrator] LLM fallback failed: %s", e, exc_info=True)
            return {
                "state": {
                    self.output_key: {
                        "action": "COMPLETE",
                        "reason": f"LLM fallback failed: {str(e)}",
                        "mention_based": False,
                        "error": str(e)
                    }
                },
                "logs": [f"LLM fallback error: {str(e)}"]
            }
    
    def _format_participant_list(self, participants: List[Dict], db) -> str:
        """Format participants for prompt."""
        lines = []
        for p in participants:
            if p.get("type") == "agent":
                agent = db.query(Agent).filter_by(id=p["id"]).first()
                if agent:
                    persona = agent.persona or "No description"
                    lines.append(f"- @{agent.slug} ({agent.name}): {persona[:100]}")
            elif p.get("type") == "user":
                lines.append(f"- User {p['id']} (Human)")
        return "\n".join(lines) if lines else "No participants"
    
    def _format_conversation_history(self, messages: List) -> str:
        """Format recent messages for context."""
        formatted = []
        for msg in messages[-10:]:  # Last 10 messages
            if isinstance(msg, dict):
                role = msg.get("role", "unknown")
                content = msg.get("content", "")[:200]  # Truncate long messages
                formatted.append(f"{role}: {content}")
            else:
                formatted.append(str(msg)[:200])
        return "\n".join(formatted) if formatted else "No history"
    
    def _parse_routing_decision(self, response: str, participants: list, db) -> Dict[str, Any]:
        """
        Parse orchestrator response to extract routing decision.
        
        Looks for patterns like:
        - [ROUTE: agent_name]
        - [COMPLETE]
        - Natural language mention of agent name
        """
        response_upper = response.upper()
        
        # Check for explicit [COMPLETE] marker
        if "[COMPLETE]" in response_upper or "CONVERSATION_COMPLETE" in response_upper:
            return {
                "action": "COMPLETE",
                "reason": "Orchestrator marked conversation complete"
            }
        
        # Check for explicit [ROUTE: agent_name] pattern
        import re
        route_match = re.search(r'\[ROUTE:\s*([^\]]+)\]', response, re.IGNORECASE)
        if route_match:
            target_name = route_match.group(1).strip()
            # Find agent by name or slug
            for p in participants:
                if p["type"] == "agent":
                    agent = db.query(Agent).filter_by(id=p["id"]).first()
                    if agent and (
                        agent.name.lower() == target_name.lower() or
                        agent.slug.lower() == target_name.lower()
                    ):
                        return {
                            "action": "ROUTE",
                            "agent_id": agent.id,
                            "reason": f"Orchestrator directed to {agent.name}"
                        }
        
        # Natural language parsing - look for agent names in response
        for p in participants:
            if p["type"] == "agent":
                agent = db.query(Agent).filter_by(id=p["id"]).first()
                if agent:
                    # Check if agent name appears in response
                    if agent.name.lower() in response.lower():
                        return {
                            "action": "ROUTE",
                            "agent_id": agent.id,
                            "reason": f"Orchestrator mentioned {agent.name}"
                        }
        
        # Default: route to first agent
        agent_participants = [p for p in participants if p["type"] == "agent"]
        if agent_participants:
            logger.warning("[MentionOrchestrator] Could not parse routing, defaulting to first agent")
            return {
                "action": "ROUTE",
                "agent_id": agent_participants[0]["id"],
                "reason": "Default routing (unclear orchestrator response)"
            }
        
        # No agents available
        return {
            "action": "COMPLETE",
            "reason": "No valid routing found"
        }

