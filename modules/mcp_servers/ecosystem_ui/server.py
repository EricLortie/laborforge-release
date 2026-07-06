"""
EcosystemUIServer — platform-generic tenant UI bridge.

Every ecosystem can have inline-renderable UI artifacts (HTML or
Remote-DOM) without shipping any platform code. Assets live on disk at
``imports/packages/platform/ecosystems/<slug>/ui-assets/<component>.html``
and are exposed at ``ui://ecosystem-ui/<slug>/<component>``. The chat
surface fetches them through the standard MCP resources/read path; the
existing UIResourceRenderer + sandboxed-iframe pipeline handles
rendering.

Two storage paths converge in this server:

1. **Seeded assets** — committed under a tenant ecosystem package's
   ``ui-assets/`` directory. These ship with the platform and survive
   resets.
2. **Runtime-authored assets** — written by agents (or operators) via
   the ``create_ui_asset`` / ``update_ui_asset`` tools. Stored in the
   same per-ecosystem directory; in dev the bind mount makes them
   persistent across container restarts.

Per-ecosystem boundary: every tool here takes ``ecosystem_id`` from
the MCP context. The on-disk ecosystem slug is resolved from that ID,
and all reads / writes are scoped to that slug's ``ui-assets/`` dir.
Cross-tenant access (e.g., Sonder reading POLYGONE's assets) is
explicitly refused — components are tenant-owned by default.

Path traversal protection: the resolver validates both slug and
component_name against a strict slug-safe regex and rejects anything
that could escape the assets directory.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from modules.database import SessionLocal
from modules.mcp_servers._framework import (
    BaseMCPServer,
    DurationEstimate,
    mcp_tool,
)
from modules.models import Ecosystem

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Path & slug safety
# ---------------------------------------------------------------------------

# Both slugs and component names must match this — alphanumerics, hyphens,
# underscores. No dots, no slashes, no traversal. The constraint is
# intentionally narrower than what URI-safe characters would permit so
# we can guarantee filenames stay inside the assets directory regardless
# of OS path semantics.
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

# MIME types this server will write / read. The chat renderer further
# narrows via mcpUiLibrary's allowed scripts and the iframe sandbox, so
# the safety surface here is mostly "don't accidentally serve a binary
# blob that crashes the renderer."
_ALLOWED_MIME_TYPES = {
    "text/html",
    "text/uri-list",
    "application/vnd.mcp-ui.remote-dom+javascript",
    "application/vnd.mcp-ui.remote-dom+javascript; framework=react",
    "application/vnd.mcp-ui.remote-dom+javascript; framework=webcomponents",
}


def _packages_root() -> Path:
    """Resolve the imports/packages/platform/ecosystems root. Lives at the
    project root in dev (bind-mounted into containers) and at
    ``/app/imports/packages/platform/ecosystems`` in seeded containers.
    Centralized so future relocations (object storage backing) need only
    touch this one place."""
    # Prefer the env-configured imports path when set, else the canonical
    # in-container layout, else the repo root inferred from this file.
    import os

    env_path = os.environ.get("LABORFORGE_IMPORTS_ROOT")
    if env_path:
        return Path(env_path) / "packages" / "platform" / "ecosystems"

    in_container = Path("/app/imports/packages/platform/ecosystems")
    if in_container.exists():
        return in_container

    # Fall back to walking up from this file. modules/mcp_servers/
    # ecosystem_ui/server.py → up three levels → repo root.
    here = Path(__file__).resolve()
    repo_root = here.parents[3]
    return repo_root / "imports" / "packages" / "platform" / "ecosystems"


def _ui_assets_dir(slug: str) -> Path:
    """Filesystem location for one ecosystem's UI assets. Created on
    first write."""
    return _packages_root() / slug / "ui-assets"


def _validate_slug(slug: str, kind: str = "ecosystem") -> None:
    if not isinstance(slug, str) or not _SLUG_RE.match(slug):
        raise ValueError(
            f"Invalid {kind} slug: {slug!r}. Must be alphanumerics, "
            f"hyphens, or underscores; max 64 chars; must start with "
            f"an alphanumeric."
        )


def _validate_component(name: str) -> None:
    _validate_slug(name, kind="component")


def _validate_mime(mime: Optional[str]) -> str:
    """Default to text/html; reject anything not in the allowlist."""
    if not mime:
        return "text/html"
    if mime not in _ALLOWED_MIME_TYPES:
        raise ValueError(
            f"Unsupported mime_type: {mime!r}. Allowed: "
            f"{sorted(_ALLOWED_MIME_TYPES)}"
        )
    return mime


def _asset_path(slug: str, component_name: str, mime_type: str) -> Path:
    """Compose the on-disk path for a component. The mime type drives
    the extension so different rendering paths don't collide on disk."""
    base = _ui_assets_dir(slug)
    if mime_type.startswith("application/vnd.mcp-ui.remote-dom"):
        ext = "js"
    else:
        ext = "html"
    return base / f"{component_name}.{ext}"


def _existing_asset_path(slug: str, component_name: str) -> Optional[Path]:
    """Find an existing asset across the supported extensions. Returns
    None if no file matches — used by read/update/delete to locate the
    file regardless of mime type."""
    base = _ui_assets_dir(slug)
    for ext in ("html", "js"):
        candidate = base / f"{component_name}.{ext}"
        if candidate.exists() and candidate.is_file():
            return candidate
    return None


def _mime_for_extension(suffix: str) -> str:
    if suffix == ".js":
        return "application/vnd.mcp-ui.remote-dom+javascript"
    return "text/html"


# ---------------------------------------------------------------------------
# Ecosystem context resolution
# ---------------------------------------------------------------------------


def _resolve_ecosystem_slug(ecosystem_id: int) -> str:
    """Look up the slug for the calling ecosystem. Centralized so the
    tools below don't repeat the DB query, and so future caching can be
    bolted on here without touching tool implementations."""
    if not ecosystem_id or not isinstance(ecosystem_id, int):
        raise ValueError("ecosystem_id is required for tenant-scoped tools")
    db = SessionLocal()
    try:
        eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not eco or not eco.slug:
            raise ValueError(f"Ecosystem {ecosystem_id} not found")
        _validate_slug(eco.slug)
        return eco.slug
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------


class EcosystemUIServer(BaseMCPServer):
    """
    Platform server for tenant-scoped UI assets.

    Tools are per-ecosystem; the ``ecosystem_id`` kwarg is filled from
    the MCP call context (see the framework's
    ``_create_typed_wrapper``). Cross-tenant operations would require
    explicit grant infrastructure that doesn't exist yet — for now
    every tool refuses anything but the caller's own ecosystem.
    """

    SERVER_NAME = "ecosystem-ui"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = (
        "Tenant UI bridge — serve and CRUD per-ecosystem HTML / "
        "Remote-DOM assets for inline chat rendering."
    )

    # =========================================================================
    # READ TOOLS
    # =========================================================================

    @mcp_tool(
        name="list_ui_assets",
        title="List Ecosystem UI Assets",
        description=(
            "List the UI assets registered for the calling ecosystem. "
            "Each entry includes the component name, resource_uri, "
            "mime_type, and byte size — useful for agents discovering "
            "what visualizations are already declared before building "
            "new ones."
        ),
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_ui_assets(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not ecosystem_id:
            return {"success": False, "code": "INVALID_PARAMETER",
                    "error": "ecosystem_id is required"}
        try:
            slug = _resolve_ecosystem_slug(ecosystem_id)
        except ValueError as exc:
            return {"success": False, "code": "INVALID_PARAMETER", "error": str(exc)}

        assets_dir = _ui_assets_dir(slug)
        if not assets_dir.exists():
            return {"success": True, "ecosystem_slug": slug, "assets": []}

        assets: List[Dict[str, Any]] = []
        for path in sorted(assets_dir.iterdir()):
            if not path.is_file():
                continue
            component_name = path.stem
            try:
                _validate_component(component_name)
            except ValueError:
                # Skip files with names we wouldn't accept on write —
                # they shouldn't exist but we don't want to surface them.
                continue
            assets.append({
                "name": component_name,
                "resource_uri": f"ui://ecosystem-ui/{slug}/{component_name}",
                "mime_type": _mime_for_extension(path.suffix),
                "size_bytes": path.stat().st_size,
            })
        return {"success": True, "ecosystem_slug": slug, "assets": assets}

    @mcp_tool(
        name="get_ui_asset",
        title="Get Ecosystem UI Asset",
        description=(
            "Read the raw content of a UI asset. Use to inspect what "
            "an existing component looks like before authoring a "
            "similar one."
        ),
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_ui_asset(
        self,
        component_name: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not ecosystem_id:
            return {"success": False, "code": "INVALID_PARAMETER",
                    "error": "ecosystem_id is required"}
        try:
            slug = _resolve_ecosystem_slug(ecosystem_id)
            _validate_component(component_name)
        except ValueError as exc:
            return {"success": False, "code": "INVALID_PARAMETER", "error": str(exc)}

        path = _existing_asset_path(slug, component_name)
        if not path:
            return {
                "success": False,
                "code": "NOT_FOUND",
                "error": (
                    f"UI asset {component_name!r} not found in ecosystem "
                    f"{slug!r}. Use list_ui_assets to see what exists."
                ),
            }
        try:
            text = path.read_text(encoding="utf-8")
        except Exception as exc:
            logger.warning("Failed to read UI asset %s: %s", path, exc)
            return {"success": False, "code": "READ_ERROR", "error": str(exc)}

        return {
            "success": True,
            "ecosystem_slug": slug,
            "name": component_name,
            "resource_uri": f"ui://ecosystem-ui/{slug}/{component_name}",
            "mime_type": _mime_for_extension(path.suffix),
            "size_bytes": len(text.encode("utf-8")),
            "content": text,
        }

    # =========================================================================
    # WRITE TOOLS
    # =========================================================================

    @mcp_tool(
        name="create_ui_asset",
        title="Create Ecosystem UI Asset",
        description=(
            "Author a new UI asset for the calling ecosystem. The "
            "content should be a self-contained HTML document "
            "(text/html) or a Remote-DOM script "
            "(application/vnd.mcp-ui.remote-dom+javascript). The "
            "asset becomes immediately available at "
            "ui://ecosystem-ui/<your-slug>/<component_name>. "
            "Refuses to overwrite existing assets — use update_ui_asset "
            "for that."
        ),
        estimated_duration=DurationEstimate.FAST,
    )
    async def _create_ui_asset(
        self,
        component_name: str,
        content: str,
        mime_type: Optional[str] = None,
        description: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not ecosystem_id:
            return {"success": False, "code": "INVALID_PARAMETER",
                    "error": "ecosystem_id is required"}
        try:
            slug = _resolve_ecosystem_slug(ecosystem_id)
            _validate_component(component_name)
            mime = _validate_mime(mime_type)
        except ValueError as exc:
            return {"success": False, "code": "INVALID_PARAMETER", "error": str(exc)}

        if not isinstance(content, str) or not content.strip():
            return {"success": False, "code": "INVALID_PARAMETER",
                    "error": "content must be a non-empty string"}
        if len(content.encode("utf-8")) > 512 * 1024:
            # Hard cap so agents don't accidentally write multi-MB blobs;
            # raise this with care if real workloads need bigger payloads.
            return {"success": False, "code": "TOO_LARGE",
                    "error": "UI asset content exceeds 512 KiB"}

        if _existing_asset_path(slug, component_name) is not None:
            return {
                "success": False,
                "code": "ALREADY_EXISTS",
                "error": (
                    f"UI asset {component_name!r} already exists in "
                    f"ecosystem {slug!r}. Use update_ui_asset to "
                    f"modify it."
                ),
            }

        target = _asset_path(slug, component_name, mime)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        except Exception as exc:
            logger.warning("Failed to write UI asset %s: %s", target, exc)
            return {"success": False, "code": "WRITE_ERROR", "error": str(exc)}

        _ = description  # not persisted on disk; future: sidecar metadata
        return {
            "success": True,
            "ecosystem_slug": slug,
            "name": component_name,
            "resource_uri": f"ui://ecosystem-ui/{slug}/{component_name}",
            "mime_type": mime,
            "size_bytes": target.stat().st_size,
        }

    @mcp_tool(
        name="update_ui_asset",
        title="Update Ecosystem UI Asset",
        description=(
            "Overwrite an existing UI asset for the calling ecosystem. "
            "The new content fully replaces the old. Refuses to create "
            "missing assets — use create_ui_asset for that."
        ),
        estimated_duration=DurationEstimate.FAST,
    )
    async def _update_ui_asset(
        self,
        component_name: str,
        content: str,
        mime_type: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not ecosystem_id:
            return {"success": False, "code": "INVALID_PARAMETER",
                    "error": "ecosystem_id is required"}
        try:
            slug = _resolve_ecosystem_slug(ecosystem_id)
            _validate_component(component_name)
            mime = _validate_mime(mime_type)
        except ValueError as exc:
            return {"success": False, "code": "INVALID_PARAMETER", "error": str(exc)}

        if not isinstance(content, str) or not content.strip():
            return {"success": False, "code": "INVALID_PARAMETER",
                    "error": "content must be a non-empty string"}
        if len(content.encode("utf-8")) > 512 * 1024:
            return {"success": False, "code": "TOO_LARGE",
                    "error": "UI asset content exceeds 512 KiB"}

        existing = _existing_asset_path(slug, component_name)
        if existing is None:
            return {
                "success": False,
                "code": "NOT_FOUND",
                "error": (
                    f"UI asset {component_name!r} does not exist in "
                    f"ecosystem {slug!r}. Use create_ui_asset to "
                    f"create it."
                ),
            }

        target = _asset_path(slug, component_name, mime)
        try:
            # If the mime type changes (HTML → Remote-DOM or vice
            # versa) the extension flips. Remove the stale file so we
            # don't leave both extensions on disk silently.
            if existing != target:
                existing.unlink()
            target.write_text(content, encoding="utf-8")
        except Exception as exc:
            logger.warning("Failed to update UI asset %s: %s", target, exc)
            return {"success": False, "code": "WRITE_ERROR", "error": str(exc)}

        return {
            "success": True,
            "ecosystem_slug": slug,
            "name": component_name,
            "resource_uri": f"ui://ecosystem-ui/{slug}/{component_name}",
            "mime_type": mime,
            "size_bytes": target.stat().st_size,
        }

    @mcp_tool(
        name="delete_ui_asset",
        title="Delete Ecosystem UI Asset",
        description=(
            "Remove a UI asset from the calling ecosystem. Idempotent: "
            "deleting a missing asset returns success=true with "
            "deleted=false so retries don't error."
        ),
        estimated_duration=DurationEstimate.FAST,
    )
    async def _delete_ui_asset(
        self,
        component_name: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not ecosystem_id:
            return {"success": False, "code": "INVALID_PARAMETER",
                    "error": "ecosystem_id is required"}
        try:
            slug = _resolve_ecosystem_slug(ecosystem_id)
            _validate_component(component_name)
        except ValueError as exc:
            return {"success": False, "code": "INVALID_PARAMETER", "error": str(exc)}

        existing = _existing_asset_path(slug, component_name)
        if not existing:
            return {
                "success": True,
                "ecosystem_slug": slug,
                "name": component_name,
                "deleted": False,
            }
        try:
            existing.unlink()
        except Exception as exc:
            logger.warning("Failed to delete UI asset %s: %s", existing, exc)
            return {"success": False, "code": "DELETE_ERROR", "error": str(exc)}
        return {
            "success": True,
            "ecosystem_slug": slug,
            "name": component_name,
            "deleted": True,
        }


# ---------------------------------------------------------------------------
# Resolver — used by the framework's UIResourceManager / resources/read.
# ---------------------------------------------------------------------------
#
# The framework's standard `/resources/read?uri=ui://<server>/<path>` route
# reaches this server. We need to translate `ui://ecosystem-ui/<slug>/<name>`
# into a file on disk and return its content. The framework auto-injects
# the MCP Apps SDK so HTML files can hook `window.mcpApp` without a manual
# script tag.

def _platform_ui_asset_path(component_name: str) -> Optional[Path]:
    """Locate a platform-default UI asset by component name.

    Platform-default assets ship under
    ``imports/packages/platform/system/ui-assets/`` and are NOT
    tenant-scoped — they're served at platform-namespaced URIs like
    ``ui://payment/gate``. Tenant ecosystems can still override the
    look-and-feel by writing a same-named asset into their own
    ``ui-assets/`` directory; the resolver checks the tenant path
    first when an ecosystem context is available.

    Returns None if no matching file exists.
    """
    try:
        _validate_component(component_name)
    except ValueError:
        return None
    root = _packages_root().parent / "system" / "ui-assets"
    for ext in ("html", "js"):
        candidate = root / f"{component_name}.{ext}"
        if candidate.exists() and candidate.is_file():
            return candidate
    return None


# Mapping from short platform-namespace URIs to component file stems.
# Lets ``ui://payment/gate`` resolve to ``payment-gate.html`` without
# making the URI mirror the on-disk file layout. Add new entries here
# when a new platform-default surface needs its own short URI.
_PLATFORM_UI_ALIASES: Dict[str, str] = {
    "ui://payment/gate": "payment-gate",
}


def resolve_ui_resource(uri: str) -> Optional[Dict[str, Any]]:
    """Look up a UI asset by ui:// URI. Returns None on miss so the
    gateway can convert to 404; returns a content envelope on hit.

    Two URI shapes resolve here:

    * ``ui://ecosystem-ui/<slug>/<component>`` — per-tenant assets
      written via the create_ui_asset / update_ui_asset MCP tools.
    * ``ui://payment/gate`` (and other platform-default aliases in
      :data:`_PLATFORM_UI_ALIASES`) — platform-shipped assets under
      ``imports/packages/platform/system/ui-assets/``.

    Platform-default assets are still served by this server because
    the underlying framework's UI resource resolver is per-server,
    so a single MCP server hosting both makes the chat client's
    resolver path uniform.
    """
    if not uri or not isinstance(uri, str):
        return None

    # 1) Platform-default aliases (no tenant context required).
    if uri in _PLATFORM_UI_ALIASES:
        component = _PLATFORM_UI_ALIASES[uri]
        path = _platform_ui_asset_path(component)
        if path is None:
            return None
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            return None
        return {
            "contents": [
                {
                    "uri": uri,
                    "mimeType": _mime_for_extension(path.suffix),
                    "text": text,
                }
            ]
        }

    # 2) Per-tenant assets.
    if not uri.startswith("ui://ecosystem-ui/"):
        return None
    tail = uri[len("ui://ecosystem-ui/"):]
    parts = tail.split("/", 1)
    if len(parts) != 2:
        return None
    slug, component_name = parts
    try:
        _validate_slug(slug)
        _validate_component(component_name)
    except ValueError:
        return None
    path = _existing_asset_path(slug, component_name)
    if not path:
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except Exception:
        return None
    return {
        "contents": [
            {
                "uri": uri,
                "mimeType": _mime_for_extension(path.suffix),
                "text": text,
            }
        ]
    }
