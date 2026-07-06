"""
Hotkey Bindings API

Configurable keyboard-shortcut bindings with a four-layer cascade:

    1. Platform defaults      — the minimal fail-closed floor in this module
    2. Admin ecosystem (id=1) — canonical seeded set; cascades to all tenants
    3. Tenant ecosystem       — Ecosystem.settings["hotkeys"] override
    4. User (platform-wide)   — User.hotkey_overrides JSONB (applied client-side)

Layers 1-3 resolve here, mirroring resource_management's cascading config
(validate-on-read, returning a validated Pydantic config + source + inheritance
flag). The user layer (4) is carried alongside the cascade result so the frontend
can compute the effective set; it is persisted via the user-profile endpoint.

See docs/architecture/HOTKEY_BINDINGS.md for the full design.
"""

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import Ecosystem, User
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.api.auth import current_active_user
from modules.api.dependencies import get_current_ecosystem_id
from modules.api.access import (
    require_ecosystem_membership,
    require_ecosystem_admin_or_superuser,
)
from modules.log_handlers_utils import performance_logger

router = APIRouter(prefix="/hotkeys", tags=["hotkeys"])
logger = logging.getLogger(__name__)


# =============================================================================
# Key-combo normalization
# =============================================================================

# Canonical modifier order so equivalent combos compare equal regardless of how
# they were authored. `mod` is platform-neutral (⌘ on macOS, Ctrl elsewhere) and
# is resolved at dispatch time on the frontend — we keep it as-is here.
_MODIFIER_ORDER = ["mod", "ctrl", "alt", "shift", "meta"]
_MODIFIERS = set(_MODIFIER_ORDER)


def normalize_keys(combo: str) -> str:
    """
    Normalize a key-combo string to the canonical grammar:
    lowercased, '+'-joined, modifiers first in canonical order, single key last.

    e.g. "Shift+Mod+K" -> "mod+shift+k", "Ctrl + S" -> "ctrl+s".
    """
    if not combo or not isinstance(combo, str):
        return ""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    modifiers = [p for p in parts if p in _MODIFIERS]
    keys = [p for p in parts if p not in _MODIFIERS]
    ordered_mods = sorted(modifiers, key=lambda m: _MODIFIER_ORDER.index(m))
    return "+".join(ordered_mods + keys)


# =============================================================================
# Pydantic Models
# =============================================================================

class HotkeyBinding(BaseModel):
    """
    A single input binding mapping an action to one or more device triggers.

    Despite the legacy name, a binding is device-agnostic: it may carry a
    keyboard combo (`keys`), a gamepad trigger (`gamepad`), or both — one action,
    multiple input devices, no parallel binding schema per device. `trigger`
    distinguishes a discrete press from a press-and-hold (push-to-talk).
    """
    action: str = Field(description="Action id; must exist in the frontend Action Registry")
    keys: Optional[str] = Field(default=None, description="Normalized key combo, e.g. 'mod+k'")
    gamepad: Optional[str] = Field(
        default=None,
        description="Gamepad trigger token, e.g. 'button:a', 'button:lb', 'axis:lstick' (Phase 2 driver)",
    )
    trigger: str = Field(default="press", description="'press' (discrete) or 'hold' (press-and-hold)")
    scope: str = Field(default="global", description="'global' or a page-id for page-scoped bindings")
    enabled: bool = Field(default=True)

    @field_validator("keys")
    @classmethod
    def _normalize(cls, v: Optional[str]) -> Optional[str]:
        return normalize_keys(v) if v else v

    @field_validator("gamepad")
    @classmethod
    def _normalize_gamepad(cls, v: Optional[str]) -> Optional[str]:
        return v.strip().lower() if isinstance(v, str) and v.strip() else None

    @field_validator("trigger")
    @classmethod
    def _validate_trigger(cls, v: str) -> str:
        return v if v in ("press", "hold") else "press"

    @model_validator(mode="after")
    def _require_a_trigger(self) -> "HotkeyBinding":
        if not self.keys and not self.gamepad:
            raise ValueError("a binding must define at least one of `keys` or `gamepad`")
        return self


class HotkeyBindingsConfig(BaseModel):
    """Full hotkey bindings configuration for one cascade layer."""
    enabled: bool = Field(default=True, description="Master enable for hotkey dispatch")
    bindings: List[HotkeyBinding] = Field(
        default_factory=list,
        description="Bindings; merged by `action` id across cascade layers",
    )


class HotkeyConfigResponse(BaseModel):
    """Response model for the resolved hotkey config."""
    config: HotkeyBindingsConfig
    source: str = Field(description="Where the ecosystem config resolved from: 'ecosystem', 'admin', or 'defaults'")
    ecosystem_id: int
    is_inherited: bool = Field(description="True if using inherited config from the admin ecosystem")
    user_overrides: List[HotkeyBinding] = Field(
        default_factory=list,
        description="The caller's personal bindings (layer 4), applied on top client-side",
    )


# =============================================================================
# Defaults (layer 1 — minimal fail-closed floor only)
# =============================================================================
#
# The authoritative default binding set is seeded into the admin ecosystem
# (imports/packages/platform/ecosystems/admin/ecosystem.yaml -> settings.hotkeys)
# and cascades to every tenant. This hardcoded floor exists only so the system
# is usable if the seed is absent — it is intentionally minimal.

DEFAULT_HOTKEY_BINDINGS_CONFIG = HotkeyBindingsConfig(
    enabled=True,
    bindings=[
        HotkeyBinding(action="open-search", keys="mod+k", scope="global"),
    ],
)


# =============================================================================
# Cascade resolver
# =============================================================================

def _merge_bindings(base: List[HotkeyBinding], override: List[HotkeyBinding]) -> List[HotkeyBinding]:
    """
    Merge two binding lists by `action` id. An override replaces the binding for
    a given action; bindings present only in `base` are inherited unchanged.
    """
    merged: Dict[str, HotkeyBinding] = {b.action: b for b in base}
    for b in override:
        merged[b.action] = b
    return list(merged.values())


def _coerce_config(raw: Any, ecosystem_id: int, layer: str) -> HotkeyBindingsConfig | None:
    """Validate a raw settings dict into a HotkeyBindingsConfig, or None if invalid."""
    if not raw:
        return None
    try:
        return HotkeyBindingsConfig(**raw)
    except Exception as e:  # noqa: BLE001 - fail soft, fall through the cascade
        logger.warning(f"Invalid hotkeys config in {layer} for ecosystem {ecosystem_id}: {e}")
        return None


def get_hotkeys_config(ecosystem_id: int, db: Session) -> tuple[HotkeyBindingsConfig, str, bool]:
    """
    Resolve hotkey bindings with cascading fallback (layers 1-3).

    Returns: (config, source, is_inherited)
      - source: 'ecosystem', 'admin', or 'defaults'
      - is_inherited: True if the resolved config came from the admin ecosystem

    Bindings are deep-merged by `action` id over the platform-default floor so a
    tenant/admin override that lists only some actions still inherits the rest.
    """
    base = DEFAULT_HOTKEY_BINDINGS_CONFIG

    # 1. Tenant ecosystem-specific config
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if ecosystem and ecosystem.settings:
        eco_cfg = _coerce_config(ecosystem.settings.get("hotkeys"), ecosystem_id, "ecosystem")
        if eco_cfg:
            merged = HotkeyBindingsConfig(
                enabled=eco_cfg.enabled,
                bindings=_merge_bindings(base.bindings, eco_cfg.bindings),
            )
            return merged, "ecosystem", False

    # 2. Admin ecosystem (cascade)
    if ecosystem_id != ADMIN_ECOSYSTEM_ID:
        admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        if admin_ecosystem and admin_ecosystem.settings:
            admin_cfg = _coerce_config(admin_ecosystem.settings.get("hotkeys"), ecosystem_id, "admin")
            if admin_cfg:
                merged = HotkeyBindingsConfig(
                    enabled=admin_cfg.enabled,
                    bindings=_merge_bindings(base.bindings, admin_cfg.bindings),
                )
                return merged, "admin", True

    # 3. Hardcoded platform-default floor
    return base, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID


def _parse_user_overrides(raw: Any) -> List[HotkeyBinding]:
    """Coerce a user's stored hotkey_overrides JSONB into validated bindings."""
    if not raw:
        return []
    # Stored shape mirrors HotkeyBindingsConfig.bindings (a list of bindings).
    items = raw.get("bindings") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return []
    out: List[HotkeyBinding] = []
    for item in items:
        try:
            out.append(HotkeyBinding(**item))
        except Exception as e:  # noqa: BLE001 - skip a bad personal override, keep the rest
            logger.warning(f"Skipping invalid user hotkey override {item!r}: {e}")
    return out


# =============================================================================
# Endpoints
# =============================================================================

@router.get("/config", response_model=HotkeyConfigResponse)
@performance_logger("get_hotkeys_config")
async def get_config(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Resolve hotkey bindings for the current ecosystem.

    Returns the cascaded ecosystem config (defaults -> admin -> tenant) plus the
    caller's personal overrides (layer 4) so the frontend can compute the
    effective binding set client-side.
    """
    require_ecosystem_membership(db, user, ecosystem_id)

    config, source, is_inherited = get_hotkeys_config(ecosystem_id, db)
    return HotkeyConfigResponse(
        config=config,
        source=source,
        ecosystem_id=ecosystem_id,
        is_inherited=is_inherited,
        user_overrides=_parse_user_overrides(getattr(user, "hotkey_overrides", None)),
    )


@router.put("/config", response_model=HotkeyConfigResponse)
@performance_logger("update_hotkeys_config")
async def update_config(
    config_update: HotkeyBindingsConfig,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Set the TENANT-level hotkey bindings (layer 3) for the current ecosystem.

    Writes Ecosystem.settings["hotkeys"]. Only superusers or ecosystem admins
    may update it. Personal (user-level) overrides are written via the
    user-profile endpoint, not here.
    """
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ecosystem {ecosystem_id} not found",
        )

    if ecosystem.settings is None:
        ecosystem.settings = {}
    ecosystem.settings["hotkeys"] = config_update.model_dump()
    # JSONB in-place mutation needs an explicit flag for SQLAlchemy to persist it.
    from sqlalchemy.orm.attributes import flag_modified
    flag_modified(ecosystem, "settings")

    db.commit()
    db.refresh(ecosystem)
    logger.info(f"Updated hotkey bindings for ecosystem {ecosystem_id}")

    return HotkeyConfigResponse(
        config=config_update,
        source="ecosystem",
        ecosystem_id=ecosystem_id,
        is_inherited=False,
        user_overrides=_parse_user_overrides(getattr(user, "hotkey_overrides", None)),
    )
