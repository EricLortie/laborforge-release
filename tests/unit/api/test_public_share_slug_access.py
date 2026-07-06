"""Slug-based access for conversations listed in the public directory."""

from unittest.mock import Mock

from modules.api.public.catalogs import (
    _is_public_directory_listed_share,
)


def test_public_directory_listed_share_accepts_indexed_public_conversation():
    conversation = Mock()
    conversation.access_level = "public"
    conversation.public_directory_listed = True
    conversation.share_link_token_hash = "hashed-token"

    assert _is_public_directory_listed_share(conversation) is True


def test_public_directory_listed_share_rejects_without_share_link():
    conversation = Mock()
    conversation.access_level = "public"
    conversation.public_directory_listed = True
    conversation.share_link_token_hash = None

    assert _is_public_directory_listed_share(conversation) is False


def test_public_directory_listed_share_rejects_unlisted_conversation():
    conversation = Mock()
    conversation.access_level = "public"
    conversation.public_directory_listed = False
    conversation.share_link_token_hash = "hashed-token"

    assert _is_public_directory_listed_share(conversation) is False


def test_public_directory_listed_share_rejects_non_public_access_level():
    conversation = Mock()
    conversation.access_level = "authenticated"
    conversation.public_directory_listed = True
    conversation.share_link_token_hash = "hashed-token"

    assert _is_public_directory_listed_share(conversation) is False
