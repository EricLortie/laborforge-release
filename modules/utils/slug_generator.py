"""
Slug and short code generator for public-facing identifiers.

This module provides utilities for generating URL-safe identifiers
that can be used in place of sequential integer IDs to prevent
enumeration attacks and provide stable federation identifiers.
"""

import secrets
import string
import hashlib
import re
from typing import Optional
from datetime import datetime


# URL-safe alphabet (lowercase alphanumeric, no ambiguous chars like 0/O, 1/l)
SAFE_ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"

# Default sizes
SHORT_CODE_SIZE = 12  # For posts, conversations (e.g., "k7m3np9qrs2v")
SLUG_SIZE = 8  # For shorter identifiers


def generate_short_code(size: int = SHORT_CODE_SIZE) -> str:
    """
    Generate a cryptographically secure short code.

    Uses a URL-safe alphabet without ambiguous characters.
    12 characters provides ~60 bits of entropy (sufficient for billions of items).

    Args:
        size: Length of the short code (default 12)

    Returns:
        URL-safe short code string

    Example:
        >>> generate_short_code()
        'k7m3np9qrs2v'
    """
    return ''.join(secrets.choice(SAFE_ALPHABET) for _ in range(size))


def generate_slug(size: int = SLUG_SIZE) -> str:
    """
    Generate a shorter slug for less critical identifiers.

    Args:
        size: Length of the slug (default 8)

    Returns:
        URL-safe slug string
    """
    return generate_short_code(size)


def slugify(text: str, max_length: int = 50) -> str:
    """
    Convert text to a URL-safe slug.

    Args:
        text: Text to convert
        max_length: Maximum length of result

    Returns:
        Lowercase, hyphen-separated slug

    Example:
        >>> slugify("Hello World! This is a Test")
        'hello-world-this-is-a-test'
    """
    # Convert to lowercase
    text = text.lower()
    # Replace spaces and underscores with hyphens
    text = re.sub(r'[\s_]+', '-', text)
    # Remove non-alphanumeric characters (except hyphens)
    text = re.sub(r'[^a-z0-9-]', '', text)
    # Remove consecutive hyphens
    text = re.sub(r'-+', '-', text)
    # Remove leading/trailing hyphens
    text = text.strip('-')
    # Truncate
    return text[:max_length]


def generate_agent_slug(
    name: str,
    hash_size: int = 6,
    max_name_length: int = 40,
) -> str:
    """Globally-unique-by-construction agent slug: readable name + short hash.

    Agents are platform-global identities (portable @mentions, agent email,
    federation), so their slug namespace is global rather than per-ecosystem.
    A short random hash suffix — the ChatGPT custom-GPT model — lets any number
    of agents share a display name (across ecosystems, or as successive versions
    of "the same" agent) without -1/-2 collision counters, and without the
    cross-tenant hard-failure the counter approach produced: a counter scoped to
    one ecosystem still collided against ``Agent.slug``'s GLOBAL unique
    constraint, so the second tenant to want "editor" simply failed to create it.

    For DERIVED slugs only (no explicit slug supplied). Explicitly-slugged agents
    — curated/system agents such as ``summarizer`` resolved by a stable, known
    slug — keep their exact slug and are never hashed.

    Args:
        name: Display name to derive the readable portion from.
        hash_size: Length of the random suffix (default 6 -> ~31^6 ~= 887M space).
        max_name_length: Cap on the readable portion before the suffix.

    Returns:
        e.g. generate_agent_slug("Research Assistant") -> "research-assistant-k7m3np"
    """
    base = slugify(name, max_length=max_name_length) if name else ""
    if not base:
        base = "agent"
    return f"{base}-{generate_short_code(hash_size)}"


def generate_unique_agent_slug(
    exists,
    name: str,
    *,
    hash_size: int = 6,
    max_name_length: int = 40,
    max_tries: int = 8,
) -> str:
    """``generate_agent_slug`` + retry until the slug is unused.

    ``exists`` is a callable ``(slug: str) -> bool`` (typically a DB lookup
    against the global ``Agent.slug``). Hash collisions are astronomically
    unlikely; if every try somehow collides we widen the hash rather than loop
    forever.
    """
    for _ in range(max(1, max_tries)):
        candidate = generate_agent_slug(
            name, hash_size=hash_size, max_name_length=max_name_length
        )
        if not exists(candidate):
            return candidate
    return generate_agent_slug(
        name, hash_size=hash_size + 6, max_name_length=max_name_length
    )


def generate_deterministic_slug(
    content: str,
    namespace: str = "",
    size: int = SHORT_CODE_SIZE
) -> str:
    """
    Generate a deterministic slug based on content hash.

    Useful for seeded content where you want the same slug
    to be generated across database resets.

    Args:
        content: The content to hash
        namespace: Optional namespace prefix (e.g., ecosystem slug)
        size: Length of the hash portion

    Returns:
        Deterministic slug based on content

    Example:
        >>> generate_deterministic_slug("Welcome to town square", "the-lofts")
        'the-lofts--a7k3m9np'
    """
    # Create hash from content
    hash_input = f"{namespace}:{content}".encode('utf-8')
    hash_bytes = hashlib.sha256(hash_input).digest()

    # Convert to our alphabet
    hash_chars = []
    for byte in hash_bytes[:size]:
        hash_chars.append(SAFE_ALPHABET[byte % len(SAFE_ALPHABET)])

    hash_part = ''.join(hash_chars)

    if namespace:
        return f"{namespace}--{hash_part}"
    return hash_part


def generate_post_slug(
    content: str,
    ecosystem_slug: str,
    author_slug: Optional[str] = None,
    deterministic: bool = False
) -> str:
    """
    Generate a slug for a social post.

    For seeded content (deterministic=True), generates a stable slug
    that survives database resets. For user-generated content,
    generates a random short code.

    Args:
        content: Post content
        ecosystem_slug: The ecosystem slug for namespacing
        author_slug: Optional author agent/user slug
        deterministic: If True, generate based on content hash

    Returns:
        Post slug suitable for URLs and federation

    Examples:
        >>> generate_post_slug("Hello world", "the-lofts", deterministic=True)
        'a7k3m9np2r4s'

        >>> generate_post_slug("Hello world", "the-lofts")
        'x9y2z4a6b8c3'  # Random each time
    """
    if deterministic:
        # For seeded content: deterministic hash
        hash_input = f"{ecosystem_slug}:{author_slug or 'system'}:{content[:200]}"
        return generate_deterministic_slug(hash_input, size=SHORT_CODE_SIZE)
    else:
        # For user content: random short code
        return generate_short_code()


def generate_conversation_slug() -> str:
    """
    Generate a slug for a conversation.

    Returns:
        Conversation slug (12 chars)
    """
    return generate_short_code()


def generate_task_slug() -> str:
    """
    Generate a slug for a task.

    Returns:
        Task slug (12 chars)
    """
    return generate_short_code()


def generate_workflow_slug(name: str, ecosystem_slug: str) -> str:
    """
    Generate a slug for a workflow.

    Combines a slugified name with a short random suffix
    to ensure uniqueness while maintaining readability.

    Args:
        name: Workflow name
        ecosystem_slug: Ecosystem slug for context

    Returns:
        Workflow slug (readable + unique)

    Example:
        >>> generate_workflow_slug("Memory Consolidation", "admin")
        'memory-consolidation-a7k3'
    """
    base = slugify(name, max_length=40)
    suffix = generate_short_code(4)
    return f"{base}-{suffix}"


def is_valid_short_code(code: str) -> bool:
    """
    Check if a string is a valid short code.

    Args:
        code: String to validate

    Returns:
        True if valid short code format
    """
    if not code or len(code) < 4 or len(code) > 24:
        return False
    return all(c in SAFE_ALPHABET for c in code)


def is_valid_slug(slug: str) -> bool:
    """
    Check if a string is a valid slug.

    Args:
        slug: String to validate

    Returns:
        True if valid slug format
    """
    if not slug or len(slug) < 1 or len(slug) > 100:
        return False
    # Allow lowercase alphanumeric and hyphens
    return bool(re.match(r'^[a-z0-9][a-z0-9-]*[a-z0-9]$|^[a-z0-9]$', slug))
