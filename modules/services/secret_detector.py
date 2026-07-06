"""Secret-leak detection — pure function over text.

Scans arbitrary text (a message body, a log line, a memory chunk) and
returns spans where a known sensitive shape was matched. Pure, fast,
testable in isolation — the scheduled scanner and the on-demand MCP
tool both call into this with the same contract.

Design constraints:

- **Pure function.** No DB, no I/O, no global state. ``scan_text(text)``
  → ``List[DetectedSecret]``. Same input, same output, every time.
- **High-precision shapes only in phase 1.** The detection set is
  things that look like real credentials with very few false-positive
  shapes in normal agent-platform text: prefixed API keys, JWT
  three-part tokens, URL-embedded credentials, the 16-char Gmail
  app-password layout *when it sits next to a password cue*, and the
  explicit ``password: <value>`` / ``api_key=<value>`` line shape.
  Lower-precision entropy heuristics are deliberately out of scope;
  for the structure-less Gmail shape, nearby context (not entropy) is
  the discriminant that keeps prose from false-firing.
- **Span-based output.** Every match carries its byte offsets in the
  source so the scrubber can replace exactly the matched range
  without re-running the regex. Lets the scrubber be deterministic
  even if the detector's heuristics change later.
- **Confidence per shape.** ``confidence`` is a 0..1 hint for the
  scrubber's auto-vs-confirm policy. ``known_prefix`` shapes (sk-,
  ya29., etc.) get 0.99; structural shapes (JWT) get 0.95;
  contextual line-shapes (``password: foo``) get 0.7. Operators can
  threshold on this in policy code.
- **Preview, never value.** ``DetectedSecret`` carries
  ``preview`` (``first4…last4``), not the raw secret. Anything that
  surfaces detections to humans (notifications, MCP responses,
  logs) reads the preview field, never the source text directly.

The shapes are deliberately ordered: more-specific matchers first so
a Gmail app-password sitting inside a ``password: <pw>`` line gets
flagged as the app-password shape, not the generic line shape.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional


# ---------------------------------------------------------------------------
# Output type
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DetectedSecret:
    """One detection on a piece of source text.

    ``start`` / ``end`` are byte offsets into the original string;
    ``text[start:end]`` returns the matched secret. The scrubber uses
    these to replace the matched range with a ``secrets_ref`` token.

    ``shape`` is one of the stable identifiers in ``KNOWN_SHAPES``.
    Adding a new detector pattern means adding a new shape ID here;
    never repurpose an existing one (downstream notifications +
    alert rows persist the shape string and operators read it).

    ``confidence`` is 0..1; see module docstring for thresholds.

    ``preview`` is ``first4…last4`` for values ≥ 9 chars, ``"****"``
    for shorter values. Suitable for inclusion in notifications and
    log lines.
    """

    start: int
    end: int
    shape: str
    confidence: float
    preview: str
    # Optional context — what surrounding text or field hint flagged
    # this. Useful for explaining low-confidence hits to operators.
    note: Optional[str] = None


# ---------------------------------------------------------------------------
# Shape registry — stable identifiers persisted on SecretLeakAlert rows
# ---------------------------------------------------------------------------

KNOWN_SHAPES = frozenset({
    "gmail_app_password",
    "sk_prefix_api_key",
    "openai_key",
    "anthropic_key",
    "openrouter_key",
    "slack_bot_token",
    "slack_user_token",
    "google_oauth_access_token",
    "jwt",
    "url_embedded_credentials",
    "contextual_password_line",
    "contextual_api_key_line",
    "private_key_pem",
})


# Detector version — bumped when patterns change. Persisted on
# SecretLeakAlert rows so operators can tell which scanner generation
# produced a given alert.
DETECTOR_VERSION = "1.1.0"


# ---------------------------------------------------------------------------
# Placeholder / fixture suppression
# ---------------------------------------------------------------------------
#
# The high-precision shapes still over-fire when content is obviously
# documentation or a test fixture. ``sk-proj-YOUR-KEY-HERE-PLACEHOLDER``
# matches ``openai_key`` at 0.95 confidence even though no operator
# would ever consider it a real leak. The suppression layer drops
# those detections before they become alerts — better to under-detect
# placeholders than to drown Guard in noise on every README.

# Substrings that strongly suggest the value is a template placeholder.
# Match case-insensitive. The list is conservative — every entry should
# be a token that NO real credential would carry.
_PLACEHOLDER_MARKERS = (
    "your-key", "your_key", "yourkey",
    "your-secret", "your_secret", "yoursecret",
    "your-token", "your_token", "yourtoken",
    "your-password", "your_password",
    "example",
    "placeholder",
    "fake",
    "dummy",
    "changeme", "change-me", "change_me",
    "replace_me", "replaceme", "replace-me",
    "insert-here", "insert_here",
    "todo",
    "sample",
    "redacted",
    "xxxxxxxx",  # 8+ consecutive X's
    "deadbeef",  # canonical hex placeholder
)

# Well-known fixture / weak passwords. These show up in test code,
# tutorials, and demos so often that flagging them as real leaks is
# pure noise. Match case-insensitive against the full extracted value.
_FIXTURE_PASSWORDS = frozenset(s.lower() for s in (
    "hunter2",
    "password",
    "password123",
    "passw0rd",
    "admin",
    "letmein",
    "qwerty",
    "qwerty123",
    "test123",
    "changeme",
    "abc123",
    "iloveyou",
    "monkey",
    "trustno1",
))


def _looks_like_placeholder(value: str) -> bool:
    """Heuristically classify a value as a documentation placeholder
    or test fixture rather than a real credential.

    Returns True if the detector should drop the detection entirely.
    This is intentionally aggressive — phase 1's contract is
    high-precision-only; a missed placeholder is fine but a noisy
    alert costs operator time.
    """
    if not value:
        return True
    v = value.strip("'\"")
    if not v:
        return True

    # Well-known fixture passwords.
    if v.lower() in _FIXTURE_PASSWORDS:
        return True

    # Template-language markers — ``{{API_KEY}}``, ``${API_KEY}``,
    # ``<API_KEY>``.
    if "{{" in v or "}}" in v:
        return True
    if v.startswith("${") and v.endswith("}"):
        return True
    if v.startswith("<") and v.endswith(">") and v.upper() == v.lower().upper():
        return True

    # Substring markers.
    lower = v.lower()
    for marker in _PLACEHOLDER_MARKERS:
        if marker in lower:
            return True

    # Mostly-one-character repetition. If the modal character covers
    # 70% or more of the value's length, treat as placeholder. The 70%
    # threshold catches ``AAAAAAA1`` and ``XXXXXXXXXXXXXXXXXXXXXXXX`` but
    # leaves real keys (which have ~uniform character distribution) alone.
    body = v
    if len(body) >= 8:
        # Ignore leading provider prefix when computing repetition so
        # ``sk-proj-XXXXXXXXXX`` is correctly classified by its body.
        for prefix in ("sk-proj-", "sk-ant-", "sk-or-", "ya29.", "xoxb-", "xoxp-"):
            if body.startswith(prefix):
                body = body[len(prefix):]
                break
        if body:
            modal_count = max(body.count(c) for c in set(body))
            if modal_count / len(body) >= 0.70:
                return True

    return False


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _preview(value: str) -> str:
    """Render a value as first4…last4, or **** if too short."""
    if not value:
        return "****"
    if len(value) >= 9:
        return f"{value[:4]}…{value[-4:]}"
    return "****"


# Shapes that carry strong structural anchors and shouldn't be
# placeholder-filtered on the full matched value:
#
#   - ``url_embedded_credentials``: the value is the whole URL
#     ``scheme://user:pass@host``; the host often contains
#     "example.com" (a placeholder marker) without the embedded
#     credential itself being a placeholder.
#   - ``private_key_pem``: the value is the whole PEM block, where
#     ``-----`` and other ASCII-art chars push the modal-character
#     ratio high without the key being a placeholder.
#
# For these shapes the structural pattern itself is the discriminant;
# the placeholder filter just creates false negatives.
_SHAPES_SKIP_PLACEHOLDER_FILTER = frozenset({
    "url_embedded_credentials",
    "private_key_pem",
})


def _make(start: int, end: int, shape: str, confidence: float, source: str,
          *, note: Optional[str] = None) -> Optional[DetectedSecret]:
    """Build a ``DetectedSecret`` or return None for obvious placeholders.

    Callers must check for None and skip — placeholder content does
    not become an alert. Returning None instead of a low-confidence
    detection keeps the scrubber-side wire format simple (every
    detection that reaches the scanner is one we'd actually want
    Guard to review).
    """
    value = source[start:end]
    if shape not in _SHAPES_SKIP_PLACEHOLDER_FILTER and _looks_like_placeholder(value):
        return None
    return DetectedSecret(
        start=start,
        end=end,
        shape=shape,
        confidence=confidence,
        preview=_preview(value),
        note=note,
    )


def _dedupe_overlapping(detections: List[DetectedSecret]) -> List[DetectedSecret]:
    """Keep the highest-confidence detection per overlapping range.

    Same byte range matched by multiple patterns (e.g. an OpenAI key
    matches both the provider-specific ``openai_key`` shape and the
    generic ``sk_prefix_api_key`` shape) collapses to one detection
    — the more specific one wins.
    """
    if not detections:
        return []
    # Sort by start, then descending confidence so higher-confidence
    # wins ties on identical spans.
    ordered = sorted(detections, key=lambda d: (d.start, -d.confidence, d.end))
    kept: List[DetectedSecret] = []
    for d in ordered:
        if any(
            # Strict overlap (not just adjacent).
            d.start < k.end and k.start < d.end
            for k in kept
        ):
            # Keep only if d is strictly higher-confidence than every
            # overlapping kept entry — otherwise drop d.
            overlapping = [k for k in kept if d.start < k.end and k.start < d.end]
            if all(d.confidence > k.confidence for k in overlapping):
                # d replaces all weaker overlapping entries.
                kept = [k for k in kept if k not in overlapping]
                kept.append(d)
            continue
        kept.append(d)
    return sorted(kept, key=lambda d: d.start)


# ---------------------------------------------------------------------------
# Pattern definitions
# ---------------------------------------------------------------------------

# Provider-prefixed API keys. Order matters — more-specific provider
# patterns first so they win the dedup over the generic sk_prefix shape.

# OpenAI: sk-...-... or sk-proj-... — at least 20 char body of base64-ish.
_OPENAI_KEY = re.compile(
    r"(?<![A-Za-z0-9_-])(sk-[A-Za-z0-9_\-]{20,})"
)

# Anthropic: sk-ant-... with the typical 90+ char body.
_ANTHROPIC_KEY = re.compile(
    r"(?<![A-Za-z0-9_-])(sk-ant-[A-Za-z0-9_\-]{20,})"
)

# OpenRouter: sk-or-...
_OPENROUTER_KEY = re.compile(
    r"(?<![A-Za-z0-9_-])(sk-or-[A-Za-z0-9_\-]{20,})"
)

# Generic sk-* prefix — last-resort catch for shapes the provider-
# specific patterns above didn't match.
_SK_GENERIC = re.compile(
    r"(?<![A-Za-z0-9_-])(sk-[A-Za-z0-9_\-]{20,})"
)

# Slack tokens (xoxb-, xoxp-, xoxa-, xoxs-, etc.)
_SLACK_BOT = re.compile(r"(?<![A-Za-z0-9_-])(xoxb-[A-Za-z0-9-]{10,})")
_SLACK_USER = re.compile(r"(?<![A-Za-z0-9_-])(xoxp-[A-Za-z0-9-]{10,})")

# Google OAuth access tokens: ya29.<base64>
_GOOGLE_ACCESS_TOKEN = re.compile(
    r"(?<![A-Za-z0-9_-])(ya29\.[A-Za-z0-9_\-]{20,})"
)

# JWT — three base64-ish segments separated by dots, leading with the
# typical eyJ header that base64-encoded JSON ``{"alg"`` produces.
_JWT = re.compile(
    r"(?<![A-Za-z0-9_\-])(eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,})"
)

# Gmail app password — 16 lowercase ASCII letters. Google only ever
# renders them two ways: four 4-letter groups separated by single
# spaces ("abcd efgh ijkl mnop"), or, once copy-pasted / typed, the
# bare 16-char run ("abcdefghijklmnop"). Those are the only shapes a
# real app password takes.
#
# The earlier pattern made each of the three spaces *independently*
# optional (``[a-z]{4} ?[a-z]{4} ?...``), so it also matched ordinary
# two-word English prose whose letters happened to line up on 4-char
# boundaries — "this conversation", "platform patterns", "your
# capabilities". A single hourly scan over agent message bodies turned
# that into 298 false-positive alerts (observed 2026-06-15). Require
# all-or-nothing spacing instead: either every group is space-separated
# or none is. Word boundaries keep us from matching inside longer
# tokens (hashes, base64).
_GMAIL_APP_PASSWORD = re.compile(
    r"(?<![A-Za-z0-9])([a-z]{4}(?: [a-z]{4}){3}|[a-z]{16})(?![A-Za-z0-9])"
)

# Unlike every other shape here, an app password has no intrinsic tell —
# no prefix, no separator, no charset signal. A bare 16-char lowercase
# run (even in the canonical 4-group spacing) is indistinguishable from
# prose ("when will they come") or a short slug/hash. The only reliable
# discriminant is context: a real leak sits next to a cue — "app
# password:", "GMAIL_APP_PASSWORD=", "the password is ...". So the
# scanner only emits the shape when such a cue falls within
# _GMAIL_CUE_WINDOW characters on either side of the candidate;
# otherwise it stays silent rather than alert on prose.
_GMAIL_CUE = re.compile(r"gmail|passw(?:or)?d|pwd", re.IGNORECASE)
_GMAIL_CUE_WINDOW = 48


def _has_gmail_cue(text: str, start: int, end: int) -> bool:
    """True if a Gmail / password cue sits within the window on either
    side of the ``[start, end)`` candidate span. Checks both sides so
    "app password: <value>" and "<value> is the app password" both
    qualify."""
    left = text[max(0, start - _GMAIL_CUE_WINDOW):start]
    right = text[end:end + _GMAIL_CUE_WINDOW]
    return bool(_GMAIL_CUE.search(left) or _GMAIL_CUE.search(right))


# URL with embedded credentials: scheme://user:pass@host
_URL_EMBEDDED_CREDS = re.compile(
    r"\b(https?|ftp|imap|imaps|smtp|smtps|ssh|postgres(?:ql)?|mysql)://"
    r"[^\s/:@]+:[^\s/@]+@[A-Za-z0-9._\-]+"
)

# Contextual password line: ``password: <value>`` or
# ``"password": "<value>"`` or ``PASSWORD=<value>`` — including the
# common ``IMAP_PASSWORD=...`` / ``OPENAI_API_KEY=...`` shape where
# the variable name is a prefix-decorated form of the key term, and
# the natural-language form ``your password is: X``.
#
# Connector list (between the key term and the value):
#
#   - ``:`` / ``=`` (config-file style)
#   - ``is:`` / ``is ``, ``= ``, ``: `` (natural-language style, e.g.
#     "Your temporary password is: TempPass!2024Welcome")
#
# No leading anchor on the key term — it's specific enough on its
# own, and the connector is what locks the match to a real assignment
# vs. an incidental occurrence in prose.
_PASSWORD_LINE = re.compile(
    r"[\"']?(?P<key>password|passwd|pwd|app[_\-]?password|imap[_\-]?password|smtp[_\-]?password)[\"']?"
    r"\s*(?:is\s*:?|[:=])\s*"
    r"[\"']?(?P<value>[A-Za-z0-9!@#$%^&*()_+\-=\[\]{};:,.<>?/`~|\\]{6,})[\"']?",
    re.IGNORECASE,
)

# Contextual api_key line.
_API_KEY_LINE = re.compile(
    r"[\"']?(?P<key>api[_\-]?key|secret[_\-]?key|access[_\-]?token|bearer[_\-]?token|auth[_\-]?token|client[_\-]?secret)[\"']?\s*[:=]\s*"
    r"[\"']?(?P<value>[A-Za-z0-9_\-]{16,})[\"']?",
    re.IGNORECASE,
)

# Private key PEM block.
_PRIVATE_KEY_PEM = re.compile(
    r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED |PRIVATE)?PRIVATE KEY-----"
    r".*?"
    r"-----END (?:RSA |EC |OPENSSH |DSA |ENCRYPTED |PRIVATE)?PRIVATE KEY-----",
    re.DOTALL,
)


# ---------------------------------------------------------------------------
# Scanner — entry point
# ---------------------------------------------------------------------------

def scan_text(text: Optional[str]) -> List[DetectedSecret]:
    """Find every credential-shaped span in ``text``.

    Returns a list ordered by start offset, with overlapping spans
    deduped to the highest-confidence shape. Empty list on falsy
    input.

    The contract: this function never raises on user input. Garbage,
    binary, malformed Unicode — all get pattern-matched as best we
    can and any non-match passes through silently. Detection bugs
    surface as missed alerts, not as scanner crashes that block the
    Celery beat.
    """
    if not text:
        return []

    detections: List[DetectedSecret] = []

    def _add(start: int, end: int, shape: str, confidence: float, note: str) -> None:
        """Build a detection and append it, or skip if it's a placeholder."""
        d = _make(start, end, shape, confidence, text, note=note)
        if d is not None:
            detections.append(d)

    # ── Provider-specific high-confidence prefixes ─────────────────
    for m in _ANTHROPIC_KEY.finditer(text):
        _add(m.start(1), m.end(1), "anthropic_key", 0.99, "sk-ant- provider prefix")
    for m in _OPENROUTER_KEY.finditer(text):
        _add(m.start(1), m.end(1), "openrouter_key", 0.99, "sk-or- provider prefix")
    for m in _OPENAI_KEY.finditer(text):
        _add(m.start(1), m.end(1), "openai_key", 0.95, "sk- provider prefix")
    # Generic sk- runs after the provider-specific ones; the dedup
    # step drops duplicates that overlap a more-specific shape.
    for m in _SK_GENERIC.finditer(text):
        _add(m.start(1), m.end(1), "sk_prefix_api_key", 0.85, "generic sk- prefix")

    for m in _SLACK_BOT.finditer(text):
        _add(m.start(1), m.end(1), "slack_bot_token", 0.99, "xoxb- Slack bot token prefix")
    for m in _SLACK_USER.finditer(text):
        _add(m.start(1), m.end(1), "slack_user_token", 0.99, "xoxp- Slack user token prefix")
    for m in _GOOGLE_ACCESS_TOKEN.finditer(text):
        _add(m.start(1), m.end(1), "google_oauth_access_token", 0.99, "ya29. Google OAuth access token")

    # ── Structural shapes ──────────────────────────────────────────
    for m in _JWT.finditer(text):
        _add(m.start(1), m.end(1), "jwt", 0.95, "three-part base64 JWT")
    for m in _PRIVATE_KEY_PEM.finditer(text):
        _add(m.start(), m.end(), "private_key_pem", 0.99, "-----BEGIN ... PRIVATE KEY----- block")
    for m in _URL_EMBEDDED_CREDS.finditer(text):
        # The whole match is the URL; the password is inside it but
        # we redact / scrub the whole URL because the username is
        # also identifying.
        _add(m.start(), m.end(), "url_embedded_credentials", 0.9, "scheme://user:pass@host")
    for m in _GMAIL_APP_PASSWORD.finditer(text):
        # No nearby password cue → far more likely prose than a leak.
        if not _has_gmail_cue(text, m.start(1), m.end(1)):
            continue
        _add(m.start(1), m.end(1), "gmail_app_password", 0.85,
             "16-char lowercase app-password layout near a password cue")

    # ── Contextual line shapes (lower confidence by design) ────────
    for m in _PASSWORD_LINE.finditer(text):
        _add(m.start("value"), m.end("value"), "contextual_password_line", 0.7, f"'{m.group('key')}' assignment")
    for m in _API_KEY_LINE.finditer(text):
        _add(m.start("value"), m.end("value"), "contextual_api_key_line", 0.7, f"'{m.group('key')}' assignment")

    return _dedupe_overlapping(detections)
