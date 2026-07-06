"""
Federation Instance Simulator

Simulates remote LaborForge instances for testing federation capabilities.
Each simulated instance has its own:
- Instance identity (keys, name, environment)
- Agent Card with skills
- Federation settings (trust levels, allowed peers)
- Configurable behavior (latency, error rates, capabilities)
"""

import hashlib
import json
import logging
import random
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)


class EnvironmentRole(Enum):
    """Environment roles for multi-environment federation."""
    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"


class TrustLevel(Enum):
    """Trust levels between federated instances."""
    UNTRUSTED = "untrusted"
    DISCOVERED = "discovered"
    VERIFIED = "verified"
    TRUSTED = "trusted"
    LINKED = "linked"  # Same org, different environments


class InstanceHealth(Enum):
    """Health states for simulated instances."""
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    OFFLINE = "offline"


@dataclass
class InstanceConfig:
    """Configuration for a simulated instance."""

    # Identity
    name: str
    instance_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    base_url: str = ""
    environment: EnvironmentRole = EnvironmentRole.PRODUCTION
    organization_id: Optional[str] = None

    # Capabilities
    a2a_enabled: bool = True
    activitypub_enabled: bool = False
    federation_enabled: bool = True
    max_skills: int = 50
    supported_protocols: List[str] = field(default_factory=lambda: ["a2a/1.0"])

    # Behavior simulation
    health: InstanceHealth = InstanceHealth.HEALTHY
    latency_ms: int = 50
    latency_variance_ms: int = 20
    error_rate: float = 0.0  # 0.0 to 1.0
    timeout_rate: float = 0.0

    # Trust & Access
    public_discovery: bool = True
    require_auth_for_tasks: bool = True
    allowed_peer_ids: List[str] = field(default_factory=list)
    blocked_peer_ids: List[str] = field(default_factory=list)

    def __post_init__(self):
        if not self.base_url:
            self.base_url = f"https://{self.name.lower().replace(' ', '-')}.example.com"
        if not self.organization_id:
            self.organization_id = f"org_{hashlib.sha256(self.name.encode()).hexdigest()[:8]}"


@dataclass
class SimulatedAgent:
    """A simulated agent within an instance."""

    id: int
    name: str
    slug: str
    persona: str
    capabilities: List[str]
    tags: List[str]
    model_provider: str
    model_id: str
    is_public: bool = True
    enabled: bool = True
    ecosystem_id: int = 1
    ecosystem_name: str = "default"

    def to_skill(self) -> Dict[str, Any]:
        """Convert to A2A skill format."""
        return {
            "id": f"agent_{self.slug}",
            "name": self.name,
            "description": self.persona,
            "tags": self.tags,
            "inputModes": ["text"],
            "outputModes": ["text"],
            "parameters": {
                "type": "object",
                "properties": {
                    "message": {"type": "string", "description": "Message to send to the agent"}
                },
                "required": ["message"]
            },
            "metadata": {
                "agent_id": self.id,
                "capabilities": self.capabilities,
                "model": f"{self.model_provider}/{self.model_id}",
                "ecosystem": self.ecosystem_name,
            }
        }


@dataclass
class SimulatedEcosystem:
    """A simulated ecosystem within an instance."""

    id: int
    name: str
    slug: str
    description: str
    agents: List[SimulatedAgent] = field(default_factory=list)
    is_public: bool = True
    federation_enabled: bool = True

    # Settings
    content_publicly_searchable: bool = False
    allow_cross_ecosystem_chat: bool = True


class SimulatedInstance:
    """
    A simulated remote LaborForge instance.

    Responds to federation API calls as if it were a real instance,
    with configurable behavior for testing various scenarios.
    """

    def __init__(self, config: InstanceConfig):
        self.config = config
        self.ecosystems: List[SimulatedEcosystem] = []
        self.agents: List[SimulatedAgent] = []
        self.request_log: List[Dict[str, Any]] = []
        self.task_queue: Dict[str, Dict[str, Any]] = {}

        # Generate instance keys (simulated)
        self._public_key = f"sim_pub_{config.instance_id[:16]}"
        self._private_key = f"sim_priv_{config.instance_id[:16]}"

        # Stats
        self.stats = {
            "requests_received": 0,
            "requests_succeeded": 0,
            "requests_failed": 0,
            "tasks_received": 0,
            "tasks_completed": 0,
        }

    def _simulate_latency(self):
        """Simulate network latency."""
        if self.config.health == InstanceHealth.OFFLINE:
            raise ConnectionError(f"Instance {self.config.name} is offline")

        base_latency = self.config.latency_ms
        if self.config.health == InstanceHealth.DEGRADED:
            base_latency *= 3
        elif self.config.health == InstanceHealth.UNHEALTHY:
            base_latency *= 10

        variance = random.randint(-self.config.latency_variance_ms, self.config.latency_variance_ms)
        latency = max(1, base_latency + variance)
        time.sleep(latency / 1000.0)

    def _should_error(self) -> bool:
        """Determine if this request should fail."""
        if self.config.health == InstanceHealth.UNHEALTHY:
            return random.random() < 0.5
        return random.random() < self.config.error_rate

    def _should_timeout(self) -> bool:
        """Determine if this request should timeout."""
        if self.config.health == InstanceHealth.OFFLINE:
            return True
        return random.random() < self.config.timeout_rate

    def _log_request(self, endpoint: str, method: str, success: bool, error: Optional[str] = None):
        """Log a request for debugging."""
        self.request_log.append({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "endpoint": endpoint,
            "method": method,
            "success": success,
            "error": error,
            "health": self.config.health.value,
        })
        self.stats["requests_received"] += 1
        if success:
            self.stats["requests_succeeded"] += 1
        else:
            self.stats["requests_failed"] += 1

    def add_ecosystem(self, ecosystem: SimulatedEcosystem):
        """Add an ecosystem to this instance."""
        self.ecosystems.append(ecosystem)
        for agent in ecosystem.agents:
            agent.ecosystem_id = ecosystem.id
            agent.ecosystem_name = ecosystem.name
            self.agents.append(agent)

    # =========================================================================
    # A2A Protocol Endpoints
    # =========================================================================

    def get_agent_card(self) -> Dict[str, Any]:
        """
        Respond to /.well-known/agent.json
        Returns the instance's A2A Agent Card.
        """
        self._simulate_latency()

        if self._should_timeout():
            raise TimeoutError(f"Request to {self.config.name} timed out")

        if self._should_error():
            self._log_request("/.well-known/agent.json", "GET", False, "Random error")
            raise Exception(f"Simulated error from {self.config.name}")

        if not self.config.a2a_enabled:
            self._log_request("/.well-known/agent.json", "GET", False, "A2A disabled")
            raise Exception("A2A protocol not enabled on this instance")

        # Build skills from public agents
        skills = []
        for agent in self.agents:
            if agent.is_public and agent.enabled:
                skills.append(agent.to_skill())

        card = {
            "name": self.config.name,
            "description": f"LaborForge instance: {self.config.name}",
            "url": self.config.base_url,
            "version": "1.0.0",
            "protocol": "a2a",
            "protocolVersion": "1.0",
            "capabilities": {
                "streaming": True,
                "pushNotifications": False,
                "stateTransitionHistory": True,
            },
            "authentication": {
                "schemes": ["bearer"] if self.config.require_auth_for_tasks else ["none"],
            },
            "defaultInputModes": ["text"],
            "defaultOutputModes": ["text"],
            "skills": skills[:self.config.max_skills],
            "metadata": {
                "instance_id": self.config.instance_id,
                "environment": self.config.environment.value,
                "organization_id": self.config.organization_id,
                "federation_enabled": self.config.federation_enabled,
                "public_key": self._public_key,
            }
        }

        self._log_request("/.well-known/agent.json", "GET", True)
        return card

    def get_skills(self, limit: int = 50, offset: int = 0) -> Dict[str, Any]:
        """
        Respond to /a2a/v1/skills
        Returns paginated list of skills.
        """
        self._simulate_latency()

        if self._should_error():
            self._log_request("/a2a/v1/skills", "GET", False, "Random error")
            raise Exception(f"Simulated error from {self.config.name}")

        skills = []
        for agent in self.agents:
            if agent.is_public and agent.enabled:
                skills.append(agent.to_skill())

        total = len(skills)
        paginated = skills[offset:offset + limit]

        result = {
            "skills": paginated,
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + limit < total,
        }

        self._log_request("/a2a/v1/skills", "GET", True)
        return result

    def execute_task(self, skill_id: str, params: Dict[str, Any], task_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Respond to /a2a/v1/ (JSON-RPC task execution)
        Simulates task execution.
        """
        self._simulate_latency()
        self.stats["tasks_received"] += 1

        if self._should_error():
            self._log_request("/a2a/v1/", "POST", False, "Task execution failed")
            return {
                "jsonrpc": "2.0",
                "id": task_id or str(uuid.uuid4()),
                "error": {
                    "code": -32000,
                    "message": "Simulated task execution failure",
                }
            }

        # Find the agent
        agent_slug = skill_id.replace("agent_", "")
        agent = next((a for a in self.agents if a.slug == agent_slug), None)

        if not agent:
            return {
                "jsonrpc": "2.0",
                "id": task_id or str(uuid.uuid4()),
                "error": {
                    "code": -32601,
                    "message": f"Skill not found: {skill_id}",
                }
            }

        # Simulate response
        message = params.get("message", "")
        response_text = f"[Simulated response from {agent.name}] Received: {message[:100]}"

        self.stats["tasks_completed"] += 1
        self._log_request("/a2a/v1/", "POST", True)

        return {
            "jsonrpc": "2.0",
            "id": task_id or str(uuid.uuid4()),
            "result": {
                "status": "completed",
                "output": response_text,
                "metadata": {
                    "agent_id": agent.id,
                    "agent_name": agent.name,
                    "execution_time_ms": random.randint(100, 2000),
                }
            }
        }

    # =========================================================================
    # Federation Endpoints
    # =========================================================================

    def get_instance_card(self) -> Dict[str, Any]:
        """
        Respond to /api/public/instance
        Returns the instance identity card.
        """
        self._simulate_latency()

        if self._should_error():
            self._log_request("/api/public/instance", "GET", False, "Error")
            raise Exception(f"Simulated error from {self.config.name}")

        card = {
            "instance_id": self.config.instance_id,
            "name": self.config.name,
            "base_url": self.config.base_url,
            "environment": self.config.environment.value,
            "organization_id": self.config.organization_id,
            "public_key": self._public_key,
            "capabilities": {
                "a2a": self.config.a2a_enabled,
                "activitypub": self.config.activitypub_enabled,
                "federation": self.config.federation_enabled,
            },
            "supported_protocols": self.config.supported_protocols,
            "ecosystem_count": len(self.ecosystems),
            "public_agent_count": len([a for a in self.agents if a.is_public]),
            "created_at": (datetime.now(timezone.utc) - timedelta(days=random.randint(30, 365))).isoformat(),
        }

        self._log_request("/api/public/instance", "GET", True)
        return card

    def get_federation_status(self) -> Dict[str, Any]:
        """
        Respond to /api/public/federation/status
        Returns federation capabilities and status.
        """
        self._simulate_latency()

        result = {
            "federation_enabled": self.config.federation_enabled,
            "public_discovery": self.config.public_discovery,
            "protocols": {
                "a2a": {
                    "enabled": self.config.a2a_enabled,
                    "version": "1.0",
                    "endpoint": f"{self.config.base_url}/.well-known/agent.json",
                },
                "activitypub": {
                    "enabled": self.config.activitypub_enabled,
                    "version": "1.0" if self.config.activitypub_enabled else None,
                },
            },
            "trust_policy": {
                "require_verification": True,
                "auto_accept_linked": True,
            },
            "stats": {
                "linked_peers": random.randint(0, 5),
                "trusted_peers": random.randint(0, 10),
                "discovered_peers": random.randint(5, 50),
            }
        }

        self._log_request("/api/public/federation/status", "GET", True)
        return result

    def get_summary(self) -> Dict[str, Any]:
        """Get a summary of this simulated instance."""
        return {
            "instance_id": self.config.instance_id,
            "name": self.config.name,
            "base_url": self.config.base_url,
            "environment": self.config.environment.value,
            "health": self.config.health.value,
            "ecosystems": len(self.ecosystems),
            "agents": len(self.agents),
            "public_agents": len([a for a in self.agents if a.is_public]),
            "a2a_enabled": self.config.a2a_enabled,
            "federation_enabled": self.config.federation_enabled,
            "stats": self.stats,
        }


class SimulationNetwork:
    """
    A network of simulated instances for testing federation.

    Manages multiple SimulatedInstance objects and provides
    routing for cross-instance communication.
    """

    def __init__(self, name: str = "test_network"):
        self.name = name
        self.instances: Dict[str, SimulatedInstance] = {}
        self.peer_relationships: Dict[str, Dict[str, TrustLevel]] = {}
        self.created_at = datetime.now(timezone.utc)

    def add_instance(self, instance: SimulatedInstance) -> str:
        """Add an instance to the network."""
        instance_id = instance.config.instance_id
        self.instances[instance_id] = instance
        self.peer_relationships[instance_id] = {}
        return instance_id

    def create_instance(self, config: InstanceConfig) -> SimulatedInstance:
        """Create and add a new instance."""
        instance = SimulatedInstance(config)
        self.add_instance(instance)
        return instance

    def set_peer_relationship(self, from_id: str, to_id: str, trust: TrustLevel):
        """Set the trust relationship between two instances."""
        if from_id not in self.peer_relationships:
            self.peer_relationships[from_id] = {}
        self.peer_relationships[from_id][to_id] = trust

    def link_instances(self, id_a: str, id_b: str):
        """Create a bidirectional linked relationship (same org, different envs)."""
        self.set_peer_relationship(id_a, id_b, TrustLevel.LINKED)
        self.set_peer_relationship(id_b, id_a, TrustLevel.LINKED)

    def get_instance(self, instance_id: str) -> Optional[SimulatedInstance]:
        """Get an instance by ID."""
        return self.instances.get(instance_id)

    def get_instance_by_url(self, url: str) -> Optional[SimulatedInstance]:
        """Get an instance by its base URL."""
        for instance in self.instances.values():
            if instance.config.base_url == url:
                return instance
        return None

    def route_request(
        self,
        from_instance_id: str,
        to_instance_id: str,
        endpoint: str,
        method: str = "GET",
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Route a request from one instance to another.
        Returns the response or raises an exception.
        """
        target = self.instances.get(to_instance_id)
        if not target:
            raise ValueError(f"Unknown instance: {to_instance_id}")

        # Check if blocked
        if from_instance_id in target.config.blocked_peer_ids:
            raise PermissionError(f"Instance {from_instance_id} is blocked by {to_instance_id}")

        # Route to appropriate handler
        if endpoint == "/.well-known/agent.json":
            return target.get_agent_card()
        elif endpoint == "/a2a/v1/skills":
            limit = (params or {}).get("limit", 50)
            offset = (params or {}).get("offset", 0)
            return target.get_skills(limit=limit, offset=offset)
        elif endpoint == "/a2a/v1/":
            return target.execute_task(
                params.get("skill_id", ""),
                params.get("params", {}),
                params.get("task_id"),
            )
        elif endpoint == "/api/public/instance":
            return target.get_instance_card()
        elif endpoint == "/api/public/federation/status":
            return target.get_federation_status()
        else:
            raise ValueError(f"Unknown endpoint: {endpoint}")

    def get_network_summary(self) -> Dict[str, Any]:
        """Get a summary of the entire network."""
        instance_summaries = []
        for instance in self.instances.values():
            instance_summaries.append(instance.get_summary())

        total_agents = sum(len(i.agents) for i in self.instances.values())
        total_ecosystems = sum(len(i.ecosystems) for i in self.instances.values())

        return {
            "name": self.name,
            "created_at": self.created_at.isoformat(),
            "instance_count": len(self.instances),
            "total_ecosystems": total_ecosystems,
            "total_agents": total_agents,
            "peer_relationships": {
                from_id: {to_id: trust.value for to_id, trust in rels.items()}
                for from_id, rels in self.peer_relationships.items()
            },
            "instances": instance_summaries,
        }

    def get_topology(self) -> Dict[str, Any]:
        """Get network topology for visualization."""
        nodes = []
        edges = []

        for inst_id, instance in self.instances.items():
            nodes.append({
                "id": inst_id,
                "label": instance.config.name,
                "environment": instance.config.environment.value,
                "health": instance.config.health.value,
                "agents": len(instance.agents),
            })

        for from_id, rels in self.peer_relationships.items():
            for to_id, trust in rels.items():
                edges.append({
                    "from": from_id,
                    "to": to_id,
                    "trust": trust.value,
                })

        return {
            "nodes": nodes,
            "edges": edges,
        }
