"""
YAML loader for ``ProviderKindConfig``.

A kind YAML lives at ``imports/packages/platform/system/provider_kinds/
{kind}.yaml`` and is loaded by ``load_kind(kind_slug)``. Python class
references (model_cls, schemas, handlers, lifecycle hooks) are written
as dotted import paths; the loader resolves each via ``importlib`` at
load time.

Errors fast and loud if a referenced symbol is missing — that way a
kind config never silently degrades into "no router mounted."

Two entry points:

- ``load_kind(slug)`` → ``ProviderKindConfig``
- ``load_all_kinds()`` → ``dict[str, ProviderKindConfig]``

A future PR will add ``register_all_with_app(app)`` that mounts every
loaded kind under ``/api`` using ``app.include_router``. For now the
loader is a pure read; callers wire the routers themselves.
"""

from __future__ import annotations

import importlib
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List

import yaml

from modules.api._provider_kinds.kind_config import (
    AdminPolicy,
    CoWriteDescriptor,
    CredentialShape,
    CredentialShapeKind,
    ExtraEndpoint,
    IntegrationSelfDescriptor,
    ProviderKindConfig,
    SensitiveFieldPolicy,
)

logger = logging.getLogger(__name__)


# Resolution order for finding kind YAML files. The first directory
# that contains ``{slug}.yaml`` wins. The platform-imports directory is
# the canonical home; the test fixtures directory is for unit tests.
_KIND_YAML_SEARCH_DIRS: List[Path] = [
    Path("/app/imports/packages/platform/system/provider_kinds"),
    Path("imports/packages/platform/system/provider_kinds"),
]


# ──────────────────────────────────────────────────────────────────────
# Public API
# ──────────────────────────────────────────────────────────────────────


@lru_cache(maxsize=None)
def load_kind(slug: str) -> ProviderKindConfig:
    """Load one kind config by slug.

    Raises ``FileNotFoundError`` if the YAML can't be located.
    Raises ``KeyError`` if a required field is missing.
    Raises ``ImportError`` if a referenced Python object can't be
    resolved.
    """
    path = _find_yaml(slug)
    if path is None:
        raise FileNotFoundError(
            f"No kind YAML found for slug={slug!r}; searched {[str(p) for p in _KIND_YAML_SEARCH_DIRS]}"
        )
    return _build_from_yaml(path)


def load_all_kinds() -> Dict[str, ProviderKindConfig]:
    """Load every kind YAML found across the search dirs.

    Same-slug collisions resolve to the first hit (matching ``load_kind``
    ordering). Returns ``{slug: ProviderKindConfig}``.
    """
    out: Dict[str, ProviderKindConfig] = {}
    for d in _KIND_YAML_SEARCH_DIRS:
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.yaml")):
            slug = f.stem
            if slug in out:
                continue
            try:
                out[slug] = _build_from_yaml(f)
            except Exception:  # noqa: BLE001
                logger.exception("Failed to load kind YAML at %s", f)
    return out


def reset_cache() -> None:
    """Drop the ``load_kind`` LRU cache. Useful for tests."""
    load_kind.cache_clear()


def prepend_search_dir(path: Path | str) -> None:
    """Add a directory to the front of the kind YAML search order.

    Used by tests (and by the path-graft conftest for the worktree
    pilot) to stage YAML files outside the canonical
    ``imports/packages/platform/system/provider_kinds`` location
    without writing into the production tree.
    """
    p = Path(path)
    if p in _KIND_YAML_SEARCH_DIRS:
        _KIND_YAML_SEARCH_DIRS.remove(p)
    _KIND_YAML_SEARCH_DIRS.insert(0, p)
    reset_cache()


# ──────────────────────────────────────────────────────────────────────
# Internal
# ──────────────────────────────────────────────────────────────────────


def _find_yaml(slug: str) -> Path | None:
    for d in _KIND_YAML_SEARCH_DIRS:
        candidate = d / f"{slug}.yaml"
        if candidate.is_file():
            return candidate
    return None


def _resolve_dotted(path: str) -> Any:
    """Resolve a dotted Python path to the referenced object.

    Accepts ``"package.module.attr"`` and walks through
    ``importlib.import_module`` + ``getattr``. Raises ``ImportError``
    if any step fails.
    """
    if not path or "." not in path:
        raise ImportError(f"Not a valid dotted path: {path!r}")
    module_path, _, attr = path.rpartition(".")
    module = importlib.import_module(module_path)
    try:
        return getattr(module, attr)
    except AttributeError as exc:
        raise ImportError(
            f"Module {module_path!r} has no attribute {attr!r}"
        ) from exc


def _build_from_yaml(path: Path) -> ProviderKindConfig:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Kind YAML at {path} must be a mapping at the top level")

    # Required identity fields.
    kind = raw["kind"]
    display_name = raw["display_name"]
    description = raw.get("description", "")
    route_prefix = raw["route_prefix"]
    tag = raw.get("tag", kind.replace("-", "_"))

    # Required persistence + schema (all dotted paths).
    model_cls = _resolve_dotted(raw["model_cls"])
    read_schema_cls = _resolve_dotted(raw["read_schema_cls"])
    create_schema_cls = _resolve_dotted(raw["create_schema_cls"])
    update_schema_cls = _resolve_dotted(raw["update_schema_cls"])

    # Optional binding persistence.
    binding_model_cls = (
        _resolve_dotted(raw["binding_model_cls"])
        if "binding_model_cls" in raw
        else None
    )
    binding_provider_fk_attr = raw.get("binding_provider_fk_attr")
    binding_override_fk_attr = raw.get("binding_override_fk_attr")

    # Policy.
    admin_policy = AdminPolicy(raw.get("admin_policy", "lax_membership"))
    sf_raw = raw.get("sensitive_fields", {}) or {}
    sensitive_fields = SensitiveFieldPolicy(
        allowlist=frozenset(sf_raw.get("allowlist", []) or []),
        suffix_match=tuple(sf_raw.get("suffix_match", []) or []),
        substring_match=tuple(sf_raw.get("substring_match", []) or []),
    )

    # Capabilities.
    supports_oauth = bool(raw.get("supports_oauth", False))
    supports_watch = bool(raw.get("supports_watch", False))
    supports_test_connection = bool(raw.get("supports_test_connection", False))
    declared_capabilities = tuple(raw.get("declared_capabilities", []) or [])
    promote_successor_on_default_delete = bool(
        raw.get("promote_successor_on_default_delete", True)
    )

    # Lifecycle hooks (each optional, each a dotted path).
    def _maybe(key: str):
        return _resolve_dotted(raw[key]) if key in raw and raw[key] else None

    # Extra endpoints.
    extras_raw = raw.get("extra_endpoints", []) or []
    extras: List[ExtraEndpoint] = []
    for e in extras_raw:
        extras.append(
            ExtraEndpoint(
                method=e["method"],
                path=e["path"],
                handler=_resolve_dotted(e["handler"]),
                response_model=(
                    _resolve_dotted(e["response_model"])
                    if e.get("response_model")
                    else None
                ),
                summary=e.get("summary"),
                status_code=e.get("status_code"),
            )
        )

    # integration_self descriptor (Phase 1 — optional)
    integration_self = _build_integration_self(raw.get("integration_self"))

    return ProviderKindConfig(
        kind=kind,
        display_name=display_name,
        description=description,
        route_prefix=route_prefix,
        tag=tag,
        model_cls=model_cls,
        read_schema_cls=read_schema_cls,
        create_schema_cls=create_schema_cls,
        update_schema_cls=update_schema_cls,
        binding_model_cls=binding_model_cls,
        binding_provider_fk_attr=binding_provider_fk_attr,
        binding_override_fk_attr=binding_override_fk_attr,
        admin_policy=admin_policy,
        sensitive_fields=sensitive_fields,
        supports_oauth=supports_oauth,
        supports_watch=supports_watch,
        supports_test_connection=supports_test_connection,
        declared_capabilities=declared_capabilities,
        promote_successor_on_default_delete=promote_successor_on_default_delete,
        on_list=_maybe("on_list"),
        pre_create=_maybe("pre_create"),
        on_create=_maybe("on_create"),
        pre_update=_maybe("pre_update"),
        on_update=_maybe("on_update"),
        on_delete=_maybe("on_delete"),
        on_oauth_disconnect=_maybe("on_oauth_disconnect"),
        extra_serializer=_maybe("extra_serializer"),
        oauth_status_resolver=_maybe("oauth_status_resolver"),
        extra_endpoints=tuple(extras),
        integration_self=integration_self,
    )


def _build_integration_self(
    raw: Any,
) -> IntegrationSelfDescriptor | None:
    """Parse the optional ``integration_self`` YAML block into an
    ``IntegrationSelfDescriptor``.

    Returns ``None`` if the block is absent — that's the safe default;
    ``integration_self.propose_install`` will refuse to act on the kind.

    Raises ``ValueError`` (with the kind YAML field name in the message)
    if any field is malformed — fail-loud so a typo doesn't silently
    leave a kind un-installable.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError(
            f"integration_self block must be a mapping; got {type(raw).__name__}"
        )

    agent_install_safe = bool(raw.get("agent_install_safe", False))

    cred_shapes_raw = raw.get("credential_shapes")
    if cred_shapes_raw is None:
        cred_shapes_raw = []
    if not isinstance(cred_shapes_raw, list):
        raise ValueError(
            f"integration_self.credential_shapes must be a list; got "
            f"{type(cred_shapes_raw).__name__}"
        )
    credential_shapes: list[CredentialShape] = []
    for i, item in enumerate(cred_shapes_raw):
        if not isinstance(item, dict):
            raise ValueError(
                f"integration_self.credential_shapes[{i}] must be a mapping"
            )
        kind_str = item.get("kind")
        if not kind_str:
            raise ValueError(
                f"integration_self.credential_shapes[{i}].kind is required"
            )
        try:
            kind_enum = CredentialShapeKind(kind_str)
        except ValueError as exc:
            valid = ", ".join(m.value for m in CredentialShapeKind)
            raise ValueError(
                f"integration_self.credential_shapes[{i}].kind={kind_str!r} is not a "
                f"known CredentialShapeKind; valid: {valid}"
            ) from exc
        slot = item.get("slot")
        if not slot:
            raise ValueError(
                f"integration_self.credential_shapes[{i}].slot is required"
            )
        credential_shapes.append(
            CredentialShape(
                kind=kind_enum,
                slot=str(slot),
                required=bool(item.get("required", True)),
                pattern=item.get("pattern"),
                description=item.get("description"),
            )
        )

    co_writes_raw = raw.get("co_writes")
    if co_writes_raw is None:
        co_writes_raw = []
    if not isinstance(co_writes_raw, list):
        raise ValueError(
            f"integration_self.co_writes must be a list; got "
            f"{type(co_writes_raw).__name__}"
        )
    co_writes: list[CoWriteDescriptor] = []
    for i, item in enumerate(co_writes_raw):
        if not isinstance(item, dict):
            raise ValueError(
                f"integration_self.co_writes[{i}] must be a mapping"
            )
        name = item.get("name")
        model_cls_path = item.get("model_cls_path") or item.get("model_cls")
        if not name or not model_cls_path:
            raise ValueError(
                f"integration_self.co_writes[{i}] requires name and "
                f"model_cls_path"
            )
        dedup_by_raw = item.get("dedup_by") or []
        if not isinstance(dedup_by_raw, list):
            raise ValueError(
                f"integration_self.co_writes[{i}].dedup_by must be a list"
            )
        co_writes.append(
            CoWriteDescriptor(
                name=str(name),
                model_cls_path=str(model_cls_path),
                dedup_by=tuple(str(x) for x in dedup_by_raw),
                link_field_on_primary=item.get("link_field_on_primary"),
            )
        )

    install_ceremony_raw = raw.get("install_ceremony")
    if install_ceremony_raw is None:
        install_ceremony_raw = []
    if not isinstance(install_ceremony_raw, list):
        raise ValueError(
            f"integration_self.install_ceremony must be a list; got "
            f"{type(install_ceremony_raw).__name__}"
        )
    install_ceremony = tuple(str(s) for s in install_ceremony_raw)

    oauth_config_key = raw.get("oauth_config_key")
    if oauth_config_key is not None and not isinstance(oauth_config_key, str):
        raise ValueError(
            f"integration_self.oauth_config_key must be a string; got "
            f"{type(oauth_config_key).__name__}"
        )

    return IntegrationSelfDescriptor(
        agent_install_safe=agent_install_safe,
        credential_shapes=tuple(credential_shapes),
        oauth_config_key=oauth_config_key,
        co_writes=tuple(co_writes),
        install_ceremony=install_ceremony,
    )
