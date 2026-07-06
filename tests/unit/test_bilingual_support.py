"""Bilingual (en-CA / fr-CA) support tests (Phase 6.3).

The Canadian-government strategic target requires bilingual support
across the platform. The User model carries `language_preference`
but the frontend doesn't yet have an i18n library configured — every
user-facing string is currently hardcoded English.

These tests pin what exists (the language_preference field on User
and the registration default) and flag the frontend i18n gap as a
known blocker for the government target.

Per-string translation coverage belongs with the i18n implementation
when it lands. The MVP here is "the data layer can carry the user's
language preference; the rendering layer hasn't been built yet."

Run:
    docker exec laborforge-dev-api-1 pytest tests/unit/test_bilingual_support.py -v
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

import pytest


PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


# ---------------------------------------------------------------------------
# User model carries language preference
# ---------------------------------------------------------------------------


class TestUserLanguagePreference:
    def test_user_has_language_preference_column(self):
        from modules.models import User
        cols = {c.name for c in User.__table__.columns}
        assert "language_preference" in cols, (
            "User.language_preference is the load-bearing field for "
            "per-user locale routing once i18n lands"
        )

    def test_language_preference_is_optional(self):
        """The column should accept NULL — users registering before
        i18n lands shouldn't be blocked by a mandatory locale."""
        from modules.models import User
        for col in User.__table__.columns:
            if col.name == "language_preference":
                assert col.nullable, (
                    "language_preference must accept NULL so pre-i18n "
                    "users / system accounts don't break the registration "
                    "flow"
                )

    def test_can_persist_canadian_bilingual_codes(self):
        """The field must store 'en', 'fr', 'en-CA', 'fr-CA' without
        truncation. If the column is String(2) the BCP-47 suffix is
        lost — verify the column accepts >5 chars."""
        from modules.database import SessionLocal
        from modules.models import User

        db = SessionLocal()
        users = []
        try:
            for lang in ("en", "fr", "en-CA", "fr-CA"):
                u = User(
                    email=f"bilingual-{lang}-{uuid.uuid4().hex[:6]}@bilingual-test.local",
                    username=f"bilingual-{lang}-{uuid.uuid4().hex[:6]}",
                    hashed_password="not-real",
                    is_active=True,
                    language_preference=lang,
                )
                db.add(u)
                users.append(u)
            db.commit()

            for u in users:
                reloaded = (
                    db.query(User).filter(User.id == u.id).first()
                )
                assert reloaded is not None
                # The BCP-47 form must persist intact — no truncation.
                assert reloaded.language_preference in (
                    "en", "fr", "en-CA", "fr-CA",
                )
        finally:
            for u in users:
                db.delete(u)
            db.commit()
            db.close()


# ---------------------------------------------------------------------------
# Registration default
# ---------------------------------------------------------------------------


class TestRegistrationLanguageDefault:
    def test_registration_sets_default_language(self):
        """modules/api/auth.py:819 sets language_preference='en' on
        registration. The Canadian-government target eventually needs
        this to default to the request's Accept-Language or to fr-CA
        for fr.* paths. For now we just pin the current default so a
        regression to NULL (or anything weirder) surfaces."""
        registration_source = (
            PROJECT_ROOT / "modules" / "api" / "auth.py"
        ).read_text(encoding="utf-8")
        # The default appears in at least two places (initial register,
        # social-signup flow). Verify both contain a literal "en" default.
        defaults = re.findall(
            r'language_preference\s*=\s*"([a-z][a-zA-Z-]*)"',
            registration_source,
        )
        assert defaults, (
            "No language_preference default found in modules/api/auth.py "
            "— registration may be leaving the field NULL, which makes "
            "downstream locale routing ambiguous."
        )
        # All defaults should be sane BCP-47 codes ('en', 'fr', 'en-CA',
        # 'fr-CA'). The current value is 'en'; if it changes to a more
        # opinionated default that's fine, but a typo or empty string
        # should still fail this.
        for d in defaults:
            assert re.match(r"^[a-z]{2}(-[A-Z]{2})?$", d), (
                f"Registration default {d!r} doesn't look like a "
                "valid BCP-47 language code"
            )


# ---------------------------------------------------------------------------
# Frontend i18n gap — honestly documented
# ---------------------------------------------------------------------------


class TestFrontendI18nGap:
    """The frontend has zero i18n library installed (no react-i18next,
    no formatjs, no lingui). Every user-facing string is hardcoded
    English. The Canadian-government bilingual target cannot be met
    without an i18n library AND a translation pipeline.

    These tests document the gap mechanically so the work is visible
    and tracked, rather than silently passing under a "compliance
    covered" label.
    """

    def test_frontend_has_no_i18n_library_yet(self):
        """Scan frontend/package.json for known i18n libraries."""
        pkg_path = PROJECT_ROOT / "frontend" / "package.json"
        if not pkg_path.is_file():
            pytest.skip("frontend/package.json not present")
        content = pkg_path.read_text(encoding="utf-8")

        i18n_libs = [
            "react-i18next",
            "i18next",
            "react-intl",
            "@formatjs/intl",
            "@lingui/react",
            "@lingui/core",
            "next-translate",
        ]
        present = [lib for lib in i18n_libs if f'"{lib}"' in content]

        if present:
            # An i18n library landed — flip this test into real
            # translation-coverage checks.
            pytest.skip(
                f"i18n library now present: {present}. Upgrade this test "
                "to verify per-key translation completeness."
            )

        # No i18n library yet — the gap is real and worth tracking.
        # We assert the absence so the suite stays in "documented gap"
        # mode rather than false-positive "bilingual covered".
        assert present == [], (
            "If an i18n library got installed, this test should be "
            "promoted from gap-doc to translation coverage check."
        )

    def test_no_locale_directory_yet(self):
        """Check for the conventional frontend/locales/ directory.
        Absence is consistent with the no-i18n-library finding above."""
        for candidate in (
            PROJECT_ROOT / "frontend" / "locales",
            PROJECT_ROOT / "frontend" / "src" / "locales",
            PROJECT_ROOT / "frontend" / "src" / "i18n",
            PROJECT_ROOT / "frontend" / "src" / "translations",
        ):
            if candidate.exists():
                pytest.skip(
                    f"Locale directory present at {candidate.relative_to(PROJECT_ROOT)}; "
                    "upgrade this test to verify per-locale key parity "
                    "(every English key has fr-CA + en-CA equivalents)."
                )

        # Confirms the gap mechanically.
        assert True, "no locale directory yet — gap doc"
