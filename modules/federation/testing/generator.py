"""
Synthetic Data Generator

Generates realistic test data for federation simulations:
- Random instances with varied configurations
- Ecosystems with coherent themes
- Agents with realistic capabilities and personas
- Network topologies with peer relationships
"""

import random
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from modules.federation.testing.simulator import (
    EnvironmentRole,
    InstanceConfig,
    InstanceHealth,
    SimulatedAgent,
    SimulatedEcosystem,
    SimulatedInstance,
    SimulationNetwork,
    TrustLevel,
)


# ============================================================================
# Data pools for realistic generation
# ============================================================================

COMPANY_PREFIXES = [
    "Acme", "Global", "Tech", "Data", "Cloud", "Smart", "Quantum", "Neural",
    "Cyber", "Digital", "Meta", "Hyper", "Ultra", "Prime", "Core", "Edge",
    "Apex", "Nova", "Stellar", "Nexus", "Omega", "Alpha", "Delta", "Sigma",
]

COMPANY_SUFFIXES = [
    "Corp", "Labs", "Systems", "Solutions", "Industries", "Dynamics",
    "Technologies", "Enterprises", "Innovations", "Analytics", "AI",
    "Research", "Works", "Hub", "Platform", "Network", "Group",
]

ECOSYSTEM_THEMES = [
    ("research", "Research & Development", ["analysis", "research", "documentation"]),
    ("engineering", "Engineering", ["coding", "debugging", "architecture"]),
    ("creative", "Creative Studio", ["writing", "design", "ideation"]),
    ("data", "Data Science", ["analytics", "visualization", "ml"]),
    ("operations", "Operations", ["monitoring", "automation", "devops"]),
    ("security", "Security", ["audit", "compliance", "threat-analysis"]),
    ("support", "Customer Support", ["helpdesk", "troubleshooting", "communication"]),
    ("marketing", "Marketing", ["content", "social", "campaigns"]),
    ("finance", "Finance", ["accounting", "forecasting", "reporting"]),
    ("hr", "Human Resources", ["recruiting", "onboarding", "training"]),
]

AGENT_ARCHETYPES = [
    # (name_pattern, persona_template, capabilities, tags)
    ("Analyst", "Specialized in data analysis and insights",
     ["data-analysis", "reporting", "visualization"], ["analytical", "detail-oriented"]),
    ("Researcher", "Expert at finding and synthesizing information",
     ["research", "summarization", "fact-checking"], ["curious", "thorough"]),
    ("Writer", "Creates clear, engaging content",
     ["writing", "editing", "content-creation"], ["creative", "articulate"]),
    ("Developer", "Builds and maintains software systems",
     ["coding", "debugging", "code-review"], ["technical", "systematic"]),
    ("Designer", "Creates visual and UX designs",
     ["design", "prototyping", "user-research"], ["creative", "visual"]),
    ("Coordinator", "Manages workflows and communication",
     ["planning", "scheduling", "communication"], ["organized", "collaborative"]),
    ("Advisor", "Provides strategic guidance and recommendations",
     ["strategy", "consulting", "decision-support"], ["experienced", "insightful"]),
    ("Monitor", "Watches systems and alerts on issues",
     ["monitoring", "alerting", "diagnostics"], ["vigilant", "responsive"]),
    ("Automator", "Automates repetitive tasks and workflows",
     ["automation", "scripting", "integration"], ["efficient", "systematic"]),
    ("Reviewer", "Reviews work for quality and compliance",
     ["review", "quality-assurance", "feedback"], ["detail-oriented", "fair"]),
]

MODEL_PROVIDERS = [
    ("anthropic", ["claude-3-5-sonnet-20241022", "claude-3-5-haiku-20241022", "claude-3-opus-20240229"]),
    ("openai", ["gpt-4o", "gpt-4o-mini", "gpt-4-turbo"]),
    ("google", ["gemini-1.5-pro", "gemini-1.5-flash", "gemini-2.0-flash-exp"]),
]

ENVIRONMENT_SUFFIXES = {
    EnvironmentRole.DEVELOPMENT: ["-dev", "-development", "-local"],
    EnvironmentRole.STAGING: ["-staging", "-stage", "-qa"],
    EnvironmentRole.PRODUCTION: ["", "-prod", "-production"],
}


@dataclass
class GeneratorConfig:
    """Configuration for synthetic data generation."""

    # Instance generation
    min_instances: int = 3
    max_instances: int = 10
    multi_env_probability: float = 0.3  # Chance of creating linked dev/staging/prod

    # Ecosystem generation
    min_ecosystems_per_instance: int = 1
    max_ecosystems_per_instance: int = 5

    # Agent generation
    min_agents_per_ecosystem: int = 2
    max_agents_per_ecosystem: int = 15
    public_agent_probability: float = 0.7

    # Health simulation
    unhealthy_probability: float = 0.1
    degraded_probability: float = 0.15
    offline_probability: float = 0.05

    # Network topology
    trust_probability: float = 0.3
    link_probability: float = 0.1  # Only for same-org instances

    # Feature flags
    a2a_enabled_probability: float = 0.9
    activitypub_enabled_probability: float = 0.2
    federation_enabled_probability: float = 0.85

    # Random seed for reproducibility
    seed: Optional[int] = None


class SyntheticGenerator:
    """
    Generates synthetic federation test data.

    Creates realistic networks of federated instances with
    ecosystems, agents, and peer relationships.
    """

    def __init__(self, config: Optional[GeneratorConfig] = None):
        self.config = config or GeneratorConfig()
        if self.config.seed is not None:
            random.seed(self.config.seed)

        self._used_names: set = set()
        self._agent_id_counter = 1
        self._ecosystem_id_counter = 1

    def _generate_company_name(self) -> str:
        """Generate a unique company name."""
        for _ in range(100):
            prefix = random.choice(COMPANY_PREFIXES)
            suffix = random.choice(COMPANY_SUFFIXES)
            name = f"{prefix} {suffix}"
            if name not in self._used_names:
                self._used_names.add(name)
                return name
        # Fallback with UUID
        return f"Company_{uuid.uuid4().hex[:6]}"

    def _generate_instance_health(self) -> InstanceHealth:
        """Generate random instance health based on probabilities."""
        r = random.random()
        if r < self.config.offline_probability:
            return InstanceHealth.OFFLINE
        elif r < self.config.offline_probability + self.config.unhealthy_probability:
            return InstanceHealth.UNHEALTHY
        elif r < self.config.offline_probability + self.config.unhealthy_probability + self.config.degraded_probability:
            return InstanceHealth.DEGRADED
        return InstanceHealth.HEALTHY

    def generate_instance_config(
        self,
        name: Optional[str] = None,
        environment: Optional[EnvironmentRole] = None,
        organization_id: Optional[str] = None,
    ) -> InstanceConfig:
        """Generate a random instance configuration."""
        if name is None:
            name = self._generate_company_name()

        if environment is None:
            environment = random.choice(list(EnvironmentRole))

        # Generate base URL with environment suffix
        slug = name.lower().replace(" ", "-")
        suffix = random.choice(ENVIRONMENT_SUFFIXES[environment])
        base_url = f"https://{slug}{suffix}.example.com"

        return InstanceConfig(
            name=f"{name} ({environment.value})",
            base_url=base_url,
            environment=environment,
            organization_id=organization_id or f"org_{uuid.uuid4().hex[:8]}",
            a2a_enabled=random.random() < self.config.a2a_enabled_probability,
            activitypub_enabled=random.random() < self.config.activitypub_enabled_probability,
            federation_enabled=random.random() < self.config.federation_enabled_probability,
            health=self._generate_instance_health(),
            latency_ms=random.randint(20, 200),
            latency_variance_ms=random.randint(5, 50),
            error_rate=random.uniform(0, 0.05),
            public_discovery=random.random() < 0.8,
        )

    def generate_agent(
        self,
        ecosystem_theme: str,
        ecosystem_name: str,
    ) -> SimulatedAgent:
        """Generate a random agent fitting the ecosystem theme."""
        archetype = random.choice(AGENT_ARCHETYPES)
        name_pattern, persona_template, base_capabilities, base_tags = archetype

        # Generate unique name
        agent_name = f"{ecosystem_name} {name_pattern}"
        agent_slug = f"{ecosystem_name.lower().replace(' ', '-')}-{name_pattern.lower()}"

        # Select model
        provider, models = random.choice(MODEL_PROVIDERS)
        model = random.choice(models)

        # Extend capabilities with theme-specific ones
        theme_caps = next((t[2] for t in ECOSYSTEM_THEMES if t[0] == ecosystem_theme), [])
        capabilities = list(set(base_capabilities + random.sample(theme_caps, min(2, len(theme_caps)))))

        agent_id = self._agent_id_counter
        self._agent_id_counter += 1

        return SimulatedAgent(
            id=agent_id,
            name=agent_name,
            slug=f"{agent_slug}-{agent_id}",
            persona=f"{persona_template} for {ecosystem_name}",
            capabilities=capabilities,
            tags=base_tags + [ecosystem_theme],
            model_provider=provider,
            model_id=model,
            is_public=random.random() < self.config.public_agent_probability,
            enabled=random.random() < 0.95,
        )

    def generate_ecosystem(self, instance_name: str) -> SimulatedEcosystem:
        """Generate a random ecosystem with agents."""
        theme, theme_name, _ = random.choice(ECOSYSTEM_THEMES)

        eco_name = f"{instance_name} {theme_name}"
        eco_slug = eco_name.lower().replace(" ", "-").replace("(", "").replace(")", "")

        eco_id = self._ecosystem_id_counter
        self._ecosystem_id_counter += 1

        # Generate agents
        num_agents = random.randint(
            self.config.min_agents_per_ecosystem,
            self.config.max_agents_per_ecosystem
        )
        agents = [self.generate_agent(theme, eco_name) for _ in range(num_agents)]

        return SimulatedEcosystem(
            id=eco_id,
            name=eco_name,
            slug=eco_slug,
            description=f"{theme_name} ecosystem for {instance_name}",
            agents=agents,
            is_public=random.random() < 0.7,
            federation_enabled=random.random() < 0.85,
        )

    def generate_instance(
        self,
        config: Optional[InstanceConfig] = None,
    ) -> SimulatedInstance:
        """Generate a complete instance with ecosystems and agents."""
        if config is None:
            config = self.generate_instance_config()

        instance = SimulatedInstance(config)

        # Generate ecosystems
        num_ecosystems = random.randint(
            self.config.min_ecosystems_per_instance,
            self.config.max_ecosystems_per_instance
        )

        for _ in range(num_ecosystems):
            ecosystem = self.generate_ecosystem(config.name)
            instance.add_ecosystem(ecosystem)

        return instance

    def generate_multi_env_instances(
        self,
        company_name: Optional[str] = None,
    ) -> List[SimulatedInstance]:
        """
        Generate linked dev/staging/prod instances for one organization.
        These represent the same org's environments that should be LINKED.
        """
        if company_name is None:
            company_name = self._generate_company_name()

        org_id = f"org_{uuid.uuid4().hex[:8]}"
        instances = []

        for env in [EnvironmentRole.DEVELOPMENT, EnvironmentRole.STAGING, EnvironmentRole.PRODUCTION]:
            config = self.generate_instance_config(
                name=company_name,
                environment=env,
                organization_id=org_id,
            )
            instance = self.generate_instance(config)
            instances.append(instance)

        return instances

    def generate_network(
        self,
        num_instances: Optional[int] = None,
        name: str = "generated_network",
    ) -> SimulationNetwork:
        """
        Generate a complete test network with instances and relationships.

        Returns a SimulationNetwork with:
        - Multiple instances (some multi-env, some standalone)
        - Peer relationships based on configuration
        - Varied health states and capabilities
        """
        network = SimulationNetwork(name=name)

        if num_instances is None:
            num_instances = random.randint(self.config.min_instances, self.config.max_instances)

        instances_created = 0
        multi_env_groups: List[List[str]] = []

        while instances_created < num_instances:
            # Decide: multi-env group or single instance?
            if random.random() < self.config.multi_env_probability and instances_created + 3 <= num_instances:
                # Create multi-env group
                multi_instances = self.generate_multi_env_instances()
                group_ids = []
                for inst in multi_instances:
                    network.add_instance(inst)
                    group_ids.append(inst.config.instance_id)
                multi_env_groups.append(group_ids)
                instances_created += 3
            else:
                # Create single instance
                instance = self.generate_instance()
                network.add_instance(instance)
                instances_created += 1

        # Set up peer relationships

        # 1. Link multi-env instances (same org)
        for group in multi_env_groups:
            for i, id_a in enumerate(group):
                for id_b in group[i + 1:]:
                    network.link_instances(id_a, id_b)

        # 2. Random trust relationships between different orgs
        instance_ids = list(network.instances.keys())
        for i, id_a in enumerate(instance_ids):
            for id_b in instance_ids[i + 1:]:
                # Skip if already linked
                if network.peer_relationships.get(id_a, {}).get(id_b) == TrustLevel.LINKED:
                    continue

                if random.random() < self.config.trust_probability:
                    # Random trust level
                    trust = random.choice([
                        TrustLevel.DISCOVERED,
                        TrustLevel.VERIFIED,
                        TrustLevel.TRUSTED,
                    ])
                    network.set_peer_relationship(id_a, id_b, trust)
                    # Reciprocal trust (possibly different level)
                    if random.random() < 0.8:
                        network.set_peer_relationship(id_b, id_a, trust)
                    else:
                        network.set_peer_relationship(id_b, id_a, TrustLevel.DISCOVERED)

        return network

    def generate_scenario_network(
        self,
        scenario: str,
    ) -> SimulationNetwork:
        """
        Generate a network tailored for a specific test scenario.

        Scenarios:
        - "basic": Simple network with 3 healthy instances
        - "multi_env": One org with dev/staging/prod
        - "degraded": Network with some unhealthy nodes
        - "large": Large network with many instances
        - "isolated": Instances with no federation
        - "mixed_protocols": Varied protocol support
        """
        if scenario == "basic":
            return self._generate_basic_scenario()
        elif scenario == "multi_env":
            return self._generate_multi_env_scenario()
        elif scenario == "degraded":
            return self._generate_degraded_scenario()
        elif scenario == "large":
            return self._generate_large_scenario()
        elif scenario == "isolated":
            return self._generate_isolated_scenario()
        elif scenario == "mixed_protocols":
            return self._generate_mixed_protocols_scenario()
        else:
            raise ValueError(f"Unknown scenario: {scenario}")

    def _generate_basic_scenario(self) -> SimulationNetwork:
        """3 healthy, federated instances."""
        network = SimulationNetwork(name="basic_scenario")

        for i in range(3):
            config = InstanceConfig(
                name=f"Basic Instance {i + 1}",
                health=InstanceHealth.HEALTHY,
                a2a_enabled=True,
                federation_enabled=True,
            )
            instance = self.generate_instance(config)
            network.add_instance(instance)

        # All instances trust each other
        ids = list(network.instances.keys())
        for i, id_a in enumerate(ids):
            for id_b in ids[i + 1:]:
                network.set_peer_relationship(id_a, id_b, TrustLevel.TRUSTED)
                network.set_peer_relationship(id_b, id_a, TrustLevel.TRUSTED)

        return network

    def _generate_multi_env_scenario(self) -> SimulationNetwork:
        """One org with linked dev/staging/prod."""
        network = SimulationNetwork(name="multi_env_scenario")

        instances = self.generate_multi_env_instances("Acme Corp")
        for inst in instances:
            network.add_instance(inst)

        # Link all environments
        ids = [inst.config.instance_id for inst in instances]
        for i, id_a in enumerate(ids):
            for id_b in ids[i + 1:]:
                network.link_instances(id_a, id_b)

        return network

    def _generate_degraded_scenario(self) -> SimulationNetwork:
        """Network with varied health states."""
        network = SimulationNetwork(name="degraded_scenario")

        health_states = [
            InstanceHealth.HEALTHY,
            InstanceHealth.HEALTHY,
            InstanceHealth.DEGRADED,
            InstanceHealth.UNHEALTHY,
            InstanceHealth.OFFLINE,
        ]

        for i, health in enumerate(health_states):
            config = InstanceConfig(
                name=f"Instance {i + 1}",
                health=health,
                a2a_enabled=True,
                error_rate=0.3 if health == InstanceHealth.UNHEALTHY else 0.0,
            )
            instance = self.generate_instance(config)
            network.add_instance(instance)

        return network

    def _generate_large_scenario(self) -> SimulationNetwork:
        """Large network with 20+ instances."""
        old_config = self.config
        self.config = GeneratorConfig(
            min_instances=15,
            max_instances=25,
            multi_env_probability=0.2,
            min_agents_per_ecosystem=3,
            max_agents_per_ecosystem=8,
        )
        network = self.generate_network(name="large_scenario")
        self.config = old_config
        return network

    def _generate_isolated_scenario(self) -> SimulationNetwork:
        """Instances with limited or no federation."""
        network = SimulationNetwork(name="isolated_scenario")

        configs = [
            InstanceConfig(name="Federated Instance", federation_enabled=True, a2a_enabled=True),
            InstanceConfig(name="No A2A Instance", federation_enabled=True, a2a_enabled=False),
            InstanceConfig(name="No Federation Instance", federation_enabled=False, a2a_enabled=False),
            InstanceConfig(name="Private Instance", federation_enabled=True, a2a_enabled=True, public_discovery=False),
        ]

        for config in configs:
            instance = self.generate_instance(config)
            network.add_instance(instance)

        return network

    def _generate_mixed_protocols_scenario(self) -> SimulationNetwork:
        """Instances with different protocol support."""
        network = SimulationNetwork(name="mixed_protocols_scenario")

        configs = [
            InstanceConfig(name="A2A Only", a2a_enabled=True, activitypub_enabled=False),
            InstanceConfig(name="ActivityPub Only", a2a_enabled=False, activitypub_enabled=True),
            InstanceConfig(name="Both Protocols", a2a_enabled=True, activitypub_enabled=True),
            InstanceConfig(name="Neither Protocol", a2a_enabled=False, activitypub_enabled=False),
        ]

        for config in configs:
            instance = self.generate_instance(config)
            network.add_instance(instance)

        return network
