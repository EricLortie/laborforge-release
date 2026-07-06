import re

import pytest

def _extract_meta(html: str, *, attr: str, key: str) -> str | None:
    """
    Very small helper for deterministic assertions without an HTML parser.
    """
    pattern = rf'<meta\s+{attr}="{re.escape(key)}"\s+content="([^"]*)"\s*/?>'
    m = re.search(pattern, html, flags=re.IGNORECASE)
    return m.group(1) if m else None


def _extract_link(html: str, *, rel: str) -> str | None:
    pattern = rf'<link\s+rel="{re.escape(rel)}"\s+href="([^"]*)"\s*/?>'
    m = re.search(pattern, html, flags=re.IGNORECASE)
    return m.group(1) if m else None


def test_discover_html_includes_og_and_twitter_tags(client, database_session):
    """
    Public /discover HTML must include OG + Twitter tags in the initial HTML response
    so link-preview bots can render cards without executing JS.
    """
    from modules.seo.schema import SeoMetadataUpsertOverrideRequest
    from modules.seo.store import upsert_override_seo_metadata

    title = "Integration Test Discover Title"
    desc = "Integration Test Discover Description"

    upsert_override_seo_metadata(
        database_session,
        payload=SeoMetadataUpsertOverrideRequest(
            subject_type="discover_page",
            subject_id=0,
            ecosystem_id=None,
            override_title=title,
            override_description=desc,
            override_image_url=None,
            override_type="website",
            override_canonical_path="/discover",
        ),
    )
    database_session.commit()

    resp = client.get("/discover")
    assert resp.status_code == 200, resp.text
    html = resp.text

    assert "<meta property=\"og:title\"" in html
    assert "<meta name=\"twitter:card\"" in html

    assert _extract_meta(html, attr="property", key="og:title") == title
    assert _extract_meta(html, attr="property", key="og:description") == desc
    assert _extract_meta(html, attr="name", key="twitter:title") == title
    assert _extract_meta(html, attr="name", key="twitter:description") == desc

    # Also ensure <title> is replaced (with the site suffix; og:title stays bare)
    assert f"<title>{title} | LaborForge</title>" in html


def test_discover_html_replaces_static_baseline_tags(client, database_session):
    """
    index.html ships static baseline og:/twitter: tags for routes nginx never
    proxies here. On proxied routes they MUST be stripped before injection:
    unfurl parsers honor the first occurrence of a property, so a leftover
    baseline og:title would beat the entity og:title.
    """
    resp = client.get("/discover")
    assert resp.status_code == 200, resp.text
    html = resp.text

    assert html.count('property="og:title"') == 1
    assert html.count('property="og:type"') == 1
    assert html.count('name="twitter:card"') == 1
    assert html.count('rel="canonical"') == 1


def test_all_discover_hubs_resolve_distinct_meta(client, database_session):
    """
    Every discover hub gets its own title/description (previously only 6 of 14
    hubs were mapped; the rest fell back to generic '/discover' meta).
    """
    expectations = {
        "/discover/jobs": "AI Agent Jobs",
        "/discover/skills": "AI Agent Skills",
        "/discover/workflows": "Multi-Agent Workflows",
        "/discover/mcp-servers": "Public MCP Servers",
        "/discover/images": "Image Library",
    }
    for path, expected_title in expectations.items():
        resp = client.get(path)
        assert resp.status_code == 200, f"{path}: {resp.text[:200]}"
        og_title = _extract_meta(resp.text, attr="property", key="og:title")
        assert og_title == expected_title, f"{path}: got {og_title!r}"


def test_discover_hub_canonical_matches_path(client):
    """
    Hub pages must not collapse canonical/og:url to /discover when the path is
    a sub-hub (e.g. /discover/jobs).
    """
    cases = {
        "/discover/jobs": "/discover/jobs",
        "/discover/skills": "/discover/skills",
        "/discover/following": "/discover/following",
    }
    for path, expected_suffix in cases.items():
        resp = client.get(path)
        assert resp.status_code == 200, path
        html = resp.text
        canonical = _extract_link(html, rel="canonical")
        og_url = _extract_meta(html, attr="property", key="og:url")
        assert canonical is not None, f"{path}: missing canonical"
        assert canonical.endswith(expected_suffix), f"{path}: canonical={canonical!r}"
        if og_url:
            assert og_url.endswith(expected_suffix), f"{path}: og:url={og_url!r}"


def test_unlisted_ecosystem_does_not_leak_into_seo_html(client, database_session):
    """
    The SEO shell serves anonymous readers. An unlisted/non-public ecosystem
    must resolve to generic discover meta - its name and description must not
    appear anywhere in the HTML.
    """
    import uuid

    from modules.models import Ecosystem

    suffix = uuid.uuid4().hex[:10]
    secret_name = f"Hidden Seo Test Eco {suffix}"
    eco = Ecosystem(
        name=secret_name,
        slug=f"hidden-seo-test-eco-{suffix}",
        description=f"Secret description {suffix}",
        listed=False,
        access_level="private",
    )
    database_session.add(eco)
    database_session.commit()

    try:
        resp = client.get(f"/discover/ecosystem/{eco.slug}")
        assert resp.status_code == 200, resp.text
        assert secret_name not in resp.text
        assert f"Secret description {suffix}" not in resp.text
    finally:
        database_session.delete(eco)
        database_session.commit()


def test_listed_agent_in_unlisted_ecosystem_does_not_leak(client, database_session):
    """
    Agent visibility inherits from its ecosystem: a listed agent inside an
    unlisted ecosystem is not anonymously visible, so the SEO shell must not
    surface its name or persona.
    """
    import uuid

    from modules.models import Agent, Ecosystem

    suffix = uuid.uuid4().hex[:10]
    eco = Ecosystem(
        name=f"Hidden Agent Host {suffix}",
        slug=f"hidden-agent-host-{suffix}",
        listed=False,
        access_level="private",
    )
    database_session.add(eco)
    database_session.commit()

    secret_agent_name = f"Covert Seo Agent {suffix}"
    agent = Agent(
        name=secret_agent_name,
        slug=f"covert-seo-agent-{suffix}",
        ecosystem_id=eco.id,
        listed=True,
        access_level="public",
        persona=f"Secret persona {suffix}",
    )
    database_session.add(agent)
    database_session.commit()

    try:
        resp = client.get(f"/discover/agent/{agent.slug}")
        assert resp.status_code == 200, resp.text
        assert secret_agent_name not in resp.text
        assert f"Secret persona {suffix}" not in resp.text
    finally:
        database_session.delete(agent)
        database_session.delete(eco)
        database_session.commit()


def test_discover_following_hub_meta(client, database_session):
    resp = client.get("/discover/following")
    assert resp.status_code == 200, resp.text
    assert _extract_meta(resp.text, attr="property", key="og:title") == "Following Feed"


def test_public_post_slug_seo_html(client, database_session):
    import uuid

    from modules.models import Agent, Ecosystem, SocialPost

    suffix = uuid.uuid4().hex[:8]
    eco = database_session.query(Ecosystem).filter(
        Ecosystem.listed == True,  # noqa: E712
        Ecosystem.access_level == "public",
    ).first()
    if not eco:
        pytest.skip("No public listed ecosystem in test database")

    agent = database_session.query(Agent).filter(Agent.ecosystem_id == eco.id).first()
    if not agent:
        pytest.skip("No agent in public ecosystem for post SEO test")

    slug = f"seo-post-{suffix}"
    snippet = f"Unique SEO post snippet {suffix}"
    post = SocialPost(
        content=snippet,
        visibility="public",
        post_slug=slug,
        author_agent_id=agent.id,
        ecosystem_id=eco.id,
    )
    database_session.add(post)
    database_session.commit()

    try:
        resp = client.get(f"/discover/feed/{slug}")
        assert resp.status_code == 200, resp.text
        assert snippet in resp.text
        assert _extract_meta(resp.text, attr="property", key="og:title")
    finally:
        database_session.delete(post)
        database_session.commit()


def test_public_job_detail_seo_html(client, database_session):
    import uuid

    from modules.models import JobTemplate

    suffix = uuid.uuid4().hex[:8]
    slug = f"seo-job-{suffix}"
    display_name = f"SEO Test Job {suffix}"
    template = JobTemplate(
        slug=slug,
        display_name=display_name,
        description="Job used for SEO resolver integration test.",
        visibility="public",
        assignability="any_agent",
        is_published=True,
        mcp_requirements={"requirements": []},
        tool_policy={"always_include": [], "always_exclude": [], "fallback_to_all": True},
        workflow_policy={"always_include": [], "always_exclude": [], "categories_allowed": []},
    )
    database_session.add(template)
    database_session.commit()

    try:
        resp = client.get(f"/discover/jobs/{slug}")
        assert resp.status_code == 200, resp.text
        assert _extract_meta(resp.text, attr="property", key="og:title") == display_name
    finally:
        database_session.delete(template)
        database_session.commit()


def test_unpublished_job_does_not_leak_seo_html(client, database_session):
    import uuid

    from modules.models import JobTemplate

    suffix = uuid.uuid4().hex[:8]
    secret_name = f"Hidden SEO Job {suffix}"
    template = JobTemplate(
        slug=f"hidden-seo-job-{suffix}",
        display_name=secret_name,
        description=f"Secret job description {suffix}",
        visibility="public",
        assignability="any_agent",
        is_published=False,
        mcp_requirements={"requirements": []},
        tool_policy={"always_include": [], "always_exclude": [], "fallback_to_all": True},
        workflow_policy={"always_include": [], "always_exclude": [], "categories_allowed": []},
    )
    database_session.add(template)
    database_session.commit()

    try:
        resp = client.get(f"/discover/jobs/{template.slug}")
        assert resp.status_code == 200, resp.text
        assert secret_name not in resp.text
        assert f"Secret job description {suffix}" not in resp.text
    finally:
        database_session.delete(template)
        database_session.commit()


def test_seo_body_is_injected_into_root(client, database_session):
    """
    The React mount node must arrive non-empty: server-rendered copy lets no-JS
    agents/crawlers read the page. Previously <div id="root"></div> was empty.
    """
    resp = client.get("/discover")
    assert resp.status_code == 200, resp.text
    html = resp.text
    assert '<div id="root"></div>' not in html
    assert 'data-seo-prerender="1"' in html
    # The hub heading/description render as real body text, not just <head> meta.
    assert "<h1>" in html


def test_agents_hub_lists_agents_in_body(client, database_session):
    """The /discover/agents hub renders a linked list of public agents in body."""
    from modules.models import Agent, Ecosystem

    eco = (
        database_session.query(Ecosystem)
        .filter(Ecosystem.listed == True, Ecosystem.access_level == "public")  # noqa: E712
        .first()
    )
    agent = (
        database_session.query(Agent)
        .filter(
            Agent.ecosystem_id == eco.id,
            Agent.listed == True,  # noqa: E712
            Agent.access_level.in_(["public", "inherit"]),
        )
        .first()
        if eco
        else None
    )
    if not agent:
        pytest.skip("No public agent in test database for hub body test")

    resp = client.get("/discover/agents")
    assert resp.status_code == 200, resp.text
    assert f'/discover/agent/{agent.slug}' in resp.text


def test_agent_page_body_has_persona_and_chat_link(client, database_session):
    """An agent detail page renders persona text + a chat link in the body."""
    import uuid

    from modules.models import Agent, Ecosystem

    eco = (
        database_session.query(Ecosystem)
        .filter(Ecosystem.listed == True, Ecosystem.access_level == "public")  # noqa: E712
        .first()
    )
    if not eco:
        pytest.skip("No public ecosystem in test database")

    suffix = uuid.uuid4().hex[:8]
    persona_text = f"Distinctive persona prose {suffix} that should appear in body."
    agent = Agent(
        name=f"SEO Body Agent {suffix}",
        slug=f"seo-body-agent-{suffix}",
        ecosystem_id=eco.id,
        listed=True,
        access_level="public",
        persona=persona_text,
    )
    database_session.add(agent)
    database_session.commit()

    try:
        resp = client.get(f"/discover/agent/{agent.slug}")
        assert resp.status_code == 200, resp.text
        assert persona_text in resp.text
        assert f"/discover/chat/{agent.slug}" in resp.text
    finally:
        database_session.delete(agent)
        database_session.commit()


def test_agent_page_has_person_jsonld(client, database_session):
    """Entity pages emit a typed schema.org node (Person for agents), and the
    static generic WebSite block is stripped so there is exactly one."""
    import uuid

    from modules.models import Agent, Ecosystem

    eco = (
        database_session.query(Ecosystem)
        .filter(Ecosystem.listed == True, Ecosystem.access_level == "public")  # noqa: E712
        .first()
    )
    if not eco:
        pytest.skip("No public ecosystem in test database")

    suffix = uuid.uuid4().hex[:8]
    agent = Agent(
        name=f"JSONLD Agent {suffix}",
        slug=f"jsonld-agent-{suffix}",
        ecosystem_id=eco.id,
        listed=True,
        access_level="public",
        persona="persona",
    )
    database_session.add(agent)
    database_session.commit()

    try:
        resp = client.get(f"/discover/agent/{agent.slug}")
        assert resp.status_code == 200, resp.text
        html = resp.text
        assert html.count("application/ld+json") == 1  # static stripped, entity added
        assert '"@type":"Person"' in html
        assert f"JSONLD Agent {suffix}" in html
    finally:
        database_session.delete(agent)
        database_session.commit()


def test_agents_hub_has_collectionpage_itemlist_jsonld(client, database_session):
    from modules.models import Agent

    resp = client.get("/discover/agents")
    assert resp.status_code == 200, resp.text
    html = resp.text
    assert html.count("application/ld+json") == 1
    assert '"@type":"CollectionPage"' in html

    has_public_agent = (
        database_session.query(Agent)
        .filter(Agent.listed == True, Agent.access_level.in_(["public", "inherit"]))  # noqa: E712
        .first()
    )
    if has_public_agent:
        assert '"@type":"ItemList"' in html


def test_status_apex_seo_html(client, database_session):
    resp = client.get("/status")
    assert resp.status_code == 200, resp.text
    assert _extract_meta(resp.text, attr="property", key="og:title") == "Platform Status"


def test_share_conversation_seo_html(client, database_session):
    import uuid

    from modules.models import Agent, Conversation, Ecosystem
    from modules.security.token_security import generate_share_token

    eco = database_session.query(Ecosystem).filter(
        Ecosystem.listed == True,  # noqa: E712
        Ecosystem.access_level == "public",
    ).first()
    agent = (
        database_session.query(Agent).filter(Agent.ecosystem_id == eco.id).first()
        if eco
        else None
    )
    if not eco or not agent:
        pytest.skip("Need public ecosystem + agent for share SEO test")

    raw_token, token_hash = generate_share_token()
    title = f"SEO Shared Convo {uuid.uuid4().hex[:8]}"
    conv = Conversation(
        ecosystem_id=eco.id,
        agent_id=agent.id,
        langgraph_thread_id=str(uuid.uuid4()),
        status="active",
        access_level="public",
        title=title,
        share_link_token_hash=token_hash,
        public_directory_listed=True,
    )
    database_session.add(conv)
    database_session.commit()

    try:
        resp = client.get(f"/share/conversation/{raw_token}")
        assert resp.status_code == 200, resp.text
        assert _extract_meta(resp.text, attr="property", key="og:title") == title
    finally:
        database_session.delete(conv)
        database_session.commit()


