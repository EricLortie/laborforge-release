#!/usr/bin/env python3
"""
Seed Prompt Graphs Script
Creates example prompt graphs for testing and demonstration.
"""

import sys
import os
from pathlib import Path

# Add the project root to Python path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from modules.database import SessionLocal, engine
from modules.models import PromptGraph, User, Ecosystem, Agent
from sqlalchemy.orm import sessionmaker

def seed_prompt_graphs():
    """Seed the database with example prompt graphs."""
    print("🌱 Seeding prompt graphs...")
    
    db = SessionLocal()
    try:
        # Get admin user and ecosystem
        admin_user = db.query(User).filter(User.is_superuser == True).first()
        if not admin_user:
            print("❌ No admin user found. Please create an admin user first.")
            return False
        
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == 1).first()
        if not ecosystem:
            print("❌ No ecosystem found. Please create an ecosystem first.")
            return False
        
        # Get first agent
        agent = db.query(Agent).filter(Agent.ecosystem_id == 1).first()
        if not agent:
            print("❌ No agent found. Please create an agent first.")
            return False
        
        print(f"✅ Found admin user: {admin_user.username}")
        print(f"✅ Found ecosystem: {ecosystem.name}")
        print(f"✅ Found agent: {agent.name}")
        
        # Example 1: Simple Conversation Flow
        simple_conversation = PromptGraph(
            name="Simple Conversation Flow",
            description="Basic conversation flow with user input and response processing",
            graph_data={
                "nodes": [
                    {
                        "id": "user-input",
                        "type": "custom",
                        "position": {"x": 100, "y": 100},
                        "data": {
                            "label": "User Input",
                            "description": "Process user message",
                            "message": "{{user_message}}"
                        }
                    },
                    {
                        "id": "response-generator",
                        "type": "custom",
                        "position": {"x": 400, "y": 100},
                        "data": {
                            "label": "Response Generator",
                            "description": "Generate AI response",
                            "response": "{{ai_response}}"
                        }
                    }
                ],
                "edges": [
                    {
                        "id": "e1-2",
                        "source": "user-input",
                        "target": "response-generator",
                        "type": "custom"
                    }
                ]
            },
            version="1.0",
            execution_config={
                "max_iterations": 5,
                "timeout_ms": 30000
            },
            ecosystem_id=1,
            agent_id=agent.id,
            is_template=True,
            is_public=True,
            tags=["conversation", "simple", "template"],
            created_by_user_id=admin_user.id
        )
        
        # Example 2: Tool-Enabled Agent Flow
        tool_enabled_flow = PromptGraph(
            name="Tool-Enabled Agent Flow",
            description="Advanced flow with tool selection and execution",
            graph_data={
                "nodes": [
                    {
                        "id": "user-input",
                        "type": "custom",
                        "position": {"x": 100, "y": 100},
                        "data": {
                            "label": "User Input",
                            "description": "Process user message",
                            "message": "{{user_message}}"
                        }
                    },
                    {
                        "id": "tool-selector",
                        "type": "custom",
                        "position": {"x": 400, "y": 100},
                        "data": {
                            "label": "Tool Selector",
                            "description": "Choose appropriate tools",
                            "selected_tools": "{{tool_selection}}"
                        }
                    },
                    {
                        "id": "tool-executor",
                        "type": "custom",
                        "position": {"x": 700, "y": 100},
                        "data": {
                            "label": "Tool Executor",
                            "description": "Execute selected tools",
                            "tool_results": "{{tool_outputs}}"
                        }
                    },
                    {
                        "id": "response-assembler",
                        "type": "custom",
                        "position": {"x": 1000, "y": 100},
                        "data": {
                            "label": "Response Assembler",
                            "description": "Assemble final response",
                            "final_response": "{{assembled_response}}"
                        }
                    }
                ],
                "edges": [
                    {
                        "id": "e1-2",
                        "source": "user-input",
                        "target": "tool-selector",
                        "type": "custom"
                    },
                    {
                        "id": "e2-3",
                        "source": "tool-selector",
                        "target": "tool-executor",
                        "type": "custom"
                    },
                    {
                        "id": "e3-4",
                        "source": "tool-executor",
                        "target": "response-assembler",
                        "type": "custom"
                    }
                ]
            },
            version="1.0",
            execution_config={
                "max_iterations": 10,
                "timeout_ms": 60000
            },
            tool_mappings={
                "tavily_search_tool": "web_search",
                "browser_tool": "web_browsing",
                "wikipedia_tool": "encyclopedic_search"
            },
            ecosystem_id=1,
            agent_id=agent.id,
            is_template=True,
            is_public=True,
            tags=["tools", "advanced", "template"],
            created_by_user_id=admin_user.id
        )
        
        # Example 3: Multi-Step Reasoning Flow
        reasoning_flow = PromptGraph(
            name="Multi-Step Reasoning Flow",
            description="Complex reasoning flow with multiple decision points",
            graph_data={
                "nodes": [
                    {
                        "id": "user-input",
                        "type": "custom",
                        "position": {"x": 100, "y": 100},
                        "data": {
                            "label": "User Input",
                            "description": "Process user message",
                            "message": "{{user_message}}"
                        }
                    },
                    {
                        "id": "initial-analysis",
                        "type": "custom",
                        "position": {"x": 400, "y": 100},
                        "data": {
                            "label": "Initial Analysis",
                            "description": "Analyze user request",
                            "analysis": "{{initial_analysis}}"
                        }
                    },
                    {
                        "id": "decision-point",
                        "type": "custom",
                        "position": {"x": 700, "y": 100},
                        "data": {
                            "label": "Decision Point",
                            "description": "Determine next steps",
                            "decision": "{{next_steps}}"
                        }
                    },
                    {
                        "id": "research-phase",
                        "type": "custom",
                        "position": {"x": 1000, "y": 100},
                        "data": {
                            "label": "Research Phase",
                            "description": "Gather information",
                            "research": "{{research_results}}"
                        }
                    },
                    {
                        "id": "synthesis",
                        "type": "custom",
                        "position": {"x": 1300, "y": 100},
                        "data": {
                            "label": "Synthesis",
                            "description": "Synthesize findings",
                            "synthesis": "{{synthesized_response}}"
                        }
                    }
                ],
                "edges": [
                    {
                        "id": "e1-2",
                        "source": "user-input",
                        "target": "initial-analysis",
                        "type": "custom"
                    },
                    {
                        "id": "e2-3",
                        "source": "initial-analysis",
                        "target": "decision-point",
                        "type": "custom"
                    },
                    {
                        "id": "e3-4",
                        "source": "decision-point",
                        "target": "research-phase",
                        "type": "custom"
                    },
                    {
                        "id": "e4-5",
                        "source": "research-phase",
                        "target": "synthesis",
                        "type": "custom"
                    }
                ]
            },
            version="1.0",
            execution_config={
                "max_iterations": 15,
                "timeout_ms": 90000
            },
            variable_definitions={
                "user_message": {"type": "string", "required": True},
                "initial_analysis": {"type": "object", "required": True},
                "next_steps": {"type": "array", "required": True},
                "research_results": {"type": "object", "required": True},
                "synthesized_response": {"type": "string", "required": True}
            },
            ecosystem_id=1,
            agent_id=agent.id,
            is_template=True,
            is_public=True,
            tags=["reasoning", "complex", "template"],
            created_by_user_id=admin_user.id
        )
        
        # Add graphs to database
        db.add(simple_conversation)
        db.add(tool_enabled_flow)
        db.add(reasoning_flow)
        
        db.commit()
        
        print("✅ Successfully seeded 3 example prompt graphs:")
        print(f"   - {simple_conversation.name}")
        print(f"   - {tool_enabled_flow.name}")
        print(f"   - {reasoning_flow.name}")
        
        return True
        
    except Exception as e:
        print(f"❌ Error seeding prompt graphs: {e}")
        db.rollback()
        return False
        
    finally:
        db.close()

if __name__ == "__main__":
    success = seed_prompt_graphs()
    sys.exit(0 if success else 1) 