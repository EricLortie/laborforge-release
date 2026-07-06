"""
RFC 8785 JSON Canonicalization Scheme (JCS).

Produces the canonical byte serialization that the `eddsa-jcs-2022` Data
Integrity cryptosuite signs over. Implemented here (no `jcs` library ships in
the container) for the subset of JSON we actually sign: objects, arrays,
strings, integers, booleans, null.

Floats are deliberately REJECTED. RFC 8785's number rule (ECMAScript
Number-to-String) is the one genuinely tricky part of JCS, and none of our
signed payloads (counts, slugs, DIDs, ISO timestamps, hex digests) contain
floats — so failing closed on a float is safer than risking a non-canonical
serialization that would break signature interop.

Refs: https://www.rfc-editor.org/rfc/rfc8785
"""

from __future__ import annotations

from typing import Any

# Short escapes mandated by JSON/ECMAScript for these control characters.
_SHORT_ESCAPES = {
    0x08: "\\b",
    0x09: "\\t",
    0x0A: "\\n",
    0x0C: "\\f",
    0x0D: "\\r",
}


def _serialize_string(s: str) -> str:
    out = ['"']
    for ch in s:
        o = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif o in _SHORT_ESCAPES:
            out.append(_SHORT_ESCAPES[o])
        elif o < 0x20:
            out.append("\\u%04x" % o)
        else:
            # All other characters (incl. non-ASCII) are emitted literally;
            # the final UTF-8 encode handles them.
            out.append(ch)
    out.append('"')
    return "".join(out)


def _serialize(value: Any) -> str:
    # bool must be checked before int (bool is a subclass of int).
    if value is True:
        return "true"
    if value is False:
        return "false"
    if value is None:
        return "null"
    if isinstance(value, str):
        return _serialize_string(value)
    if isinstance(value, float):
        raise ValueError(
            "JCS: floats are not supported in signed payloads "
            f"(got {value!r}); use integers or strings"
        )
    if isinstance(value, int):
        return str(value)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(_serialize(v) for v in value) + "]"
    if isinstance(value, dict):
        # RFC 8785: object members sorted by key, ordered by UTF-16 code units.
        items = sorted(value.items(), key=lambda kv: _utf16_sort_key(kv[0]))
        return "{" + ",".join(
            _serialize_string(k) + ":" + _serialize(v) for k, v in items
        ) + "}"
    raise ValueError(f"JCS: unsupported type {type(value).__name__}")


def _utf16_sort_key(key: Any) -> bytes:
    if not isinstance(key, str):
        raise ValueError(f"JCS: object keys must be strings (got {type(key).__name__})")
    # Sorting by big-endian UTF-16 code units matches RFC 8785's ordering
    # (and equals code-point order for the Basic Multilingual Plane).
    return key.encode("utf-16-be")


def canonicalize(value: Any) -> bytes:
    """Return the RFC 8785 canonical UTF-8 byte serialization of ``value``."""
    return _serialize(value).encode("utf-8")
