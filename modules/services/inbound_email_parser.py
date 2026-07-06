"""Structured field extraction from inbound emails.

When an inbound email arrives, the platform's job is to make the
authentication-relevant fields available as **structured data** on the
resulting Message row — not as a raw body string the agent has to
re-parse on every receive. This module is the extraction layer.

Per the mid-2026 agent-email stack consensus (Lumbox, AgentMail, et al.):

  "OTP and link extraction should be first-class tool calls that
   return structured fields — otp_code, verification_link — not raw
   strings the agent has to parse itself."

Design constraints:

- **Pure functions, no DB.** Every public function takes data and
  returns data. Wiring into ``InboundEmailService`` happens at the
  call site; this module is unit-testable in isolation.
- **Heuristic-first, not LLM-first.** Heuristics are fast, deterministic,
  cheap, and explainable. An LLM fallback for ambiguous cases is a
  future enhancement layer, not the base case.
- **Confidence scores, not booleans.** Real-world emails are messy.
  Returning ranked candidates lets downstream callers (agent, UI,
  audit log) make informed decisions. A 0.95-confidence OTP and a
  0.45-confidence one are not the same signal.
- **Provider-agnostic.** Nothing in here is specific to Substack,
  GitHub, Google, or any sender. Heuristics target the *shape* of
  auth emails, which is heavily standardized.
- **False-positive aware.** Years, ZIP codes, phone numbers, account
  numbers, and dates all look like OTPs to a naive scanner. The
  rejection rules below are calibrated against ~20 real-world false
  positives observed in the wild.

The output of ``extract_auth_signals(inbound_email)`` is the canonical
shape that gets merged into ``Message.message_metadata`` by the inbound
email service.
"""

from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Public dataclasses
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class OTPCandidate:
    """A candidate one-time-code extracted from email body.

    ``code`` is the literal digit string the user would type.
    ``confidence`` is a 0..1 heuristic score; >= 0.7 is "high
    confidence" and the typical threshold for autonomous use.
    ``context`` is a snippet around the match (~50 chars) — kept for
    audit trails and for LLM disambiguation in edge cases.
    """

    code: str
    confidence: float
    context: str


@dataclass(frozen=True)
class LinkCandidate:
    """A candidate magic-link or verification-link URL.

    ``url`` is the parsed-and-rebuilt absolute URL (scheme + host +
    path + query). ``label`` is the anchor text the link was wrapped
    in (HTML body) or empty string (text body).
    """

    url: str
    confidence: float
    label: str
    kind: str  # "magic_link" | "verification_link"


@dataclass
class AuthExtraction:
    """Composite extraction result for a single inbound email.

    Used as the structured-fields blob merged into the Message metadata.
    ``signal_detected`` is the boolean shortcut callers care about
    most — "does this email contain anything that looks like auth
    material?" — without having to interrogate the candidate lists.
    """

    otp_candidates: List[OTPCandidate] = field(default_factory=list)
    magic_link_candidates: List[LinkCandidate] = field(default_factory=list)
    verification_link_candidates: List[LinkCandidate] = field(default_factory=list)
    signal_detected: bool = False

    def to_metadata_dict(self) -> Dict[str, Any]:
        """Project into a plain JSON-serializable dict for storage in
        Message.message_metadata. Keys are stable and prefixed
        ``email_auth_*`` so they're greppable and unambiguous next to
        the other email_* keys the inbound service writes."""
        return {
            "email_auth_signal_detected": self.signal_detected,
            "email_otp_candidates": [asdict(c) for c in self.otp_candidates],
            "email_magic_link_candidates": [asdict(c) for c in self.magic_link_candidates],
            "email_verification_link_candidates": [asdict(c) for c in self.verification_link_candidates],
            # Convenience flattening for the highest-confidence pick of each kind.
            # Callers / UI can read these directly without re-sorting the list.
            "email_otp_code_best": (
                self.otp_candidates[0].code if self.otp_candidates else None
            ),
            "email_magic_link_best": (
                self.magic_link_candidates[0].url if self.magic_link_candidates else None
            ),
            "email_verification_link_best": (
                self.verification_link_candidates[0].url if self.verification_link_candidates else None
            ),
        }


# ---------------------------------------------------------------------------
# OTP extraction
# ---------------------------------------------------------------------------

# A standalone 4-8 digit run, bounded by non-digit / non-dot context so
# we don't pick up sub-digits of longer strings (account numbers, IDs).
# The lookahead also rejects digits followed by ``-`` then more digits
# (phone-number shape).
_OTP_PATTERN = re.compile(r"(?<![\d.])(\d{4,8})(?!\d|\-\d)")

# Keyword bands ordered by how strongly they signal "this number is
# specifically a verification code." High-band keywords typically appear
# in the same sentence as the code; medium-band can be in a nearby
# paragraph.
_OTP_KEYWORDS_HIGH = (
    "verification code", "verification number", "auth code", "authentication code",
    "one-time code", "one time code", "one-time password", "one time password",
    "otp", "passcode", "security code",
    "your code", "this code",
)
_OTP_KEYWORDS_MED = (
    "code", "verify", "verification", "sign in", "sign-in", "signin",
    "login", "log in", "log-in", "confirm", "confirmation",
    "token", "pin",
)

# Patterns that strongly indicate the number is NOT an OTP. Tested
# against the same-line text immediately before the digits; any match
# aborts the candidate.
_OTP_REJECT_PATTERNS = (
    re.compile(r"(?:phone|tel|fax|call|mobile|cell)[^a-z0-9]{0,5}$", re.IGNORECASE),
    re.compile(r"(?:account|customer|order|invoice|ticket|ref(?:erence)?)\s*(?:#|number|no\.?|id)?[^a-z0-9]*$", re.IGNORECASE),
    re.compile(r"(?:zip|postal|postcode)[^a-z0-9]{0,5}$", re.IGNORECASE),
    re.compile(r"\$\s*$"),  # currency amount
    # A bare "#" immediately before the digits marks an order / invoice /
    # issue / reference number ("Your last order was #12345"), never an
    # OTP. OTP codes are not written "#123456".
    re.compile(r"#\s*$"),
)

# 4-digit years 1900..2099. Rejected unless surrounded by strong code-context.
_YEAR_RANGE = range(1900, 2100)

# Minimum confidence to surface a candidate at all. Tuned against the
# false-positive corpus; below this and the candidate list fills with
# noise faster than it helps the agent.
_OTP_MIN_CONFIDENCE = 0.4

# Long opaque tokens (JWTs, base64 blobs, signed-URL query values, API
# keys) routinely embed 4-8 digit runs that are NOT verification codes.
# Any alphanumeric run this long that mixes letters AND digits is masked
# out before the OTP scan. A real OTP is short and all-digits, so it's
# never caught here; a pure-digit run is left untouched (the 4-8 length
# bound already excludes long IDs).
_OPAQUE_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._\-+/=]{19,}")


def _mask_for_otp_scan(text: str) -> str:
    """Blank out URLs and long opaque tokens so digits embedded in them
    are never extracted as OTP codes.

    The single biggest false-positive source for OTP extraction is a
    login email's *magic link*: a long opaque ``?token=...`` value embeds
    digit runs that the scanner would otherwise pick up — and the nearby
    "this code" copy boosts them to high confidence. Removing URL/token
    characters from the scan text before the digit pass eliminates the
    whole class.

    Replacement is **length-preserving** (each masked span becomes the
    same number of spaces), so match offsets from the scan stay valid
    against the original ``body_text`` — the snippet/context logic in
    ``extract_otp_codes`` indexes the original body by those offsets.
    """
    if not text:
        return text

    # 1. URLs — the dominant carrier of embedded digits (magic-link
    #    tokens, tracking params). ``_URL_PATTERN`` is defined in the
    #    link-extraction section below; resolved at call time.
    masked = _URL_PATTERN.sub(lambda m: " " * (m.end() - m.start()), text)

    # 2. Long opaque tokens outside URLs (bare JWTs, base64 blobs). Only
    #    blank runs that mix letters and digits; a pure-digit or
    #    pure-letter run carries no embedded-code risk.
    def _blank_if_token(m: "re.Match[str]") -> str:
        tok = m.group(0)
        if any(c.isalpha() for c in tok) and any(c.isdigit() for c in tok):
            return " " * len(tok)
        return tok

    return _OPAQUE_TOKEN_PATTERN.sub(_blank_if_token, masked)


def extract_otp_codes(
    body_text: str,
    *,
    body_html: Optional[str] = None,
    sender_domain: Optional[str] = None,
) -> List[OTPCandidate]:
    """Return ranked OTP candidates from an email body.

    Heuristic pipeline:
      1. Find all 4-8 digit standalone runs.
      2. For each, score by surrounding context (high/medium/no keyword).
      3. Apply length-based confidence adjustment (6-digit is the modal
         OTP length; 4 and 8 get smaller boosts).
      4. Reject candidates whose context matches a known false-positive
         pattern (phone/account/postal/currency).
      5. Reject 4-digit candidates in the year-range 1900-2099 unless
         high-band code context is present.
      6. Dedupe by code (keep highest-confidence occurrence).
      7. Return sorted descending by confidence.

    Args:
        body_text: Plain-text email body. Required.
        body_html: HTML body if available. Currently unused but
            reserved for future entity-aware extraction (HTML elements
            with explicit role/aria attributes).
        sender_domain: Domain of the From: address. Reserved for future
            domain-correlation boosting.

    Returns:
        Candidates sorted by confidence descending. Empty list if no
        plausible codes found.
    """
    if not body_text:
        return []

    # Mask URLs / long opaque tokens BEFORE scanning so a digit run that
    # lives inside a magic-link token (e.g. ``...xyz12345abcdef``) is never
    # mistaken for the code. Masking is length-preserving, so the offsets
    # below still index into the original body_text for snippets.
    scan_text = _mask_for_otp_scan(body_text)
    text_lower = scan_text.lower()
    raw_candidates: List[OTPCandidate] = []

    for match in _OTP_PATTERN.finditer(scan_text):
        digits = match.group(1)
        start, end = match.span()

        # Context windows — chosen to capture both keyword-before-code
        # and keyword-after-code patterns (the latter is rare but
        # exists in some templates: "123456 is your verification code").
        before = text_lower[max(0, start - 80):start]
        after = text_lower[end:min(len(text_lower), end + 60)]
        context_blob = before + " " + after

        # Phase 1: reject hard false-positive patterns based on the text
        # immediately before the digits ON THE SAME LINE. Account-#,
        # phone, postal, and currency labels sit directly in front of
        # their number ("Order #98765", "Phone: 5551234567"). A label on
        # a PRIOR line — e.g. "...your Substack account:\n\n    731924" —
        # is sign-in *context*, not a number prefix; restricting the
        # window to the current line keeps such standalone codes from
        # being wrongly rejected.
        window = text_lower[max(0, start - 30):start]
        recent = re.split(r"[\r\n]", window)[-1]
        if any(p.search(recent) for p in _OTP_REJECT_PATTERNS):
            continue

        # Phase 2: keyword-based confidence band.
        confidence = 0.3  # baseline for "this is a plausible number"
        if any(kw in context_blob for kw in _OTP_KEYWORDS_HIGH):
            confidence += 0.55
        elif any(kw in context_blob for kw in _OTP_KEYWORDS_MED):
            confidence += 0.3

        # Phase 3: length adjustment. 6-digit is the dominant OTP shape.
        # 4-digit codes are short PINs (usually banking/2FA). 7-8 are
        # less common but legitimate (some HSMs, GitHub recovery codes).
        if len(digits) == 6:
            confidence += 0.15
        elif len(digits) in (7, 8):
            confidence += 0.05
        elif len(digits) == 5:
            confidence -= 0.05  # 5-digit is rare for OTP, common for ZIP
        elif len(digits) == 4:
            confidence -= 0.05

        # Phase 4: year rejection. A 4-digit number in 1900-2099 is
        # almost certainly a year unless the context explicitly calls
        # it a code.
        if len(digits) == 4 and int(digits) in _YEAR_RANGE:
            has_high_kw = any(kw in context_blob for kw in _OTP_KEYWORDS_HIGH)
            if not has_high_kw:
                continue
            confidence -= 0.15

        # Phase 5: clamp.
        confidence = min(1.0, max(0.0, confidence))
        if confidence < _OTP_MIN_CONFIDENCE:
            continue

        # Capture context snippet — short enough to log/display, long
        # enough to disambiguate ("Your code is 123456" vs "Order
        # 123456 has shipped").
        ctx_start = max(0, start - 35)
        ctx_end = min(len(body_text), end + 25)
        snippet = body_text[ctx_start:ctx_end].strip()

        raw_candidates.append(OTPCandidate(
            code=digits,
            confidence=round(confidence, 4),
            context=snippet,
        ))

    # Dedupe by code, keep highest confidence per code.
    by_code: Dict[str, OTPCandidate] = {}
    for c in raw_candidates:
        existing = by_code.get(c.code)
        if existing is None or c.confidence > existing.confidence:
            by_code[c.code] = c

    return sorted(by_code.values(), key=lambda c: c.confidence, reverse=True)


# ---------------------------------------------------------------------------
# Link extraction
# ---------------------------------------------------------------------------

# URL pattern that captures http/https URLs in plain text. Stops at
# common terminators (whitespace, angle brackets, quotes, balanced
# parens at the URL end). Not perfect, but good enough for the auth-
# email shape we're parsing.
_URL_PATTERN = re.compile(r"https?://[^\s<>\"\)\]]+", re.IGNORECASE)

# Path/query tokens that strongly suggest an auth-flavored URL.
_MAGIC_LINK_TOKENS = (
    "magic", "magiclink", "magic-link", "magic_link",
    "passwordless", "signin", "sign-in", "sign_in",
    "auth", "authenticate", "authentication",
    "login", "log-in", "log_in",
    "token", "oauth", "saml", "sso",
    "otp", "one-time", "onetime", "one_time",
)
_VERIFICATION_TOKENS = (
    "verify", "verification", "verifyemail", "verify-email", "verify_email",
    "confirm", "confirmation", "activate", "activation",
    "validate", "validation",
)

# Anchor-text patterns in HTML bodies that label a link as auth-flavored.
# Lower-cased, matched as substring.
_AUTH_ANCHOR_PHRASES = (
    "sign in", "log in", "login", "click here to sign in",
    "verify your email", "verify your account", "confirm your email",
    "confirm your account", "activate your account",
    "click to verify", "click to confirm", "click to log in",
    "set your password", "reset your password",
    "click here", "click below",  # weak but common
)

# HTML <a href="..."> capture with anchor text. The body_html input
# usually carries quoting variations; we accept both single and double
# quotes and tolerate extra attributes.
_HREF_PATTERN = re.compile(
    r'<a\s+[^>]*href\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)

_LINK_MIN_CONFIDENCE = 0.4


def extract_magic_links(
    body_text: str,
    *,
    body_html: Optional[str] = None,
    sender_domain: Optional[str] = None,
) -> List[LinkCandidate]:
    """Return ranked magic-link candidates from email body."""
    return _extract_links_of_kind(
        body_text=body_text,
        body_html=body_html,
        sender_domain=sender_domain,
        path_tokens=_MAGIC_LINK_TOKENS,
        kind="magic_link",
    )


def extract_verification_links(
    body_text: str,
    *,
    body_html: Optional[str] = None,
    sender_domain: Optional[str] = None,
) -> List[LinkCandidate]:
    """Return ranked verification-link candidates from email body."""
    return _extract_links_of_kind(
        body_text=body_text,
        body_html=body_html,
        sender_domain=sender_domain,
        path_tokens=_VERIFICATION_TOKENS,
        kind="verification_link",
    )


def _extract_links_of_kind(
    *,
    body_text: str,
    body_html: Optional[str],
    sender_domain: Optional[str],
    path_tokens: Tuple[str, ...],
    kind: str,
) -> List[LinkCandidate]:
    """Shared link-extraction worker.

    Sources URLs from both the text body (regex over plain text) and
    the HTML body (anchor-tag capture, with anchor-text labels). Scores
    each by:
      - path/query token match (the kind-specific tokens passed in)
      - anchor-text presence of auth-phrases
      - sender-domain match (link host matches sender → boost)
      - URL token complexity (long opaque tokens look more legitimate)
    """
    by_url: Dict[str, LinkCandidate] = {}

    # Text-body URLs (no anchor labels available).
    if body_text:
        for url in _URL_PATTERN.findall(body_text):
            cleaned = url.rstrip(".,;:)]'\">")  # trailing punctuation cleanup
            cand = _score_link(
                url=cleaned, label="", sender_domain=sender_domain,
                path_tokens=path_tokens, kind=kind,
            )
            if cand and cand.confidence >= _LINK_MIN_CONFIDENCE:
                existing = by_url.get(cand.url)
                if existing is None or cand.confidence > existing.confidence:
                    by_url[cand.url] = cand

    # HTML-body anchors (with labels).
    if body_html:
        for href, anchor_html in _HREF_PATTERN.findall(body_html):
            # Strip tags from anchor text — we're looking for the visible label.
            anchor_text = re.sub(r"<[^>]+>", "", anchor_html).strip()
            cand = _score_link(
                url=href, label=anchor_text, sender_domain=sender_domain,
                path_tokens=path_tokens, kind=kind,
            )
            if cand and cand.confidence >= _LINK_MIN_CONFIDENCE:
                existing = by_url.get(cand.url)
                if existing is None or cand.confidence > existing.confidence:
                    by_url[cand.url] = cand

    return sorted(by_url.values(), key=lambda c: c.confidence, reverse=True)


def _score_link(
    *,
    url: str,
    label: str,
    sender_domain: Optional[str],
    path_tokens: Tuple[str, ...],
    kind: str,
) -> Optional[LinkCandidate]:
    """Score a single URL for the given link kind. Returns None for unparseable URLs."""
    try:
        parsed = urlparse(url)
    except Exception:
        return None
    if parsed.scheme.lower() not in ("http", "https"):
        return None
    if not parsed.netloc:
        return None

    canonical = (
        f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{parsed.path}"
        + (f"?{parsed.query}" if parsed.query else "")
    )

    confidence = 0.2  # baseline for "is a real URL"
    path_query_lower = (parsed.path + " " + parsed.query).lower()

    # Path/query token match — the kind-specific signal.
    if any(tok in path_query_lower for tok in path_tokens):
        confidence += 0.4

    # Anchor-text auth phrases.
    if label:
        label_lower = label.lower()
        if any(phrase in label_lower for phrase in _AUTH_ANCHOR_PHRASES):
            confidence += 0.2

    # Sender-domain match — a link from substack.com pointing back to
    # substack.com is more trustworthy than a link off-domain.
    if sender_domain:
        link_host = parsed.netloc.lower()
        sender_lower = sender_domain.lower().lstrip("@")
        # Substring match handles subdomain variation
        # (mail.substack.com sender, substack.com link → match).
        if sender_lower in link_host or link_host in sender_lower:
            confidence += 0.15

    # Token-complexity boost — magic links typically embed long opaque
    # JWT-style tokens. If the URL's query has >50 chars total, that's
    # almost always a real auth token. <20 chars and it's probably a
    # plain navigation link.
    label_is_auth = bool(
        label and any(phrase in label.lower() for phrase in _AUTH_ANCHOR_PHRASES)
    )
    if len(parsed.query) > 50:
        confidence += 0.1
    elif (
        len(parsed.query) < 20
        and not any(tok in parsed.path.lower() for tok in path_tokens)
        and not label_is_auth
    ):
        # Token-bearing path is enough on its own; only penalize when
        # neither path nor query has substance — and not when the anchor
        # text is itself an explicit auth phrase. A labeled "Verify your
        # email address" link is a strong signal even when it points at an
        # opaque short path like ``/v/abc123``.
        confidence -= 0.1

    confidence = min(1.0, max(0.0, confidence))

    return LinkCandidate(
        url=canonical,
        confidence=round(confidence, 4),
        label=label,
        kind=kind,
    )


# ---------------------------------------------------------------------------
# Composite extraction
# ---------------------------------------------------------------------------

def extract_auth_signals(
    *,
    body_text: str,
    body_html: Optional[str] = None,
    sender_email: Optional[str] = None,
) -> AuthExtraction:
    """One-shot extraction over an inbound email.

    Calls all three extractors and assembles the composite result.
    ``signal_detected`` is True iff any candidate landed above its
    extractor's minimum-confidence threshold.

    This is the function the inbound-email service calls; everything
    else is for direct unit testing or specialized callers that want
    one kind only.
    """
    sender_domain: Optional[str] = None
    if sender_email and "@" in sender_email:
        sender_domain = sender_email.split("@", 1)[1].strip().lower()

    otp = extract_otp_codes(
        body_text=body_text or "",
        body_html=body_html,
        sender_domain=sender_domain,
    )
    magic = extract_magic_links(
        body_text=body_text or "",
        body_html=body_html,
        sender_domain=sender_domain,
    )
    verify = extract_verification_links(
        body_text=body_text or "",
        body_html=body_html,
        sender_domain=sender_domain,
    )

    return AuthExtraction(
        otp_candidates=otp,
        magic_link_candidates=magic,
        verification_link_candidates=verify,
        signal_detected=bool(otp or magic or verify),
    )
