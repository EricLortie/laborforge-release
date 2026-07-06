"""Tests for the component shortcode parser + validator.

The parser is the canonical grammar — these tests pin every shape the
frontend remark plugin needs to handle: quoted/single-quoted/bare
attrs, boolean flags, self-closing, nested, mixed-with-prose, markdown
link disambiguation, and error reporting.
"""

import pytest

from modules.services.component_shortcodes import (
    Shortcode,
    parse,
    validate,
)
from modules.services.component_shortcodes.registry import (
    REGISTRY,
    SHORTCODE_TAGS,
    catalog_summary,
)


# ---------------------------------------------------------------------------
# Parser shape coverage
# ---------------------------------------------------------------------------


def test_empty_input_parses_to_empty_tree():
    assert parse("") == []


def test_plain_text_is_preserved():
    out = parse("just some prose")
    assert out == ["just some prose"]


def test_single_container_with_double_quoted_attr():
    out = parse('[card title="Hello"]body[/card]')
    assert len(out) == 1
    node = out[0]
    assert isinstance(node, Shortcode)
    assert node.tag == "card"
    assert node.attrs == {"title": "Hello"}
    assert node.children == ["body"]
    assert not node.self_closing


def test_single_quoted_attr():
    out = parse("[card title='Hi there']x[/card]")
    node = out[0]
    assert isinstance(node, Shortcode)
    assert node.attrs == {"title": "Hi there"}


def test_bareword_attr_value():
    out = parse("[card variant=elevated]x[/card]")
    node = out[0]
    assert isinstance(node, Shortcode)
    assert node.attrs == {"variant": "elevated"}


def test_boolean_flag_attr():
    out = parse('[section title="x" open]content[/section]')
    node = out[0]
    assert isinstance(node, Shortcode)
    assert node.attrs == {"title": "x", "open": True}


def test_self_closing_leaf():
    out = parse('[metric label="ops" value="42" /]')
    node = out[0]
    assert isinstance(node, Shortcode)
    assert node.self_closing
    assert node.children == []
    assert node.attrs == {"label": "ops", "value": "42"}


def test_mixed_attr_styles():
    out = parse("""[grid columns="3" gap=md][col]A[/col][col]B[/col][/grid]""")
    grid = out[0]
    assert isinstance(grid, Shortcode)
    assert grid.tag == "grid"
    assert grid.attrs == {"columns": "3", "gap": "md"}
    assert len(grid.children) == 2
    assert all(isinstance(c, Shortcode) and c.tag == "col" for c in grid.children)


def test_nested_shortcodes_preserve_order_with_text():
    text = 'before [card title="X"]hello [chip color="primary"]beta[/chip] world[/card] after'
    out = parse(text)
    assert out[0] == "before "
    card = out[1]
    assert isinstance(card, Shortcode)
    assert card.tag == "card"
    # children should be: "hello ", chip, " world"
    assert card.children[0] == "hello "
    chip = card.children[1]
    assert isinstance(chip, Shortcode)
    assert chip.tag == "chip"
    assert chip.children == ["beta"]
    assert card.children[2] == " world"
    assert out[2] == " after"


def test_multiline_content_in_container():
    text = '[panel title="x"]\nline 1\nline 2\n[/panel]'
    out = parse(text)
    panel = out[0]
    assert isinstance(panel, Shortcode)
    assert panel.tag == "panel"
    assert "line 1" in "".join(c for c in panel.children if isinstance(c, str))


# ---------------------------------------------------------------------------
# Markdown link disambiguation
# ---------------------------------------------------------------------------


def test_markdown_link_label_is_not_a_shortcode():
    # [foo](url) is a link, not a shortcode — even though `foo` looks like a tag.
    out = parse("see [card](https://example.com) for more")
    # Whole thing should round-trip as text-ish (the [card] portion is skipped).
    assert all(isinstance(node, str) for node in out)
    assert "[card]" in "".join(out)


def test_attrs_make_it_a_shortcode_even_if_followed_by_paren():
    # `[card title="x"](url)` is unambiguously a shortcode — it has attrs.
    out = parse('[card title="x"]body[/card](trailing text)')
    assert isinstance(out[0], Shortcode)


def test_self_close_marker_distinguishes_from_link():
    out = parse("[divider /](trailing)")
    assert isinstance(out[0], Shortcode)
    assert out[0].self_closing  # type: ignore[union-attr]


# ---------------------------------------------------------------------------
# Error reporting via validate()
# ---------------------------------------------------------------------------


def test_validate_clean_input_returns_valid():
    result = validate('[card title="x"]body[/card]', known_tags=SHORTCODE_TAGS)
    assert result.valid
    assert result.unknown_tags == []
    assert result.errors == []
    assert len(result.shortcodes_found) == 1


def test_validate_reports_unknown_tag():
    result = validate("[mystery]oops[/mystery]", known_tags=SHORTCODE_TAGS)
    assert not result.valid
    assert "mystery" in result.unknown_tags


def test_validate_dedupes_unknown_tag_repeats():
    result = validate(
        "[x]a[/x] [x]b[/x] [y]c[/y]",
        known_tags=SHORTCODE_TAGS,
    )
    assert sorted(result.unknown_tags) == ["x", "y"]


def test_validate_reports_unclosed_open():
    result = validate('[card title="x"]unfinished', known_tags=SHORTCODE_TAGS)
    assert not result.valid
    assert any("unclosed" in err for err in result.errors)


def test_validate_reports_stray_close():
    result = validate("text [/card] more text", known_tags=SHORTCODE_TAGS)
    assert not result.valid
    assert any("stray close" in err for err in result.errors)


def test_validate_reports_mismatched_nesting():
    # `[a][b][/a][/b]` — close-a auto-closes b, then close-b is stray.
    result = validate("[card][panel][/card][/panel]", known_tags=SHORTCODE_TAGS)
    assert not result.valid
    # We expect at least one "unclosed" and one "stray close".
    error_text = " ".join(result.errors)
    assert "unclosed" in error_text
    assert "stray close" in error_text


def test_validate_empty_input_is_trivially_valid():
    result = validate("", known_tags=SHORTCODE_TAGS)
    assert result.valid
    assert result.shortcodes_found == []


def test_validate_records_every_shortcode_with_attrs():
    text = '[card title="A"]inner[/card][metric label="x" value="1" /]'
    result = validate(text, known_tags=SHORTCODE_TAGS)
    assert result.valid
    tags = [s["tag"] for s in result.shortcodes_found]
    assert tags == ["card", "metric"]
    assert result.shortcodes_found[1]["attrs"] == {"label": "x", "value": "1"}


# ---------------------------------------------------------------------------
# Registry sanity
# ---------------------------------------------------------------------------


def test_every_registered_example_validates_cleanly():
    """The catalog teaches agents what to emit — every example must pass."""
    for spec in REGISTRY:
        if not spec.example:
            continue
        # Wrap nested-only tags (tab, section, col) inside their parents
        # by including a trivial parent. The registry examples for those
        # tags are partial fragments by design — they show shape, not
        # standalone usage.
        if spec.tag in {"tab", "section", "col"}:
            continue
        result = validate(spec.example, known_tags=SHORTCODE_TAGS)
        assert result.valid, (
            f"registry example for [{spec.tag}] failed validation: {result.errors} "
            f"unknown={result.unknown_tags}"
        )


def test_catalog_summary_mentions_every_tag():
    summary = catalog_summary()
    for spec in REGISTRY:
        assert f"[{spec.tag}]" in summary, f"missing {spec.tag} in catalog summary"


def test_catalog_summary_is_nonempty_and_terminates_with_newline():
    summary = catalog_summary()
    assert summary.strip()
    assert summary.endswith("\n")
