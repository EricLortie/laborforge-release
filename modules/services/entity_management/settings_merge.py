"""
Settings merge utilities for entity management.

Provides deep merge functionality and settings whitelists for
ecosystem/agent configuration updates.
"""

from typing import Any, Dict, List


def deep_merge_dicts(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """
    Deep merge two dictionaries. Override values take precedence.

    Used for ecosystem inheritance to merge parent settings with child overrides,
    and for incremental settings updates.

    Args:
        base: The base dictionary to merge into
        override: The dictionary with override values

    Returns:
        A new dictionary with merged values

    Example:
        >>> base = {"a": 1, "nested": {"x": 1, "y": 2}}
        >>> override = {"b": 2, "nested": {"y": 3, "z": 4}}
        >>> deep_merge_dicts(base, override)
        {"a": 1, "b": 2, "nested": {"x": 1, "y": 3, "z": 4}}
    """
    result = base.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = deep_merge_dicts(result[key], value)
        else:
            result[key] = value
    return result


# Comprehensive list of ecosystem settings keys that should be synced from YAML.
# Using an explicit list (not dynamic keys) for security audit purposes.
# These are platform configuration settings, not secrets.
SETTINGS_TO_SYNC: List[str] = [
    # Core platform settings
    "circuit_breaker_exempt",       # Provider circuit breaker bypass
    "content_publicly_searchable",  # System content accessibility
    "public_transparency",          # Public-surface opt-ins (cost metrics, audience analytics).
                                    # Without this, a tenant YAML's
                                    # settings.public_transparency is silently
                                    # dropped on seed and the opt-in never applies.
    "platform_ecosystems",          # Ecosystem role mapping
    "admin_only",                   # Admin-only flag
    "landing",                      # Page-as-data landing composition
                                    # (ecosystems.settings["landing"]; see
                                    # docs/architecture/DYNAMIC_PAGES.md). Without
                                    # this entry the per-ecosystem landing seeded
                                    # in ecosystem.yaml is silently dropped and
                                    # the apex falls back to the frontend code
                                    # default. Served by /api/public/platform/landing.
    "active_landing_ecosystem",     # Apex landing pointer (admin only): the
                                    # platform-ecosystem slug whose landing serves
                                    # laborforge.io. Default brand. Operator-editable.
    "view_mode",                    # What an ecosystem's in-app view page serves:
                                    # "standard" (GameTheme tabs) or "landing" (its
                                    # own settings.landing composition). Default
                                    # standard. Served by
                                    # /api/public/ecosystems/{slug}/landing.

    # Session and conversation settings
    "session_config",               # Session lifecycle configuration
    "public_chat",                  # Public/anonymous chat settings
    "agents",                       # Agent behavior settings (context reset, etc.)
    "presence",                     # Human/agent online status indicators

    # Voice and provider settings
    "voice_mode",                   # Voice architecture configuration
    "provider_configs",             # Provider-specific connection configs
    "provider_isolation",           # Data-plane/surface routing policy
    "osprey",                       # Osprey policy rail defaults and risk mapping

    # Processing and scheduling settings
    "activity_control",             # Activity kill switch
    "processing",                   # On-demand processing configuration
    "summarization",                # Conversation summarization cadence
    "memory",                       # Memory extraction settings
    "assistant_orientation",        # Opt-in to the assistant "coming online"
                                    # orientation ritual (PR #863). Read by
                                    # ecosystem_assistant_orientation_task_seeder
                                    # via Ecosystem.settings. Same gotcha as
                                    # `avatar`/`images` below — without this
                                    # entry the tenant YAML's
                                    # `settings.assistant_orientation` is
                                    # silently dropped on seed and the
                                    # orientation task is never created.

    # Content and RAG settings
    "ontology",                     # Knowledge graph configuration
    "knowledge_vault",              # Obsidian-style vault import configuration
    "rag_capabilities",             # Advanced RAG features
    "chunking_config",              # Document chunking settings
    "vector",                       # Vector search settings
    "content_views",                # Content view styling

    # Federation and reporting
    "federation",                   # Federation privacy configuration
    "reports",                      # Report generation settings
    "seo_generation",               # SEO metadata generation

    # Validation and caching
    "response_validation",          # Agent response validation
    "http_cache",                   # HTTP cache configuration
    "feature_flags",                # Feature toggle flags

    # Branding and styling
    "brand_palette",                # Brand color tokens
    "theme",                        # Game theme configuration (preset, colors, effects)
    "theming",                      # Ecosystem theming feature toggle and policy
    "style_guide",                  # AI image generation style
    "model_capability_visibility",  # Model capability UI controls
    "avatar",                       # Tenant default avatar family / visualizer / palette
                                    # (consumed by YAMLSeeder._generate_agent_avatar via
                                    # CascadingConfigManager.get_setting("avatar.default_*").
                                    # Without this entry the per-tenant avatar identity
                                    # block in ecosystem.yaml is silently dropped on seed
                                    # and every agent falls back to the weighted-random
                                    # default — defeating PR #498's portfolio variety.)
    "images",                       # Per-tenant image variant config (size presets, output
                                    # format, sync/async split). Consumed by
                                    # ImageVariantProcessor and `serve_image` via
                                    # cascading-config lookups under `images.*`. Lets a
                                    # tenant register custom named sizes (POLYGONE
                                    # `card_banner: 600x200`), tune quality per size,
                                    # or switch to AVIF output. Same gotcha as
                                    # `avatar` — without this entry, the tenant YAML's
                                    # `settings.images.*` block is silently dropped.

    # Resource management
    "resource_management",          # Action points and quotas
    "rate_limits",                  # Rate limiting configuration

    # Interaction / UI
    "hotkeys",                      # Configurable keyboard-shortcut bindings.
                                    # Cascades admin -> tenant via
                                    # CascadingConfigManager-style resolution in
                                    # modules/api/hotkeys.py:get_hotkeys_config.
                                    # Without this entry the per-ecosystem
                                    # settings.hotkeys block authored in
                                    # ecosystem.yaml is silently dropped on seed
                                    # and the platform-default floor is used.
                                    # See docs/architecture/HOTKEY_BINDINGS.md.

    # VM provisioning (platform ecosystems only)
    "vm_provisioning",              # VM provisioning quotas and permissions

    # Instincts / gutcheck — per-ecosystem overrides of the curated instinct
    # panel (see docs/architecture/INSTINCT_GUTCHECK.md). Bundled defaults ship
    # in imports/packages/platform/system/gutcheck_profiles.yaml; these let a
    # tenant override profiles/knobs. Without these entries the per-ecosystem
    # blocks authored in ecosystem.yaml are silently dropped on seed and the
    # bundled defaults always win.
    "gutcheck_profiles",            # Named instinct sets {name: [slug, ...]} (merged per-key)
    "gutcheck_default_profile",     # Profile used when a gutcheck names neither profile nor instincts
    "gutcheck_max_instincts",       # Per-call cap (int; null = no cap)
    "gutcheck_cache_ttl_seconds",   # Result-cache TTL (int; <=0 disables caching)
]


# Top-level YAML keys that map to settings (not under `settings:` in YAML)
# These are convenience shortcuts in ecosystem YAML that map to settings["key"]
TOP_LEVEL_TO_SETTINGS: Dict[str, str] = {
    "voice_config": "voice_config",
    "session_config": "session_config",
}


def merge_settings_from_yaml(
    existing_settings: Dict[str, Any],
    yaml_settings: Dict[str, Any],
    settings_whitelist: List[str] = None,
) -> tuple[Dict[str, Any], List[str]]:
    """
    Merge YAML settings into existing settings using whitelist.

    Args:
        existing_settings: Current settings dictionary
        yaml_settings: Settings from YAML to merge
        settings_whitelist: List of setting keys to sync (defaults to SETTINGS_TO_SYNC)

    Returns:
        Tuple of (merged_settings, list_of_updated_keys)
    """
    whitelist = settings_whitelist or SETTINGS_TO_SYNC
    result = existing_settings.copy() if existing_settings else {}
    updated_keys = []

    for key in whitelist:
        if key in yaml_settings:
            yaml_value = yaml_settings[key]
            existing_value = result.get(key)

            # Deep merge for dicts, direct assignment for other types
            if isinstance(yaml_value, dict) and isinstance(existing_value, dict):
                result[key] = deep_merge_dicts(existing_value, yaml_value)
            else:
                result[key] = yaml_value

            updated_keys.append(key)

    return result, updated_keys


def apply_settings_patch(
    existing_settings: Dict[str, Any],
    patch: Dict[str, Any],
    deep: bool = True,
) -> Dict[str, Any]:
    """
    Apply a settings patch to existing settings.

    Args:
        existing_settings: Current settings dictionary
        patch: Patch to apply
        deep: If True, use deep merge; if False, shallow merge

    Returns:
        Updated settings dictionary
    """
    if not patch:
        return existing_settings.copy() if existing_settings else {}

    if deep:
        return deep_merge_dicts(existing_settings or {}, patch)
    else:
        result = (existing_settings or {}).copy()
        result.update(patch)
        return result


def merge_list_fields(
    existing: List[Any],
    incoming: List[Any],
    mode: str = "replace",
) -> List[Any]:
    """
    Merge list fields (tools, capabilities) based on mode.

    Args:
        existing: Existing list values
        incoming: New list values
        mode: "replace", "append", or "remove"

    Returns:
        Merged list
    """
    existing = existing or []
    incoming = incoming or []

    if mode == "replace":
        return incoming
    elif mode == "append":
        # Maintain order, avoid duplicates
        combined = list(existing)
        for item in incoming:
            if item not in combined:
                combined.append(item)
        return combined
    elif mode == "remove":
        return [item for item in existing if item not in incoming]
    else:
        raise ValueError(f"Unknown merge mode: {mode}")
