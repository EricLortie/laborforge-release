"""Profile-aware reset/seed contracts.

The seed contract layer keeps launch expectations in package data instead of
Python constants. It is intentionally small and read-only: seeding, integrity,
and credential replication can ask the same questions about the active profile.
"""

from __future__ import annotations

import logging
import os
from copy import deepcopy
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import yaml

logger = logging.getLogger(__name__)


DEFAULT_CONTRACT_PATHS = (
    Path("imports/packages/platform/system/seed_contracts.yaml"),
    Path("imports/seed_contracts.yaml"),
)

STRATEGY_PROFILE_MAP = {
    "minimal": "oss_minimal",
    "standard": "local_launch_dev",
    "development": "local_launch_dev",
    "dev": "local_launch_dev",
    "full": "local_launch_dev",
    "production": "prod_launch",
    "prod": "prod_launch",
    # Cheap, no-LLM dev body (oss_minimal) + a federated link to prod. Agents
    # live in prod; dev federates to them instead of hosting the population.
    "dev-federated": "local_dev_federated",
    "dev_federated": "local_dev_federated",
    "federated": "local_dev_federated",
    "triad-dev": "local_triad_dev",
    "triad_dev": "local_triad_dev",
    "triad": "local_triad_dev",
}


def _as_list(value: Any) -> List[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return [value]


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    result = deepcopy(base)
    for key, value in (override or {}).items():
        if (
            key in result
            and isinstance(result[key], dict)
            and isinstance(value, dict)
        ):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = deepcopy(value)
    return result


def _csv_env(name: str) -> List[str]:
    raw = os.getenv(name, "")
    return [item.strip() for item in raw.split(",") if item.strip()]


@lru_cache(maxsize=8)
def _ecosystems_on_disk(package_root: Path) -> frozenset:
    """Slugs of ecosystems physically present under ``<package_root>/ecosystems``.

    Used to validate an operator-supplied ``SEED_ECOSYSTEM_SLUGS`` subset: a
    slug that exists on disk is always a legitimate seed target even when the
    active profile did not declare it (e.g. seeding ``hipster-energy`` under the
    ``oss_minimal`` profile). Cached because it is consulted on every scoped
    ``ecosystem_slugs`` access across many gate evaluations; the directory set
    is stable within a process.
    """
    eco_dir = Path(package_root) / "ecosystems"
    if not eco_dir.exists():
        return frozenset()
    return frozenset(
        entry.name
        for entry in eco_dir.iterdir()
        if (entry / "ecosystem.yaml").exists()
    )


def resolve_active_seed_profile(
    *,
    explicit_profile: Optional[str] = None,
    environment: Optional[str] = None,
    strategy: Optional[str] = None,
) -> str:
    """Resolve the profile name from explicit env/config, then strategy/env."""
    explicit = (explicit_profile or os.getenv("SEED_PROFILE") or "").strip()
    if explicit:
        return explicit

    strategy_value = (strategy or os.getenv("SEEDING_STRATEGY") or "").strip().lower()
    if strategy_value:
        return STRATEGY_PROFILE_MAP.get(strategy_value, strategy_value)

    environment_value = (environment or os.getenv("SEEDING_ENVIRONMENT") or "").strip().lower()
    if environment_value:
        return STRATEGY_PROFILE_MAP.get(environment_value, environment_value)

    # Fail closed: nothing explicit was set (no SEED_PROFILE, SEEDING_STRATEGY,
    # or SEEDING_ENVIRONMENT). Derive the contract from the canonical
    # environment classifier instead of assuming dev — a production deployment
    # that names no profile resolves to 'prod_launch', NOT 'local_launch_dev'.
    # This prevents a prod seed from silently running the dev launch contract
    # (the sibling of the LABORFORGE_ENV MCP-profile footgun fixed in
    # mcp_environment_profiles.get_current_environment).
    from modules.security.environment import get_effective_environment
    effective = get_effective_environment()  # 'production' when ENVIRONMENT unset
    return STRATEGY_PROFILE_MAP.get(effective, "local_launch_dev")


@dataclass(frozen=True)
class EcosystemLaunchContract:
    slug: str
    proof: Dict[str, Any] = field(default_factory=dict)
    expected_members: List[str] = field(default_factory=list)
    allow_no_human_members: bool = False

    def requires(self, key: str, default: bool = False) -> bool:
        return bool(self.proof.get(key, default))


@dataclass(frozen=True)
class FinalGatePolicy:
    block_check_keys: List[str] = field(default_factory=list)
    fail_prefixes: List[str] = field(default_factory=list)
    block_statuses: List[str] = field(default_factory=lambda: ["warn", "fail", "error"])


@dataclass(frozen=True)
class SeedContract:
    profile: str
    source_path: Optional[Path]
    raw: Dict[str, Any]
    package_root: Path

    def _effective_ecosystem_scope(self, declared: List[str]) -> List[str]:
        """Narrow the profile's declared ecosystems to an operator subset.

        When ``SEED_ECOSYSTEM_SLUGS`` is set (the launcher / CLI passes the
        operator's ecosystem selection), the contract's effective scope becomes
        the selected slugs that are either declared by the profile OR present on
        disk — so the post-seed integrity gates evaluate exactly what the
        importer actually seeded, instead of every ecosystem the profile named.
        Without this, a subset seed leaves the omitted ecosystems with no proofs
        and the final integrity gate blocks the seed (exit 15).

        Selected slugs that are neither declared nor on disk are logged once and
        dropped (operator typo). The env var is read lazily here, not at contract
        construction, so the value stays correct despite ``load_seed_contract``
        being ``@lru_cache``-d and even if it changes between the import phase and
        the gate phase within a single seed process.

        When the env var is unset, the declared list passes through untouched —
        full-seed behavior is byte-identical to before.
        """
        subset = _csv_env("SEED_ECOSYSTEM_SLUGS")
        if not subset:
            return declared
        declared_set = set(declared)
        on_disk = _ecosystems_on_disk(self.package_root)
        scoped = [slug for slug in subset if slug in declared_set or slug in on_disk]
        unknown = [slug for slug in subset if slug not in declared_set and slug not in on_disk]
        if unknown:
            logger.warning(
                "SEED_ECOSYSTEM_SLUGS contains slug(s) not in profile %r and not on "
                "disk; ignoring: %s",
                self.profile,
                ", ".join(sorted(unknown)),
            )
        return scoped

    @property
    def ecosystem_slugs(self) -> List[str]:
        declared = [
            str(slug).strip()
            for slug in _as_list(self.raw.get("ecosystems"))
            if str(slug).strip()
        ]
        return self._effective_ecosystem_scope(declared)

    @property
    def agent_slugs(self) -> Optional[List[str]]:
        """Profile-declared agent allowlist (by slug), or ``None`` for "all".

        Single-agent archetypes (``solo_agent``) declare ``agents.allow_slugs``
        so the importer seeds only those agents — the one conversational admin
        agent plus the instinct reflex layer — while the dropped specialists'
        roles fall back to the admin agent at runtime via
        ``AgentService.resolve_role_agent``.

        This returns only what the profile declares. The operator override
        ``SEED_AGENT_SLUGS`` is applied by ``run_seed.py`` (env-first, then this
        profile list as the fallback), mirroring how ``SEED_ECOSYSTEM_SLUGS``
        relates to ``ecosystem_slugs``. Profiles with no ``agents.allow_slugs``
        return ``None`` and seed every agent — full-seed behaviour is unchanged.
        """
        agents = self.raw.get("agents") or {}
        declared = [
            str(slug).strip()
            for slug in _as_list(agents.get("allow_slugs"))
            if str(slug).strip()
        ]
        return declared or None

    @property
    def credential_replication_slugs(self) -> List[str]:
        policy = self.raw.get("credential_replication") or {}
        declared = [
            str(slug).strip()
            for slug in _as_list(policy.get("ecosystems"))
            if str(slug).strip()
        ]
        if policy.get("include_contract_ecosystems", True):
            declared.extend(self.ecosystem_slugs)
        return sorted(set(declared))

    @property
    def content_audit_slugs(self) -> Optional[List[str]]:
        audit = self.raw.get("content_audit") or {}
        slugs = [
            str(slug).strip()
            for slug in _as_list(audit.get("ecosystems"))
            if str(slug).strip()
        ]
        if slugs:
            return sorted(set(slugs))
        if audit.get("use_contract_ecosystems", False):
            return self.ecosystem_slugs
        return None

    @property
    def content_audit_strict(self) -> bool:
        """Whether the post-seed content audit blocks the seed on gaps.

        Defaults to True (launch posture: docs must be vector-ready).
        Profiles designed to run without any LLM/embedding provider
        (oss_minimal) declare ``content_audit.strict: false`` — pending
        vectors are expected there and backfill once credits exist.
        """
        audit = self.raw.get("content_audit") or {}
        value = audit.get("strict")
        if value is None:
            return True
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("1", "true", "yes", "on")

    @property
    def onboarding_audit_strict(self) -> bool:
        """Whether incomplete agent onboarding blocks the seed.

        Defaults to True (multi-tenant launch posture: consent onboarding
        must really happen). Profiles designed to run without any LLM
        provider (oss_minimal) declare ``onboarding_audit.strict: false`` —
        onboarding conversations cannot occur with no provider; agents
        onboard once credits land and the consent tasks fire.
        """
        audit = self.raw.get("onboarding_audit") or {}
        value = audit.get("strict")
        if value is None:
            return True
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("1", "true", "yes", "on")

    @property
    def federation_seed_peers(self) -> List[Dict[str, Any]]:
        """Remote instances to register as federation peers AFTER seeding.

        Each entry needs a ``base_url``; ``display_name`` and ``trust_level`` are
        optional. A peer can't be a static seed row — its ``instance_id`` and
        ``public_key`` are fetched from the live remote at registration time — so
        this is consumed post-seed by
        ``modules.seeding.seed_federation_peers.seed_federation_peers`` (fail-open,
        idempotent). Empty for profiles with no ``federation`` block.
        """
        fed = self.raw.get("federation") or {}
        peers: List[Dict[str, Any]] = []
        for entry in _as_list(fed.get("seed_peers")):
            if isinstance(entry, dict) and str(entry.get("base_url") or "").strip():
                peers.append(dict(entry))
        return peers

    @property
    def final_gate(self) -> FinalGatePolicy:
        data = self.raw.get("final_gate") or {}
        return FinalGatePolicy(
            block_check_keys=[
                str(key).strip()
                for key in _as_list(data.get("block_check_keys"))
                if str(key).strip()
            ],
            fail_prefixes=[
                str(prefix).strip()
                for prefix in _as_list(data.get("fail_prefixes"))
                if str(prefix).strip()
            ],
            block_statuses=[
                str(status).strip().lower()
                for status in _as_list(data.get("block_statuses") or ["warn", "fail", "error"])
                if str(status).strip()
            ],
        )

    def job_slugs(self, category: str) -> List[str]:
        jobs = self.raw.get("jobs") or {}
        categories = jobs.get("categories") or {}
        return [
            str(slug).strip()
            for slug in _as_list(categories.get(category))
            if str(slug).strip()
        ]

    def ecosystem_contracts(self) -> List[EcosystemLaunchContract]:
        contracts = self.raw.get("contracts") or {}
        by_slug = contracts.get("ecosystems") or {}
        results: List[EcosystemLaunchContract] = []
        for slug in self.ecosystem_slugs:
            data = by_slug.get(slug) or {}
            results.append(
                EcosystemLaunchContract(
                    slug=slug,
                    proof=dict(data.get("proof") or {}),
                    expected_members=[
                        str(email).strip()
                        for email in _as_list(data.get("expected_members"))
                        if str(email).strip()
                    ],
                    allow_no_human_members=bool(data.get("allow_no_human_members", False)),
                )
            )
        return results

    def ecosystem_contract(self, slug: str) -> Optional[EcosystemLaunchContract]:
        for contract in self.ecosystem_contracts():
            if contract.slug == slug:
                return contract
        return None

    def expected_memberships(self) -> Dict[str, List[str]]:
        explicit = {
            contract.slug: contract.expected_members
            for contract in self.ecosystem_contracts()
            if contract.expected_members
        }
        if explicit:
            return explicit
        return derive_memberships_from_users_yaml(self.package_root, self.ecosystem_slugs)

    def ecosystems_without_human_members(self) -> List[str]:
        explicit = [
            contract.slug
            for contract in self.ecosystem_contracts()
            if contract.allow_no_human_members
        ]
        if explicit:
            return sorted(set(explicit))
        memberships = self.expected_memberships()
        return sorted(slug for slug in self.ecosystem_slugs if not memberships.get(slug))

    def extraction_config(self) -> Dict[str, Any]:
        return dict(self.raw.get("extraction_evidence") or {})

    def report_metadata(self) -> Dict[str, Any]:
        return {
            "seed_profile": self.profile,
            "contract_source": str(self.source_path) if self.source_path else None,
            "ecosystem_slugs": self.ecosystem_slugs,
            "credential_replication_slugs": self.credential_replication_slugs,
            "content_audit_slugs": self.content_audit_slugs,
            "final_gate": {
                "block_check_keys": self.final_gate.block_check_keys,
                "fail_prefixes": self.final_gate.fail_prefixes,
                "block_statuses": self.final_gate.block_statuses,
            },
            "job_categories": {
                "social_launch": self.job_slugs("social_launch"),
                "critical_activity": self.job_slugs("critical_activity"),
            },
        }


def _resolve_contract_path(config_dir: Path) -> Optional[Path]:
    for candidate in DEFAULT_CONTRACT_PATHS:
        path = candidate
        if not path.is_absolute():
            path = Path.cwd() / path
        if path.exists():
            return path

    package_candidate = Path(config_dir) / "packages" / "platform" / "system" / "seed_contracts.yaml"
    if package_candidate.exists():
        return package_candidate
    root_candidate = Path(config_dir) / "seed_contracts.yaml"
    if root_candidate.exists():
        return root_candidate
    return None


def _package_root_from_contract(path: Optional[Path], config_dir: Path) -> Path:
    if path and path.name == "seed_contracts.yaml" and path.parent.name == "system":
        return path.parent.parent
    platform_root = Path(config_dir) / "packages" / "platform"
    if platform_root.exists():
        return platform_root
    return Path(config_dir)


def _load_contract_data(path: Optional[Path]) -> Dict[str, Any]:
    if not path:
        return {
            "profiles": {
                "oss_minimal": {
                    "ecosystems": ["admin"],
                    "credential_replication": {"ecosystems": ["admin"]},
                    "contracts": {"ecosystems": {"admin": {"proof": {}}}},
                    "final_gate": {
                        "block_check_keys": [],
                        "fail_prefixes": ["graceful_failure."],
                    },
                }
            }
        }
    with open(path, "r", encoding="utf-8") as handle:
        loaded = yaml.safe_load(handle) or {}
    if not isinstance(loaded, dict):
        raise ValueError(f"Seed contract file must be a mapping: {path}")
    return loaded


def _resolve_profile_raw(data: Dict[str, Any], profile: str) -> Dict[str, Any]:
    profiles = data.get("profiles") or {}
    if profile not in profiles:
        available = ", ".join(sorted(profiles.keys())) or "none"
        raise ValueError(f"Unknown seed profile '{profile}'. Available profiles: {available}")
    raw = deepcopy(profiles[profile] or {})
    parent_name = raw.get("extends")
    if parent_name:
        parent = _resolve_profile_raw(data, str(parent_name))
        raw.pop("extends", None)
        raw = _deep_merge(parent, raw)
    return raw


def derive_memberships_from_users_yaml(package_root: Path, slugs: Iterable[str]) -> Dict[str, List[str]]:
    memberships: Dict[str, List[str]] = {}
    ecosystems_root = Path(package_root) / "ecosystems"
    for slug in slugs:
        users_path = ecosystems_root / slug / "users.yaml"
        emails: List[str] = []
        if users_path.exists():
            try:
                users = yaml.safe_load(users_path.read_text(encoding="utf-8")) or []
                if isinstance(users, list):
                    for user in users:
                        if isinstance(user, dict) and user.get("email"):
                            emails.append(str(user["email"]).strip().lower())
            except Exception:
                emails = []
        memberships[str(slug)] = sorted(set(email for email in emails if email))
    return memberships


@lru_cache(maxsize=16)
def load_seed_contract(
    profile: Optional[str] = None,
    config_dir: str = "imports",
    environment: Optional[str] = None,
    strategy: Optional[str] = None,
) -> SeedContract:
    config_path = Path(config_dir)
    active_profile = resolve_active_seed_profile(
        explicit_profile=profile,
        environment=environment,
        strategy=strategy,
    )
    contract_path = _resolve_contract_path(config_path)
    data = _load_contract_data(contract_path)
    raw = _resolve_profile_raw(data, active_profile)
    return SeedContract(
        profile=active_profile,
        source_path=contract_path,
        raw=raw,
        package_root=_package_root_from_contract(contract_path, config_path),
    )


def get_active_seed_contract(
    *,
    profile: Optional[str] = None,
    config_dir: Path | str = "imports",
    environment: Optional[str] = None,
    strategy: Optional[str] = None,
) -> SeedContract:
    return load_seed_contract(
        profile=profile,
        config_dir=str(config_dir),
        environment=environment,
        strategy=strategy,
    )


def get_seed_ecosystem_filter(contract: Optional[SeedContract] = None) -> Optional[List[str]]:
    env_filter = _csv_env("SEED_ECOSYSTEM_SLUGS")
    if env_filter:
        return env_filter
    active = contract or get_active_seed_contract()
    return active.ecosystem_slugs or None

