"""fetch_url helpers: the SSRF guard must block internal targets, and HTML
extraction must strip scripts/markup and recover the title + body text. These
are the two failure modes that matter for the raw-URL reader an agent uses on a
link it is handed — the capability Uncertain Eric was missing when he couldn't
read a Substack URL he'd been given (prod 2026-06-21).
"""
from modules.mcp_servers.search.url_fetch import validate_public_url, html_to_text


def test_ssrf_blocks_loopback_and_private():
    for u in (
        "http://localhost:8000/admin",
        "http://127.0.0.1/",
        "http://10.0.0.5/",
        "http://192.168.1.1/",
        "http://172.16.0.1/",
        "http://169.254.169.254/latest/meta-data/",  # cloud metadata endpoint
        "http://[::1]/",
    ):
        ok, reason = validate_public_url(u)
        assert not ok, f"should block {u}"
        assert reason


def test_ssrf_blocks_non_http_schemes():
    for u in ("file:///etc/passwd", "ftp://example.com/x", "data:text/html,hi"):
        ok, _ = validate_public_url(u)
        assert not ok, f"should block {u}"


def test_ssrf_allows_public_ip():
    # 8.8.8.8 is a literal public address — no DNS needed, stable for CI.
    ok, reason = validate_public_url("http://8.8.8.8/")
    assert ok, reason


def test_html_to_text_strips_scripts_and_recovers_body():
    html = (
        "<html><head><title>Thirty Bucks To Sunset</title>"
        "<style>.x{color:red}</style></head>"
        "<body><script>track('x')</script>"
        "<h1>Heading</h1><p>First paragraph.</p>"
        "<p>Second &amp; final.</p></body></html>"
    )
    title, text = html_to_text(html)
    assert title == "Thirty Bucks To Sunset"
    assert "First paragraph." in text
    assert "Second & final." in text
    assert "track(" not in text
    assert "color:red" not in text


def test_html_to_text_handles_empty():
    title, text = html_to_text("")
    assert title is None
    assert text == ""
