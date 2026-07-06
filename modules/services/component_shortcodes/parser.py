"""WordPress-style shortcode parser.

Grammar:
    [name attr="val" attr='val' flag]children[/name]
    [name attr="val" /]                          (self-closing)

Markdown link disambiguation:
    `[foo](url)` — markdown link reference. The parser ignores `[foo]`
    when the closing bracket is immediately followed by `(`, unless the
    opening token carries attributes or a self-close marker. Names with
    attributes/self-close are never link references in well-formed text.

The parser is intentionally fail-soft. Malformed shortcodes (unclosed
opens, mismatched closes) are reported in `errors` but the rest of the
document still parses. Unknown tags also parse cleanly — the registry
check is a separate step so the same parser can power validation
(`validate()`) and rendering (`parse()` returns the AST).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Union

# Identifier: lowercase, digits, hyphens, underscores. Must start with a
# letter. Caps + dots intentionally excluded so the parser doesn't trip
# on markdown reference link labels and shortcodes survive a round-trip
# through any future case-folding.
_NAME_RE = r"[a-z][a-z0-9_-]*"

# Token regex. Captures:
#   1: optional leading "/" (closing tag marker)
#   2: tag name
#   3: raw attribute body (may be empty)
#   4: optional trailing "/" before "]" (self-closing marker)
_TOKEN_RE = re.compile(
    r"\[(/)?(" + _NAME_RE + r")([^\]\[]*?)\s*(/)?\]",
    re.DOTALL,
)

# Attribute scan: `key="quoted"` | `key='quoted'` | `key=bareword` | `flag`
_ATTR_RE = re.compile(
    r"""
    (?P<key>[a-z][a-z0-9_-]*)        # attribute name
    (?:                              # optional value
        \s*=\s*
        (?:
            "(?P<dq>[^"]*)"          # double-quoted value
          | '(?P<sq>[^']*)'          # single-quoted value
          | (?P<bare>[^\s\]'"]+)     # bareword (no spaces / brackets / quotes)
        )
    )?
    """,
    re.VERBOSE,
)


AttrValue = Union[str, bool]


@dataclass
class Shortcode:
    """A parsed shortcode node.

    `children` interleaves text fragments (str) with nested Shortcode
    nodes, preserving source order. For self-closing shortcodes the
    `children` list is empty and `self_closing` is True.
    """

    tag: str
    attrs: dict[str, AttrValue] = field(default_factory=dict)
    children: List[Union["Shortcode", str]] = field(default_factory=list)
    self_closing: bool = False
    # Source offsets into the original input. Useful for error messages.
    start: int = 0
    end: int = 0

    def to_dict(self) -> dict:
        return {
            "tag": self.tag,
            "attrs": dict(self.attrs),
            "self_closing": self.self_closing,
            "children": [
                c.to_dict() if isinstance(c, Shortcode) else {"text": c}
                for c in self.children
            ],
        }


@dataclass
class ValidationResult:
    """Outcome of `validate()` — what the agent (or test) needs to know.

    `valid` is True iff there are no parse errors AND no unknown tags.
    Empty input is trivially valid.
    """

    valid: bool
    shortcodes_found: List[dict]
    unknown_tags: List[str]
    errors: List[str]

    def to_dict(self) -> dict:
        return {
            "valid": self.valid,
            "shortcodes_found": list(self.shortcodes_found),
            "unknown_tags": list(self.unknown_tags),
            "errors": list(self.errors),
        }


def _parse_attrs(raw: str) -> dict[str, AttrValue]:
    """Parse the attribute portion of an opening tag.

    Boolean flags (no `=`) become `True`. Quoted values keep their
    contents verbatim. Barewords are passed through as strings.
    """
    out: dict[str, AttrValue] = {}
    for m in _ATTR_RE.finditer(raw):
        key = m.group("key")
        dq = m.group("dq")
        sq = m.group("sq")
        bare = m.group("bare")
        if dq is not None:
            out[key] = dq
        elif sq is not None:
            out[key] = sq
        elif bare is not None:
            out[key] = bare
        else:
            out[key] = True
    return out


def _is_markdown_link_ref(text: str, end_pos: int, attrs_raw: str, self_close: bool) -> bool:
    """Heuristic: is `[name]` actually the label of a markdown link?

    Only ambiguous when the token has no attributes and no self-close
    marker, AND the next character is `(`. Tokens like `[card title="x"]`
    can never be a markdown link.
    """
    if attrs_raw.strip() or self_close:
        return False
    if end_pos < len(text) and text[end_pos] == "(":
        return True
    return False


def parse(text: str) -> List[Union[Shortcode, str]]:
    """Parse `text` into a tree of text + Shortcode nodes.

    Unclosed open tags are skipped (left as literal text) so the caller
    can still render the rest of the document. Use `validate()` if you
    need explicit error reporting.
    """
    root, _ = _parse_internal(text)
    return root


def _parse_internal(
    text: str,
) -> tuple[List[Union[Shortcode, str]], List[str]]:
    """Tokenize and build the tree. Returns (nodes, errors)."""
    errors: List[str] = []

    # Pass 1: tokenize. Build a list of (kind, start, end, payload).
    tokens: list[tuple[str, int, int, dict]] = []
    cursor = 0
    for m in _TOKEN_RE.finditer(text):
        closing = m.group(1) == "/"
        tag = m.group(2)
        attrs_raw = m.group(3) or ""
        self_close = m.group(4) == "/"
        if not closing and _is_markdown_link_ref(text, m.end(), attrs_raw, self_close):
            # Treat as literal text — skip without emitting a token.
            continue
        if cursor < m.start():
            tokens.append(("text", cursor, m.start(), {"text": text[cursor : m.start()]}))
        if closing:
            tokens.append(("close", m.start(), m.end(), {"tag": tag}))
        else:
            tokens.append(
                (
                    "open",
                    m.start(),
                    m.end(),
                    {
                        "tag": tag,
                        "attrs": _parse_attrs(attrs_raw),
                        "self_closing": self_close,
                    },
                )
            )
        cursor = m.end()
    if cursor < len(text):
        tokens.append(("text", cursor, len(text), {"text": text[cursor:]}))

    # Pass 2: tree assembly. Stack of (Shortcode, children) frames; the
    # outermost frame is the document root.
    root: List[Union[Shortcode, str]] = []
    stack: list[tuple[Optional[Shortcode], List[Union[Shortcode, str]]]] = [(None, root)]

    for kind, start, end, payload in tokens:
        _, current = stack[-1]
        if kind == "text":
            current.append(payload["text"])
        elif kind == "open":
            node = Shortcode(
                tag=payload["tag"],
                attrs=payload["attrs"],
                self_closing=payload["self_closing"],
                start=start,
                end=end,
            )
            if node.self_closing:
                current.append(node)
            else:
                current.append(node)
                stack.append((node, node.children))
        elif kind == "close":
            closing_tag = payload["tag"]
            # Find the nearest open frame matching this tag.
            match_depth = None
            for depth in range(len(stack) - 1, 0, -1):
                frame_node = stack[depth][0]
                if frame_node is not None and frame_node.tag == closing_tag:
                    match_depth = depth
                    break
            if match_depth is None:
                errors.append(f"stray close tag [/{closing_tag}] at offset {start}")
                continue
            # Frames above the match got auto-closed by this — that's an
            # error (mismatched nesting), but recover by popping them.
            while len(stack) - 1 > match_depth:
                orphan = stack.pop()[0]
                if orphan is not None:
                    errors.append(
                        f"unclosed [{orphan.tag}] at offset {orphan.start} — "
                        f"auto-closed by [/{closing_tag}] at offset {start}"
                    )
            # Close the matching frame.
            closed = stack.pop()[0]
            if closed is not None:
                closed.end = end

    # Any remaining open frames are unclosed.
    while len(stack) > 1:
        orphan = stack.pop()[0]
        if orphan is not None:
            errors.append(f"unclosed [{orphan.tag}] at offset {orphan.start}")

    return root, errors


def _walk(nodes: Iterable[Union[Shortcode, str]]) -> Iterable[Shortcode]:
    for node in nodes:
        if isinstance(node, Shortcode):
            yield node
            yield from _walk(node.children)


def validate(text: str, known_tags: Iterable[str]) -> ValidationResult:
    """Validate `text` against a registry of `known_tags`.

    Returns a `ValidationResult` summarizing what was found and what's
    wrong. Empty input is trivially valid.
    """
    if not text:
        return ValidationResult(valid=True, shortcodes_found=[], unknown_tags=[], errors=[])

    root, errors = _parse_internal(text)
    known = set(known_tags)

    found: list[dict] = []
    unknown: list[str] = []
    seen_unknown: set[str] = set()

    for node in _walk(root):
        found.append({"tag": node.tag, "attrs": dict(node.attrs)})
        if node.tag not in known and node.tag not in seen_unknown:
            unknown.append(node.tag)
            seen_unknown.add(node.tag)

    valid = not errors and not unknown
    return ValidationResult(
        valid=valid,
        shortcodes_found=found,
        unknown_tags=unknown,
        errors=errors,
    )
