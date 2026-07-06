"""
Conversation state management for LangGraph.

Defines the state schema used in multi-agent conversation workflows.
"""

from typing import TypedDict, List, Optional, Dict, Any, Annotated
from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class ConversationState(TypedDict):
    """
    State schema for multi-agent conversations in LangGraph.
    
    This state is passed through all nodes in the conversation graph.
    All orchestration logic uses this state - NO HARDCODED VALUES.
    """
    
    # Message history (with add_messages reducer for appending)
    messages: Annotated[List[BaseMessage], add_messages]
    
    # Conversation identifiers
    conversation_id: int
    ecosystem_id: int
    
    # Iteration control (from configuration)
    iteration_count: int
    max_iterations: int
    
    # Participant tracking
    participant_ids: List[int]
    participant_types: Dict[int, str]  # Map participant_id -> "user" or "agent"
    active_participant_id: Optional[int]
    last_agent_id: Optional[int]
    
    # Routing state (driven by configuration)
    routing_decision: Optional[Dict[str, Any]]
    next_agent: Optional[str]
    guidance: Optional[str]  # From orchestrator
    
    # Pattern-specific state
    orchestration_mode: str  # "supervised", "network", "broadcast"
    conversation_type: str  # Pattern type
    conversation_rules: Dict[str, Any]  # Pattern-specific configuration
    
    # Metadata
    conversation_metadata: Optional[Dict[str, Any]]
    
    # Tool usage tracking
    tools_used: Optional[List[str]]
    
    # Judge evaluation
    needs_judge_review: Optional[bool]
    judge_decision: Optional[Dict[str, Any]]
    
    # Completion tracking
    is_complete: bool
    completion_reason: Optional[str]


class ConversationStateManager:
    """
    Manages conversation state transitions.
    
    Provides utilities for safely updating state and enforcing constraints.
    """
    
    @staticmethod
    def initialize_state(
        conversation_id: int,
        ecosystem_id: int,
        conversation_type: str,
        orchestration_mode: str,
        participant_ids: List[int],
        participant_types: Dict[int, str],
        max_iterations: int,
        conversation_rules: Dict[str, Any] = None
    ) -> ConversationState:
        """
        Initialize conversation state.
        
        All parameters come from conversation pattern configuration.
        NO HARDCODED VALUES.
        """
        
        return ConversationState(
            messages=[],
            conversation_id=conversation_id,
            ecosystem_id=ecosystem_id,
            iteration_count=0,
            max_iterations=max_iterations,
            participant_ids=participant_ids,
            participant_types=participant_types,
            active_participant_id=None,
            last_agent_id=None,
            routing_decision=None,
            next_agent=None,
            guidance=None,
            orchestration_mode=orchestration_mode,
            conversation_type=conversation_type,
            conversation_rules=conversation_rules or {},
            conversation_metadata={},
            tools_used=[],
            needs_judge_review=False,
            judge_decision=None,
            is_complete=False,
            completion_reason=None
        )
    
    @staticmethod
    def increment_iteration(state: ConversationState) -> ConversationState:
        """Increment iteration count."""
        state["iteration_count"] += 1
        return state
    
    @staticmethod
    def set_active_participant(
        state: ConversationState,
        participant_id: int
    ) -> ConversationState:
        """Set the active participant."""
        state["active_participant_id"] = participant_id
        if state["participant_types"].get(participant_id) == "agent":
            state["last_agent_id"] = participant_id
        return state
    
    @staticmethod
    def add_routing_decision(
        state: ConversationState,
        decision: Dict[str, Any]
    ) -> ConversationState:
        """Add routing decision metadata."""
        state["routing_decision"] = decision
        return state
    
    @staticmethod
    def mark_complete(
        state: ConversationState,
        reason: str
    ) -> ConversationState:
        """Mark conversation as complete."""
        state["is_complete"] = True
        state["completion_reason"] = reason
        return state
    
    @staticmethod
    def should_continue(state: ConversationState) -> bool:
        """
        Determine if conversation should continue.
        
        Uses configuration-driven rules, not hardcoded logic.
        """
        
        # Check if explicitly marked complete
        if state.get("is_complete", False):
            return False
        
        # Check iteration limit (from configuration)
        if state["iteration_count"] >= state["max_iterations"]:
            return False
        
        # Check for completion signals in routing decision
        routing = state.get("routing_decision")
        if routing and routing.get("action") == "COMPLETE":
            return False
        
        return True
    
    @staticmethod
    def get_participant_list(state: ConversationState) -> List[Dict[str, Any]]:
        """Get formatted list of participants for prompts."""
        
        participants = []
        for pid in state["participant_ids"]:
            ptype = state["participant_types"].get(pid, "unknown")
            participants.append({
                "id": pid,
                "type": ptype,
                "is_active": pid == state.get("active_participant_id")
            })
        
        return participants



