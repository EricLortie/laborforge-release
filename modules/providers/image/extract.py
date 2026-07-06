"""
Image-response byte extraction.

Engine-agnostic helpers that pull image bytes out of the many shapes
providers return (OpenAI-style `data[].b64_json`/`url`, LiteLLM
`ImageResponse.data`, Gemini image-modal `choices[].message.images`, and
arbitrary nested URL/base64 leaves). Shared by every image backend.

Moved verbatim out of `modules.content.hero_image` so the provider layer no
longer depends on the content layer.
"""

from __future__ import annotations

import base64
import logging
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


def response_shape_summary(obj: Any) -> Dict[str, Any]:
    """Return a compact response shape summary without logging image payloads."""
    try:
        if isinstance(obj, dict):
            return {"type": "dict", "keys": sorted([str(k) for k in obj.keys()])[:50]}
        if hasattr(obj, "model_dump") and callable(getattr(obj, "model_dump")):
            dumped = obj.model_dump()
            if isinstance(dumped, dict):
                return {"type": type(obj).__name__, "keys": sorted([str(k) for k in dumped.keys()])[:50]}
        attrs = [k for k in ("data", "choices", "content", "images", "result") if hasattr(obj, k)]
        return {"type": type(obj).__name__, "attrs": attrs}
    except Exception:
        return {"type": type(obj).__name__}


async def _download_image_url(url: str) -> Optional[bytes]:
    try:
        import aiohttp

        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
                if resp.status != 200:
                    return None
                data = await resp.read()
                return data if data else None
    except Exception:
        logger.warning("Generated image URL download failed", exc_info=True)
        return None


def _extract_data_url_bytes(value: str) -> Optional[bytes]:
    if not isinstance(value, str):
        return None
    v = value.strip()
    if not v.startswith("data:image/") or "base64," not in v:
        return None
    try:
        return base64.b64decode(v.split("base64,", 1)[1])
    except Exception:
        return None


def _maybe_base64_bytes(value: Any) -> Optional[bytes]:
    if value is None:
        return None
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    if not isinstance(value, str):
        return None
    s = value.strip()
    if not s:
        return None
    if s.startswith("data:image/"):
        return _extract_data_url_bytes(s)
    if len(s) < 128:
        return None
    try:
        return base64.b64decode(s)
    except Exception:
        return None


def _iter_leaf_values(obj: Any, *, max_nodes: int = 2000):
    """Walk common dict/list/LiteLLM response objects looking for leaf values."""
    seen_ids = set()
    stack = [([], obj)]
    steps = 0
    while stack and steps < max_nodes:
        steps += 1
        path, cur = stack.pop()
        try:
            oid = id(cur)
            if oid in seen_ids:
                continue
            seen_ids.add(oid)
        except Exception:
            pass

        if isinstance(cur, dict):
            for k, v in cur.items():
                stack.append((path + [str(k)], v))
            continue
        if isinstance(cur, (list, tuple)):
            for i, v in enumerate(cur[:50]):
                stack.append((path + [str(i)], v))
            continue
        if hasattr(cur, "model_dump") and callable(getattr(cur, "model_dump")):
            try:
                stack.append((path + ["model_dump"], cur.model_dump()))
                continue
            except Exception:
                pass

        yield (".".join(path) if path else "", cur)


async def extract_image_bytes_from_response(response_obj: Any) -> Optional[bytes]:
    """
    Extract image bytes from common provider/LiteLLM image response shapes.

    Supports OpenAI-style dicts, LiteLLM ImageResponse objects with `.data`,
    Gemini image-modal `choices[].message.images`, and nested URL/base64 fields.
    """
    if isinstance(response_obj, dict):
        data = response_obj.get("data")
        if isinstance(data, list) and data:
            item = data[0] if isinstance(data[0], dict) else None
            if item:
                b = _maybe_base64_bytes(item.get("b64_json") or item.get("base64") or item.get("image_base64"))
                if b:
                    return b
                url = item.get("url") or item.get("image_url")
                if isinstance(url, str) and url:
                    b = _extract_data_url_bytes(url) or await _download_image_url(url)
                    if b:
                        return b

    if hasattr(response_obj, "data"):
        try:
            data = getattr(response_obj, "data")
            if isinstance(data, list) and data:
                first = data[0]
                b = _maybe_base64_bytes(
                    getattr(first, "b64_json", None)
                    or getattr(first, "base64", None)
                    or getattr(first, "image_base64", None)
                )
                if b:
                    return b
                url = getattr(first, "url", None) or getattr(first, "image_url", None)
                if isinstance(url, str) and url:
                    b = _extract_data_url_bytes(url) or await _download_image_url(url)
                    if b:
                        return b
        except Exception:
            logger.debug("Failed to parse LiteLLM image response data", exc_info=True)

    if hasattr(response_obj, "choices"):
        try:
            choices = getattr(response_obj, "choices")
            if isinstance(choices, list) and choices:
                msg = getattr(choices[0], "message", None)
                images = getattr(msg, "images", None) if msg is not None else None
                if isinstance(images, list) and images:
                    img0 = images[0]
                    if isinstance(img0, dict):
                        image_url = img0.get("image_url")
                        url = image_url.get("url") if isinstance(image_url, dict) else img0.get("url")
                    else:
                        image_url = getattr(img0, "image_url", None)
                        url = getattr(image_url, "url", None) if image_url is not None else getattr(img0, "url", None)
                    if isinstance(url, str) and url:
                        b = _extract_data_url_bytes(url) or await _download_image_url(url)
                        if b:
                            return b
        except Exception:
            logger.debug("Failed to parse Gemini image response choices", exc_info=True)

    candidate_keys = {"b64_json", "base64", "image_base64", "image_data", "image", "url", "image_url"}
    first_url: Optional[str] = None
    for key_path, value in _iter_leaf_values(response_obj):
        leaf_key = key_path.split(".")[-1] if key_path else ""
        if leaf_key not in candidate_keys:
            continue
        b = _maybe_base64_bytes(value)
        if b:
            return b
        if isinstance(value, str) and value:
            if value.startswith("data:image/"):
                b = _extract_data_url_bytes(value)
                if b:
                    return b
            if value.startswith(("http://", "https://")):
                first_url = first_url or value
    if first_url:
        return await _download_image_url(first_url)
    return None
