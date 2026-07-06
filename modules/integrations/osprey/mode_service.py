"""
Osprey mode resolution service.

Resolves the effective Osprey mode for an ecosystem using the
locked precedence chain:

1. OspreyIntegrationConfig row for the ecosystem.
2. Admin ecosystem default via cascading settings.
3. Platform default: "observe".
"""

import logging

from sqlalchemy.orm import Session

from modules.models import OspreyIntegrationConfig

logger = logging.getLogger(__name__)

VALID_MODES = {"disabled", "observe", "enforce_selected", "enforce_full"}
PLATFORM_DEFAULT_MODE = "observe"


class ResolvedMode:
    """Immutable snapshot of resolved Osprey config for a request/turn."""

    __slots__ = ("mode", "enabled", "fail_open", "inline_action_types", "source")

    def __init__(self, mode: str, enabled: bool, fail_open: bool, inline_action_types: list, source: str):
        self.mode = mode
        self.enabled = enabled
        self.fail_open = fail_open
        self.inline_action_types = inline_action_types
        self.source = source

    @property
    def is_enforcing(self) -> bool:
        return self.mode in ("enforce_selected", "enforce_full")

    @property
    def is_observing(self) -> bool:
        return self.mode == "observe"

    @property
    def is_disabled(self) -> bool:
        return self.mode == "disabled" or not self.enabled

    def should_enforce_action(self, action_type: str) -> bool:
        if self.mode == "enforce_full":
            return True
        if self.mode == "enforce_selected":
            return action_type in self.inline_action_types
        return False


class ModeService:
    """Resolve and manage per-ecosystem Osprey mode."""

    def __init__(self, db: Session):
        self.db = db

    def resolve(self, ecosystem_id: int) -> ResolvedMode:
        """Resolve the effective mode for an ecosystem.

        Returns an immutable snapshot suitable for caching per-request.
        """
        config = (
            self.db.query(OspreyIntegrationConfig)
            .filter(OspreyIntegrationConfig.ecosystem_id == ecosystem_id)
            .first()
        )
        if config:
            return ResolvedMode(
                mode=config.mode,
                enabled=config.enabled,
                fail_open=config.fail_open,
                inline_action_types=config.inline_action_types or [],
                source="ecosystem_config",
            )

        # Cascading fallback from ecosystems.settings["osprey"].
        # This is used when no explicit OspreyIntegrationConfig row exists.
        try:
            from modules.cascading_config import CascadingConfigManager
            manager = CascadingConfigManager(self.db)
            osprey_cfg, source, inherited = manager.get_osprey_config(ecosystem_id)
            mode = str(osprey_cfg.get("mode", PLATFORM_DEFAULT_MODE))
            if mode not in VALID_MODES:
                mode = PLATFORM_DEFAULT_MODE
            return ResolvedMode(
                mode=mode,
                enabled=bool(osprey_cfg.get("enabled", True)),
                fail_open=bool(osprey_cfg.get("fail_open", True)),
                inline_action_types=list(osprey_cfg.get("inline_action_types") or []),
                source=f"cascading_{source}",
            )
        except Exception as e:
            logger.warning("Failed to resolve Osprey mode from cascading config: %s", e)

        return ResolvedMode(
            mode=PLATFORM_DEFAULT_MODE,
            enabled=True,
            fail_open=True,
            inline_action_types=[],
            source="platform_default",
        )

    def transition_mode(self, ecosystem_id: int, new_mode: str) -> OspreyIntegrationConfig:
        """Update the mode for an ecosystem. Creates config row if absent."""
        if new_mode not in VALID_MODES:
            raise ValueError(f"Invalid mode '{new_mode}'; must be one of {sorted(VALID_MODES)}")

        config = (
            self.db.query(OspreyIntegrationConfig)
            .filter(OspreyIntegrationConfig.ecosystem_id == ecosystem_id)
            .first()
        )
        if not config:
            config = OspreyIntegrationConfig(ecosystem_id=ecosystem_id, enabled=True)
            self.db.add(config)

        old_mode = config.mode
        config.mode = new_mode
        self.db.flush()
        logger.info("Osprey mode transition for ecosystem %d: %s -> %s", ecosystem_id, old_mode, new_mode)
        return config
