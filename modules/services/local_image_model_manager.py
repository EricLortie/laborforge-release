"""
Local image model manager — served discovery (installed + installable).

The platform/UI/agent-read counterpart to the CLI `lf image models list`. It is a
MANAGEMENT-PLANE READ surface and is deliberately OUT-OF-BAND from the inference
path: plain HTTP to the engine's management endpoints, never the provider client,
circuit breaker, cost metering, or degradation system. It is gated to LOCAL image
providers and SOFT (returns empty + a reason) when no local engine is configured
or reachable — so in prod / cloud-image deployments it's a graceful no-op and
can't "sound alarms in the wrong circumstances".

See docs/architecture/LOCAL_IMAGE_MODEL_MANAGER.md.
"""

from __future__ import annotations

import json
import logging
import urllib.request
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Providers whose models live behind a local OpenAI-compatible image engine.
LOCAL_IMAGE_PROVIDERS = {"openai_compatible", "localai"}

# Name heuristic for image-generation models in the engine gallery (which mixes
# text/audio/image). Conservative — diffusion families only.
_IMAGE_NAME_MARKERS = (
    "stable-diffusion", "stablediffusion", "sd-", "sd_", "sd3", "sdxl",
    "diffus", "flux", "dreamshaper", "qwen-image", "z-image",
)


def _is_image_model(name: str) -> bool:
    n = (name or "").lower()
    return any(m in n for m in _IMAGE_NAME_MARKERS)


def _size_class(name: str) -> str:
    """Coarse VRAM/size hint so a picker can show 'fits my box'. Heuristic by
    family; quantized (ggml/qN) variants run lighter."""
    n = (name or "").lower()
    quant = any(q in n for q in ("ggml", "q4", "q8", "-q5", "gguf"))
    if "flux" in n:
        return "~6-12 GB quantized" if quant else "~12-24 GB (GPU)"
    if "sd3" in n or "sd-3" in n or "stable-diffusion-3" in n:
        return "~6-10 GB"
    if "sdxl" in n:
        return "~8 GB"
    if "sd-1.5" in n or "sd1.5" in n or "dreamshaper" in n:
        return "~2-4 GB (CPU-friendly)"
    return "quantized (lower)" if quant else "unknown"


class LocalImageModelManager:
    """Read-only, gated, out-of-band discovery of local image models."""

    def __init__(self, db: Any = None, ecosystem_id: int = 1):
        self.db = db
        self.ecosystem_id = ecosystem_id

    def discover(self) -> Dict[str, Any]:
        """Return {applicable, engine_reachable, endpoint, installed, installable}.

        Never raises. `applicable=False` when image generation isn't served by a
        local engine for this ecosystem (e.g. cloud image) — the manager simply
        doesn't apply, which is not an error.
        """
        endpoint = self._resolve_local_endpoint()
        if not endpoint:
            return {
                "applicable": False,
                "engine_reachable": False,
                "reason": "image_generation is not served by a local engine for this ecosystem",
                "endpoint": None,
                "installed": [],
                "installable": [],
            }
        if not self._reachable(endpoint):
            return {
                "applicable": True,
                "engine_reachable": False,
                "endpoint": endpoint,
                "installed": [],
                "installable": [],
            }
        installed = self._installed(endpoint)
        installed_ids = {m["id"] for m in installed}
        installable = [m for m in self._installable(endpoint) if m["id"] not in installed_ids]
        return {
            "applicable": True,
            "engine_reachable": True,
            "endpoint": endpoint,
            "installed": installed,
            "installable": installable,
        }

    def _resolve_local_endpoint(self) -> Optional[str]:
        """Engine base URL IFF image_generation resolves to a LOCAL provider."""
        try:
            from modules.providers.unified_model_resolver import (
                ModelResolutionScope,
                UnifiedModelResolver,
            )

            spec = UnifiedModelResolver().resolve_model(
                ModelResolutionScope(ecosystem_id=self.ecosystem_id, capability="image_generation")
            )
            provider_key = (getattr(spec, "provider_key", None) or "").lower()
            if provider_key not in LOCAL_IMAGE_PROVIDERS:
                return None
            overrides = getattr(spec, "overrides", None) or {}
            endpoint = overrides.get("api_base") or overrides.get("base_url") or overrides.get("endpoint")
            if endpoint:
                return str(endpoint).rstrip("/")
        except Exception:
            logger.debug("local image endpoint resolution failed", exc_info=True)
            return None
        try:
            from modules import local_models_overlay

            return local_models_overlay.get_image_endpoint().rstrip("/")
        except Exception:
            return None

    def install(self, name: str) -> Dict[str, Any]:
        """Trigger a gallery pull of `name` on the local engine (= the CLI's
        `lf image models install`). Returns {accepted, job_id?, reason?} and
        returns immediately — the download runs in the engine; callers poll
        `discover()` until the model appears installed. Soft + gated: never
        raises, no-ops when no local engine is configured/reachable.
        """
        if not name:
            return {"accepted": False, "reason": "model name required"}
        endpoint = self._resolve_local_endpoint()
        if not endpoint:
            return {"accepted": False, "reason": "image_generation is not served by a local engine for this ecosystem"}
        if not self._reachable(endpoint):
            return {"accepted": False, "reason": "local image engine not reachable"}
        try:
            payload = json.dumps({"id": name}).encode("utf-8")
            req = urllib.request.Request(
                endpoint + "/models/apply",
                data=payload,
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
                data = json.loads(resp.read() or b"null") or {}
            job_id = data.get("uuid")
            if not job_id:
                return {"accepted": False, "reason": "engine rejected install (is the name a valid gallery id?)"}
            return {"accepted": True, "job_id": job_id}
        except Exception:
            logger.debug("image model install request failed", exc_info=True)
            return {"accepted": False, "reason": "install request failed"}

    def _get_json(self, url: str, timeout: float = 8.0) -> Any:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            return json.loads(resp.read() or b"null")

    def _reachable(self, endpoint: str) -> bool:
        try:
            with urllib.request.urlopen(endpoint + "/readyz", timeout=4):  # noqa: S310
                return True
        except Exception:
            return False

    def _installed(self, endpoint: str) -> List[Dict[str, Any]]:
        try:
            data = self._get_json(endpoint + "/v1/models") or {}
            out = [
                {"id": m["id"], "installed": True, "size_class": _size_class(m["id"])}
                for m in (data.get("data") or [])
                if isinstance(m, dict) and m.get("id")
            ]
            return sorted(out, key=lambda x: x["id"])
        except Exception:
            logger.debug("installed image models query failed", exc_info=True)
            return []

    def _installable(self, endpoint: str) -> List[Dict[str, Any]]:
        try:
            gallery = self._get_json(endpoint + "/models/available") or []
            out = []
            for g in gallery:
                if not isinstance(g, dict):
                    continue
                name = g.get("name")
                if name and _is_image_model(name):
                    out.append({
                        "id": name,
                        "installed": False,
                        "size_class": _size_class(name),
                        "description": g.get("description"),
                    })
            return sorted(out, key=lambda x: x["id"])
        except Exception:
            logger.debug("installable image models query failed", exc_info=True)
            return []
