"""Contract-aware YAML seeding entry shared by run_seed.py and UI bootstrap.

The SetupWizard bootstrap path and ``lf reset`` must converge on the same
seed contract selection (profile, ecosystem filter, agent filters, environment
overlay). This module is the single place that mirrors ``run_seed.py``'s
pre-``seed_all()`` contract resolution without pulling in the full CLI
orchestration script.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from modules.seeding.seed_contracts import (
    SeedContract,
    get_active_seed_contract,
    get_seed_ecosystem_filter,
)

logger = logging.getLogger(__name__)


def resolve_seeding_environment(environment: Optional[str] = None) -> Optional[str]:
    value = (environment or os.getenv("SEEDING_ENVIRONMENT") or "").strip()
    return value or None


def resolve_agent_seed_filters(
    seed_contract: SeedContract,
) -> Tuple[Optional[List[str]], Optional[List[str]], Optional[List[str]]]:
    """Mirror run_seed.py agent filter precedence: env overrides contract."""
    agent_slugs = None
    agent_tags = None
    capabilities = None

    if os.getenv("SEED_AGENT_SLUGS"):
        agent_slugs = [
            s.strip()
            for s in os.getenv("SEED_AGENT_SLUGS", "").split(",")
            if s.strip()
        ]
    elif seed_contract.agent_slugs:
        agent_slugs = list(seed_contract.agent_slugs)

    if os.getenv("SEED_AGENT_TAGS"):
        agent_tags = [
            t.strip()
            for t in os.getenv("SEED_AGENT_TAGS", "").split(",")
            if t.strip()
        ]

    if os.getenv("SEED_CAPABILITIES"):
        capabilities = [
            c.strip()
            for c in os.getenv("SEED_CAPABILITIES", "").split(",")
            if c.strip()
        ]

    return agent_slugs, agent_tags, capabilities


def run_contract_aware_yaml_seed(
    db: Session,
    *,
    config_dir: Path | str = Path("imports"),
    environment: Optional[str] = None,
    skip_model_validation: bool = False,
) -> Tuple[Dict[str, Any], SeedContract]:
    """Seed package/YAML data using the active seed contract."""
    seeding_environment = resolve_seeding_environment(environment)
    seed_contract = get_active_seed_contract(
        config_dir=config_dir,
        environment=seeding_environment,
    )
    ecosystem_slugs = get_seed_ecosystem_filter(seed_contract)
    agent_slugs, agent_tags, capabilities = resolve_agent_seed_filters(seed_contract)

    logger.info(
        "Contract-aware YAML seed: profile=%s source=%s ecosystems=%s agent_slugs=%s",
        seed_contract.profile,
        seed_contract.source_path,
        ecosystem_slugs or "all",
        agent_slugs or "all",
    )

    from modules.yaml_seeder import YAMLSeeder

    seeder = YAMLSeeder(config_dir=Path(config_dir), environment=seeding_environment)
    seeder.db.close()
    seeder.db = db

    result = seeder.seed_all(
        ecosystem_slugs=ecosystem_slugs,
        agent_slugs=agent_slugs,
        agent_tags=agent_tags,
        capabilities=capabilities,
        skip_model_validation=skip_model_validation,
    )
    return result, seed_contract
