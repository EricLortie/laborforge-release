"""
Custom exceptions for external skill registries.

Provides structured error handling for registry operations
including fetching, parsing, importing, and syncing skills.
"""


class RegistryError(Exception):
    """Base exception for all registry-related errors."""

    def __init__(self, message: str, registry_slug: str = None, details: dict = None):
        self.message = message
        self.registry_slug = registry_slug
        self.details = details or {}
        super().__init__(self.message)


class RegistryNotFoundError(RegistryError):
    """Raised when a registry is not found or not configured."""

    def __init__(self, registry_slug: str):
        super().__init__(
            f"Registry '{registry_slug}' not found or not configured",
            registry_slug=registry_slug,
        )


class RegistryNotEnabledError(RegistryError):
    """Raised when attempting to use a disabled registry."""

    def __init__(self, registry_slug: str):
        super().__init__(
            f"Registry '{registry_slug}' is disabled",
            registry_slug=registry_slug,
        )


class RegistryConnectionError(RegistryError):
    """Raised when unable to connect to a registry."""

    def __init__(self, registry_slug: str, reason: str = None, original_error: Exception = None):
        message = f"Failed to connect to registry '{registry_slug}'"
        if reason:
            message += f": {reason}"
        self.original_error = original_error
        super().__init__(message, registry_slug=registry_slug)


class RegistryAuthenticationError(RegistryError):
    """Raised when registry authentication fails."""

    def __init__(self, registry_slug: str, reason: str = None):
        message = f"Authentication failed for registry '{registry_slug}'"
        if reason:
            message += f": {reason}"
        super().__init__(message, registry_slug=registry_slug)


class RegistryRateLimitError(RegistryError):
    """Raised when rate limited by a registry."""

    def __init__(self, registry_slug: str, retry_after: int = None):
        message = f"Rate limited by registry '{registry_slug}'"
        if retry_after:
            message += f", retry after {retry_after} seconds"
        self.retry_after = retry_after
        super().__init__(message, registry_slug=registry_slug)


class SkillNotFoundError(RegistryError):
    """Raised when a skill is not found in a registry."""

    def __init__(self, registry_slug: str, skill_slug: str):
        self.skill_slug = skill_slug
        super().__init__(
            f"Skill '{skill_slug}' not found in registry '{registry_slug}'",
            registry_slug=registry_slug,
        )


class SkillParseError(RegistryError):
    """Raised when unable to parse skill content from a registry."""

    def __init__(self, registry_slug: str, skill_slug: str, reason: str = None):
        self.skill_slug = skill_slug
        message = f"Failed to parse skill '{skill_slug}' from registry '{registry_slug}'"
        if reason:
            message += f": {reason}"
        super().__init__(message, registry_slug=registry_slug)


class SkillImportError(RegistryError):
    """Raised when importing a skill fails."""

    def __init__(self, registry_slug: str, skill_slug: str, reason: str = None):
        self.skill_slug = skill_slug
        message = f"Failed to import skill '{skill_slug}' from registry '{registry_slug}'"
        if reason:
            message += f": {reason}"
        super().__init__(message, registry_slug=registry_slug)


class SkillAlreadyExistsError(RegistryError):
    """Raised when attempting to import a skill that already exists."""

    def __init__(self, registry_slug: str, skill_slug: str, existing_skill_id: int):
        self.skill_slug = skill_slug
        self.existing_skill_id = existing_skill_id
        super().__init__(
            f"Skill '{skill_slug}' already exists (id={existing_skill_id}) from registry '{registry_slug}'",
            registry_slug=registry_slug,
        )


class SkillSyncError(RegistryError):
    """Raised when syncing a skill fails."""

    def __init__(self, skill_id: int, reason: str = None, original_error: Exception = None):
        self.skill_id = skill_id
        self.original_error = original_error
        message = f"Failed to sync skill (id={skill_id})"
        if reason:
            message += f": {reason}"
        super().__init__(message)


class AdapterNotFoundError(RegistryError):
    """Raised when a registry adapter type is not found."""

    def __init__(self, adapter_type: str):
        self.adapter_type = adapter_type
        super().__init__(f"Registry adapter type '{adapter_type}' not found")


class AdapterConfigurationError(RegistryError):
    """Raised when an adapter is misconfigured."""

    def __init__(self, adapter_type: str, reason: str = None):
        self.adapter_type = adapter_type
        message = f"Invalid configuration for adapter '{adapter_type}'"
        if reason:
            message += f": {reason}"
        super().__init__(message)
