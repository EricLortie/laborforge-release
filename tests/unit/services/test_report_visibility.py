"""
Report visibility default + derivation.

Regression guard for the launch fix: daily/weekly/monthly reports are routine
operational telemetry and must NOT auto-publish to public surfaces. They
default to private ("ecosystem") and opt INTO publishing via
reports.storage.visibility. Previously the default was "auto", which published
one report for every active public ecosystem and flooded the public content
carousels.
"""

from modules.services.report_generation_service import (
    DEFAULT_REPORT_CONFIG,
    _derive_report_is_public,
)


def test_default_report_visibility_is_private():
    assert DEFAULT_REPORT_CONFIG["storage"]["visibility"] == "ecosystem"


def test_default_visibility_keeps_public_ecosystem_report_private():
    # The whole point: a public-access ecosystem no longer auto-publishes its
    # routine reports just because it is itself public.
    assert (
        _derive_report_is_public(
            DEFAULT_REPORT_CONFIG["storage"]["visibility"],
            ecosystem_slug="hipster-energy",
            ecosystem_access_level="public",
        )
        is False
    )


def test_ecosystem_and_private_are_not_public():
    for mode in ("ecosystem", "private", "", None, "garbage"):
        assert (
            _derive_report_is_public(
                mode, ecosystem_slug="admin", ecosystem_access_level="public"
            )
            is False
        ), mode


def test_explicit_public_and_platform_publish():
    assert _derive_report_is_public(
        "public", ecosystem_slug="whatever", ecosystem_access_level=None
    )
    assert _derive_report_is_public(
        "platform", ecosystem_slug="whatever", ecosystem_access_level="private"
    )


def test_auto_publishes_for_platform_slug_or_public_policy():
    # platform slug, regardless of access_level
    assert _derive_report_is_public(
        "auto", ecosystem_slug="admin", ecosystem_access_level=None
    )
    # public-policy tenant
    assert _derive_report_is_public(
        "auto", ecosystem_slug="hipster-energy", ecosystem_access_level="public"
    )
    # private tenant under auto stays private
    assert (
        _derive_report_is_public(
            "auto", ecosystem_slug="hipster-energy", ecosystem_access_level="private"
        )
        is False
    )


def test_visibility_mode_is_case_insensitive():
    assert _derive_report_is_public(
        "PUBLIC", ecosystem_slug=None, ecosystem_access_level=None
    )
    assert _derive_report_is_public(
        "Auto", ecosystem_slug="admin", ecosystem_access_level=None
    )
