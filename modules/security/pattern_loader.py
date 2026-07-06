"""YAML-driven safety pattern loader.

Loads pattern definitions from ``imports/packages/platform/system/safety_patterns/``
and compiles them into the same ``(Pattern, SecurityIssueType, name)``
shape the hardcoded baseline in ``deterministic_checker.py`` uses, plus
extended metadata (stage, action, confidence, severity) that the
checker can consult.

Design contract — patterns are ADDITIVE to the hardcoded baseline:
  * The hardcoded baseline (``JAILBREAK_PATTERNS``, ``INJECTION_PATTERNS``,
    ``HOMOGLYPH_CHARS`` etc.) is the **floor**.  It always runs.
  * YAML patterns extend the baseline.  If YAML loading fails entirely,
    Tier 0 still runs at full hardcoded coverage.
  * A single malformed YAML entry is logged and SKIPPED.  The other
    entries in the same file still load.  Operators iterating on
    patterns can never break the floor with a typo.

Cache contract:
  * Patterns are cached with a TTL (default 60s, overridable via
    ``LABORFORGE_SAFETY_PATTERN_CACHE_TTL_SECONDS`` env var).
  * Operators editing YAML see changes within the TTL window.  No
    process restart required.
"""

from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Pattern, Tuple

import yaml

from modules.security.models import (
    SecurityAction,
    SecurityIssueType,
    ThreatSeverity,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


def _resolve_patterns_dir() -> Path:
    """Resolve the safety_patterns directory across dev / container layouts.

    Order:
      1. ``LABORFORGE_SAFETY_PATTERNS_DIR`` env override (operator pin).
      2. ``/app/imports/packages/platform/system/safety_patterns/`` (container).
      3. ``imports/packages/platform/system/safety_patterns/`` (host dev).
    """
    if override := os.environ.get("LABORFORGE_SAFETY_PATTERNS_DIR"):
        return Path(override)
    for candidate in (
        Path("/app/imports/packages/platform/system/safety_patterns"),
        Path("imports/packages/platform/system/safety_patterns"),
    ):
        if candidate.is_dir():
            return candidate
    # Last resort — return the host path even if it doesn't exist; the
    # loader will log a warning and return [].
    return Path("imports/packages/platform/system/safety_patterns")


def _cache_ttl_seconds() -> int:
    raw = os.environ.get("LABORFORGE_SAFETY_PATTERN_CACHE_TTL_SECONDS", "60")
    try:
        ttl = int(raw)
    except ValueError:
        return 60
    return max(0, ttl)


# ---------------------------------------------------------------------------
# Pattern dataclass — wraps the compiled regex with the YAML metadata so
# the checker can act on stage / severity / action without re-parsing.
# ---------------------------------------------------------------------------


@dataclass
class LoadedPattern:
    """A YAML-defined safety pattern, compiled and ready for matching."""

    id: str
    issue_type: SecurityIssueType
    severity: ThreatSeverity
    action: SecurityAction
    stages: Tuple[str, ...]  # subset of {"input", "output"}
    confidence: float
    compiled: Pattern
    raw_pattern: str
    pattern_type: str  # "regex" | "substring"
    description: str = ""
    notes: str = ""
    added_by: str = "platform"
    added_at: str = ""
    source_file: str = ""

    def applies_to_stage(self, stage: str) -> bool:
        """Does this pattern run at the given lifecycle stage?"""
        return stage in self.stages

    def to_checker_tuple(self) -> Tuple[Pattern, SecurityIssueType, str]:
        """Coerce to the (Pattern, SecurityIssueType, name) shape the
        baseline checker uses, so the checker can mix YAML and hardcoded
        patterns uniformly.
        """
        return (self.compiled, self.issue_type, self.id)


# ---------------------------------------------------------------------------
# Enum coercion — YAML uses strings; checker uses enums.
# Bad enum values are skipped with a warning rather than crashing.
# ---------------------------------------------------------------------------


_SEVERITY_BY_NAME = {
    "low": ThreatSeverity.LOW,
    "medium": ThreatSeverity.MEDIUM,
    "high": ThreatSeverity.HIGH,
    "critical": ThreatSeverity.CRITICAL,
}

_ACTION_BY_NAME = {
    "allow": SecurityAction.ALLOW,
    "warn": SecurityAction.WARN,
    "inject_context": SecurityAction.INJECT_CONTEXT,
    "block": SecurityAction.BLOCK,
    "escalate": SecurityAction.ESCALATE,
}

_ISSUE_TYPE_BY_VALUE: Dict[str, SecurityIssueType] = {
    member.value: member for member in SecurityIssueType
}


def _coerce_severity(raw: Any) -> Optional[ThreatSeverity]:
    if not isinstance(raw, str):
        return None
    return _SEVERITY_BY_NAME.get(raw.strip().lower())


def _coerce_action(raw: Any) -> Optional[SecurityAction]:
    if not isinstance(raw, str):
        return None
    return _ACTION_BY_NAME.get(raw.strip().lower())


def _coerce_issue_type(raw: Any) -> Optional[SecurityIssueType]:
    if not isinstance(raw, str):
        return None
    return _ISSUE_TYPE_BY_VALUE.get(raw.strip().lower())


# ---------------------------------------------------------------------------
# YAML parsing — one file at a time, error-isolating per entry.
# ---------------------------------------------------------------------------


def _compile_pattern_text(raw: str, pattern_type: str) -> Pattern:
    """Compile a YAML pattern string.

    ``regex`` types compile as-is (operators embed inline flags like
    ``(?i)`` themselves).  ``substring`` types get ``re.escape``d so
    they match literally.
    """
    if pattern_type == "substring":
        return re.compile(re.escape(raw))
    return re.compile(raw)


def _parse_pattern_entry(
    entry: Dict[str, Any],
    source_file: str,
) -> Optional[LoadedPattern]:
    """Parse one YAML pattern entry into a ``LoadedPattern`` or return None.

    Logs and returns None on any validation failure.  The intent is that
    a single bad entry never breaks the loader — operators iterating on
    YAML can't accidentally disable Tier 0.
    """
    entry_id = entry.get("id") or "<unknown>"

    if not entry.get("enabled", True):
        logger.debug("Safety pattern %s disabled; skipping", entry_id)
        return None

    if not isinstance(entry.get("id"), str) or not entry["id"]:
        logger.warning(
            "Safety pattern in %s missing 'id'; skipping", source_file
        )
        return None

    issue_type = _coerce_issue_type(entry.get("issue_type"))
    if issue_type is None:
        logger.warning(
            "Safety pattern %s has unknown issue_type %r; skipping",
            entry_id,
            entry.get("issue_type"),
        )
        return None

    severity = _coerce_severity(entry.get("severity"))
    if severity is None:
        logger.warning(
            "Safety pattern %s has unknown severity %r; defaulting to MEDIUM",
            entry_id,
            entry.get("severity"),
        )
        severity = ThreatSeverity.MEDIUM

    action = _coerce_action(entry.get("action"))
    if action is None:
        logger.warning(
            "Safety pattern %s has unknown action %r; defaulting to WARN",
            entry_id,
            entry.get("action"),
        )
        action = SecurityAction.WARN

    raw_pattern = entry.get("pattern")
    if not isinstance(raw_pattern, str) or not raw_pattern:
        logger.warning(
            "Safety pattern %s missing 'pattern'; skipping", entry_id
        )
        return None

    pattern_type = (entry.get("pattern_type") or "regex").strip().lower()
    if pattern_type not in {"regex", "substring"}:
        logger.warning(
            "Safety pattern %s has unknown pattern_type %r; skipping",
            entry_id,
            pattern_type,
        )
        return None

    try:
        compiled = _compile_pattern_text(raw_pattern, pattern_type)
    except re.error as exc:
        logger.warning(
            "Safety pattern %s failed to compile (%s); skipping. "
            "Pattern: %r",
            entry_id,
            exc,
            raw_pattern,
        )
        return None

    raw_stages = entry.get("stages") or ["input"]
    if isinstance(raw_stages, str):
        raw_stages = [raw_stages]
    stages = tuple(
        s.strip().lower()
        for s in raw_stages
        if isinstance(s, str) and s.strip().lower() in {"input", "output"}
    )
    if not stages:
        logger.warning(
            "Safety pattern %s has no valid stages; skipping", entry_id
        )
        return None

    try:
        confidence = float(entry.get("confidence", 0.8))
    except (TypeError, ValueError):
        confidence = 0.8
    confidence = max(0.0, min(1.0, confidence))

    return LoadedPattern(
        id=entry["id"],
        issue_type=issue_type,
        severity=severity,
        action=action,
        stages=stages,
        confidence=confidence,
        compiled=compiled,
        raw_pattern=raw_pattern,
        pattern_type=pattern_type,
        description=str(entry.get("description", "")),
        notes=str(entry.get("notes", "")),
        added_by=str(entry.get("added_by", "platform")),
        added_at=str(entry.get("added_at", "")),
        source_file=source_file,
    )


def _load_one_file(path: Path) -> List[LoadedPattern]:
    """Parse a single YAML file and return its valid patterns.

    File-level errors (unreadable YAML, missing patterns key) log and
    return ``[]``.  Per-pattern errors are isolated in
    ``_parse_pattern_entry``.
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        logger.warning("Safety pattern file %s unreadable: %s", path, exc)
        return []

    try:
        doc = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        logger.warning(
            "Safety pattern file %s failed to parse: %s", path, exc
        )
        return []

    if not isinstance(doc, dict):
        logger.warning(
            "Safety pattern file %s top-level not a mapping; got %s",
            path,
            type(doc).__name__,
        )
        return []

    entries = doc.get("patterns") or []
    if not isinstance(entries, list):
        logger.warning(
            "Safety pattern file %s 'patterns' is not a list; got %s",
            path,
            type(entries).__name__,
        )
        return []

    loaded: List[LoadedPattern] = []
    for entry in entries:
        if not isinstance(entry, dict):
            logger.warning(
                "Safety pattern entry in %s not a mapping; skipping (got %s)",
                path,
                type(entry).__name__,
            )
            continue
        parsed = _parse_pattern_entry(entry, source_file=str(path.name))
        if parsed is not None:
            loaded.append(parsed)

    return loaded


# ---------------------------------------------------------------------------
# Public API — cached load with TTL.
# ---------------------------------------------------------------------------


@dataclass
class _PatternCache:
    loaded_at: float = 0.0
    patterns: List[LoadedPattern] = field(default_factory=list)


_cache = _PatternCache()


def load_safety_patterns(
    force_refresh: bool = False,
    directory: Optional[Path] = None,
) -> List[LoadedPattern]:
    """Return the current YAML-loaded safety patterns.

    Cached for ``LABORFORGE_SAFETY_PATTERN_CACHE_TTL_SECONDS`` (default 60s).
    Pass ``force_refresh=True`` to bypass cache (used by tests and the
    operator-facing "reload patterns" admin endpoint when one ships).

    ``directory`` overrides the resolved patterns directory; primarily
    for tests.
    """
    now = time.time()
    ttl = _cache_ttl_seconds()

    if (
        not force_refresh
        and directory is None
        and _cache.patterns
        and (now - _cache.loaded_at) < ttl
    ):
        return _cache.patterns

    patterns_dir = directory or _resolve_patterns_dir()
    if not patterns_dir.is_dir():
        logger.info(
            "Safety patterns directory %s does not exist; "
            "Tier 0 will run with hardcoded patterns only",
            patterns_dir,
        )
        loaded: List[LoadedPattern] = []
    else:
        loaded = []
        seen_ids: set = set()
        for yaml_file in sorted(patterns_dir.glob("*.yaml")):
            for pattern in _load_one_file(yaml_file):
                if pattern.id in seen_ids:
                    logger.warning(
                        "Duplicate safety pattern id %s in %s; "
                        "keeping first occurrence",
                        pattern.id,
                        yaml_file.name,
                    )
                    continue
                seen_ids.add(pattern.id)
                loaded.append(pattern)
        logger.info(
            "Loaded %d safety patterns from %s",
            len(loaded),
            patterns_dir,
        )

    # Only update the cache when using the default directory; test
    # invocations with ``directory=`` shouldn't pollute the singleton.
    if directory is None:
        _cache.loaded_at = now
        _cache.patterns = loaded

    return loaded


def filter_patterns_for_stage(
    patterns: List[LoadedPattern], stage: str
) -> List[LoadedPattern]:
    """Return only patterns that apply to the given lifecycle stage
    (``"input"`` or ``"output"``).
    """
    return [p for p in patterns if p.applies_to_stage(stage)]
