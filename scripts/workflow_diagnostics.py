#!/usr/bin/env python3
"""
Workflow Diagnostics Script

Diagnostic tool for testing agential workflow components:
- Provider credentials and model resolution
- MCP server connectivity and tool discovery
- Graph factory and agent execution
- Memory store and semantic search
- Full agent turn execution

This script runs inside the API container with full module access.
Output is JSON for parsing by the launcher.

Usage:
    python scripts/workflow_diagnostics.py --category provider --ecosystem-id 1
    python scripts/workflow_diagnostics.py --category all --ecosystem-id 1 --agent-id 5
"""

import argparse
import asyncio
import json
import sys
import time
import traceback
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

# Ensure modules are importable
sys.path.insert(0, "/app")


def get_db_session():
    """Get a database session."""
    from modules.database import SessionLocal
    return SessionLocal()


def check_provider_credentials(db, ecosystem_id: int) -> List[Dict[str, Any]]:
    """
    Check provider API key availability and configuration.

    Tests:
    - API key existence for each provider
    - Credential cascade (ecosystem -> admin)
    - Provider registry population
    - Default model resolution
    """
    checks = []

    try:
        from modules.models import Ecosystem, ProviderAPIKey
        from modules.services.model_resolution import UnifiedModelResolver

        # Check ecosystem exists
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            checks.append({
                "name": "Ecosystem",
                "status": "fail",
                "message": f"Ecosystem {ecosystem_id} not found"
            })
            return checks

        checks.append({
            "name": "Ecosystem",
            "status": "pass",
            "message": f"{ecosystem.name} (slug: {ecosystem.slug})"
        })

        # Check provider API keys
        known_providers = ["openai", "anthropic", "google", "openrouter", "groq", "ollama", "together"]

        for provider in known_providers:
            # Check ecosystem-level key first
            eco_key = db.query(ProviderAPIKey).filter(
                ProviderAPIKey.ecosystem_id == ecosystem_id,
                ProviderAPIKey.provider == provider
            ).first()

            # Check admin fallback
            admin_key = db.query(ProviderAPIKey).filter(
                ProviderAPIKey.ecosystem_id == 1,  # Admin ecosystem
                ProviderAPIKey.provider == provider
            ).first()

            if eco_key and eco_key.api_key:
                checks.append({
                    "name": f"{provider.title()} API Key",
                    "status": "pass",
                    "message": f"Configured (source: ecosystem {ecosystem_id})"
                })
            elif admin_key and admin_key.api_key:
                checks.append({
                    "name": f"{provider.title()} API Key",
                    "status": "pass",
                    "message": "Configured (source: admin fallback)"
                })
            elif provider == "ollama":
                # Ollama doesn't need API key, check if server is accessible
                checks.append({
                    "name": f"{provider.title()} API Key",
                    "status": "warn",
                    "message": "No key needed (local server)"
                })
            else:
                checks.append({
                    "name": f"{provider.title()} API Key",
                    "status": "warn",
                    "message": "Not configured"
                })

        # Check model resolution
        try:
            resolver = UnifiedModelResolver(db, ecosystem_id)

            # Try to resolve default chat model
            chat_model = resolver.get_default_model_for_capability("chat")
            if chat_model:
                checks.append({
                    "name": "Default Chat Model",
                    "status": "pass",
                    "message": f"{chat_model.get('provider', '?')}/{chat_model.get('model', '?')}"
                })
            else:
                checks.append({
                    "name": "Default Chat Model",
                    "status": "warn",
                    "message": "No default chat model configured"
                })

            # Try to resolve default embedding model
            embed_model = resolver.get_default_model_for_capability("embedding")
            if embed_model:
                checks.append({
                    "name": "Default Embedding Model",
                    "status": "pass",
                    "message": f"{embed_model.get('provider', '?')}/{embed_model.get('model', '?')}"
                })
            else:
                checks.append({
                    "name": "Default Embedding Model",
                    "status": "warn",
                    "message": "No default embedding model configured"
                })

        except Exception as e:
            checks.append({
                "name": "Model Resolution",
                "status": "fail",
                "message": str(e)[:100]
            })

    except Exception as e:
        checks.append({
            "name": "Provider Check",
            "status": "fail",
            "message": f"Error: {str(e)[:100]}"
        })

    return checks


def check_mcp_servers(db, ecosystem_id: int) -> List[Dict[str, Any]]:
    """
    Check MCP server connectivity and tool discovery.

    Tests:
    - Server definitions exist
    - Server instances created for ecosystem
    - Tools discovered per server
    """
    checks = []

    try:
        from modules.models import MCPServerDefinition, MCPServerInstance, MCPDiscoveredTool

        # Check server definitions
        definitions = db.query(MCPServerDefinition).all()
        checks.append({
            "name": "MCP Server Definitions",
            "status": "pass" if definitions else "warn",
            "message": f"{len(definitions)} definition(s) found"
        })

        if not definitions:
            return checks

        # Check instances for this ecosystem
        instances = db.query(MCPServerInstance).filter(
            MCPServerInstance.ecosystem_id == ecosystem_id
        ).all()

        checks.append({
            "name": "MCP Server Instances",
            "status": "pass" if instances else "warn",
            "message": f"{len(instances)} instance(s) for ecosystem {ecosystem_id}"
        })

        # Check tools per instance
        total_tools = 0
        for instance in instances:
            definition = db.query(MCPServerDefinition).filter(
                MCPServerDefinition.id == instance.definition_id
            ).first()

            tools = db.query(MCPDiscoveredTool).filter(
                MCPDiscoveredTool.server_instance_id == instance.id
            ).all()

            server_name = definition.name if definition else f"Instance {instance.id}"
            total_tools += len(tools)

            if tools:
                checks.append({
                    "name": f"Server: {server_name}",
                    "status": "pass",
                    "message": f"{len(tools)} tool(s) discovered"
                })
            else:
                checks.append({
                    "name": f"Server: {server_name}",
                    "status": "warn",
                    "message": "No tools discovered"
                })

        # Summary
        checks.append({
            "name": "Total MCP Tools",
            "status": "pass" if total_tools > 0 else "warn",
            "message": f"{total_tools} tool(s) available"
        })

    except Exception as e:
        checks.append({
            "name": "MCP Server Check",
            "status": "fail",
            "message": f"Error: {str(e)[:100]}"
        })

    return checks


def check_graph_factory(db, ecosystem_id: int, agent_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """
    Check graph factory and agent lookup.

    Tests:
    - Agent exists and is enabled
    - GraphFactory initializes
    - Graph builds successfully
    - Provider/model resolution for agent
    """
    checks = []

    try:
        from modules.models import Agent, Conversation, Ecosystem
        from modules.conversations.graph_factory import GraphFactory

        # Find test agent
        if agent_id:
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            if not agent:
                checks.append({
                    "name": "Agent Lookup",
                    "status": "fail",
                    "message": f"Agent {agent_id} not found"
                })
                return checks
        else:
            # Find any enabled agent in ecosystem
            agent = db.query(Agent).filter(
                Agent.ecosystem_id == ecosystem_id,
                Agent.is_enabled == True
            ).first()

            if not agent:
                # Try admin ecosystem agents
                agent = db.query(Agent).filter(
                    Agent.ecosystem_id == 1,
                    Agent.is_enabled == True
                ).first()

        if not agent:
            checks.append({
                "name": "Agent Lookup",
                "status": "fail",
                "message": "No enabled agent found"
            })
            return checks

        checks.append({
            "name": "Agent Found",
            "status": "pass",
            "message": f"{agent.name} (ID: {agent.id}, Provider: {agent.provider or 'default'})"
        })

        # Check agent is enabled
        checks.append({
            "name": "Agent Enabled",
            "status": "pass" if agent.is_enabled else "fail",
            "message": "Enabled" if agent.is_enabled else "Disabled"
        })

        # Initialize GraphFactory
        try:
            factory = GraphFactory(db=db, require_checkpointer=False)
            checks.append({
                "name": "GraphFactory Init",
                "status": "pass",
                "message": "Initialized successfully"
            })
        except Exception as e:
            checks.append({
                "name": "GraphFactory Init",
                "status": "fail",
                "message": str(e)[:100]
            })
            return checks

        # Create a minimal test conversation
        try:
            test_conv = Conversation(
                ecosystem_id=ecosystem_id,
                conversation_type="user-agent",
                agent_id=agent.id,
                langgraph_thread_id=f"diagnostic-test-{uuid.uuid4().hex[:8]}",
                is_public=False,
                title="Diagnostic Test Conversation"
            )
            db.add(test_conv)
            db.flush()  # Get ID without committing

            checks.append({
                "name": "Test Conversation",
                "status": "pass",
                "message": f"Created (ID: {test_conv.id})"
            })

            # Try building the graph
            try:
                graph = factory.build_graph(test_conv, enable_scratchpad=False)
                checks.append({
                    "name": "Graph Build",
                    "status": "pass" if graph else "fail",
                    "message": "Built successfully" if graph else "Graph is None"
                })
            except Exception as e:
                error_msg = str(e)
                # Check for common issues
                if "API key" in error_msg.lower():
                    checks.append({
                        "name": "Graph Build",
                        "status": "fail",
                        "message": f"API key issue: {error_msg[:80]}"
                    })
                elif "model" in error_msg.lower():
                    checks.append({
                        "name": "Graph Build",
                        "status": "fail",
                        "message": f"Model issue: {error_msg[:80]}"
                    })
                else:
                    checks.append({
                        "name": "Graph Build",
                        "status": "fail",
                        "message": error_msg[:100]
                    })

            # Rollback the test conversation
            db.rollback()

        except Exception as e:
            db.rollback()
            checks.append({
                "name": "Test Conversation",
                "status": "fail",
                "message": str(e)[:100]
            })

    except Exception as e:
        checks.append({
            "name": "Graph Factory Check",
            "status": "fail",
            "message": f"Error: {str(e)[:100]}"
        })

    return checks


def check_memory_store(db, ecosystem_id: int) -> List[Dict[str, Any]]:
    """
    Check memory store functionality.

    Tests:
    - Memory store initializes
    - Can write memory
    - Can read memory
    - Semantic search works
    """
    checks = []

    try:
        from modules.conversations.memory_store import get_memory_store

        # Initialize store
        try:
            store = get_memory_store(db, ecosystem_id)
            checks.append({
                "name": "Memory Store Init",
                "status": "pass",
                "message": "Initialized successfully"
            })
        except Exception as e:
            error_msg = str(e)
            if "embedding" in error_msg.lower():
                checks.append({
                    "name": "Memory Store Init",
                    "status": "fail",
                    "message": f"Embedding model issue: {error_msg[:80]}"
                })
            else:
                checks.append({
                    "name": "Memory Store Init",
                    "status": "fail",
                    "message": error_msg[:100]
                })
            return checks

        # Test namespace for diagnostics
        namespace = (str(ecosystem_id), "diagnostic", "test", "workflow_check")
        test_memory_id = f"diag-{uuid.uuid4().hex[:8]}"

        # Test write
        try:
            store.put(namespace, test_memory_id, {
                "text": "This is a diagnostic test memory entry for workflow testing.",
                "importance": 0.5,
                "metadata": {"source": "workflow_diagnostics"}
            })
            checks.append({
                "name": "Memory Write",
                "status": "pass",
                "message": f"Written memory: {test_memory_id}"
            })
        except Exception as e:
            checks.append({
                "name": "Memory Write",
                "status": "fail",
                "message": str(e)[:100]
            })
            return checks

        # Test read
        try:
            result = store.get(namespace, test_memory_id)
            if result:
                checks.append({
                    "name": "Memory Read",
                    "status": "pass",
                    "message": "Read back successfully"
                })
            else:
                checks.append({
                    "name": "Memory Read",
                    "status": "warn",
                    "message": "No result returned"
                })
        except Exception as e:
            checks.append({
                "name": "Memory Read",
                "status": "fail",
                "message": str(e)[:100]
            })

        # Test search
        try:
            results = store.search(namespace, "diagnostic test workflow", limit=5)
            checks.append({
                "name": "Memory Search",
                "status": "pass",
                "message": f"{len(results)} result(s) found"
            })
        except Exception as e:
            checks.append({
                "name": "Memory Search",
                "status": "fail",
                "message": str(e)[:100]
            })

        # Cleanup - delete test memory
        try:
            store.delete(namespace, test_memory_id)
        except:
            pass  # Best effort cleanup

    except Exception as e:
        checks.append({
            "name": "Memory Store Check",
            "status": "fail",
            "message": f"Error: {str(e)[:100]}"
        })

    return checks


async def check_agent_execution(db, ecosystem_id: int, agent_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """
    Check full agent execution pipeline.

    Tests:
    - Create test conversation
    - Execute agent turn
    - Verify response
    - Check for CoT leakage
    """
    checks = []
    test_conv = None

    try:
        from modules.models import Agent, Conversation, User, Message
        from modules.conversations.graph_executor import ConversationGraphExecutor

        # Find test agent
        if agent_id:
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
        else:
            agent = db.query(Agent).filter(
                Agent.ecosystem_id == ecosystem_id,
                Agent.is_enabled == True
            ).first()

            if not agent:
                agent = db.query(Agent).filter(
                    Agent.ecosystem_id == 1,
                    Agent.is_enabled == True
                ).first()

        if not agent:
            checks.append({
                "name": "Agent Execution",
                "status": "skip",
                "message": "No enabled agent found for testing"
            })
            return checks

        checks.append({
            "name": "Test Agent",
            "status": "pass",
            "message": f"{agent.name} (ID: {agent.id})"
        })

        # Find test user
        user = db.query(User).filter(User.is_superuser == True).first()
        if not user:
            user = db.query(User).first()

        if not user:
            checks.append({
                "name": "Test User",
                "status": "fail",
                "message": "No user found for testing"
            })
            return checks

        checks.append({
            "name": "Test User",
            "status": "pass",
            "message": f"{user.email} (ID: {user.id})"
        })

        # Create test conversation
        try:
            test_conv = Conversation(
                ecosystem_id=ecosystem_id,
                conversation_type="user-agent",
                agent_id=agent.id,
                langgraph_thread_id=f"diagnostic-exec-{uuid.uuid4().hex[:8]}",
                is_public=False,
                title="Diagnostic Execution Test"
            )
            db.add(test_conv)
            db.commit()
            db.refresh(test_conv)

            checks.append({
                "name": "Test Conversation",
                "status": "pass",
                "message": f"Created (ID: {test_conv.id})"
            })
        except Exception as e:
            checks.append({
                "name": "Test Conversation",
                "status": "fail",
                "message": str(e)[:100]
            })
            return checks

        # Initialize executor
        try:
            executor = ConversationGraphExecutor(db=db)
            checks.append({
                "name": "Graph Executor",
                "status": "pass",
                "message": "Initialized"
            })
        except Exception as e:
            checks.append({
                "name": "Graph Executor",
                "status": "fail",
                "message": str(e)[:100]
            })
            return checks

        # Execute turn
        test_message = "Hello! Please respond with a brief greeting. This is a diagnostic test."

        try:
            response_chunks = []
            start_time = time.time()

            async for chunk in executor.execute_turn(
                conversation=test_conv,
                user_message=test_message,
                user=user,
                metadata={"source": "workflow_diagnostics"}
            ):
                response_chunks.append(chunk)

            duration_ms = int((time.time() - start_time) * 1000)
            response = "".join(response_chunks)

            if response and len(response) > 10:
                checks.append({
                    "name": "Agent Response",
                    "status": "pass",
                    "message": f"{len(response)} chars in {duration_ms}ms"
                })
            elif response:
                checks.append({
                    "name": "Agent Response",
                    "status": "warn",
                    "message": f"Short response: {len(response)} chars"
                })
            else:
                checks.append({
                    "name": "Agent Response",
                    "status": "fail",
                    "message": "Empty response"
                })

            # Check for CoT leakage
            cot_patterns = ["<think>", "</think>", "<reasoning>", "</reasoning>",
                          "<inner_monologue>", "<reflection>"]
            leaked = [p for p in cot_patterns if p in response]

            if leaked:
                checks.append({
                    "name": "CoT Cleaning",
                    "status": "fail",
                    "message": f"Leaked tags: {', '.join(leaked)}"
                })
            else:
                checks.append({
                    "name": "CoT Cleaning",
                    "status": "pass",
                    "message": "No leakage detected"
                })

            # Check message persistence
            messages = db.query(Message).filter(
                Message.conversation_id == test_conv.id
            ).all()

            if len(messages) >= 2:  # User + Agent
                checks.append({
                    "name": "Message Persistence",
                    "status": "pass",
                    "message": f"{len(messages)} message(s) saved"
                })
            else:
                checks.append({
                    "name": "Message Persistence",
                    "status": "warn",
                    "message": f"Only {len(messages)} message(s) found"
                })

        except Exception as e:
            error_msg = str(e)
            tb = traceback.format_exc()

            # Categorize the error
            if "API key" in error_msg.lower() or "authentication" in error_msg.lower():
                checks.append({
                    "name": "Agent Execution",
                    "status": "fail",
                    "message": f"Auth error: {error_msg[:80]}"
                })
            elif "rate limit" in error_msg.lower() or "quota" in error_msg.lower():
                checks.append({
                    "name": "Agent Execution",
                    "status": "warn",
                    "message": f"Rate limited: {error_msg[:80]}"
                })
            elif "timeout" in error_msg.lower():
                checks.append({
                    "name": "Agent Execution",
                    "status": "fail",
                    "message": f"Timeout: {error_msg[:80]}"
                })
            else:
                checks.append({
                    "name": "Agent Execution",
                    "status": "fail",
                    "message": error_msg[:100]
                })

    except Exception as e:
        checks.append({
            "name": "Execution Check",
            "status": "fail",
            "message": f"Error: {str(e)[:100]}"
        })

    finally:
        # Cleanup test conversation
        if test_conv:
            try:
                from modules.models import Message
                db.query(Message).filter(Message.conversation_id == test_conv.id).delete()
                db.query(Conversation).filter(Conversation.id == test_conv.id).delete()
                db.commit()
            except:
                db.rollback()

    return checks


def run_diagnostics(category: str, ecosystem_id: int, agent_id: Optional[int] = None) -> Dict[str, Any]:
    """
    Run diagnostics for the specified category.

    Args:
        category: One of 'provider', 'mcp', 'graph', 'memory', 'execution', 'all'
        ecosystem_id: Ecosystem to test against
        agent_id: Optional specific agent to test

    Returns:
        Dictionary with results
    """
    db = get_db_session()
    start_time = time.time()

    all_checks = []
    categories_run = []

    try:
        if category in ("provider", "all"):
            categories_run.append("provider")
            all_checks.extend(check_provider_credentials(db, ecosystem_id))

        if category in ("mcp", "all"):
            categories_run.append("mcp")
            all_checks.extend(check_mcp_servers(db, ecosystem_id))

        if category in ("graph", "all"):
            categories_run.append("graph")
            all_checks.extend(check_graph_factory(db, ecosystem_id, agent_id))

        if category in ("memory", "all"):
            categories_run.append("memory")
            all_checks.extend(check_memory_store(db, ecosystem_id))

        if category in ("execution", "all"):
            categories_run.append("execution")
            # Run async execution check
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                exec_checks = loop.run_until_complete(
                    check_agent_execution(db, ecosystem_id, agent_id)
                )
                all_checks.extend(exec_checks)
            finally:
                loop.close()

    finally:
        db.close()

    # Calculate summary
    pass_count = sum(1 for c in all_checks if c["status"] == "pass")
    fail_count = sum(1 for c in all_checks if c["status"] == "fail")
    warn_count = sum(1 for c in all_checks if c["status"] == "warn")
    skip_count = sum(1 for c in all_checks if c["status"] == "skip")

    duration_ms = int((time.time() - start_time) * 1000)

    return {
        "category": category,
        "categories_run": categories_run,
        "ecosystem_id": ecosystem_id,
        "agent_id": agent_id,
        "timestamp": datetime.utcnow().isoformat(),
        "checks": all_checks,
        "summary": {
            "total": len(all_checks),
            "pass": pass_count,
            "fail": fail_count,
            "warn": warn_count,
            "skip": skip_count
        },
        "duration_ms": duration_ms
    }


def main():
    parser = argparse.ArgumentParser(
        description="Run workflow diagnostics for agent execution pipeline"
    )
    parser.add_argument(
        "--category",
        choices=["provider", "mcp", "graph", "memory", "execution", "all"],
        default="all",
        help="Diagnostic category to run"
    )
    parser.add_argument(
        "--ecosystem-id",
        type=int,
        default=1,
        help="Ecosystem ID to test against"
    )
    parser.add_argument(
        "--agent-id",
        type=int,
        default=None,
        help="Specific agent ID to test (optional)"
    )
    parser.add_argument(
        "--pretty",
        action="store_true",
        help="Pretty-print JSON output"
    )

    args = parser.parse_args()

    results = run_diagnostics(
        category=args.category,
        ecosystem_id=args.ecosystem_id,
        agent_id=args.agent_id
    )

    if args.pretty:
        print(json.dumps(results, indent=2))
    else:
        print(json.dumps(results))


if __name__ == "__main__":
    main()
