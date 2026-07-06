# Multi-Agent Conversations Seeding Integration

## Overview

This document explains how multi-agent conversations integrate with LaborForge's seeding system, from launcher reset/seed operations through to functional workflows visible in the `/workflows` UI.

## Seeding Integration Points

### 1. System Configuration Seeding

**Location**: `modules/seed_complete_database.py`

The seeding system needs to load conversation patterns and orchestration prompts:

```python
# modules/seed_complete_database.py

def seed_complete_database():
    """Complete database seeding including multi-agent conversations."""
    
    # ... existing seeding ...
    
    # Seed conversation patterns and workflows
    logger.info("Seeding multi-agent conversation system...")
    seed_conversation_system()
    
    # ... rest of seeding ...

def seed_conversation_system():
    """Seed conversation patterns, prompts, and workflows."""
    
    from modules.conversations.seeder import ConversationSystemSeeder
    
    db = SessionLocal()
    try:
        seeder = ConversationSystemSeeder(db)
        
        # 1. Validate system agents exist
        seeder.validate_system_agents()
        
        # 2. Load and validate configuration files
        seeder.load_configurations()
        
        # 3. Seed workflow definitions
        seeder.seed_workflows()
        
        # 4. Create example conversations (optional)
        seeder.seed_example_conversations()
        
        logger.info("✅ Multi-agent conversation system seeded successfully")
        
    except Exception as e:
        logger.error(f"❌ Failed to seed conversation system: {e}")
        raise
    finally:
        db.close()
```

### 2. Conversation System Seeder

**Location**: `modules/conversations/seeder.py`

```python
# modules/conversations/seeder.py

import logging
from pathlib import Path
from sqlalchemy.orm import Session
from typing import Dict, Any, List

from modules.models import Agent, Workflow, WorkflowNode, WorkflowEdge
from modules.conversations.config_loader import (
    load_conversation_patterns,
    load_orchestration_prompts
)

logger = logging.getLogger(__name__)

class ConversationSystemSeeder:
    """Seeds multi-agent conversation system from configuration files."""
    
    def __init__(self, db: Session):
        self.db = db
        self.patterns = None
        self.prompts = None
    
    def validate_system_agents(self) -> bool:
        """Ensure required system agents exist in ecosystem 1."""
        
        required_agents = [
            ("orchestrator_agent", "Orchestrator Agent"),
            ("judge_agent", "Judge Agent"),
            ("admin_agent", "Admin Agent")
        ]
        
        missing = []
        for slug, name in required_agents:
            agent = self.db.query(Agent).filter(
                Agent.slug == slug,
                Agent.ecosystem_id == 1,
                Agent.is_platform_agent == True
            ).first()
            
            if not agent:
                missing.append(f"{name} ({slug})")
        
        if missing:
            raise ValueError(
                f"Missing system agents in ecosystem 1: {', '.join(missing)}. "
                f"These must be seeded from imports/ecosystems/admin/agents.yaml"
            )
        
        logger.info("✅ All required system agents present in ecosystem 1")
        return True
    
    def load_configurations(self) -> bool:
        """Load and validate configuration files."""
        
        try:
            # Load conversation patterns
            self.patterns = load_conversation_patterns()
            logger.info(f"Loaded {len(self.patterns)} conversation patterns")
            
            # Load orchestration prompts
            self.prompts = load_orchestration_prompts()
            logger.info(f"Loaded {len(self.prompts)} orchestration prompts")
            
            # Validate pattern references to prompts
            self._validate_prompt_references()
            
            return True
            
        except FileNotFoundError as e:
            logger.error(
                f"Configuration file not found: {e}. "
                f"Copy .example files in imports/system/ to create them."
            )
            raise
        except Exception as e:
            logger.error(f"Failed to load configurations: {e}")
            raise
    
    def _validate_prompt_references(self):
        """Validate that all prompt references in patterns exist."""
        
        for pattern_name, pattern_config in self.patterns.items():
            prompt_config = pattern_config.get("prompts", {})
            
            for prompt_key, prompt_ref in prompt_config.items():
                if prompt_ref not in self.prompts:
                    raise ValueError(
                        f"Pattern '{pattern_name}' references unknown prompt: "
                        f"{prompt_ref}"
                    )
    
    def seed_workflows(self) -> List[Workflow]:
        """Create workflow definitions for each conversation pattern."""
        
        workflows = []
        
        for pattern_type, pattern_config in self.patterns.items():
            # Check if workflow already exists
            existing = self.db.query(Workflow).filter(
                Workflow.name == f"multi_agent_{pattern_type}",
                Workflow.workflow_type == "multi_agent_conversation"
            ).first()
            
            if existing:
                logger.info(f"Workflow for {pattern_type} already exists, skipping")
                continue
            
            # Create workflow
            workflow = self._create_workflow_for_pattern(pattern_type, pattern_config)
            workflows.append(workflow)
            
            logger.info(f"✅ Created workflow: {workflow.name}")
        
        return workflows
    
    def _create_workflow_for_pattern(
        self,
        pattern_type: str,
        pattern_config: Dict[str, Any]
    ) -> Workflow:
        """Create workflow definition for conversation pattern."""
        
        workflow = Workflow(
            name=f"multi_agent_{pattern_type}",
            display_name=pattern_config["display_name"],
            description=pattern_config["description"],
            workflow_type="multi_agent_conversation",
            category="collaboration",
            is_active=True,
            is_system_workflow=True,
            ecosystem_id=1,  # System workflows in ecosystem 1
            
            # Configuration stored in JSON
            configuration={
                "pattern_type": pattern_type,
                "pattern_config": pattern_config,
                "min_participants": pattern_config["participants"]["min"],
                "max_participants": pattern_config["participants"]["max"],
                "allowed_participant_types": pattern_config["participants"]["allowed_types"],
                "requires_system_agents": {
                    "orchestrator": pattern_config["orchestration"]["system_agent"],
                    "judge": pattern_config["orchestration"].get("judge_agent"),
                    "requires_judge": pattern_config["orchestration"]["requires_judge"]
                }
            },
            
            # Input schema defines what's needed to start workflow
            input_schema={
                "type": "object",
                "properties": {
                    "participant_specs": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "integer"},
                                "type": {"type": "string", "enum": ["user", "agent"]}
                            }
                        },
                        "minItems": pattern_config["participants"]["min"],
                        "maxItems": pattern_config["participants"]["max"]
                    },
                    "title": {"type": "string"},
                    "initial_message": {"type": "string"},
                    "conversation_rules": {"type": "object"}
                },
                "required": ["participant_specs", "title", "initial_message"]
            },
            
            # Output schema defines what workflow produces
            output_schema={
                "type": "object",
                "properties": {
                    "conversation_id": {"type": "integer"},
                    "messages": {"type": "array"},
                    "status": {"type": "string"}
                }
            },
            
            # Metadata for UI display
            metadata={
                "icon": self._get_pattern_icon(pattern_type),
                "color": self._get_pattern_color(pattern_type),
                "tags": ["multi-agent", "collaboration", pattern_type],
                "estimated_duration": self._estimate_duration(pattern_config),
                "use_cases": self._get_use_cases(pattern_type)
            }
        )
        
        self.db.add(workflow)
        self.db.commit()
        self.db.refresh(workflow)
        
        # Create workflow nodes (visual representation)
        self._create_workflow_nodes(workflow, pattern_config)
        
        return workflow
    
    def _create_workflow_nodes(
        self,
        workflow: Workflow,
        pattern_config: Dict[str, Any]
    ):
        """Create visual workflow nodes for UI display."""
        
        orchestration_mode = pattern_config["orchestration"]["mode"]
        
        # Input node
        input_node = WorkflowNode(
            workflow_id=workflow.id,
            node_id="input",
            node_type="input",
            label="Conversation Input",
            position_x=100,
            position_y=100,
            configuration={
                "fields": ["participant_specs", "title", "initial_message"]
            }
        )
        self.db.add(input_node)
        
        if orchestration_mode == "supervisor":
            # Supervisor orchestration
            self._create_supervisor_nodes(workflow, pattern_config)
        elif orchestration_mode == "network":
            # Network orchestration
            self._create_network_nodes(workflow, pattern_config)
        elif orchestration_mode == "broadcast":
            # Broadcast orchestration
            self._create_broadcast_nodes(workflow, pattern_config)
        else:
            # Simple turn-based
            self._create_turnbased_nodes(workflow, pattern_config)
        
        # Output node
        output_node = WorkflowNode(
            workflow_id=workflow.id,
            node_id="output",
            node_type="output",
            label="Conversation Result",
            position_x=700,
            position_y=100,
            configuration={
                "fields": ["conversation_id", "messages", "status"]
            }
        )
        self.db.add(output_node)
        
        self.db.commit()
    
    def _create_supervisor_nodes(
        self,
        workflow: Workflow,
        pattern_config: Dict[str, Any]
    ):
        """Create nodes for supervisor orchestration."""
        
        # Orchestrator node
        orchestrator = WorkflowNode(
            workflow_id=workflow.id,
            node_id="orchestrator",
            node_type="system_agent",
            label="Orchestrator Agent",
            position_x=300,
            position_y=100,
            configuration={
                "system_agent": pattern_config["orchestration"]["system_agent"],
                "role": "supervisor",
                "prompt_key": pattern_config["prompts"]["orchestrator_system_prompt_key"]
            }
        )
        self.db.add(orchestrator)
        
        # Participant agents node (dynamic)
        participants = WorkflowNode(
            workflow_id=workflow.id,
            node_id="participants",
            node_type="dynamic_agents",
            label="Participant Agents",
            position_x=500,
            position_y=100,
            configuration={
                "min_count": pattern_config["participants"]["min"],
                "max_count": pattern_config["participants"]["max"],
                "allowed_types": pattern_config["participants"]["allowed_types"],
                "prompt_key": pattern_config["prompts"]["participant_context_key"]
            }
        )
        self.db.add(participants)
        
        # Judge node (if required)
        if pattern_config["orchestration"]["requires_judge"]:
            judge = WorkflowNode(
                workflow_id=workflow.id,
                node_id="judge",
                node_type="system_agent",
                label="Judge Agent",
                position_x=400,
                position_y=250,
                configuration={
                    "system_agent": pattern_config["orchestration"]["judge_agent"],
                    "role": "evaluator",
                    "prompt_key": "judge_evaluation_prompt"
                }
            )
            self.db.add(judge)
        
        # Create edges
        self._create_edge(workflow, "input", "orchestrator")
        self._create_edge(workflow, "orchestrator", "participants")
        self._create_edge(workflow, "participants", "orchestrator")
        
        if pattern_config["orchestration"]["requires_judge"]:
            self._create_edge(workflow, "orchestrator", "judge", condition="conflict_detected")
            self._create_edge(workflow, "judge", "orchestrator")
        
        self._create_edge(workflow, "orchestrator", "output", condition="complete")
    
    def _create_edge(
        self,
        workflow: Workflow,
        from_node: str,
        to_node: str,
        condition: str = None
    ):
        """Create workflow edge."""
        
        edge = WorkflowEdge(
            workflow_id=workflow.id,
            from_node_id=from_node,
            to_node_id=to_node,
            condition=condition,
            label=condition or "next"
        )
        self.db.add(edge)
    
    def _get_pattern_icon(self, pattern_type: str) -> str:
        """Get icon for pattern type."""
        icons = {
            "agent_to_agent": "👥",
            "supervised_group": "🎯",
            "network_group": "🕸️",
            "mixed_group": "🤝"
        }
        return icons.get(pattern_type, "💬")
    
    def _get_pattern_color(self, pattern_type: str) -> str:
        """Get color for pattern type."""
        colors = {
            "agent_to_agent": "#3B82F6",
            "supervised_group": "#8B5CF6",
            "network_group": "#10B981",
            "mixed_group": "#F59E0B"
        }
        return colors.get(pattern_type, "#6B7280")
    
    def _estimate_duration(self, pattern_config: Dict[str, Any]) -> str:
        """Estimate workflow duration."""
        max_iterations = pattern_config["routing"]["config"].get("max_iterations", 10)
        
        if max_iterations <= 5:
            return "1-2 minutes"
        elif max_iterations <= 15:
            return "2-5 minutes"
        else:
            return "5-10 minutes"
    
    def _get_use_cases(self, pattern_type: str) -> List[str]:
        """Get use cases for pattern."""
        use_cases = {
            "agent_to_agent": [
                "Expert consultation",
                "Specialized analysis",
                "Focused collaboration"
            ],
            "supervised_group": [
                "Complex research tasks",
                "Multi-domain analysis",
                "Coordinated problem solving"
            ],
            "network_group": [
                "Brainstorming sessions",
                "Peer review",
                "Collaborative ideation"
            ],
            "mixed_group": [
                "Team collaboration",
                "Project planning",
                "Customer support"
            ]
        }
        return use_cases.get(pattern_type, [])
    
    def seed_example_conversations(self) -> List:
        """Create example conversations for demonstration (optional)."""
        
        # Only seed examples in development
        import os
        if os.getenv("ENVIRONMENT") != "development":
            logger.info("Skipping example conversations (not in development)")
            return []
        
        examples = []
        
        # Example: Agent-to-Agent
        # This would create actual example conversations
        # Left as TODO for demonstration purposes
        
        logger.info("Example conversations seeding skipped (implement if needed)")
        return examples
```

### 3. Workflow Discovery System

**Location**: `modules/conversations/agent_discovery.py`

```python
# modules/conversations/agent_discovery.py

from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from modules.models import Agent, Ecosystem

class AgentDiscoveryService:
    """
    Enables agents to discover and communicate with other agents.
    
    Used by orchestrator to find appropriate specialist agents
    and by agents to request peer collaboration.
    """
    
    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
    
    def discover_agents_by_capability(
        self,
        required_capabilities: List[str],
        exclude_agent_ids: List[int] = None
    ) -> List[Agent]:
        """
        Find agents with specific capabilities in the ecosystem.
        
        Used by orchestrator when routing requires specific expertise.
        """
        
        query = self.db.query(Agent).filter(
            Agent.ecosystem_id == self.ecosystem_id,
            Agent.enabled == True
        )
        
        if exclude_agent_ids:
            query = query.filter(~Agent.id.in_(exclude_agent_ids))
        
        agents = query.all()
        
        # Filter by capabilities
        matching_agents = []
        for agent in agents:
            agent_capabilities = agent.capabilities or []
            if any(cap in agent_capabilities for cap in required_capabilities):
                matching_agents.append(agent)
        
        return matching_agents
    
    def discover_agents_by_role(self, role: str) -> List[Agent]:
        """Find agents with specific role or persona matching."""
        
        agents = self.db.query(Agent).filter(
            Agent.ecosystem_id == self.ecosystem_id,
            Agent.enabled == True
        ).all()
        
        # Match against persona or capabilities
        matching = []
        role_lower = role.lower()
        
        for agent in agents:
            persona_match = role_lower in (agent.persona or "").lower()
            capability_match = any(
                role_lower in cap.lower()
                for cap in (agent.capabilities or [])
            )
            
            if persona_match or capability_match:
                matching.append(agent)
        
        return matching
    
    def get_available_agents(
        self,
        conversation_type: str,
        exclude_ids: List[int] = None
    ) -> List[Dict[str, Any]]:
        """
        Get all agents available for a conversation type.
        
        Returns formatted list for UI display.
        """
        
        query = self.db.query(Agent).filter(
            Agent.ecosystem_id == self.ecosystem_id,
            Agent.enabled == True,
            Agent.is_platform_agent == False  # Don't include system agents
        )
        
        if exclude_ids:
            query = query.filter(~Agent.id.in_(exclude_ids))
        
        agents = query.all()
        
        return [
            {
                "id": agent.id,
                "name": agent.name,
                "slug": agent.slug,
                "persona": agent.persona,
                "capabilities": agent.capabilities or [],
                "provider": agent.provider,
                "model": agent.model
            }
            for agent in agents
        ]
    
    def find_agent_by_expertise(
        self,
        expertise_query: str,
        top_k: int = 3
    ) -> List[Agent]:
        """
        Find agents best matching an expertise query.
        
        Uses semantic matching against persona and capabilities.
        """
        
        agents = self.db.query(Agent).filter(
            Agent.ecosystem_id == self.ecosystem_id,
            Agent.enabled == True
        ).all()
        
        # Simple keyword matching (could be enhanced with embeddings)
        query_lower = expertise_query.lower()
        query_terms = query_lower.split()
        
        scored_agents = []
        for agent in agents:
            score = 0
            
            # Check persona
            persona = (agent.persona or "").lower()
            score += sum(1 for term in query_terms if term in persona)
            
            # Check capabilities
            capabilities = " ".join(agent.capabilities or []).lower()
            score += sum(1 for term in query_terms if term in capabilities)
            
            # Check name
            name = agent.name.lower()
            score += sum(1 for term in query_terms if term in name)
            
            if score > 0:
                scored_agents.append((score, agent))
        
        # Sort by score and return top K
        scored_agents.sort(key=lambda x: x[0], reverse=True)
        return [agent for score, agent in scored_agents[:top_k]]
    
    def suggest_collaborators(
        self,
        current_agent_id: int,
        conversation_context: str
    ) -> List[Agent]:
        """
        Suggest other agents that could collaborate on current task.
        
        Used by agents in network conversations to find peers.
        """
        
        # Get current agent
        current_agent = self.db.query(Agent).get(current_agent_id)
        if not current_agent:
            return []
        
        # Find complementary agents
        # (agents with different but relevant capabilities)
        current_capabilities = set(current_agent.capabilities or [])
        
        other_agents = self.db.query(Agent).filter(
            Agent.ecosystem_id == self.ecosystem_id,
            Agent.enabled == True,
            Agent.id != current_agent_id
        ).all()
        
        # Score by capability complementarity
        suggestions = []
        for agent in other_agents:
            agent_capabilities = set(agent.capabilities or [])
            
            # Look for overlap but also new capabilities
            overlap = len(current_capabilities & agent_capabilities)
            new_caps = len(agent_capabilities - current_capabilities)
            
            # Prefer agents with some overlap but also new capabilities
            if overlap > 0 and new_caps > 0:
                suggestions.append(agent)
        
        return suggestions[:5]  # Top 5 suggestions
```

### 4. Integration with Workflows UI

**Location**: `modules/api/workflows.py` (additions)

```python
# modules/api/workflows.py

@router.get("/multi-agent-patterns")
async def list_multi_agent_patterns(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    List available multi-agent conversation workflows.
    
    Displayed in /workflows UI.
    """
    
    require_ecosystem_membership(user, ecosystem_id)
    
    # Get multi-agent workflows
    workflows = db.query(Workflow).filter(
        Workflow.workflow_type == "multi_agent_conversation",
        Workflow.is_active == True
    ).all()
    
    # Get available agents for participant selection
    from modules.conversations.agent_discovery import AgentDiscoveryService
    
    discovery = AgentDiscoveryService(db, ecosystem_id)
    
    result = []
    for workflow in workflows:
        pattern_config = workflow.configuration["pattern_config"]
        
        result.append({
            "workflow_id": workflow.id,
            "name": workflow.name,
            "display_name": workflow.display_name,
            "description": workflow.description,
            "icon": workflow.metadata.get("icon"),
            "color": workflow.metadata.get("color"),
            "pattern_type": workflow.configuration["pattern_type"],
            "participants": {
                "min": workflow.configuration["min_participants"],
                "max": workflow.configuration["max_participants"],
                "allowed_types": workflow.configuration["allowed_participant_types"]
            },
            "available_agents": discovery.get_available_agents(
                workflow.configuration["pattern_type"]
            ),
            "estimated_duration": workflow.metadata.get("estimated_duration"),
            "use_cases": workflow.metadata.get("use_cases", []),
            "tags": workflow.metadata.get("tags", [])
        })
    
    return {"patterns": result}

@router.post("/multi-agent/{workflow_id}/start")
async def start_multi_agent_workflow(
    workflow_id: int,
    workflow_input: Dict[str, Any],
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Start a multi-agent conversation workflow.
    
    Called from /workflows UI when user selects agents and starts workflow.
    """
    
    require_ecosystem_membership(user, ecosystem_id)
    
    # Get workflow
    workflow = db.query(Workflow).get(workflow_id)
    if not workflow:
        raise HTTPException(status_code=404, detail="Workflow not found")
    
    # Validate input against schema
    # ... validation logic ...
    
    # Create conversation
    from modules.api.multi_agent_conversations import create_multi_agent_conversation
    
    conversation = await create_multi_agent_conversation(
        ConversationCreateDTO(
            conversation_type=workflow.configuration["pattern_type"],
            participant_specs=workflow_input["participant_specs"],
            title=workflow_input["title"],
            initial_message=workflow_input["initial_message"],
            conversation_rules=workflow_input.get("conversation_rules", {})
        ),
        db=db,
        ecosystem_id=ecosystem_id,
        user=user
    )
    
    # Execute workflow
    from modules.api.multi_agent_conversations import execute_conversation
    
    result = await execute_conversation(
        conversation["conversation_id"],
        db=db,
        ecosystem_id=ecosystem_id,
        user=user
    )
    
    return {
        "workflow_execution_id": conversation["conversation_id"],
        "conversation_id": conversation["conversation_id"],
        "status": "completed",
        **result
    }
```

## Complete Seeding Flow

```
1. Launcher Reset/Seed Operation
   ↓
2. seed_complete_database() runs
   ↓
3. Seed system agents (orchestrator, judge, admin) → ecosystem 1
   ↓
4. seed_conversation_system() runs
   ↓
5. Validate system agents exist
   ↓
6. Load conversation_patterns.yaml
   ↓
7. Load orchestration_prompts.yaml
   ↓
8. Create Workflow records for each pattern
   ↓
9. Create WorkflowNodes (visual representation)
   ↓
10. Workflows appear in /workflows UI
    ↓
11. Users select agents + start workflow
    ↓
12. ConversationOrchestrator executes
    ↓
13. Agents communicate via orchestrator
```

## Agent Communication Flow

```
Agent A needs expertise → Requests collaboration
         ↓
    Orchestrator receives request
         ↓
    AgentDiscoveryService.discover_agents_by_capability()
         ↓
    Finds Agent B with required capability
         ↓
    Orchestrator routes message to Agent B
         ↓
    Agent B responds with expertise
         ↓
    Response routed back to Agent A
         ↓
    Conversation continues...
```

## Verification After Seeding

### Check System Agents

```bash
curl http://localhost:8000/api/ecosystems/1/agents | jq '.agents[] | select(.is_platform_agent==true) | {name, slug}'
```

Expected output:
```json
{"name": "Orchestrator Agent", "slug": "orchestrator_agent"}
{"name": "Judge Agent", "slug": "judge_agent"}
{"name": "Admin Agent", "slug": "admin_agent"}
```

### Check Workflows Created

```bash
curl http://localhost:8000/api/workflows/multi-agent-patterns \
  -H "X-Ecosystem-ID: 2" | jq '.patterns[] | {display_name, pattern_type}'
```

Expected output:
```json
{"display_name": "Agent-to-Agent Private Chat", "pattern_type": "agent_to_agent"}
{"display_name": "Supervised Agent Group", "pattern_type": "supervised_group"}
{"display_name": "Network Agent Chat", "pattern_type": "network_group"}
{"display_name": "Mixed User-Agent Group", "pattern_type": "mixed_group"}
```

### Check Agent Discovery

```bash
curl http://localhost:8000/api/workflows/agents/discover \
  -H "X-Ecosystem-ID: 2" \
  -d '{"capabilities": ["research", "analysis"]}'
```

Returns agents with matching capabilities.

## See Also

- [Configuration Guide](./CONFIGURATION.md)
- [Implementation Guide](./IMPLEMENTATION.md)
- [Quick Start](./QUICK_START.md)



