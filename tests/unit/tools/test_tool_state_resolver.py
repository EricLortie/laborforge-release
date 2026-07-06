"""The effective-tool-state resolver is the single source of truth for an
agent's tool surface. These cover the pure layering logic (granted x available
-> usable / granted_unavailable) and base-name normalisation — the part the
toolbox, prompt, and availability loop-in all depend on. The DB-backed
``resolve_tool_state`` glue is exercised by the full-stack integration test.
"""
from modules.tools.tool_state_resolver import EffectiveToolState, tool_base_name


def test_base_name_strips_a_single_namespace():
    assert tool_base_name("send_agent_message") == "send_agent_message"
    assert tool_base_name("social::send_agent_message") == "send_agent_message"
    assert tool_base_name("social.send_agent_message") == "send_agent_message"
    assert tool_base_name("  web_search  ") == "web_search"
    assert tool_base_name(None) == ""
    assert tool_base_name("") == ""


def test_usable_is_granted_intersect_available():
    s = EffectiveToolState(
        granted={"web_search", "send_agent_message", "fetch_url"},
        # send_agent_message granted but NOT available (server down);
        # create_post available on the server but NOT granted.
        available={"web_search", "fetch_url", "create_post"},
        fallback_to_all=False,
    )
    assert s.usable == {"web_search", "fetch_url"}
    # the Eric bug, surfaced instead of silent: granted-but-down is its own set
    assert s.granted_unavailable == {"send_agent_message"}
    # available-but-ungranted must never be treated as usable (toolbox must not recommend it)
    assert s.is_usable("create_post") is False
    assert s.is_granted("create_post") is False
    assert s.is_usable("web_search") is True


def test_fallback_to_all_makes_available_usable():
    s = EffectiveToolState(
        granted=set(),  # ignored under fallback
        available={"web_search", "admin_tool"},
        fallback_to_all=True,
    )
    assert s.usable == {"web_search", "admin_tool"}
    assert s.granted_unavailable == set()
    assert s.is_usable("admin_tool") is True
    assert s.is_granted("anything_at_all") is True


def test_filter_usable_keeps_only_callable_tools():
    s = EffectiveToolState(
        granted={"web_search", "send_agent_message"},
        available={"web_search"},
        fallback_to_all=False,
    )
    tools = [
        {"name": "web_search", "server_id": 1},
        {"name": "send_agent_message", "server_id": 2},  # granted but down -> excluded
        {"name": "create_post", "server_id": 2},         # available but not granted -> excluded
        {"name": "social::web_search", "server_id": 3},  # namespaced -> normalises, kept
        {"not_a": "dict"},                               # junk -> ignored
    ]
    kept = {t["name"] for t in s.filter_usable(tools)}
    assert kept == {"web_search", "social::web_search"}


def test_is_usable_requires_both_granted_and_available():
    s = EffectiveToolState(granted={"a"}, available={"a", "b"}, fallback_to_all=False)
    assert s.is_usable("a") is True   # granted + available
    assert s.is_usable("b") is False  # available, not granted
    assert s.is_usable("c") is False  # neither
