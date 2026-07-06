"""Unit tests for entity-link unfurl: favicon extraction + metadata folding.

Pure logic — no DB or network. Covers the favicon parsing added to
URLMetadataService and the unfurl→LinkMetadata fold in entity_link_service.
"""

from modules.services.url_metadata_service import URLMetadataService
from modules.services.entity_link_service import unfurl_to_metadata


def test_parse_html_extracts_favicon_from_link_tag():
    svc = URLMetadataService(redis_client=None)
    html = '<html><head><link rel="icon" href="/fav.png"><title>T</title></head></html>'
    md = svc._parse_html(html, "https://example.com/page")
    assert md.favicon_url == "https://example.com/fav.png"


def test_parse_html_favicon_falls_back_to_root_ico():
    svc = URLMetadataService(redis_client=None)
    html = "<html><head><title>No favicon link</title></head></html>"
    md = svc._parse_html(html, "https://example.com/some/path")
    assert md.favicon_url == "https://example.com/favicon.ico"


def test_parse_html_apple_touch_icon_absolute():
    svc = URLMetadataService(redis_client=None)
    html = (
        '<html><head><link rel="apple-touch-icon" '
        'href="https://cdn.example.com/icon.png"></head></html>'
    )
    md = svc._parse_html(html, "https://example.com/")
    assert md.favicon_url == "https://cdn.example.com/icon.png"


def test_parse_html_shortcut_icon_rel_list():
    # BeautifulSoup parses rel="shortcut icon" as a multi-valued list.
    svc = URLMetadataService(redis_client=None)
    html = '<html><head><link rel="shortcut icon" href="/s.ico"></head></html>'
    md = svc._parse_html(html, "https://example.com/x")
    assert md.favicon_url == "https://example.com/s.ico"


def test_unfurl_to_metadata_none_when_empty_or_unrenderable():
    assert unfurl_to_metadata(None) is None
    assert unfurl_to_metadata({}) is None
    assert unfurl_to_metadata({"unfurl": {}}) is None
    # Only bookkeeping fields, nothing to render → None (no empty card).
    assert unfurl_to_metadata({"unfurl": {"fetch_status": "error", "fetched_at": "t"}}) is None


def test_unfurl_to_metadata_populated():
    md = unfurl_to_metadata(
        {
            "unfurl": {
                "title": "Hi",
                "image_url": "https://x/og.png",
                "favicon_url": "https://x/f.ico",
                "fetch_status": "success",
            }
        }
    )
    assert md is not None
    assert md.title == "Hi"
    assert md.image_url == "https://x/og.png"
    assert md.favicon_url == "https://x/f.ico"
