# Multi-Agent Conversation Implementation Guide

## Overview

This guide provides a step-by-step implementation roadmap for the multi-agent conversation system, following LaborForge's architecture principles of zero hardcoding, system agent usage, and configuration-driven behavior.

## Prerequisites

Before implementing multi-agent conversations, ensure:

1. **System agents are seeded** in ecosystem 1:
   - Orchestrator Agent (`orchestrator_agent`)
   - Judge Agent (`judge_agent`)
   - Admin Agent (`admin_agent`)

2. **Configuration files are created**:
   - `imports/system/conversation_patterns.yaml`
   - `imports/system/orchestration_prompts.yaml`

3. **Database schema is updated** (via Alembic migration)

4. **Existing infrastructure is working**:
   - UnifiedAgent
   - LangGraph integration
   - Cascading configuration
   - Streaming system

## Implementation Phases

### Phase 1: Database Schema (Week 1)

#### 1.1 Create Alembic Migration

```bash
# In Docker container
docker-compose -f docker/docker-compose.dev.yml exec api bash
alembic revision -m "add_multi_agent_conversation_support"
```

#### 1.2 Migration File

**Location**: `alembic/versions/XXXXX_add_multi_agent_conversation_support.py`

```python
"""add multi-agent conversation support

Revision ID: XXXXX
Revises: c6e78610e5cc
Create Date: 2025-XX-XX
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSON

def upgrade() -> None:
    # Extend conversations table
    op.add_column('conversations',
        sa.Column('conversation_type', sa.String(), 
                  server_default='user-agent', nullable=False)
    )
    op.add_column('conversations',
        sa.Column('participants', JSON, nullable=True)
    )
    op.add_column('conversations',
        sa.Column('orchestration_mode', sa.String(), nullable=True)
    )
    op.add_column('conversations',
        sa.Column('supervisor_agent_id', sa.Integer(), 
                  sa.ForeignKey('agents.id'), nullable=True)
    )
    op.add_column('conversations',
        sa.Column('conversation_rules', JSON, nullable=True)
    )
    op.add_column('conversations',
        sa.Column('active_participant_id', sa.Integer(), nullable=True)
    )
    op.add_column('conversations',
        sa.Column('active_participant_type', sa.String(), nullable=True)
    )
    
    # Extend messages table
    op.add_column('messages',
        sa.Column('sender_id', sa.Integer(), nullable=True)
    )
    op.add_column('messages',
        sa.Column('sender_type', sa.String(), nullable=True)
    )
    op.add_column('messages',
        sa.Column('target_id', sa.Integer(), nullable=True)
    )
    op.add_column('messages',
        sa.Column('target_type', sa.String(), nullable=True)
    )
    op.add_column('messages',
        sa.Column('addressed_to', JSON, nullable=True)
    )
    op.add_column('messages',
        sa.Column('routing_decision', JSON, nullable=True)
    )
    op.add_column('messages',
        sa.Column('agent_metadata', JSON, nullable=True)
    )
    
    # Backfill existing messages
    op.execute("""
        UPDATE messages 
        SET sender_type = 'user', sender_id = 0 
        WHERE sender = 'user' AND sender_id IS NULL
    """)
    op.execute("""
        UPDATE messages 
        SET sender_type = 'agent', sender_id = conversation.agent_id
        FROM conversations conversation
        WHERE messages.conversation_id = conversation.id 
        AND messages.sender = 'agent' 
        AND messages.sender_id IS NULL
    """)
    
    # Create conversation_participants table
    op.create_table(
        'conversation_participants',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('conversation_id', sa.Integer(), 
                  sa.ForeignKey('conversations.id'), nullable=False),
        sa.Column('participant_id', sa.Integer(), nullable=False),
        sa.Column('participant_type', sa.String(), nullable=False),
        sa.Column('role', sa.String(), server_default='participant'),
        sa.Column('join_order', sa.Integer(), nullable=False),
        sa.Column('permissions', JSON, server_default='{}'),
        sa.Column('status', sa.String(), server_default='active'),
        sa.Column('joined_at', sa.DateTime(), server_default=sa.func.now()),
        sa.Column('last_active_at', sa.DateTime(), nullable=True),
    )
    
    op.create_index('ix_conversation_participants_conversation_id',
                    'conversation_participants', ['conversation_id'])
    op.create_index('ix_conversation_participants_participant',
                    'conversation_participants', ['participant_id', 'participant_type'])

def downgrade() -> None:
    # Drop new table
    op.drop_table('conversation_participants')
    
    # Remove new columns from messages
    op.drop_column('messages', 'agent_metadata')
    op.drop_column('messages', 'routing_decision')
    op.drop_column('messages', 'addressed_to')
    op.drop_column('messages', 'target_type')
    op.drop_column('messages', 'target_id')
    op.drop_column('messages', 'sender_type')
    op.drop_column('messages', 'sender_id')
    
    # Remove new columns from conversations
    op.drop_column('conversations', 'active_participant_type')
    op.drop_column('conversations', 'active_participant_id')
    op.drop_column('conversations', 'conversation_rules')
    op.drop_column('conversations', 'supervisor_agent_id')
    op.drop_column('conversations', 'orchestration_mode')
    op.drop_column('conversations', 'participants')
    op.drop_column('conversations', 'conversation_type')
```

#### 1.3 Update Models

**Location**: `modules/models.py`

Add new columns to existing `Conversation` and `Message` classes, and add `ConversationParticipant` model as specified in the CONFIGURATION.md.

### Phase 2: Configuration System (Week 1-2)

#### 2.1 Create Configuration Files

**Location**: `imports/system/conversation_patterns.yaml`

Copy complete configuration from CONFIGURATION.md.

**Location**: `imports/system/orchestration_prompts.yaml`

Copy complete prompt definitions from CONFIGURATION.md.

#### 2.2 Create Configuration Loader

**Location**: `modules/conversations/config_loader.py`

```python
# modules/conversations/config_loader.py

import yaml
import logging
from typing import Dict, Any
from pathlib import Path
from functools import lru_cache

logger = logging.getLogger(__name__)

class ConversationConfigLoader:
    """Loads conversation pattern configuration from YAML files."""
    
    _patterns_cache = None
    _prompts_cache = None
    
    @classmethod
    @lru_cache(maxsize=1)
    def load_patterns(cls) -> Dict[str, Any]:
        """Load conversation patterns with caching."""
        
        patterns_file = Path("imports/system/conversation_patterns.yaml")
        
        if not patterns_file.exists():
            raise FileNotFoundError(
                f"Conversation patterns file not found: {patterns_file}"
            )
        
        with open(patterns_file, 'r') as f:
            config = yaml.safe_load(f)
        
        logger.info(f"Loaded {len(config['conversation_patterns'])} conversation patterns")
        return config["conversation_patterns"]
    
    @classmethod
    @lru_cache(maxsize=1)
    def load_prompts(cls) -> Dict[str, Any]:
        """Load orchestration prompts with caching."""
        
        prompts_file = Path("imports/system/orchestration_prompts.yaml")
        
        if not prompts_file.exists():
            raise FileNotFoundError(
                f"Orchestration prompts file not found: {prompts_file}"
            )
        
        with open(prompts_file, 'r') as f:
            config = yaml.safe_load(f)
        
        logger.info(f"Loaded {len(config['orchestration_prompts'])} orchestration prompts")
        return config["orchestration_prompts"]
    
    @classmethod
    def get_pattern(cls, pattern_type: str) -> Dict[str, Any]:
        """Get specific conversation pattern."""
        
        patterns = cls.load_patterns()
        
        if pattern_type not in patterns:
            available = list(patterns.keys())
            raise ValueError(
                f"Unknown conversation pattern: {pattern_type}. "
                f"Available patterns: {available}"
            )
        
        return patterns[pattern_type]
    
    @classmethod
    def get_prompt(cls, prompt_key: str) -> Dict[str, Any]:
        """Get specific orchestration prompt."""
        
        prompts = cls.load_prompts()
        
        if prompt_key not in prompts:
            available = list(prompts.keys())
            raise ValueError(
                f"Unknown orchestration prompt: {prompt_key}. "
                f"Available prompts: {available}"
            )
        
        return prompts[prompt_key]
    
    @classmethod
    def validate_pattern_config(cls, pattern_config: Dict[str, Any]) -> bool:
        """Validate conversation pattern configuration."""
        
        required_fields = [
            "display_name", "description", "participants",
            "orchestration", "routing", "prompts", "settings"
        ]
        
        for field in required_fields:
            if field not in pattern_config:
                raise ValueError(f"Missing required field in pattern config: {field}")
        
        # Validate orchestration
        orch_config = pattern_config["orchestration"]
        if "system_agent" not in orch_config:
            raise ValueError("Orchestration config missing 'system_agent'")
        
        return True

# Convenience functions
def load_conversation_patterns() -> Dict[str, Any]:
    """Load all conversation patterns."""
    return ConversationConfigLoader.load_patterns()

def load_conversation_pattern(pattern_type: str) -> Dict[str, Any]:
    """Load specific conversation pattern."""
    return ConversationConfigLoader.get_pattern(pattern_type)

def load_orchestration_prompts() -> Dict[str, Any]:
    """Load all orchestration prompts."""
    return ConversationConfigLoader.load_prompts()

def load_orchestration_prompt(prompt_key: str) -> Dict[str, Any]:
    """Load specific orchestration prompt."""
    return ConversationConfigLoader.get_prompt(prompt_key)
```

#### 2.3 Create Prompt Resolver

**Location**: `modules/conversations/prompt_resolver.py`

```python
# modules/conversations/prompt_resolver.py

import logging
import re
from typing import Dict, Any, Optional
from modules.cascading_config import CascadingConfigManager
from modules.conversations.config_loader import load_orchestration_prompt

logger = logging.getLogger(__name__)

class OrchestrationPromptResolver:
    """
    Resolves orchestration prompts with ecosystem-specific customization.
    
    Resolution hierarchy:
    1. Ecosystem custom prompt override
    2. System prompt from orchestration_prompts.yaml
    3. Runtime variable substitution
    
    NO HARDCODED PROMPTS - all come from configuration.
    """
    
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
        self.config_manager = CascadingConfigManager()
    
    def resolve_prompt(
        self,
        prompt_key: str,
        variables: Dict[str, Any]
    ) -> str:
        """
        Resolve prompt with ecosystem customization and variable substitution.
        
        Args:
            prompt_key: Key from orchestration_prompts.yaml
            variables: Runtime variables to substitute
        
        Returns:
            Fully resolved prompt string
        """
        
        # 1. Check for ecosystem override
        ecosystem_override = self.config_manager.get_setting(
            self.ecosystem_id,
            f"orchestration_prompts.{prompt_key}"
        )
        
        if ecosystem_override and "custom_prompt" in ecosystem_override:
            logger.info(
                f"Using ecosystem override for prompt: {prompt_key} "
                f"in ecosystem {self.ecosystem_id}"
            )
            base_prompt = ecosystem_override["custom_prompt"]
            variable_overrides = ecosystem_override.get("variables", {})
        else:
            # 2. Load from system configuration
            logger.info(f"Loading system prompt: {prompt_key}")
            prompt_config = load_orchestration_prompt(prompt_key)
            base_prompt = prompt_config["base_prompt"]
            variable_overrides = {}
        
        # 3. Merge variables (ecosystem overrides + runtime)
        final_variables = {**variables, **variable_overrides}
        
        # 4. Substitute variables
        resolved_prompt = self._substitute_variables(base_prompt, final_variables)
        
        logger.debug(
            f"Resolved prompt '{prompt_key}' with {len(final_variables)} variables"
        )
        
        return resolved_prompt
    
    def _substitute_variables(
        self,
        template: str,
        variables: Dict[str, Any]
    ) -> str:
        """
        Substitute {{variable}} placeholders in template.
        
        Handles missing variables gracefully by leaving placeholder.
        """
        
        result = template
        
        # Find all {{variable}} patterns
        pattern = r'\{\{(\w+)\}\}'
        matches = re.findall(pattern, template)
        
        for var_name in matches:
            placeholder = f"{{{{{var_name}}}}}"
            
            if var_name in variables:
                value = variables[var_name]
                # Convert to string, handling various types
                if isinstance(value, (list, dict)):
                    import json
                    value_str = json.dumps(value, indent=2)
                else:
                    value_str = str(value)
                
                result = result.replace(placeholder, value_str)
            else:
                logger.warning(
                    f"Variable '{var_name}' not provided for prompt substitution"
                )
                # Leave placeholder so it's obvious something is missing
        
        return result
    
    def get_available_variables(self, prompt_key: str) -> list[str]:
        """Get list of variables expected by a prompt."""
        
        try:
            prompt_config = load_orchestration_prompt(prompt_key)
            return prompt_config.get("variables", [])
        except Exception as e:
            logger.error(f"Error loading prompt variables: {e}")
            return []
```

### Phase 3: Core Implementation (Week 2-3)

#### 3.1 System Agent Manager

**Location**: `modules/conversations/system_agent_manager.py`

See complete implementation in SYSTEM_AGENTS.md.

#### 3.2 Conversation State

**Location**: `modules/conversations/state_coordinator.py`

```python
# modules/conversations/state_coordinator.py

from typing import TypedDict, List, Optional, Dict, Any
from langchain_core.messages import BaseMessage
from typing_extensions import Annotated
from langgraph.graph.message import add_messages

class ConversationState(TypedDict):
    """
    State schema for multi-agent conversations in LangGraph.
    
    This state is passed through all nodes in the conversation graph.
    """
    
    # Message history (with add_messages for appending)
    messages: Annotated[List[BaseMessage], add_messages]
    
    # Conversation identifiers
    conversation_id: int
    ecosystem_id: int
    
    # Iteration control
    iteration_count: int
    max_iterations: int
    
    # Participant tracking
    participant_ids: List[int]
    active_participant_id: Optional[int]
    last_agent_id: Optional[int]
    
    # Routing state
    routing_decision: Optional[Dict[str, Any]]
    next_agent: Optional[str]
    guidance: Optional[str]
    
    # Metadata
    conversation_metadata: Optional[Dict[str, Any]]
    
    # Tool usage tracking
    tools_used: Optional[List[str]]
    
    # Judge evaluation
    needs_judge_review: Optional[bool]
    judge_decision: Optional[Dict[str, Any]]
```

#### 3.3 Conversation Orchestrator

**Location**: `modules/conversations/orchestrator.py`

See complete implementation in TECHNICAL_ARCHITECTURE.md.

### Phase 4: API Endpoints (Week 3-4)

#### 4.1 Multi-Agent Conversation Endpoints

**Location**: `modules/api/multi_agent_conversations.py`

```python
# modules/api/multi_agent_conversations.py

from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.orm import Session
from typing import List, Dict, Any
from pydantic import BaseModel

from modules.database import get_db
from modules.models import Conversation, Message, Agent, User
from modules.api.auth import current_active_user
from modules.api.agents import get_current_ecosystem_id, require_ecosystem_membership
from modules.conversations.orchestrator import ConversationOrchestrator
from modules.conversations.config_loader import load_conversation_patterns

router = APIRouter(prefix="/multi-agent-conversations", tags=["multi-agent-conversations"])

class ConversationCreateDTO(BaseModel):
    """DTO for creating multi-agent conversation."""
    conversation_type: str
    participant_specs: List[Dict[str, Any]]
    title: str
    initial_message: str
    conversation_rules: Dict[str, Any] = {}

class MessageAddDTO(BaseModel):
    """DTO for adding message to conversation."""
    content: str
    sender_id: int
    sender_type: str

@router.get("/patterns")
async def list_conversation_patterns(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """List available conversation patterns."""
    
    require_ecosystem_membership(user, ecosystem_id)
    
    patterns = load_conversation_patterns()
    
    # Return pattern metadata
    return {
        "patterns": [
            {
                "type": pattern_type,
                "display_name": pattern_config["display_name"],
                "description": pattern_config["description"],
                "participants": pattern_config["participants"]
            }
            for pattern_type, pattern_config in patterns.items()
        ]
    }

@router.post("")
async def create_multi_agent_conversation(
    payload: ConversationCreateDTO,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Create new multi-agent conversation."""
    
    require_ecosystem_membership(user, ecosystem_id)
    
    # Validate conversation type
    patterns = load_conversation_patterns()
    if payload.conversation_type not in patterns:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid conversation type: {payload.conversation_type}"
        )
    
    pattern_config = patterns[payload.conversation_type]
    
    # Validate participants
    _validate_participants(
        payload.participant_specs,
        pattern_config["participants"],
        ecosystem_id,
        db
    )
    
    # Create conversation
    conversation = Conversation(
        agent_id=None,  # No single primary agent
        ecosystem_id=ecosystem_id,
        conversation_type=payload.conversation_type,
        orchestration_mode=pattern_config["orchestration"]["mode"],
        title=payload.title,
        status="active",
        participants=payload.participant_specs,
        conversation_rules=payload.conversation_rules,
        created_by_user_id=user.id
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    
    # Add initial message
    initial_message = Message(
        conversation_id=conversation.id,
        sender_id=user.id,
        sender_type="user",
        content=payload.initial_message,
        role="user",
        sender="user"
    )
    db.add(initial_message)
    db.commit()
    
    return {
        "conversation_id": conversation.id,
        "conversation_type": payload.conversation_type,
        "participants": payload.participant_specs,
        "status": "active"
    }

@router.post("/{conversation_id}/execute")
async def execute_conversation(
    conversation_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Execute multi-agent conversation orchestration."""
    
    require_ecosystem_membership(user, ecosystem_id)
    
    # Load conversation
    conversation = db.query(Conversation).filter(
        Conversation.id == conversation_id,
        Conversation.ecosystem_id == ecosystem_id
    ).first()
    
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    
    # Create orchestrator
    orchestrator = ConversationOrchestrator(conversation, db)
    
    # Execute conversation
    messages = orchestrator.execute()
    
    return {
        "conversation_id": conversation_id,
        "messages_created": len(messages),
        "messages": [
            {
                "id": msg.id,
                "sender_id": msg.sender_id,
                "sender_type": msg.sender_type,
                "content": msg.content,
                "created_at": msg.created_at.isoformat()
            }
            for msg in messages
        ]
    }

def _validate_participants(
    participant_specs: List[Dict],
    requirements: Dict,
    ecosystem_id: int,
    db: Session
):
    """Validate participant specifications against requirements."""
    
    # Check min/max
    if len(participant_specs) < requirements["min"]:
        raise HTTPException(
            status_code=400,
            detail=f"Minimum {requirements['min']} participants required"
        )
    
    if len(participant_specs) > requirements["max"]:
        raise HTTPException(
            status_code=400,
            detail=f"Maximum {requirements['max']} participants allowed"
        )
    
    # Check allowed types
    allowed_types = requirements["allowed_types"]
    for spec in participant_specs:
        if spec["type"] not in allowed_types:
            raise HTTPException(
                status_code=400,
                detail=f"Participant type '{spec['type']}' not allowed for this pattern"
            )
        
        # Verify participant exists and is in ecosystem
        if spec["type"] == "agent":
            agent = db.query(Agent).filter(
                Agent.id == spec["id"],
                Agent.ecosystem_id == ecosystem_id
            ).first()
            if not agent:
                raise HTTPException(
                    status_code=404,
                    detail=f"Agent {spec['id']} not found in ecosystem"
                )
        elif spec["type"] == "user":
            user = db.query(User).get(spec["id"])
            if not user:
                raise HTTPException(
                    status_code=404,
                    detail=f"User {spec['id']} not found"
                )
    
    # Check special requirements
    if requirements.get("require_human"):
        has_human = any(spec["type"] == "user" for spec in participant_specs)
        if not has_human:
            raise HTTPException(
                status_code=400,
                detail="At least one human participant required"
            )
```

### Phase 5: Testing (Week 4-5)

#### 5.1 Unit Tests

**Location**: `tests/unit/test_multi_agent_conversations.py`

```python
# tests/unit/test_multi_agent_conversations.py

import pytest
from modules.conversations.config_loader import load_conversation_pattern
from modules.conversations.prompt_resolver import OrchestrationPromptResolver
from modules.conversations.system_agent_manager import SystemAgentManager

def test_load_conversation_patterns():
    """Test loading conversation patterns from YAML."""
    
    pattern = load_conversation_pattern("supervised_group")
    
    assert pattern["display_name"] == "Supervised Agent Group"
    assert "orchestration" in pattern
    assert pattern["orchestration"]["mode"] == "supervisor"

def test_prompt_resolution():
    """Test prompt resolution with variable substitution."""
    
    resolver = OrchestrationPromptResolver(ecosystem_id=1)
    
    variables = {
        "participant_list": "Agent 1, Agent 2",
        "conversation_objective": "Test objective"
    }
    
    resolved = resolver.resolve_prompt(
        "agent_to_agent_orchestrator_prompt",
        variables
    )
    
    assert "Agent 1, Agent 2" in resolved
    assert "Test objective" in resolved
    assert "{{" not in resolved  # All variables substituted

def test_system_agent_loading(db_session):
    """Test loading system agents from ecosystem 1."""
    
    # Assuming system agents are seeded
    manager = SystemAgentManager(ecosystem_id=2, db=db_session)
    
    orchestrator = manager.get_orchestrator(
        "supervised_group",
        {"conversation_type": "supervised_group"}
    )
    
    assert orchestrator is not None
    assert orchestrator.agent_config["ecosystem_id"] == 1  # From ecosystem 1
```

#### 5.2 Integration Tests

**Location**: `tests/integration/test_multi_agent_orchestration.py`

```python
# tests/integration/test_multi_agent_orchestration.py

import pytest
from modules.conversations.orchestrator import ConversationOrchestrator
from modules.models import Conversation, Agent

@pytest.mark.integration
def test_agent_to_agent_conversation(db_session, test_agents):
    """Test agent-to-agent private conversation."""
    
    # Create conversation
    conversation = Conversation(
        ecosystem_id=1,
        conversation_type="agent_to_agent",
        orchestration_mode="supervised",
        title="Test A2A",
        status="active",
        participants=[
            {"id": test_agents[0].id, "type": "agent"},
            {"id": test_agents[1].id, "type": "agent"}
        ]
    )
    db_session.add(conversation)
    db_session.commit()
    
    # Execute orchestration
    orchestrator = ConversationOrchestrator(conversation, db_session)
    messages = orchestrator.execute()
    
    assert len(messages) > 0
    assert all(msg.sender_type == "agent" for msg in messages)
```

## Deployment Checklist

- [ ] Alembic migration created and tested
- [ ] Configuration files created and validated
- [ ] System agents seeded in ecosystem 1
- [ ] Code implemented and tested
- [ ] API endpoints documented
- [ ] Frontend components integrated
- [ ] Performance tested with multiple agents
- [ ] Security review completed
- [ ] Documentation updated

## See Also

- [Configuration Guide](./CONFIGURATION.md)
- [System Agent Integration](./SYSTEM_AGENTS.md)
- [Technical Architecture](./TECHNICAL_ARCHITECTURE.md)
- [API Documentation](./API.md)



