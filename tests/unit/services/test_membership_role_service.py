"""
Unit tests for MembershipRoleService.

These tests exercise the service logic without touching a real DB session
— mock sessions are used so the suite runs even on an empty database and
the tests stay fast.  The contract under test:

- System-role protection on writes (requires allow_system=True, which the
  API layer only sets for superusers).
- Slug conflict detection on create.
- "Role in use" guard on delete — refuses when any membership still
  references the role.
- Cascade shadowing on list_available — ecosystem-scoped rows override
  system rows with the same slug.
- count_members returns 0 when no memberships reference the role.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from modules.services.membership_role_service import (
    MembershipRoleService,
    RoleInUseError,
    RoleNotFoundError,
    RoleSlugConflictError,
    SystemRoleMutationError,
)


def _make_role(
    *,
    id: int,
    slug: str,
    access_tier: str = "member",
    is_system: bool = False,
    ecosystem_id: int | None = None,
    sort_order: int = 100,
    display_name: str | None = None,
    badge_color: str = "default",
    badge_icon: str | None = None,
    role_config: dict | None = None,
    is_active: bool = True,
    description: str | None = None,
):
    """Produce a SimpleNamespace that mimics an EcosystemMembershipRole row."""
    return SimpleNamespace(
        id=id,
        slug=slug,
        display_name=display_name or slug.replace("_", " ").title(),
        description=description,
        access_tier=access_tier,
        ecosystem_id=ecosystem_id,
        badge_color=badge_color,
        badge_icon=badge_icon,
        role_config=role_config or {},
        is_system=is_system,
        is_active=is_active,
        sort_order=sort_order,
        created_at=None,
        updated_at=None,
        to_dict=lambda: {
            "id": id,
            "slug": slug,
            "display_name": display_name or slug.replace("_", " ").title(),
            "description": description,
            "access_tier": access_tier,
            "ecosystem_id": ecosystem_id,
            "badge_color": badge_color,
            "badge_icon": badge_icon,
            "role_config": role_config or {},
            "is_system": is_system,
            "is_active": is_active,
            "sort_order": sort_order,
        },
    )


@pytest.fixture
def service():
    """Service instance with a mock DB.  The `db` is accessible for tests
    that need to assert on .add/.commit/.delete calls."""
    mock_db = MagicMock()
    return MembershipRoleService(db=mock_db, ecosystem_id=42)


# ---------------------------------------------------------------------------
# list_available — cascade shadowing


class TestListAvailable:
    def test_merges_system_and_ecosystem_rows(self, service):
        system_intern = _make_role(id=1, slug="intern", ecosystem_id=None, is_system=True)
        custom_game_master = _make_role(
            id=2, slug="game_master", ecosystem_id=42, sort_order=25
        )
        query = service.db.query.return_value
        query.filter.return_value.all.return_value = [system_intern, custom_game_master]
        query.filter.return_value.filter.return_value.all.return_value = [
            system_intern,
            custom_game_master,
        ]

        # Include_inactive path: first filter returns both rows directly.
        result = service.list_available(include_inactive=True)

        slugs = {r.slug for r in result}
        assert slugs == {"intern", "game_master"}

    def test_ecosystem_row_shadows_system_row_with_same_slug(self, service):
        """When ecosystem & system rows share a slug, the ecosystem row wins."""
        system_owner = _make_role(
            id=1, slug="owner", ecosystem_id=None, is_system=True, sort_order=10
        )
        custom_owner = _make_role(
            id=2, slug="owner", ecosystem_id=42, is_system=False, sort_order=10
        )
        query = service.db.query.return_value
        query.filter.return_value.all.return_value = [system_owner, custom_owner]
        query.filter.return_value.filter.return_value.all.return_value = [
            system_owner,
            custom_owner,
        ]

        result = service.list_available(include_inactive=True)

        # Exactly one entry for 'owner', and it's the ecosystem-scoped one.
        owner_rows = [r for r in result if r.slug == "owner"]
        assert len(owner_rows) == 1
        assert owner_rows[0].ecosystem_id == 42
        assert owner_rows[0].is_system is False


# ---------------------------------------------------------------------------
# create_ecosystem_role


class TestCreateRole:
    def test_creates_new_row(self, service):
        # No existing ecosystem row for the slug
        service.db.query.return_value.filter.return_value.first.return_value = None

        role = service.create_ecosystem_role(
            slug="beta_tester",
            display_name="Beta Tester",
            access_tier="member",
        )

        service.db.add.assert_called_once()
        service.db.commit.assert_called_once()
        added = service.db.add.call_args[0][0]
        assert added.slug == "beta_tester"
        assert added.ecosystem_id == 42
        assert added.is_system is False

    def test_conflict_on_duplicate_slug(self, service):
        existing = _make_role(id=99, slug="beta_tester", ecosystem_id=42)
        service.db.query.return_value.filter.return_value.first.return_value = existing

        with pytest.raises(RoleSlugConflictError, match="beta_tester"):
            service.create_ecosystem_role(
                slug="beta_tester",
                display_name="Another",
                access_tier="member",
            )

        service.db.add.assert_not_called()


# ---------------------------------------------------------------------------
# update_role — system-role protection


class TestUpdateRole:
    def test_update_ecosystem_row_succeeds_without_allow_system(self, service):
        """Ecosystem-scoped rows never require allow_system."""
        eco_role = _make_role(
            id=10, slug="game_master", ecosystem_id=42, display_name="GM"
        )
        # First lookup hits the ecosystem row.
        service.db.query.return_value.filter.return_value.first.return_value = eco_role

        result = service.update_role(
            "game_master", allow_system=False, display_name="Grand Master"
        )

        assert result.display_name == "Grand Master"
        service.db.commit.assert_called_once()

    def test_update_system_row_without_allow_system_raises(self, service):
        """If the only row is a system row, allow_system is required."""
        sys_role = _make_role(
            id=1, slug="curator", ecosystem_id=None, is_system=True
        )
        # get_ecosystem_row returns None; get_system_row returns the row.
        filter_chain = service.db.query.return_value.filter.return_value
        filter_chain.first.side_effect = [None, sys_role]

        with pytest.raises(SystemRoleMutationError, match="superuser"):
            service.update_role(
                "curator", allow_system=False, display_name="Head Curator"
            )

    def test_update_system_row_with_allow_system_succeeds(self, service):
        sys_role = _make_role(id=1, slug="curator", ecosystem_id=None, is_system=True)
        filter_chain = service.db.query.return_value.filter.return_value
        filter_chain.first.side_effect = [None, sys_role]

        result = service.update_role(
            "curator", allow_system=True, display_name="Head Curator"
        )

        assert result.display_name == "Head Curator"

    def test_update_missing_role_raises_not_found(self, service):
        filter_chain = service.db.query.return_value.filter.return_value
        filter_chain.first.side_effect = [None, None]

        with pytest.raises(RoleNotFoundError, match="ghost"):
            service.update_role("ghost", allow_system=True, display_name="x")

    def test_update_ignores_unknown_fields(self, service):
        eco_role = _make_role(id=10, slug="x", ecosystem_id=42, display_name="X")
        service.db.query.return_value.filter.return_value.first.return_value = eco_role

        service.update_role(
            "x",
            allow_system=False,
            display_name="Y",
            not_a_real_field="surprise",
        )

        assert eco_role.display_name == "Y"
        assert not hasattr(eco_role, "not_a_real_field") or getattr(eco_role, "not_a_real_field", None) != "surprise"

    def test_update_skips_none_values(self, service):
        """Passing None for a field must NOT clobber the existing value."""
        eco_role = _make_role(
            id=10, slug="x", ecosystem_id=42, display_name="Original"
        )
        service.db.query.return_value.filter.return_value.first.return_value = eco_role

        service.update_role("x", allow_system=False, display_name=None)

        assert eco_role.display_name == "Original"


# ---------------------------------------------------------------------------
# delete_role — in-use guard + system protection


class TestDeleteRole:
    def test_delete_ecosystem_row_with_no_members_succeeds(self, service):
        eco_role = _make_role(id=10, slug="beta_tester", ecosystem_id=42)
        service.db.query.return_value.filter.return_value.first.return_value = eco_role
        # count_members path → scalar() returns 0
        service.db.query.return_value.filter.return_value.scalar.return_value = 0

        service.delete_role("beta_tester", allow_system=False)

        service.db.delete.assert_called_once_with(eco_role)
        service.db.commit.assert_called_once()

    def test_delete_refuses_when_members_attached(self, service):
        eco_role = _make_role(id=10, slug="beta_tester", ecosystem_id=42)
        service.db.query.return_value.filter.return_value.first.return_value = eco_role
        service.db.query.return_value.filter.return_value.scalar.return_value = 3

        with pytest.raises(RoleInUseError) as excinfo:
            service.delete_role("beta_tester", allow_system=False)

        assert excinfo.value.member_count == 3
        service.db.delete.assert_not_called()

    def test_delete_system_row_without_allow_system_raises(self, service):
        sys_role = _make_role(id=1, slug="curator", ecosystem_id=None, is_system=True)
        filter_chain = service.db.query.return_value.filter.return_value
        filter_chain.first.side_effect = [None, sys_role]

        with pytest.raises(SystemRoleMutationError, match="superuser"):
            service.delete_role("curator", allow_system=False)

        service.db.delete.assert_not_called()

    def test_delete_missing_role_raises_not_found(self, service):
        filter_chain = service.db.query.return_value.filter.return_value
        filter_chain.first.side_effect = [None, None]

        with pytest.raises(RoleNotFoundError, match="ghost"):
            service.delete_role("ghost", allow_system=True)


# ---------------------------------------------------------------------------
# count_members


class TestCountMembers:
    def test_returns_zero_when_no_memberships(self, service):
        role = _make_role(id=10, slug="x", ecosystem_id=42)
        service.db.query.return_value.filter.return_value.scalar.return_value = None

        assert service.count_members(role) == 0

    def test_returns_scalar_count(self, service):
        role = _make_role(id=10, slug="x", ecosystem_id=42)
        service.db.query.return_value.filter.return_value.scalar.return_value = 7

        assert service.count_members(role) == 7


# ---------------------------------------------------------------------------
# get_by_slug — delegates to participation resolver (cascade)


class TestGetBySlug:
    def test_delegates_to_resolve_membership_role(self, service):
        with patch(
            "modules.services.membership_role_service.resolve_membership_role"
        ) as mock_resolver:
            mock_resolver.return_value = _make_role(id=1, slug="owner")
            result = service.get_by_slug("owner")

            mock_resolver.assert_called_once_with(service.db, 42, "owner")
            assert result.slug == "owner"
