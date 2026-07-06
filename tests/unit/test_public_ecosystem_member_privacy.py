"""Privacy gate for the public ecosystem member roster.

``member_profile_is_public`` decides whether a member appears in the public
``members`` list on an ecosystem discovery payload (and therefore in the
frontend Community section). It must mirror the public profile endpoint's gate
(``GET /api/by-username/{username}`` → ``if not privacy.get("profile_public", True)``)
so a listed member never links to a profile that 403s, and so operator/private
accounts (e.g. a superuser with ``profile_public=False``) stay out of public
rosters.
"""

from types import SimpleNamespace

from modules.api.discover_helpers import member_profile_is_public


def _user(privacy):
    return SimpleNamespace(privacy_settings=privacy)


def test_public_by_default_when_unset():
    assert member_profile_is_public(_user({})) is True
    assert member_profile_is_public(_user(None)) is True


def test_explicit_true_is_public():
    assert member_profile_is_public(_user({"profile_public": True})) is True


def test_explicit_false_is_hidden():
    # The operator/private account (e.g. the `eric` superuser) opts out here.
    assert member_profile_is_public(_user({"profile_public": False})) is False


def test_falsy_values_hidden_matching_by_username_gate():
    # by-username uses `if not privacy.get("profile_public", True)`, so any
    # falsy value hides the profile. Mirror that exactly.
    assert member_profile_is_public(_user({"profile_public": None})) is False
    assert member_profile_is_public(_user({"profile_public": 0})) is False
    assert member_profile_is_public(_user({"profile_public": ""})) is False
