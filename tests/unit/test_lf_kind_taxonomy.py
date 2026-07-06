"""lf_kind taxonomy: recognized image kinds + write-time normalization.

Regression for the ``storage.file_record_lf_kind`` integrity check.
``image_upload_service`` forwarded the caller's ``image_type`` straight into
``FileRecord.lf_kind`` (and fanned it out to every variant record), so kinds
like ``gallery`` / ``thumbnail`` / ``hero_image`` / ``avatar_self_design`` /
``ai_generated`` landed off-taxonomy: retention/quota skipped them and the
integrity check flagged them — the same class the ``logo`` / ``cover``
entries fixed earlier.

These tests are pure (no DB) — they pin the taxonomy + the normalizer, and
source-pin that the image upload path normalizes at the write boundary.
"""
from pathlib import Path

import pytest

from modules.constants import VALID_LF_KINDS, is_valid_lf_kind, normalize_lf_kind


# Every image_type literal callers pass to ImageUploadService.upload_image
# (git grep "image_type=" across modules/). Each must be a recognized kind so
# it passes through normalize_lf_kind unchanged instead of being coerced.
KNOWN_IMAGE_KINDS = [
    "avatar",
    "avatar_variant",
    "logo",
    "logo_variant",
    "cover",
    "cover_photo",
    "cover_photo_variant",
    "gallery",
    "thumbnail",
    "hero_image",
    "avatar_self_design",
    "ai_generated",
]


@pytest.mark.parametrize("kind", KNOWN_IMAGE_KINDS)
def test_known_image_kinds_are_recognized(kind):
    assert is_valid_lf_kind(kind), (
        f"{kind!r} is written by an image upload path but missing from "
        "VALID_LF_KINDS — it would land off-taxonomy and be skipped by "
        "retention/quota + flagged by storage.file_record_lf_kind"
    )


@pytest.mark.parametrize("kind", KNOWN_IMAGE_KINDS)
def test_normalize_passes_recognized_image_kinds_through(kind):
    assert normalize_lf_kind(kind, default="generated_image") == kind


@pytest.mark.parametrize("bad", [None, "", "banner", "icon", "totally-novel-kind"])
def test_normalize_coerces_off_taxonomy_to_default(bad):
    out = normalize_lf_kind(bad, default="generated_image")
    assert out == "generated_image"
    # the coerced value is itself recognized — never a NEW off-taxonomy value
    assert is_valid_lf_kind(out)


def test_normalize_default_param_must_itself_be_valid():
    with pytest.raises(ValueError):
        normalize_lf_kind("banner", default="not-a-real-kind")


def test_default_fallback_document_is_valid():
    # The default ``default`` must be a real kind, else the helper is a
    # source of off-taxonomy values.
    assert is_valid_lf_kind(normalize_lf_kind("anything-unknown"))


def test_image_upload_service_normalizes_at_write_boundary():
    """Source-pin: the image upload path must run lf_kind through
    normalize_lf_kind before persisting, so a future refactor can't drop it
    and silently reopen the off-taxonomy gap. Reads the file directly to
    avoid importing the FastAPI/storage dependency chain."""
    src = (
        Path(__file__).resolve().parents[2]
        / "modules"
        / "services"
        / "image_upload_service.py"
    ).read_text(encoding="utf-8")
    assert "normalize_lf_kind(" in src, (
        "image_upload_service must normalize lf_kind at the write boundary "
        "(image_type is caller-supplied and would otherwise persist raw)"
    )
