"""Unit tests for EcosystemPackageExporter.

These tests exercise the exporter without a real database session.
SimpleNamespace stands in for ORM rows; a small MagicMock fakes the
db.query(...).filter(...).order_by(...).all() chain. The AgentSnapshot
layer is patched -- those have their own pinned tests under
tests/unit/snapshots/.

The main integration test runs a full export against a tmp_path and feeds
the result back through PackageReader to prove the import<->export shape
matches.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import yaml

from modules.export.ecosystem_package_export import (
    ECOSYSTEM_YAML_FIELDS,
    EcosystemPackageExportOptions,
    EcosystemPackageExportStats,
    EcosystemPackageExporter,
)


# ----------------------------------------------------------------------
# Fixtures / builders
# ----------------------------------------------------------------------


def _make_ecosystem(**overrides):
    base = {
        "id": 42,
        "name": "Demo Ecosystem",
        "slug": "demo-ecosystem",
        "description": "An exporter test fixture.",
        "system_prompt": "You are testing.",
        "ecosystem_prompt": "## Ecosystem\n\nA demo.",
        "logo_url": None,
        "cover_photo_url": None,
        "website_url": "https://demo.example",
        "contact_email": "ops@demo.example",
        "access_level": "public",
        "access_config": {"show_agents": True},
        "interaction_policy": {"default_chat_policy": "rate_limited"},
        "rate_limits": {"views_per_hour": 100, "chats_per_hour": 10},
        "default_tools": ["search"],
        "system_agent_default_tools": [],
        "is_active": True,
        "is_platform": False,
        "listed": True,
        "featured": False,
        "verified": False,
        "indexable": True,
        "tags": ["demo", "test"],
        "categories": ["sandbox"],
        "fork_policy": "with_attribution",
        "attribution_required": True,
        "commercial_use_allowed": False,
        "settings": {"theme": {"preset": "forge"}},
        "a2a_enabled": False,
        "a2a_public_discovery": False,
        # State that must NOT appear in the export
        "view_count": 999,
        "interaction_count": 50,
        "fork_count": 3,
        "forked_from_id": None,
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-06-01T00:00:00Z",
        "primary_agent_id": None,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _make_agent(slug: str, **overrides):
    base = {
        "id": hash(slug) & 0xFFFF,
        "slug": slug,
        "name": slug.title(),
        "enabled": True,
        "ecosystem_id": 42,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _fake_db_with_results(
    *,
    agents=(),
    contents=(),
    content_categories=(),
    conversations=(),
    social_subscriptions=(),
    job_templates=(),
    job_releases=(),
    job_installs=(),
    job_assignments=(),
    memberships=(),
    users=(),
    secrets=(),
    prompt_templates=(),
    mcp_definitions=(),
    mcp_instances=(),
    skills=(),
    workflows=(),
    ecosystem=None,
):
    """Build a MagicMock session that returns the right list per ORM class.

    The exporter does ``db.query(Model).filter(...).order_by(...).all()``
    for agents/contents/memberships/secrets/installs/releases/assignments
    and ``db.query(Ecosystem).filter(...).first()`` for the ecosystem
    lookup. We dispatch by class via a registry rather than by introspecting
    filter() args.

    ``users`` is keyed by id via ``db.get(User, id)`` (used by both the
    user-row resolver and the author-agent-slug resolver).
    """
    from modules.models import (
        Agent, AgentJobAssignment, Content, ContentCategory, Conversation,
        Ecosystem, EcosystemSecret, JobInstall, JobRelease, JobTemplate,
        LangGraphWorkflow, MCPServerDefinition, MCPServerInstance, Skill,
        SocialRoomSubscription, SystemPromptTemplate, User,
        UserEcosystemMembership,
    )

    registry = {
        Agent: list(agents),
        Content: list(contents),
        ContentCategory: list(content_categories),
        Conversation: list(conversations),
        SocialRoomSubscription: list(social_subscriptions),
        JobTemplate: list(job_templates),
        JobRelease: list(job_releases),
        JobInstall: list(job_installs),
        AgentJobAssignment: list(job_assignments),
        UserEcosystemMembership: list(memberships),
        EcosystemSecret: list(secrets),
        SystemPromptTemplate: list(prompt_templates),
        MCPServerDefinition: list(mcp_definitions),
        MCPServerInstance: list(mcp_instances),
        Skill: list(skills),
        LangGraphWorkflow: list(workflows),
    }
    users_by_id = {u.id: u for u in users}

    def fake_query(model):
        chain = MagicMock()
        chain.filter.return_value = chain
        chain.order_by.return_value = chain
        if model is Ecosystem:
            chain.first.return_value = ecosystem
            chain.all.return_value = [ecosystem] if ecosystem else []
        else:
            chain.all.return_value = registry.get(model, [])
            chain.first.return_value = (registry.get(model, []) or [None])[0]
        return chain

    def fake_get(model, ident):
        if model is User:
            return users_by_id.get(int(ident))
        return None

    db = MagicMock()
    db.query.side_effect = fake_query
    db.get.side_effect = fake_get
    return db


@pytest.fixture(autouse=True)
def _patch_agent_snapshot():
    """Replace AgentSnapshot.build_minimal so tests don't hit the cascade resolvers.

    AgentSnapshot is unit-tested separately at tests/unit/snapshots/;
    here we only need a deterministic stand-in that returns a dict.

    The exporter does ``from modules.snapshots import AgentSnapshot`` inside
    its build_agent_yaml method, so we patch at the source module where
    the lookup resolves.
    """
    with patch("modules.snapshots.AgentSnapshot") as snap_cls:
        def build_minimal(_db, agent):
            inner = MagicMock()
            inner.to_export_dict.return_value = {
                "name": agent.name,
                "slug": agent.slug,
                "email": getattr(agent, "email", None),
                "enabled": getattr(agent, "enabled", True),
                "is_platform_agent": False,
            }
            return inner

        snap_cls.build_minimal.side_effect = build_minimal
        yield snap_cls


# ----------------------------------------------------------------------
# Pure-function tests (no DB, no FS)
# ----------------------------------------------------------------------


def test_build_ecosystem_yaml_strips_stack_state():
    eco = _make_ecosystem()
    exporter = EcosystemPackageExporter(db=None)
    out = exporter.build_ecosystem_yaml(eco)

    for forbidden in ("id", "view_count", "interaction_count", "fork_count",
                      "created_at", "updated_at", "forked_from_id"):
        assert forbidden not in out, f"{forbidden} must not be exported"

    # All emitted keys must be in the published whitelist.
    for key in out:
        assert key in ECOSYSTEM_YAML_FIELDS, (
            f"Unexpected key {key!r} in ecosystem.yaml; update "
            f"ECOSYSTEM_YAML_FIELDS or strip the field"
        )


def test_build_ecosystem_yaml_drops_none_fields():
    eco = _make_ecosystem(logo_url=None, cover_photo_url=None, website_url=None)
    out = EcosystemPackageExporter(db=None).build_ecosystem_yaml(eco)
    assert "logo_url" not in out
    assert "cover_photo_url" not in out
    assert "website_url" not in out
    # Non-None values still come through.
    assert out["slug"] == "demo-ecosystem"


def test_build_ecosystem_yaml_redacts_email_when_requested():
    eco = _make_ecosystem(contact_email="opscontact@demo.example")
    opts = EcosystemPackageExportOptions(redact_pii=True)
    out = EcosystemPackageExporter(db=None, options=opts).build_ecosystem_yaml(eco)
    assert out["contact_email"] == "op***@demo.example"


def test_default_package_id_uses_slug_and_timestamp():
    package_id = EcosystemPackageExporter._default_package_id("widget-co")
    assert package_id.startswith("ecosystem-widget-co-")
    # YYYYMMDD-HHMMSS suffix = 15 chars
    suffix = package_id.removeprefix("ecosystem-widget-co-")
    assert len(suffix) == 15
    assert suffix[8] == "-"


def test_build_manifest_matches_package_manifest_pydantic():
    """Round-trip: build_manifest output must validate as PackageManifest."""
    from modules.import_package.models import PackageManifest

    eco = _make_ecosystem()
    stats = EcosystemPackageExportStats(
        ecosystems=1, agents=3, documents=5, jobs=2, users=4,
        content_categories=6, social_rooms=3, prompt_templates=4,
        ecosystem_tools=5, skills=7, workflows=2,
        conversations=10, messages=99, memories=15, social_posts=4,
        workflow_executions=3, required_secrets=2,
    )
    manifest = EcosystemPackageExporter(db=None).build_manifest(
        package_id="ecosystem-demo-test",
        ecosystem=eco,
        stats=stats,
    )

    parsed = PackageManifest(**manifest)
    assert parsed.package_id == "ecosystem-demo-test"
    assert parsed.package_type == "ecosystem"
    assert parsed.ecosystems == ["demo-ecosystem"]
    assert parsed.components == {
        "ecosystems": 1, "agents": 3, "documents": 5, "jobs": 2,
        "users": 4, "content_categories": 6, "social_rooms": 3,
        "prompt_templates": 4, "ecosystem_tools": 5,
        "skills": 7, "workflows": 2, "required_secrets": 2,
        "runtime_conversations": 10, "runtime_messages": 99,
        "runtime_memories": 15, "runtime_social_posts": 4,
        "runtime_workflow_executions": 3,
        "document_bodies": 0,
    }


# ----------------------------------------------------------------------
# Full export -> PackageReader round-trip
# ----------------------------------------------------------------------


def test_export_full_roundtrip_through_package_reader(tmp_path):
    """Run the exporter, then load the result with PackageReader.

    This is the load-bearing test: the whole point of the export format
    is that the reader can parse it. If this passes, the import path
    works against this exporter's output.
    """
    from modules.import_package.reader import PackageReader

    eco = _make_ecosystem()
    agents = [_make_agent("alice"), _make_agent("bob"), _make_agent("carol")]
    contents = [
        SimpleNamespace(
            id=1,
            filename="GETTING_STARTED.md",
            title="Getting Started",
            category="documentation",
            tags=["onboarding"],
            agent_id=None,
            created_by_agent_id=None,
            rag_enabled=True,
        ),
        SimpleNamespace(
            id=2,
            filename="ARCHITECTURE.md",
            title="Architecture",
            category="architecture",
            tags=[],
            agent_id=None,
            created_by_agent_id=None,
            rag_enabled=True,
        ),
    ]
    # Job state for a tenant ecosystem: a JobInstall pointing at a
    # JobRelease (which carries the canonical manifest) backed by a
    # JobTemplate, plus an AgentJobAssignment so the seed_assignments
    # field comes through populated.
    job_template = SimpleNamespace(
        id=11, slug="curator", display_name="Curator",
        description="Curates content.", category="content",
        visibility="ecosystem", assignability="any_agent",
        is_published=True,
    )
    job_release = SimpleNamespace(
        id=22, template_id=11, version="1.0.0",
        manifest_json={
            "mcp_requirements": {"requirements": []},
            "tool_policy": {"always_include": []},
        },
    )
    job_install = SimpleNamespace(
        id=33, ecosystem_id=42, release_id=22,
    )
    job_assignment = SimpleNamespace(
        id=44, job_install_id=33, agent_id=agents[0].id,
    )
    db = _fake_db_with_results(
        ecosystem=eco, agents=agents, contents=contents,
        job_templates=[job_template], job_releases=[job_release],
        job_installs=[job_install], job_assignments=[job_assignment],
    )

    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-demo-test"),
    ).export(ecosystem_id=42)

    assert result.success, result.errors
    assert result.stats.agents == 3
    assert result.stats.documents == 2
    assert result.stats.jobs == 1

    package_root = tmp_path / "ecosystem-demo-test"
    assert (package_root / "manifest.json").exists()
    assert (package_root / "ecosystems" / "demo-ecosystem" / "ecosystem.yaml").exists()
    assert (package_root / "ecosystems" / "demo-ecosystem" / "agents" / "alice.yaml").exists()
    assert (package_root / "ecosystems" / "demo-ecosystem" / "agents" / "index.json").exists()
    assert (package_root / "ecosystems" / "demo-ecosystem" / "documents" / "index.json").exists()
    assert (package_root / "ecosystems" / "demo-ecosystem" / "jobs.yaml").exists()

    # Reader can construct against the package root (validates manifest).
    reader = PackageReader(package_root)
    assert reader.is_valid(), reader.validate()
    assert reader.manifest.package_type == "ecosystem"
    assert reader.manifest.package_id == "ecosystem-demo-test"
    assert "demo-ecosystem" in reader.get_ecosystem_slugs()

    # Indexes parse cleanly through their Pydantic models.
    agent_index = reader.get_agent_index("demo-ecosystem")
    assert {entry.slug for entry in agent_index.agents} == {"alice", "bob", "carol"}

    doc_index = reader.get_document_index("demo-ecosystem")
    assert {doc.filename for doc in doc_index.documents} == {
        "GETTING_STARTED.md", "ARCHITECTURE.md",
    }

    job_index = reader.get_job_index("demo-ecosystem")
    assert {entry.slug for entry in job_index.jobs} == {"curator"}

    # Direct YAML inspection: the install-based export carries the
    # canonical manifest fields + seed_assignments back to the seed
    # shape that yaml_importer._import_jobs expects.
    jobs_yaml_path = (
        package_root / "ecosystems" / "demo-ecosystem" / "jobs.yaml"
    )
    job_doc = yaml.safe_load(jobs_yaml_path.read_text(encoding="utf-8"))
    assert isinstance(job_doc, dict) and "jobs" in job_doc
    curator = next(j for j in job_doc["jobs"] if j["slug"] == "curator")
    assert curator["display_name"] == "Curator"
    assert curator["seed_installs"] == ["demo-ecosystem"]
    assert curator["seed_assignments"] == [
        {"ecosystem_slug": "demo-ecosystem", "agent_slug": "alice"},
    ]
    # Release.manifest_json fields round-trip:
    assert curator["mcp_requirements"] == {"requirements": []}
    assert curator["version"] == "1.0.0"

    eco_config = reader.get_ecosystem_config("demo-ecosystem")
    assert eco_config["slug"] == "demo-ecosystem"
    assert eco_config["name"] == "Demo Ecosystem"
    # Stack-bound fields must not be present in the loaded config either.
    assert "id" not in eco_config
    assert "view_count" not in eco_config


def test_export_missing_ecosystem_returns_error(tmp_path):
    db = _fake_db_with_results(ecosystem=None)
    result = EcosystemPackageExporter(db=db, output_dir=str(tmp_path)).export(
        ecosystem_id=9999
    )
    assert not result.success
    assert "9999" in result.errors[0]


def test_export_with_no_agents_documents_or_jobs(tmp_path):
    """A bare ecosystem still produces a valid package."""
    from modules.import_package.reader import PackageReader

    eco = _make_ecosystem(slug="empty-demo")
    db = _fake_db_with_results(ecosystem=eco)
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-empty"),
    ).export(ecosystem_id=42)

    assert result.success, result.errors
    assert result.stats.agents == 0
    assert result.stats.documents == 0
    assert result.stats.jobs == 0
    assert result.stats.users == 0

    reader = PackageReader(tmp_path / "ecosystem-empty")
    assert reader.is_valid(), reader.validate()
    # Empty agent index still readable.
    agent_index = reader.get_agent_index("empty-demo")
    assert agent_index.agents == []


# ----------------------------------------------------------------------
# users.yaml-specific coverage
# ----------------------------------------------------------------------


def _make_user(**overrides):
    base = {
        "id": 1,
        "email": "operator@example.org",
        "username": "operator",
        "first_name": "Op",
        "last_name": "Erator",
        "bio": "Runs the place.",
        "location": "Edge of the platform",
        "website_url": "https://example.org/op",
        "social_links": {"github": "operator"},
        "timezone": "Etc/UTC",
        "ap_federation_enabled": True,
        "ap_discoverable": True,
        "ap_indexable": False,
        "is_verified": True,
        "is_active": True,
        "is_superuser": False,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _make_membership(user_id: int, role: str = "admin"):
    return SimpleNamespace(user_id=user_id, role=role, ecosystem_id=42)


def test_build_user_yaml_carries_identity_and_profile():
    user = _make_user()
    membership = _make_membership(user.id, role="admin")

    out = EcosystemPackageExporter(db=None).build_user_yaml(
        user, membership, ecosystem_slug="demo-ecosystem"
    )

    # Identity columns are always present (matches seed shape).
    assert out["email"] == "operator@example.org"
    assert out["username"] == "operator"
    assert out["role"] == "admin"
    assert out["ecosystem_name"] == "demo-ecosystem"
    # hashed_password is blank by design -- accounts move with their
    # identity, not with their password material.
    assert out["hashed_password"] == ""
    # Profile fields round-trip.
    assert out["bio"] == "Runs the place."
    assert out["ap_federation_enabled"] is True


def test_build_user_yaml_drops_empty_profile_fields():
    user = _make_user(bio=None, location="", social_links=None, website_url=None)
    membership = _make_membership(user.id)
    out = EcosystemPackageExporter(db=None).build_user_yaml(
        user, membership, ecosystem_slug="demo-ecosystem"
    )
    assert "bio" not in out
    assert "location" not in out
    assert "social_links" not in out
    assert "website_url" not in out
    # Identity columns are still emitted regardless.
    assert out["email"] == "operator@example.org"


def test_build_user_yaml_redacts_email_when_requested():
    user = _make_user(email="opscontact@example.org")
    membership = _make_membership(user.id)
    out = EcosystemPackageExporter(
        db=None,
        options=EcosystemPackageExportOptions(redact_pii=True),
    ).build_user_yaml(user, membership, ecosystem_slug="demo-ecosystem")
    assert out["email"] == "op***@example.org"


def test_export_writes_users_yaml_with_memberships(tmp_path):
    """users.yaml lands on disk and PackageReader can still load the package."""
    from modules.import_package.reader import PackageReader

    eco = _make_ecosystem()
    user = _make_user(id=7, email="lead@example.org", username="lead")
    membership = _make_membership(user.id, role="admin")
    db = _fake_db_with_results(
        ecosystem=eco, memberships=[membership], users=[user],
    )

    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-demo-test"),
    ).export(ecosystem_id=42)

    assert result.success, result.errors
    assert result.stats.users == 1

    users_path = (
        tmp_path / "ecosystem-demo-test" / "ecosystems" / "demo-ecosystem" / "users.yaml"
    )
    assert users_path.exists()
    rows = yaml.safe_load(users_path.read_text(encoding="utf-8"))
    assert isinstance(rows, list) and len(rows) == 1
    assert rows[0]["email"] == "lead@example.org"
    assert rows[0]["role"] == "admin"
    assert rows[0]["ecosystem_name"] == "demo-ecosystem"

    # Manifest still validates and the package as a whole is loadable.
    reader = PackageReader(tmp_path / "ecosystem-demo-test")
    assert reader.is_valid(), reader.validate()
    assert reader.manifest.components.get("users") == 1


def test_export_warns_when_membership_user_missing(tmp_path):
    """A membership pointing at a missing User row warns but doesn't abort."""
    eco = _make_ecosystem()
    orphan_membership = _make_membership(user_id=9999, role="member")
    db = _fake_db_with_results(
        ecosystem=eco, memberships=[orphan_membership], users=[],
    )

    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-orphan"),
    ).export(ecosystem_id=42)

    assert result.success, result.errors
    assert result.stats.users == 0
    assert any("9999" in w for w in result.warnings), result.warnings

    # No users.yaml is written when the row list is empty.
    users_path = (
        tmp_path / "ecosystem-orphan" / "ecosystems" / "demo-ecosystem" / "users.yaml"
    )
    assert not users_path.exists()


# ----------------------------------------------------------------------
# social_rooms.yaml
# ----------------------------------------------------------------------


def _make_room(
    *, conv_id: int, slug: str, title: str = None, conv_type: str = "mixed-group",
    metadata: dict = None,
):
    """Build a SimpleNamespace mimicking a Conversation row carrying a seeded room."""
    base_meta = {
        "room_format": "forum",
        "is_public": True,
        "tags": ["public", "lounge"],
        "scope": "ecosystem",
    }
    if metadata:
        base_meta.update(metadata)
    base_meta.setdefault("slug", slug)
    return SimpleNamespace(
        id=conv_id,
        title=title or slug.replace("-", " ").title(),
        conversation_type=conv_type,
        ecosystem_id=42,
        conversation_metadata=base_meta,
    )


def _make_room_subscription(conv_id: int, agent_id: int, role: str = "participant",
                            is_active: bool = True):
    return SimpleNamespace(
        id=hash((conv_id, agent_id)) & 0xFFFF,
        conversation_id=conv_id,
        agent_id=agent_id,
        role=role,
        is_active=is_active,
    )


def test_build_social_room_yaml_carries_identity_and_subscriptions():
    """The seed shape needs slug, type, public flag, and agent_subscriptions."""
    room = _make_room(conv_id=100, slug="clubhaus", title="ClübHaus")
    agents_by_id = {
        1: SimpleNamespace(id=1, slug="clubhaus"),
        2: SimpleNamespace(id=2, slug="curator"),
    }
    subs = [
        _make_room_subscription(100, 1, role="facilitator"),
        _make_room_subscription(100, 2, role="participant"),
    ]
    out = EcosystemPackageExporter(db=None).build_social_room_yaml(
        room, subs, agents_by_id
    )
    assert out is not None
    assert out["slug"] == "clubhaus"
    assert out["display_name"] == "ClübHaus"
    assert out["conversation_type"] == "mixed-group"
    assert out["is_public"] is True
    assert out["room_format"] == "forum"
    assert out["tags"] == ["public", "lounge"]
    assert out["agent_subscriptions"] == [
        {"agent_slug": "clubhaus", "role": "facilitator", "is_facilitator": True},
        {"agent_slug": "curator", "role": "participant"},
    ]


def test_build_social_room_yaml_returns_none_without_slug():
    """Rooms without a stable slug cannot round-trip -- refuse rather than fabricate."""
    room = SimpleNamespace(
        id=999, title="Anonymous",
        conversation_type="mixed-group", conversation_metadata={},
    )
    out = EcosystemPackageExporter(db=None).build_social_room_yaml(room, [], {})
    assert out is None


def test_export_writes_social_rooms_yaml(tmp_path):
    eco = _make_ecosystem()
    agent = _make_agent("clubhaus")
    room = _make_room(conv_id=200, slug="clubhaus")
    sub = _make_room_subscription(200, agent.id, role="facilitator")

    db = _fake_db_with_results(
        ecosystem=eco, agents=[agent],
        conversations=[room], social_subscriptions=[sub],
    )
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-rooms"),
    ).export(ecosystem_id=42)

    assert result.success, result.errors
    assert result.stats.social_rooms == 1

    rooms_path = (
        tmp_path / "ecosystem-rooms" / "ecosystems" / "demo-ecosystem" / "social_rooms.yaml"
    )
    assert rooms_path.exists()
    rows = yaml.safe_load(rooms_path.read_text(encoding="utf-8"))
    assert isinstance(rows, list) and len(rows) == 1
    assert rows[0]["slug"] == "clubhaus"
    # Facilitator marker comes through.
    assert rows[0]["agent_subscriptions"][0]["is_facilitator"] is True


def test_export_skips_ad_hoc_group_conversations_without_room_marker(tmp_path):
    """Group conversations without seed-room metadata are NOT exported as rooms.

    The exporter must not capture every ad-hoc agent-agent multi-party
    conversation; only seeded rooms (marker in conversation_metadata).
    """
    eco = _make_ecosystem()
    seeded_room = _make_room(conv_id=300, slug="real-room")
    ad_hoc = SimpleNamespace(
        id=301, title="Ad-hoc call", conversation_type="mixed-group",
        ecosystem_id=42, conversation_metadata={},  # no room marker
    )
    db = _fake_db_with_results(
        ecosystem=eco, conversations=[seeded_room, ad_hoc],
    )
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-mixed"),
    ).export(ecosystem_id=42)

    assert result.success
    # Only the seeded room exports.
    assert result.stats.social_rooms == 1


def test_export_can_disable_social_rooms_section(tmp_path):
    eco = _make_ecosystem()
    room = _make_room(conv_id=400, slug="suppressed")
    db = _fake_db_with_results(ecosystem=eco, conversations=[room])
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(
            include_social_rooms=False,
            package_id_override="ecosystem-no-rooms",
        ),
    ).export(ecosystem_id=42)

    assert result.success
    assert result.stats.social_rooms == 0
    rooms_path = (
        tmp_path / "ecosystem-no-rooms" / "ecosystems" / "demo-ecosystem"
        / "social_rooms.yaml"
    )
    assert not rooms_path.exists()


# ----------------------------------------------------------------------
# content_categories.yaml
# ----------------------------------------------------------------------


def _make_content_category(slug: str, **overrides):
    base = {
        "id": hash(slug) & 0xFFFF,
        "slug": slug,
        "name": slug.replace("-", " ").title(),
        "description": f"{slug} content",
        "icon": "Article",
        "color": "#2196F3",
        "is_public": True,
        "is_system": False,
        "display_order": 10,
        "default_rag_enabled": True,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_build_content_category_yaml_carries_seed_shape():
    cat = _make_content_category("blog", display_order=5)
    out = EcosystemPackageExporter(db=None).build_content_category_yaml(cat)
    assert out["slug"] == "blog"
    assert out["name"] == "Blog"
    assert out["description"] == "blog content"
    assert out["icon"] == "Article"
    assert out["display_order"] == 5
    assert out["is_public"] is True
    assert out["default_rag_enabled"] is True


def test_build_content_category_yaml_drops_empty_fields():
    cat = _make_content_category("notes", description=None, icon="", color=None)
    out = EcosystemPackageExporter(db=None).build_content_category_yaml(cat)
    assert "description" not in out
    assert "icon" not in out
    assert "color" not in out
    # Required identity fields remain.
    assert out["slug"] == "notes"
    assert out["name"] == "Notes"


def test_export_writes_content_categories_yaml(tmp_path):
    eco = _make_ecosystem()
    categories = [
        _make_content_category("blog", display_order=10),
        _make_content_category("docs", display_order=20),
    ]
    db = _fake_db_with_results(ecosystem=eco, content_categories=categories)

    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-cats"),
    ).export(ecosystem_id=42)

    assert result.success, result.errors
    assert result.stats.content_categories == 2

    cats_path = (
        tmp_path / "ecosystem-cats" / "ecosystems" / "demo-ecosystem"
        / "content_categories.yaml"
    )
    assert cats_path.exists()
    doc = yaml.safe_load(cats_path.read_text(encoding="utf-8"))
    assert isinstance(doc, dict) and "categories" in doc
    assert {c["slug"] for c in doc["categories"]} == {"blog", "docs"}


def test_export_omits_content_categories_yaml_when_none_present(tmp_path):
    """No ContentCategory rows -> no file written. Empty seed files confuse the seeder."""
    eco = _make_ecosystem()
    db = _fake_db_with_results(ecosystem=eco)
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-no-cats"),
    ).export(ecosystem_id=42)

    assert result.success
    assert result.stats.content_categories == 0
    cats_path = (
        tmp_path / "ecosystem-no-cats" / "ecosystems" / "demo-ecosystem"
        / "content_categories.yaml"
    )
    assert not cats_path.exists()


def test_export_can_disable_content_categories_section(tmp_path):
    eco = _make_ecosystem()
    categories = [_make_content_category("blog")]
    db = _fake_db_with_results(ecosystem=eco, content_categories=categories)
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(
            include_content_categories=False,
            package_id_override="ecosystem-no-cats-flag",
        ),
    ).export(ecosystem_id=42)

    assert result.success
    assert result.stats.content_categories == 0
    cats_path = (
        tmp_path / "ecosystem-no-cats-flag" / "ecosystems" / "demo-ecosystem"
        / "content_categories.yaml"
    )
    assert not cats_path.exists()


# ----------------------------------------------------------------------
# jobs.yaml -- install + assignment round-trip
# ----------------------------------------------------------------------


def test_export_jobs_with_no_installs_writes_no_file(tmp_path):
    """If the ecosystem has zero JobInstall rows, jobs.yaml is omitted."""
    eco = _make_ecosystem()
    db = _fake_db_with_results(ecosystem=eco)
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-no-jobs"),
    ).export(ecosystem_id=42)
    assert result.success
    assert result.stats.jobs == 0
    assert not (
        tmp_path / "ecosystem-no-jobs" / "ecosystems" / "demo-ecosystem" / "jobs.yaml"
    ).exists()


def test_export_jobs_warns_when_install_template_missing(tmp_path):
    """An orphan JobInstall (release/template gone) warns rather than crashes."""
    eco = _make_ecosystem()
    orphan_install = SimpleNamespace(id=999, ecosystem_id=42, release_id=12345)
    db = _fake_db_with_results(
        ecosystem=eco, job_installs=[orphan_install],
    )
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-orphan-job"),
    ).export(ecosystem_id=42)
    assert result.success
    assert result.stats.jobs == 0
    assert any("no resolvable template" in w for w in result.warnings), result.warnings


# ----------------------------------------------------------------------
# required_secrets.json (the credential strategy artifact)
# ----------------------------------------------------------------------


def _make_secret(secret_key: str, **overrides):
    base = {
        "id": hash(secret_key) & 0xFFFF,
        "secret_key": secret_key,
        # encrypted_value is intentionally NOT exposed -- the exporter must
        # never read it. We set it here so a mis-implementation that copied
        # the column would fail loudly under assertions below.
        "encrypted_value": "ciphertext-bound-to-source-APP_SECRET",
        "secret_metadata": {"description": "for the test", "namespace": "test"},
        "version": 1,
        "expires_at": None,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_build_required_secrets_list_omits_values():
    """The KEY assertion of this whole subsystem: no ciphertext in the export."""
    secrets = [
        _make_secret("api:openai:OPENAI_API_KEY"),
        _make_secret("mcp:slack:SLACK_BOT_TOKEN", version=3),
    ]
    listing = EcosystemPackageExporter(db=None).build_required_secrets_list(
        secrets, ecosystem_slug="demo-ecosystem"
    )

    assert listing["ecosystem_slug"] == "demo-ecosystem"
    assert listing["format_version"]
    assert "APP_SECRET" in listing["policy"], (
        "policy string must remind operators that values are env-bound"
    )

    assert len(listing["secrets_required"]) == 2
    for entry in listing["secrets_required"]:
        assert "secret_key" in entry
        # No value column ever appears in the sidecar, by any name.
        for forbidden in ("encrypted_value", "value", "plaintext", "raw_value"):
            assert forbidden not in entry, (
                f"required_secrets must never leak {forbidden!r} -- "
                f"encryption is APP_SECRET-bound and not portable"
            )


def test_export_writes_required_secrets_json(tmp_path):
    eco = _make_ecosystem()
    secrets = [
        _make_secret("api:openai:OPENAI_API_KEY"),
        _make_secret("mcp:slack:SLACK_BOT_TOKEN", version=3),
    ]
    db = _fake_db_with_results(ecosystem=eco, secrets=secrets)

    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-demo-test"),
    ).export(ecosystem_id=42)

    assert result.success, result.errors
    assert result.stats.required_secrets == 2

    artifact = (
        tmp_path / "ecosystem-demo-test" / "ecosystems" / "demo-ecosystem"
        / "required_secrets.json"
    )
    assert artifact.exists()
    data = json.loads(artifact.read_text(encoding="utf-8"))
    keys = {row["secret_key"] for row in data["secrets_required"]}
    assert keys == {"api:openai:OPENAI_API_KEY", "mcp:slack:SLACK_BOT_TOKEN"}
    # Sanity check: the ciphertext from _make_secret() must not appear.
    assert "ciphertext-bound-to-source-APP_SECRET" not in artifact.read_text(
        encoding="utf-8"
    )

    # Warning surfaces the count so the operator notices.
    assert any("2 secret KEYS" in w for w in result.warnings), result.warnings


def test_export_writes_empty_required_secrets_when_none_present(tmp_path):
    """No secrets -> still produce the sidecar with an empty list."""
    eco = _make_ecosystem()
    db = _fake_db_with_results(ecosystem=eco)
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-no-secrets"),
    ).export(ecosystem_id=42)

    assert result.success
    artifact = (
        tmp_path / "ecosystem-no-secrets" / "ecosystems" / "demo-ecosystem"
        / "required_secrets.json"
    )
    assert artifact.exists()
    data = json.loads(artifact.read_text(encoding="utf-8"))
    assert data["secrets_required"] == []


def test_export_can_disable_required_secrets_section(tmp_path):
    eco = _make_ecosystem()
    db = _fake_db_with_results(ecosystem=eco, secrets=[_make_secret("k")])
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(
            include_required_secrets=False,
            package_id_override="ecosystem-no-secret-listing",
        ),
    ).export(ecosystem_id=42)

    assert result.success
    artifact = (
        tmp_path / "ecosystem-no-secret-listing" / "ecosystems"
        / "demo-ecosystem" / "required_secrets.json"
    )
    assert not artifact.exists()


# ----------------------------------------------------------------------
# CLI argument parser
# ----------------------------------------------------------------------


def test_cli_parser_maps_flags_to_options():
    """A spot-check that the CLI flags toggle the right knobs.

    The parser is tested rather than `main()` so we don't have to mock
    out SessionLocal -- option-mapping is the part most likely to drift
    when flags get added.
    """
    from modules.export.ecosystem_package_export import _build_argument_parser

    args = _build_argument_parser().parse_args(
        [
            "--ecosystem-id", "7",
            "--output-dir", "/tmp/out",
            "--no-agents",
            "--no-users",
            "--no-content-categories",
            "--no-social-rooms",
            "--no-prompt-templates",
            "--no-ecosystem-tools",
            "--no-skills",
            "--no-workflows",
            "--include-runtime",
            "--include-document-bodies",
            "--bundle",
            "--no-required-secrets",
            "--redact-pii",
            "--package-id", "demo-pkg",
        ]
    )
    assert args.ecosystem_id == 7
    assert args.output_dir == "/tmp/out"
    assert args.package_id == "demo-pkg"
    assert args.no_agents is True
    assert args.no_documents is False
    assert args.no_jobs is False
    assert args.no_users is True
    assert args.no_content_categories is True
    assert args.no_social_rooms is True
    assert args.no_prompt_templates is True
    assert args.no_ecosystem_tools is True
    assert args.no_skills is True
    assert args.no_workflows is True
    assert args.include_runtime is True
    assert args.include_document_bodies is True
    assert args.bundle is True
    assert args.no_required_secrets is True
    assert args.redact_pii is True


def test_cli_parser_requires_ecosystem_id():
    from modules.export.ecosystem_package_export import _build_argument_parser

    with pytest.raises(SystemExit):
        _build_argument_parser().parse_args(["--output-dir", "/tmp"])


def test_export_can_disable_users_section(tmp_path):
    eco = _make_ecosystem()
    user = _make_user()
    db = _fake_db_with_results(
        ecosystem=eco, memberships=[_make_membership(user.id)], users=[user],
    )

    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(
            include_users=False,
            package_id_override="ecosystem-no-users",
        ),
    ).export(ecosystem_id=42)

    assert result.success
    assert result.stats.users == 0
    users_path = (
        tmp_path / "ecosystem-no-users" / "ecosystems" / "demo-ecosystem" / "users.yaml"
    )
    assert not users_path.exists()

# ----------------------------------------------------------------------
# prompt_templates.yaml
# ----------------------------------------------------------------------


def _make_prompt_template(key, **overrides):
    base = {
        "id": hash(key) & 0xFFFF,
        "template_key": key,
        "template_type": "analysis",
        "name": key.replace(".", " ").replace("_", " ").title(),
        "description": f"Template {key}",
        "content": "Hello {name}. Reasoning: {goal}.",
        "variables": ["name", "goal"],
        "is_system_template": False,
        "ecosystem_id": 42,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_build_prompt_template_yaml_carries_seed_shape():
    tpl = _make_prompt_template("analysis.standard")
    out = EcosystemPackageExporter(db=None).build_prompt_template_yaml(tpl)
    assert out["template_key"] == "analysis.standard"
    assert out["name"]
    assert out["content"].startswith("Hello {name}")
    assert out["template_type"] == "analysis"
    assert out["variables"] == ["name", "goal"]


def test_build_prompt_template_yaml_drops_empty_optional_fields():
    tpl = _make_prompt_template(
        "checkin.agent",
        template_type=None, description="", variables=None,
        is_system_template=False,
    )
    out = EcosystemPackageExporter(db=None).build_prompt_template_yaml(tpl)
    assert "template_type" not in out
    assert "description" not in out
    assert "variables" not in out
    # is_system_template == False is falsy but explicit; current builder drops it.
    # Required fields stay.
    assert out["template_key"] == "checkin.agent"
    assert out["content"]


def test_export_writes_prompt_templates_yaml(tmp_path):
    eco = _make_ecosystem()
    templates = [
        _make_prompt_template("analysis.standard"),
        _make_prompt_template("checkin.daily"),
    ]
    db = _fake_db_with_results(ecosystem=eco, prompt_templates=templates)

    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-tpls"),
    ).export(ecosystem_id=42)

    assert result.success, result.errors
    assert result.stats.prompt_templates == 2

    path = (
        tmp_path / "ecosystem-tpls" / "ecosystems" / "demo-ecosystem"
        / "prompt_templates.yaml"
    )
    assert path.exists()
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(doc, list) and len(doc) == 2
    assert {t["template_key"] for t in doc} == {"analysis.standard", "checkin.daily"}


def test_export_omits_prompt_templates_yaml_when_none(tmp_path):
    eco = _make_ecosystem()
    db = _fake_db_with_results(ecosystem=eco)
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-no-tpls"),
    ).export(ecosystem_id=42)

    assert result.success
    assert result.stats.prompt_templates == 0
    assert not (
        tmp_path / "ecosystem-no-tpls" / "ecosystems" / "demo-ecosystem"
        / "prompt_templates.yaml"
    ).exists()


def test_export_can_disable_prompt_templates_section(tmp_path):
    eco = _make_ecosystem()
    templates = [_make_prompt_template("analysis.standard")]
    db = _fake_db_with_results(ecosystem=eco, prompt_templates=templates)
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(
            include_prompt_templates=False,
            package_id_override="ecosystem-no-tpls-flag",
        ),
    ).export(ecosystem_id=42)

    assert result.success
    assert result.stats.prompt_templates == 0
    assert not (
        tmp_path / "ecosystem-no-tpls-flag" / "ecosystems" / "demo-ecosystem"
        / "prompt_templates.yaml"
    ).exists()


# ----------------------------------------------------------------------
# ecosystem_tools.yaml
# ----------------------------------------------------------------------


def _make_mcp_definition(name, **overrides):
    base = {
        "id": hash(name) & 0xFFFF,
        "name": name,
        "display_name": name.replace("-", " ").title(),
        "scope": "ecosystem",
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _make_mcp_instance(name, definition_id, **overrides):
    base = {
        "id": hash(name) & 0xFFFF,
        "instance_name": name,
        "ecosystem_id": 42,
        "definition_id": definition_id,
        "enabled": True,
        "status": "running",
        "scope": "ecosystem",
        "container_name": f"mcp-{name}",
        "oauth_status": None,
        "capability_metadata": None,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_build_ecosystem_tool_yaml_carries_definition_and_instance():
    defn = _make_mcp_definition("memory")
    inst = _make_mcp_instance("memory", defn.id)
    out = EcosystemPackageExporter(db=None).build_ecosystem_tool_yaml(inst, defn)
    assert out["definition_name"] == "memory"
    assert out["instance_name"] == "memory"
    assert out["display_name"] == "Memory"
    assert out["enabled"] is True
    assert out["status"] == "running"
    assert out["container_name"] == "mcp-memory"


def test_build_ecosystem_tool_yaml_returns_none_without_definition():
    """An instance whose definition is missing on the target stack cannot round-trip."""
    inst = _make_mcp_instance("orphan", definition_id=9999)
    out = EcosystemPackageExporter(db=None).build_ecosystem_tool_yaml(inst, None)
    assert out is None


def test_export_writes_ecosystem_tools_yaml(tmp_path):
    eco = _make_ecosystem()
    defns = [
        _make_mcp_definition("memory"),
        _make_mcp_definition("content"),
    ]
    insts = [
        _make_mcp_instance("memory", defns[0].id),
        _make_mcp_instance("content", defns[1].id),
    ]
    db = _fake_db_with_results(
        ecosystem=eco, mcp_definitions=defns, mcp_instances=insts,
    )

    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-mcp"),
    ).export(ecosystem_id=42)

    assert result.success, result.errors
    assert result.stats.ecosystem_tools == 2

    path = (
        tmp_path / "ecosystem-mcp" / "ecosystems" / "demo-ecosystem"
        / "ecosystem_tools.yaml"
    )
    assert path.exists()
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(doc, dict) and "instances" in doc
    assert {row["definition_name"] for row in doc["instances"]} == {"memory", "content"}


def test_export_omits_ecosystem_tools_yaml_when_none(tmp_path):
    eco = _make_ecosystem()
    db = _fake_db_with_results(ecosystem=eco)
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-no-mcp"),
    ).export(ecosystem_id=42)

    assert result.success
    assert result.stats.ecosystem_tools == 0
    assert not (
        tmp_path / "ecosystem-no-mcp" / "ecosystems" / "demo-ecosystem"
        / "ecosystem_tools.yaml"
    ).exists()


def test_export_skips_orphan_mcp_instances(tmp_path):
    """Instances whose definition can't be resolved are dropped, not crashed."""
    eco = _make_ecosystem()
    orphan = _make_mcp_instance("phantom", definition_id=99999)
    db = _fake_db_with_results(
        ecosystem=eco, mcp_definitions=[], mcp_instances=[orphan],
    )
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-phantom"),
    ).export(ecosystem_id=42)

    assert result.success
    assert result.stats.ecosystem_tools == 0
    assert not (
        tmp_path / "ecosystem-phantom" / "ecosystems" / "demo-ecosystem"
        / "ecosystem_tools.yaml"
    ).exists()


def test_export_can_disable_ecosystem_tools_section(tmp_path):
    eco = _make_ecosystem()
    defn = _make_mcp_definition("memory")
    inst = _make_mcp_instance("memory", defn.id)
    db = _fake_db_with_results(
        ecosystem=eco, mcp_definitions=[defn], mcp_instances=[inst],
    )
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(
            include_ecosystem_tools=False,
            package_id_override="ecosystem-no-mcp-flag",
        ),
    ).export(ecosystem_id=42)

    assert result.success
    assert result.stats.ecosystem_tools == 0
    assert not (
        tmp_path / "ecosystem-no-mcp-flag" / "ecosystems" / "demo-ecosystem"
        / "ecosystem_tools.yaml"
    ).exists()


# ----------------------------------------------------------------------
# skills + workflows
# ----------------------------------------------------------------------


def _make_skill(slug, **overrides):
    base = {
        "id": hash(slug) & 0xFFFF,
        "slug": slug,
        "name": slug.replace("-", " ").title(),
        "description": f"Skill {slug}",
        "category": "operations",
        "prompt_template": f"Do {slug}.",
        "input_schema": {"type": "object"},
        "output_schema": None,
        "output_format": "json",
        "required_tools": [],
        "required_capabilities": ["content.search"],
        "visibility": "ecosystem",
        "is_active": True,
        "is_published": False,
        "fork_policy": "disabled",
        "tags": ["test"],
        "version": 1,
        "author": "tester",
        "icon": None,
        "ecosystem_id": 42,
        "is_system": False,
        "source_registry": None,
        "source_slug": None,
        "source_version": None,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _make_workflow(slug, **overrides):
    base = {
        "id": hash(slug) & 0xFFFF,
        "slug": slug,
        "name": slug.replace("-", " ").title(),
        "description": f"Workflow {slug}",
        "workflow_category": "automation",
        "schedule_cron": None,
        "reactflow_definition": {"nodes": []},
        "langgraph_definition": {"steps": []},
        "input_schema": None,
        "output_schema": None,
        "is_active": True,
        "is_public": False,
        "is_system": False,
        "timeout_seconds": 60,
        "max_retries": 0,
        "conversation_integration": False,
        "can_be_called_as_subworkflow": False,
        "version": 1,
        "ecosystem_id": 42,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_build_skill_yaml_carries_required_and_optional_fields():
    skill = _make_skill("analyze-logs")
    out = EcosystemPackageExporter(db=None).build_skill_yaml(skill)
    assert out["slug"] == "analyze-logs"
    assert out["name"] == "Analyze Logs"
    assert out["category"] == "operations"
    assert out["prompt_template"].startswith("Do analyze-logs")
    assert out["required_capabilities"] == ["content.search"]


def test_build_skill_yaml_carries_source_block_when_imported():
    skill = _make_skill(
        "mcp-browserbase",
        source_registry="mcp-registry",
        source_slug="mcp-browserbase",
        source_version="0.4.1",
    )
    out = EcosystemPackageExporter(db=None).build_skill_yaml(skill)
    assert out["source"] == {
        "registry": "mcp-registry",
        "slug": "mcp-browserbase",
        "version": "0.4.1",
    }


def test_build_workflow_yaml_carries_definitions():
    workflow = _make_workflow("nightly-roll-up")
    out = EcosystemPackageExporter(db=None).build_workflow_yaml(workflow)
    assert out["slug"] == "nightly-roll-up"
    assert out["workflow_category"] == "automation"
    assert out["reactflow_definition"] == {"nodes": []}
    assert out["langgraph_definition"] == {"steps": []}
    assert out["timeout_seconds"] == 60


def test_export_writes_skills_per_category(tmp_path):
    eco = _make_ecosystem()
    skills = [
        _make_skill("analyze-logs"),  # category=operations by default
        _make_skill("write-report", category="document-creation"),
    ]
    db = _fake_db_with_results(ecosystem=eco, skills=skills)
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-skills"),
    ).export(ecosystem_id=42)

    assert result.success, result.errors
    assert result.stats.skills == 2

    skills_dir = (
        tmp_path / "ecosystem-skills" / "ecosystems" / "demo-ecosystem" / "skills"
    )
    assert (skills_dir / "operations" / "analyze-logs.yaml").exists()
    assert (skills_dir / "document-creation" / "write-report.yaml").exists()


def test_export_writes_workflows_yaml_per_slug(tmp_path):
    eco = _make_ecosystem()
    workflows = [
        _make_workflow("nightly-roll-up"),
        _make_workflow("incident-comms"),
    ]
    db = _fake_db_with_results(ecosystem=eco, workflows=workflows)
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-wfs"),
    ).export(ecosystem_id=42)

    assert result.success, result.errors
    assert result.stats.workflows == 2

    wf_dir = (
        tmp_path / "ecosystem-wfs" / "ecosystems" / "demo-ecosystem" / "workflows"
    )
    assert (wf_dir / "nightly-roll-up.yaml").exists()
    assert (wf_dir / "incident-comms.yaml").exists()


def test_export_can_disable_skills_and_workflows(tmp_path):
    eco = _make_ecosystem()
    db = _fake_db_with_results(
        ecosystem=eco,
        skills=[_make_skill("analyze-logs")],
        workflows=[_make_workflow("nightly-roll-up")],
    )
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(
            include_skills=False, include_workflows=False,
            package_id_override="ecosystem-no-sk-wf",
        ),
    ).export(ecosystem_id=42)

    assert result.success
    assert result.stats.skills == 0
    assert result.stats.workflows == 0
    root = tmp_path / "ecosystem-no-sk-wf" / "ecosystems" / "demo-ecosystem"
    assert not (root / "skills").exists()
    assert not (root / "workflows").exists()


# ----------------------------------------------------------------------
# runtime data integration
# ----------------------------------------------------------------------


def test_export_skips_runtime_by_default(tmp_path):
    """include_runtime defaults to False -- runtime/ must NOT appear."""
    eco = _make_ecosystem()
    db = _fake_db_with_results(ecosystem=eco)
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-noruntime"),
    ).export(ecosystem_id=42)

    assert result.success
    assert result.stats.conversations == 0
    runtime_dir = (
        tmp_path / "ecosystem-noruntime" / "ecosystems" / "demo-ecosystem" / "runtime"
    )
    assert not runtime_dir.exists()


def test_export_invokes_runtime_exporter_when_enabled(tmp_path):
    """With include_runtime=True, we call RuntimeDataExporter and roll up stats.

    Patches RuntimeDataExporter at the import site so the test doesn't
    require any DB -- it only verifies the integration plumbing.
    """
    eco = _make_ecosystem()
    db = _fake_db_with_results(ecosystem=eco)

    fake_stats = MagicMock(
        conversations=12,
        messages=120,
        memories=4,
        social_posts=2,
        workflow_executions=1,
        errors=[],
    )
    fake_exporter_instance = MagicMock()
    fake_exporter_instance.export_all.return_value = fake_stats

    with patch(
        "modules.export.runtime_data_export.RuntimeDataExporter",
        return_value=fake_exporter_instance,
    ) as runtime_cls:
        result = EcosystemPackageExporter(
            db=db, output_dir=str(tmp_path),
            options=EcosystemPackageExportOptions(
                include_runtime=True,
                package_id_override="ecosystem-runtime",
            ),
        ).export(ecosystem_id=42)

    assert result.success, result.errors
    # Constructor was called with the runtime/ subdir as the output path.
    runtime_cls.assert_called_once()
    call_args = runtime_cls.call_args
    output_dir_arg = call_args.args[2] if len(call_args.args) >= 3 else call_args.kwargs.get("output_dir")
    assert "runtime" in str(output_dir_arg)

    # Stats rolled up correctly.
    assert result.stats.conversations == 12
    assert result.stats.messages == 120
    assert result.stats.memories == 4
    assert result.stats.social_posts == 2
    assert result.stats.workflow_executions == 1


def test_export_runtime_failure_warns_but_does_not_abort(tmp_path):
    """If runtime export blows up, the package still ships with config."""
    eco = _make_ecosystem()
    db = _fake_db_with_results(ecosystem=eco)

    with patch(
        "modules.export.runtime_data_export.RuntimeDataExporter",
        side_effect=RuntimeError("vector store timeout"),
    ):
        result = EcosystemPackageExporter(
            db=db, output_dir=str(tmp_path),
            options=EcosystemPackageExportOptions(
                include_runtime=True,
                package_id_override="ecosystem-runtime-fail",
            ),
        ).export(ecosystem_id=42)

    assert result.success
    assert any("runtime" in w for w in result.warnings), result.warnings


# ----------------------------------------------------------------------
# document body extraction
# ----------------------------------------------------------------------


def test_documents_emits_warning_when_bodies_disabled(tmp_path):
    """Default (include_document_bodies=False) emits the heads-up warning."""
    eco = _make_ecosystem()
    contents = [SimpleNamespace(
        id=1, filename="GETTING_STARTED.md", title="Get Started",
        category="documentation", tags=[], agent_id=None,
        created_by_agent_id=None, rag_enabled=True,
        path="eco/42/documentation/GETTING_STARTED.md",
    )]
    db = _fake_db_with_results(ecosystem=eco, contents=contents)
    result = EcosystemPackageExporter(
        db=db, output_dir=str(tmp_path),
        options=EcosystemPackageExportOptions(package_id_override="ecosystem-doc-meta"),
    ).export(ecosystem_id=42)

    assert result.success
    assert result.stats.documents == 1
    assert result.stats.document_bodies == 0
    assert any("include_document_bodies" in w for w in result.warnings), result.warnings


def test_document_bodies_extracted_when_enabled(tmp_path):
    """include_document_bodies=True -> FileStorageService is invoked + file written."""
    import io

    eco = _make_ecosystem()
    contents = [
        SimpleNamespace(
            id=1, filename="GETTING_STARTED.md", title="Get Started",
            category="documentation", tags=[], agent_id=None,
            created_by_agent_id=None, rag_enabled=True,
            path="eco/42/documentation/GETTING_STARTED.md",
        ),
        SimpleNamespace(
            id=2, filename="ARCHITECTURE.md", title="Architecture",
            category="architecture", tags=[], agent_id=None,
            created_by_agent_id=None, rag_enabled=True,
            path="eco/42/architecture/ARCHITECTURE.md",
        ),
    ]
    db = _fake_db_with_results(ecosystem=eco, contents=contents)

    fake_service = MagicMock()

    async def fake_download(key, provider_name=None):
        return io.BytesIO(f"# Body for {key}".encode("utf-8"))

    fake_service.download_file_by_key.side_effect = fake_download

    with patch(
        "modules.services.file_storage_service.FileStorageService",
        return_value=fake_service,
    ) as service_cls:
        result = EcosystemPackageExporter(
            db=db, output_dir=str(tmp_path),
            options=EcosystemPackageExportOptions(
                include_document_bodies=True,
                package_id_override="ecosystem-doc-bodies",
            ),
        ).export(ecosystem_id=42)

    assert result.success, result.errors
    assert result.stats.documents == 2
    assert result.stats.document_bodies == 2
    docs_dir = (
        tmp_path / "ecosystem-doc-bodies" / "ecosystems" / "demo-ecosystem" / "documents"
    )
    assert (docs_dir / "documentation" / "GETTING_STARTED.md").exists()
    assert (docs_dir / "architecture" / "ARCHITECTURE.md").exists()
    # FileStorageService was constructed once with the right ecosystem id.
    service_cls.assert_called_once()


def test_document_body_failures_warn_and_continue(tmp_path):
    """Bodies that fail to download warn; the rest still ship."""
    import io

    eco = _make_ecosystem()
    contents = [
        SimpleNamespace(
            id=1, filename="ok.md", title="OK", category="documentation",
            tags=[], agent_id=None, created_by_agent_id=None, rag_enabled=True,
            path="eco/42/documentation/ok.md",
        ),
        SimpleNamespace(
            id=2, filename="missing.md", title="Missing", category="documentation",
            tags=[], agent_id=None, created_by_agent_id=None, rag_enabled=True,
            path="eco/42/documentation/missing.md",
        ),
        SimpleNamespace(
            id=3, filename="binary.bin", title="Binary", category="general",
            tags=[], agent_id=None, created_by_agent_id=None, rag_enabled=True,
            path="eco/42/general/binary.bin",
        ),
    ]
    db = _fake_db_with_results(ecosystem=eco, contents=contents)

    fake_service = MagicMock()

    async def fake_download(key, provider_name=None):
        if "missing" in key:
            return None
        if "binary" in key:
            return io.BytesIO(b"\xff\xfe\x00\x01\x02 not utf8")
        return io.BytesIO(b"OK body")

    fake_service.download_file_by_key.side_effect = fake_download

    with patch(
        "modules.services.file_storage_service.FileStorageService",
        return_value=fake_service,
    ):
        result = EcosystemPackageExporter(
            db=db, output_dir=str(tmp_path),
            options=EcosystemPackageExportOptions(
                include_document_bodies=True,
                package_id_override="ecosystem-doc-partials",
            ),
        ).export(ecosystem_id=42)

    assert result.success
    assert result.stats.documents == 3
    assert result.stats.document_bodies == 1  # only OK extracted
    # Two warnings: missing + binary.
    assert sum(1 for w in result.warnings if "document body" in w) == 2
    docs_dir = (
        tmp_path / "ecosystem-doc-partials" / "ecosystems" / "demo-ecosystem" / "documents"
    )
    assert (docs_dir / "documentation" / "ok.md").exists()
    assert not (docs_dir / "documentation" / "missing.md").exists()
    assert not (docs_dir / "general" / "binary.bin").exists()


# ----------------------------------------------------------------------
# bundle_package() -- wraps a package dir into EcosystemImporter ZIP shape
# ----------------------------------------------------------------------


def test_bundle_package_writes_zip_with_importer_layout(tmp_path):
    """Bundle a synthetic package dir; verify the importer-compatible
    layout (``bundle-name/packages/platform/...``) inside the ZIP."""
    import zipfile

    from modules.export.ecosystem_package_export import bundle_package

    # Build a tiny package directory by hand.
    pkg_dir = tmp_path / "ecosystem-fixture-001"
    (pkg_dir / "ecosystems" / "demo").mkdir(parents=True)
    (pkg_dir / "manifest.json").write_text(
        '{"format_version": "1.0", "package_id": "ecosystem-fixture-001",'
        ' "display_name": "fixture", "description": "x", "version": "1.0.0",'
        ' "package_type": "ecosystem"}',
        encoding="utf-8",
    )
    (pkg_dir / "ecosystems" / "demo" / "ecosystem.yaml").write_text(
        "name: demo\nslug: demo\n", encoding="utf-8",
    )

    out_zip = bundle_package(pkg_dir)
    assert out_zip.exists()
    assert out_zip.suffix == ".zip"

    with zipfile.ZipFile(out_zip, "r") as zf:
        names = sorted(zf.namelist())

    # The importer expects packages/platform/ to be the root of the package
    # tree inside the bundle dir. Confirm.
    assert "ecosystem-fixture-001/packages/platform/manifest.json" in names
    assert any(
        n.endswith("ecosystems/demo/ecosystem.yaml") for n in names
    ), names


def test_bundle_package_missing_manifest_raises(tmp_path):
    from modules.export.ecosystem_package_export import bundle_package

    empty = tmp_path / "ecosystem-empty"
    empty.mkdir()
    with pytest.raises(FileNotFoundError, match="manifest"):
        bundle_package(empty)


def test_bundle_package_missing_directory_raises(tmp_path):
    from modules.export.ecosystem_package_export import bundle_package

    with pytest.raises(FileNotFoundError, match="package directory"):
        bundle_package(tmp_path / "does-not-exist")


def test_bundle_package_custom_output_and_bundle_name(tmp_path):
    import zipfile

    from modules.export.ecosystem_package_export import bundle_package

    pkg_dir = tmp_path / "src-pkg"
    pkg_dir.mkdir()
    (pkg_dir / "manifest.json").write_text("{}", encoding="utf-8")

    custom_out = tmp_path / "nested" / "custom.zip"
    bundle_package(pkg_dir, output_zip=custom_out, bundle_name="my-bundle")

    assert custom_out.exists()
    with zipfile.ZipFile(custom_out, "r") as zf:
        names = zf.namelist()
    assert "my-bundle/packages/platform/manifest.json" in names


# ----------------------------------------------------------------------
# primary_agent_name / primary_agent_slug resolution
# ----------------------------------------------------------------------


def test_ecosystem_yaml_emits_primary_agent_name_and_slug():
    """Required by the platform validator -- not emitting it broke install."""
    eco = _make_ecosystem(primary_agent_id=999)
    agent = _make_agent("primary", id=999)
    agent.name = "Primary Agent"
    # Plain mock that returns the agent for db.get(Agent, 999).
    db = MagicMock()
    db.get.return_value = agent
    out = EcosystemPackageExporter(db=db).build_ecosystem_yaml(eco)
    assert out["primary_agent_name"] == "Primary Agent"
    assert out["primary_agent_slug"] == "primary"


def test_ecosystem_yaml_handles_missing_primary_agent_gracefully():
    """primary_agent_id pointing at a missing row -> just skip the field."""
    eco = _make_ecosystem(primary_agent_id=9999)
    db = MagicMock()
    db.get.return_value = None
    out = EcosystemPackageExporter(db=db).build_ecosystem_yaml(eco)
    assert "primary_agent_name" not in out
    assert "primary_agent_slug" not in out


def test_ecosystem_yaml_no_primary_agent_id_no_lookup():
    """Ecosystems with no primary_agent_id never query the DB."""
    eco = _make_ecosystem(primary_agent_id=None)
    db = MagicMock()
    EcosystemPackageExporter(db=db).build_ecosystem_yaml(eco)
    db.get.assert_not_called()


def test_ecosystem_yaml_pure_builder_works_without_db():
    """db=None is supported for pure-function tests; just skip the lookup."""
    eco = _make_ecosystem(primary_agent_id=42)
    out = EcosystemPackageExporter(db=None).build_ecosystem_yaml(eco)
    assert "primary_agent_name" not in out  # db=None, skipped silently

