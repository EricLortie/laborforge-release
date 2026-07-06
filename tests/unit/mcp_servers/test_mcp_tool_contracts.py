"""Source-contract tests for two MCP tool bugs found via external-agent
probing on 2026-05-17.

Background:
    External-agent probe of platform tools surfaced two bugs that
    explained large gaps in the stats (zero organic image generation,
    low social-post count) — both bugs caused tool calls to crash with
    no agent-visible signal, so the stats just showed "nobody uses it"
    rather than "nobody can use it."

Bug 1 — generate_image (modules/mcp_servers/media/server.py):
    The tool calls `EntityImageService._generate_single_image(...)` but
    that method only existed on the unrelated `SpriteAvatarService`.
    Every agent call crashed with
    `'EntityImageService' object has no attribute '_generate_single_image'`.
    The seed-time entity-keyed `generate_image()` path worked (which is
    why 26 branding images were generated post-reset), but the
    agent-facing free-form path was dead. This is why the platform had
    zero agent-initiated image generation.

Bug 2 — create_post (modules/mcp_servers/social/server.py):
    `post_type` was a required positional argument with no default.
    Agents calling without specifying it got a Pydantic
    `create_post_wrapperArguments / post_type / Field required` error
    and no post was created. This is why social.posts was stuck at 11.

Both fixes are tiny:
- Add `_generate_single_image` to `EntityImageService` that wraps
  `_generate_image_bytes` + `ImageUploadService.upload_image`.
- Default `post_type="thought"` on the social MCP tool's signature.

These tests pin the contracts so a future refactor can't silently
delete the method again or re-require post_type.
"""

from __future__ import annotations

import inspect


class TestGenerateImageMCPMethodExists:
    """The media MCP server's `generate_image` tool depends on
    `EntityImageService._generate_single_image`. Pin its existence and
    its return-contract."""

    def test_method_exists_on_entity_image_service(self):
        from modules.services.entity_image_service import EntityImageService

        assert hasattr(EntityImageService, "_generate_single_image"), (
            "EntityImageService must have `_generate_single_image` — the "
            "`media` MCP server's `generate_image` tool calls it. Without "
            "it every agent-initiated image generation crashes with "
            "AttributeError, which is exactly the 2026-05-17 bug."
        )

    def test_method_is_async(self):
        from modules.services.entity_image_service import EntityImageService

        assert inspect.iscoroutinefunction(
            EntityImageService._generate_single_image
        ), (
            "_generate_single_image must be async — the MCP server awaits "
            "it (line 61 of modules/mcp_servers/media/server.py)."
        )

    def test_method_signature_accepts_prompt_and_size(self):
        from modules.services.entity_image_service import EntityImageService

        sig = inspect.signature(EntityImageService._generate_single_image)
        params = sig.parameters
        assert "prompt" in params, (
            "_generate_single_image must accept `prompt` (the MCP server "
            "calls it with `prompt=prompt`)."
        )
        assert "size" in params, (
            "_generate_single_image must accept `size` (the MCP server "
            "calls it with `size=size or '1024x1024'`)."
        )
        # size should have a default so callers without it (rare but
        # possible) don't crash on a re-introduction of the wrapper.
        assert params["size"].default is not inspect.Parameter.empty, (
            "`size` should have a default value so the MCP wrapper can "
            "skip it for caller convenience."
        )

    def test_method_uses_hero_image_bytes_helper(self):
        """The implementation should reuse `_generate_image_bytes` from
        `modules.content.hero_image` so the provider-resolution and
        failure-mode discipline stays aligned with seed-time hero image
        generation. Avoids two divergent codepaths for the same call."""
        from modules.services.entity_image_service import EntityImageService

        source = inspect.getsource(EntityImageService._generate_single_image)
        assert "_generate_image_bytes" in source, (
            "_generate_single_image should reuse `_generate_image_bytes` "
            "from modules/content/hero_image.py rather than re-implementing "
            "the provider call. This keeps the agent-facing and seed-facing "
            "image generation in lockstep."
        )

    def test_method_uploads_via_upload_service(self):
        """The method must actually upload the bytes — not just return
        them. The MCP server expects an `image_url` in the result."""
        from modules.services.entity_image_service import EntityImageService

        source = inspect.getsource(EntityImageService._generate_single_image)
        assert "_upload_image" in source or "upload_service" in source, (
            "_generate_single_image must upload the generated bytes via "
            "ImageUploadService (or the `_upload_image` helper that wraps "
            "it). Otherwise the MCP server returns an empty image_url and "
            "the caller has no way to actually see the image."
        )


class TestMediaServerDoesNotDoubleCreateFileRecord:
    """The original `generate_image` MCP handler created its OWN
    FileRecord after calling `_generate_single_image` (which already
    uploads via ImageUploadService and creates a properly-hashed
    FileRecord). The duplicate FileRecord was missing sha256_hash and
    crashed on the NOT NULL constraint. Pin that we don't re-introduce
    the duplicate-create pattern."""

    def test_no_manual_filerecord_construction(self):
        from modules.mcp_servers.media.server import MediaServer

        source = inspect.getsource(MediaServer._generate_image)
        # The handler should NOT construct its own FileRecord — that's
        # the upload service's job, called inside _generate_single_image.
        assert "FileRecord(" not in source, (
            "MediaServer._generate_image must not construct a FileRecord "
            "directly. `_generate_single_image` already uploads via "
            "ImageUploadService which creates a properly-hashed FileRecord. "
            "Constructing a second one by hand was the 2026-05-17 bug "
            "(missing sha256_hash -> NotNullViolation)."
        )

    def test_handler_uses_generate_single_image(self):
        from modules.mcp_servers.media import server as media_server

        source = inspect.getsource(media_server.MediaServer._generate_image)
        assert "_generate_single_image" in source, (
            "media server's _generate_image must call "
            "EntityImageService._generate_single_image — that's where the "
            "provider call and upload are wrapped. Anything else duplicates "
            "logic and risks reintroducing the missing-hash bug."
        )


class TestCreatePostHasDefaultPostType:
    """The social MCP `create_post` tool had `post_type` as a required
    field with no default. Agents calling without it crashed with
    `Field required`. Pin that the default exists going forward."""

    def test_post_type_has_default(self):
        from modules.mcp_servers.social.server import SocialServer

        sig = inspect.signature(SocialServer.create_post)
        params = sig.parameters
        assert "post_type" in params, (
            "create_post must accept a `post_type` parameter."
        )
        assert params["post_type"].default is not inspect.Parameter.empty, (
            "create_post.post_type must have a default value — making it "
            "required without a default was the 2026-05-17 bug that "
            "rejected every agent post-attempt with a Pydantic validation "
            "error."
        )

    def test_default_is_one_of_known_types(self):
        from modules.mcp_servers.social.server import SocialServer

        sig = inspect.signature(SocialServer.create_post)
        default = sig.parameters["post_type"].default
        # The docstring enumerates the valid types: thought, discovery,
        # question, reflection. Default must be one of those.
        assert default in {"thought", "discovery", "question", "reflection"}, (
            f"create_post.post_type default {default!r} must be one of "
            "the documented valid types (thought | discovery | question "
            "| reflection)."
        )
