"""Regression: capability_inference keywords must match the REAL tool names.

social.discover_rooms was phantom for ~62 agents because its taxonomy keywords
(find_room / list_room — singular) never matched the actual tools
(list_social_rooms, search_social_rooms, get_featured_rooms — plural, infixed).
capability_inference does substring matching of keywords against
"<tool_name> <description>", so a keyword must be a substring that actually
appears in the tool name/description.
"""

from modules.mcp.capability_inference import get_capability_keywords


def _matches(keywords, tool_name, description=""):
    text = f"{tool_name} {description}".lower()
    return any(k.lower() in text for k in keywords)


def test_discover_rooms_keywords_match_real_room_tools():
    kw = get_capability_keywords()["social.discover_rooms"]
    for tool in ("list_social_rooms", "search_social_rooms", "get_featured_rooms"):
        assert _matches(kw, tool), (
            f"discover_rooms keywords do not match tool {tool!r}: {kw}"
        )


def test_discover_rooms_does_not_mis_tag_room_creation():
    """Creating a room is social.post-ish, not discovery — must not be mis-tagged."""
    kw = get_capability_keywords()["social.discover_rooms"]
    assert not _matches(kw, "create_social_room"), (
        f"create_social_room wrongly matched discover_rooms: {kw}"
    )


def test_newly_backed_capabilities_match_real_tools():
    """Wave A: every capability we added/corrected must exist in the taxonomy AND
    substring-match the real prod tool that backs it (so capability_inference tags
    the tool and the agent's declared capability stops being phantom)."""
    kw = get_capability_keywords()
    cases = {
        "content.research": "rag_search_content",
        "knowledge.glossary_search": "search_glossary",
        "admin.platform_health": "get_platform_health",
        "conversation.continue": "continue_conversation",
        "conversation.manage": "get_my_conversations",
        "document.draft": "create_document_draft",
        "document.read": "read_document_chunks",
        "scratchpad.read": "read_scratchpad_slot",
        "scratchpad.write": "write_scratchpad_slot",
        "scratchpad.append": "append_scratchpad_slot",
        "scratchpad.list": "list_scratchpad_slots",
        "agent.delegate": "delegate_task",
        "agent.invoke": "invoke_agent",
        "skill.discover": "semantic_skill_search",
    }
    for cap, tool in cases.items():
        assert cap in kw, f"{cap} missing from taxonomy after Wave A fix"
        assert _matches(kw[cap], tool), (
            f"{cap} keywords do not match real tool {tool!r}: {kw.get(cap)}"
        )
