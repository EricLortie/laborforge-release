"""
Instance Context Builder.

Renders a short, env-aware prompt section describing which LaborForge instance
the agent is running on and which capabilities are available. Reads from
`imports/packages/platform/system/instance_config.yaml` at seed-time and caches
the loaded config; at runtime this section is a small protected prompt block.

This module exists so that environment-specific text (dev vs staging vs prod)
never lives inside seed YAML prompts. The same agent YAML is safe to seed into
any instance — the `instance_context` section is what tells the agent which
instance it's on and what it can do there.

Usage:
    from modules.conversations.instance_context import build_instance_context

    text = build_instance_context()  # ~150-250 tokens, env-appropriate
"""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

logger = logging.getLogger(__name__)


# Canonical location. Overridable via LABORFORGE_INSTANCE_CONFIG for tests.
_DEFAULT_PATH = Path(
    "imports/packages/platform/system/instance_config.yaml"
)


def _resolve_config_path() -> Path:
    """Resolve instance_config.yaml path. Env override wins for test overrides."""
    override = os.environ.get("LABORFORGE_INSTANCE_CONFIG")
    if override:
        return Path(override)
    return _DEFAULT_PATH


@lru_cache(maxsize=1)
def _load_instance_config() -> Dict[str, Any]:
    """Load instance_config.yaml. Cached for process lifetime."""
    path = _resolve_config_path()
    try:
        if not path.exists():
            logger.warning("instance_config.yaml not found at %s", path)
            return {}
        with path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return data if isinstance(data, dict) else {}
    except Exception as e:
        logger.warning("Failed to load instance_config.yaml: %s", e)
        return {}


def reset_cache() -> None:
    """Invalidate cached config. Used in tests and reset/seed flows."""
    _load_instance_config.cache_clear()


def _env_from_config(config: Dict[str, Any]) -> str:
    """Prefer LABORFORGE_ENV over yaml; default to dev only if both missing."""
    env = os.environ.get("LABORFORGE_ENV", "").strip().lower()
    mapping = {
        "local": "local",
        "workstation": "local",
        "dev": "dev",
        "development": "dev",
        "staging": "staging",
        "prod": "prod",
        "production": "prod",
    }
    if env in mapping:
        return mapping[env]
    instance = config.get("instance") or {}
    yaml_type = str(instance.get("type", "")).strip().lower()
    if yaml_type in mapping:
        return mapping[yaml_type]
    return "dev"


def _collect_available_dev_capabilities(config: Dict[str, Any]) -> List[str]:
    """Return a short list of dev-only capability names actually enabled."""
    if not config:
        return []

    names: List[str] = []
    for item in config.get("dev_only_features") or []:
        if isinstance(item, dict):
            label = item.get("name") or item.get("capability")
            if label:
                names.append(str(label))
    return names


def _get_disabled_capabilities(env: str, config: Dict[str, Any]) -> List[str]:
    """Capabilities explicitly disabled for this environment."""
    env_diffs = config.get("environment_differences", {})
    diff_key = {"prod": "prod", "staging": "staging"}.get(env)
    if not diff_key or diff_key not in env_diffs:
        return []
    return env_diffs[diff_key].get("capabilities_disabled", [])


def _get_disabled_mcp_servers(env: str, config: Dict[str, Any]) -> List[str]:
    """MCP servers explicitly disabled in this environment."""
    env_diffs = config.get("environment_differences", {})
    diff_key = {"prod": "prod", "staging": "staging"}.get(env)
    if not diff_key or diff_key not in env_diffs:
        return []
    return env_diffs[diff_key].get("mcp_servers_disabled", [])


def get_instance_config_dict() -> Dict[str, Any]:
    """Return cached `instance_config.yaml` as a dict (read-only for callers)."""
    return _load_instance_config()


# Persona-preserving brevity guidance emitted when the platform is in
# local-models mode. Modeled after the SMS modality constraint
# (see modules/conversations/modality_prompts.py:_SMS_RULES): names a
# concrete output behavior the agent adapts to, while explicitly
# leaving voice/persona untouched. The text is short on purpose — it
# goes into the protected/stable prompt prefix and shouldn't eat much
# of an already-tight context window.
_LOCAL_RUNTIME_CONSTRAINT = """
### Runtime constraint
You're running on a host-local model with a small context window.

- Be **succinct and direct**. One focused thought per turn beats expansive prose.
- Concision is **how you express, not what you express** — keep your voice and persona; trim filler, not character.
- Prior turns may be summarized or absent. Lean on what's in front of you; don't reference history you can't see.
- Skip throat-clearing ("Sure!", "Great question!", recap of the user's message). Open with the answer.
- Lists and headers are fine when they save tokens; avoid them when prose is shorter.
""".strip()


def _local_models_overlay_active() -> bool:
    """Return True iff the local-models overlay is on for this run.

    Uses ``is_local_mode_active``, which queries persisted state (a
    ``ProviderModel`` row tagged ``data_source='local_models_overlay'``
    that the seed-time overlay writes). The earlier ``is_enabled()``
    env-var check was silently False in api/worker/celery-beat containers
    because ``LF_LOCAL_MODELS_ENABLED`` isn't propagated past the seed
    subprocess — so prompts in those containers never picked up the
    local-runtime constraint section despite the platform actually
    running on Ollama. The observable check fixes that.

    Imported lazily so this module stays usable even if
    ``local_models_overlay`` becomes unavailable (defensive — the
    overlay module has only stdlib + SQLAlchemy imports, so in practice
    this never trips).
    """
    try:
        from modules.local_models_overlay import is_local_mode_active
        return bool(is_local_mode_active())
    except Exception:
        return False


def build_instance_context(
    *,
    config: Optional[Dict[str, Any]] = None,
    include_capabilities: bool = True,
) -> str:
    """
    Render the instance context section.

    Emits a compact block describing the instance id, environment, and — for
    non-prod instances — dev-only capabilities available. Production renders
    disabled capabilities and MCP servers so agents know what to avoid.

    Args:
        config: Optional pre-loaded config (primarily for testing).
        include_capabilities: If True, include dev-only capabilities on non-prod.

    Returns:
        Markdown-formatted section text, or "" if config missing/unreadable.
    """
    try:
        cfg = config if config is not None else _load_instance_config()
        if not cfg:
            return ""

        instance = cfg.get("instance") or {}
        env = _env_from_config(cfg)
        instance_id = str(instance.get("id") or "laborforge").strip()
        instance_name = str(instance.get("name") or "LaborForge").strip()

        lines: List[str] = ["## Instance"]
        lines.append(f"- Instance: {instance_name} ({instance_id})")
        lines.append(f"- Environment: {env}")

        if env == "prod":
            # Surface what's NOT available so agents don't attempt it
            disabled_caps = _get_disabled_capabilities(env, cfg)
            disabled_mcp = _get_disabled_mcp_servers(env, cfg)

            if disabled_caps:
                lines.append(f"- Capabilities unavailable: {', '.join(disabled_caps)}")
            if disabled_mcp:
                lines.append(f"- MCP servers not running: {', '.join(disabled_mcp)}")

            lines.append(
                "- This is a production environment. Focus on available capabilities: "
                "content creation, social engagement, project management, marketing, "
                "communications, and collaboration."
            )
            return "\n".join(lines).strip()

        # dev / local / staging
        if env in ("dev", "local"):
            lines.append(
                "- This is a development environment. Data may be reset. "
                "Some capabilities are dev-only and won't exist in production."
            )

            if include_capabilities:
                dev_caps = _collect_available_dev_capabilities(cfg)
                if dev_caps:
                    caps_line = ", ".join(dev_caps[:8])
                    lines.append(f"- Dev-only capabilities available: {caps_line}")

            lines.append(
                "- Note: Some capabilities require optional infrastructure "
                "(game servers, Unity Editor, external repos). If a tool is "
                "unavailable, adapt your work to what you can do - documentation, "
                "planning, design, content creation - rather than failing."
            )

        elif env == "staging":
            lines.append(
                "- This is a staging environment. Behavior should mirror "
                "production; avoid relying on dev-only capabilities."
            )

        # Runtime constraint for host-local models. Independent of the
        # environment text above — we only emit when the local-models
        # overlay is actually active for this run, regardless of
        # LABORFORGE_ENV. (Someone could in principle flip the overlay
        # on in staging for cost-controlled QA; the constraint should
        # follow the actual model, not the env label.)
        if _local_models_overlay_active():
            lines.append("")
            lines.append(_LOCAL_RUNTIME_CONSTRAINT)

        return "\n".join(lines).strip()

    except Exception as e:
        logger.warning("Error building instance_context: %s", e)
        return ""
