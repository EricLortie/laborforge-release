"""
MCP Resource Templates

Provides URI template expansion for MCP 2025-11-25 resource templates.
Enables dynamic resource resolution based on URI parameters.

Features:
- RFC 6570 Level 1 URI template expansion
- Parameter extraction from URIs
- Template validation and matching
- Variable type coercion

References:
- https://modelcontextprotocol.io/specification/2025-11-25/server/resources
- RFC 6570: URI Template
"""

import re
import logging
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List, Tuple, Callable, Awaitable

logger = logging.getLogger(__name__)


@dataclass
class ResourceTemplate:
    """
    Definition of a resource template.

    Attributes:
        uriTemplate: URI template string (e.g., "file:///{path}")
        name: Template name
        description: Template description
        mimeType: Expected MIME type of resources
        handler: Async function to generate resource content
    """
    uriTemplate: str
    name: str
    description: Optional[str] = None
    mimeType: str = "text/plain"
    handler: Optional[Callable[[Dict[str, Any]], Awaitable[Dict[str, Any]]]] = None

    # Compiled regex for matching (populated by compile())
    _pattern: Optional[re.Pattern] = field(default=None, repr=False)
    _variables: List[str] = field(default_factory=list, repr=False)

    def __post_init__(self):
        """Compile the template pattern."""
        self._compile()

    def _compile(self) -> None:
        """Compile URI template to regex pattern."""
        # Extract variables from template
        variable_pattern = r'\{([^}]+)\}'
        self._variables = re.findall(variable_pattern, self.uriTemplate)

        # Build regex pattern for matching
        # Replace {var} with named capture groups
        pattern = self.uriTemplate
        for var in self._variables:
            # Support simple and explode modifiers
            if var.endswith("*"):
                var_name = var[:-1]
                # Explode: match path segments
                pattern = pattern.replace(f"{{{var}}}", f"(?P<{var_name}>.+)")
            elif ":" in var:
                # Length modifier: {var:3} - not commonly used, treat as regular
                var_name = var.split(":")[0]
                pattern = pattern.replace(f"{{{var}}}", f"(?P<{var_name}>[^/]+)")
            else:
                # Simple variable
                pattern = pattern.replace(f"{{{var}}}", f"(?P<{var}>[^/]+)")

        # Escape special regex characters except named groups
        # We need to be careful not to escape the named group syntax
        escaped_parts = []
        in_group = False
        for char in pattern:
            if char == '(':
                in_group = True
                escaped_parts.append(char)
            elif char == ')':
                in_group = False
                escaped_parts.append(char)
            elif not in_group and char in r'.+*?[]{}()^$|\\':
                escaped_parts.append('\\' + char)
            else:
                escaped_parts.append(char)

        # Actually, let's use a simpler approach
        # Start fresh with the template
        regex_pattern = re.escape(self.uriTemplate)

        # Replace escaped variable placeholders with capture groups
        for var in self._variables:
            escaped_var = re.escape(f"{{{var}}}")
            var_name = var.rstrip("*").split(":")[0]
            if var.endswith("*"):
                regex_pattern = regex_pattern.replace(escaped_var, f"(?P<{var_name}>.+)")
            else:
                regex_pattern = regex_pattern.replace(escaped_var, f"(?P<{var_name}>[^/]+)")

        try:
            self._pattern = re.compile(f"^{regex_pattern}$")
        except re.error as e:
            logger.error(f"Failed to compile template pattern: {e}")
            self._pattern = None

    def matches(self, uri: str) -> bool:
        """Check if a URI matches this template."""
        if self._pattern is None:
            return False
        return bool(self._pattern.match(uri))

    def extract(self, uri: str) -> Optional[Dict[str, str]]:
        """
        Extract variables from a URI.

        Args:
            uri: URI to extract from

        Returns:
            Dictionary of variable names to values, or None if no match
        """
        if self._pattern is None:
            return None

        match = self._pattern.match(uri)
        if not match:
            return None

        return match.groupdict()

    def expand(self, variables: Dict[str, Any]) -> str:
        """
        Expand template with variables.

        Args:
            variables: Variable values to substitute

        Returns:
            Expanded URI string
        """
        result = self.uriTemplate

        for var in self._variables:
            var_name = var.rstrip("*").split(":")[0]
            value = variables.get(var_name, "")

            # Handle different variable types
            if isinstance(value, list):
                # List expansion
                if var.endswith("*"):
                    # Explode: join with /
                    str_value = "/".join(str(v) for v in value)
                else:
                    # Comma-separated
                    str_value = ",".join(str(v) for v in value)
            else:
                str_value = str(value) if value is not None else ""

            result = result.replace(f"{{{var}}}", str_value)

        return result

    def to_mcp_format(self) -> Dict[str, Any]:
        """Convert to MCP protocol format."""
        return {
            "uriTemplate": self.uriTemplate,
            "name": self.name,
            "description": self.description,
            "mimeType": self.mimeType,
        }


class ResourceTemplateRegistry:
    """
    Registry for resource templates.

    Manages collection of templates and provides URI matching/resolution.

    Usage:
        registry = ResourceTemplateRegistry()

        # Register a template
        registry.register(ResourceTemplate(
            uriTemplate="file:///{path}",
            name="File access",
            handler=handle_file_read
        ))

        # Match URI to template
        template, params = registry.match("file:///config.json")
        if template:
            content = await template.handler(params)
    """

    def __init__(self):
        self._templates: Dict[str, ResourceTemplate] = {}

    def register(self, template: ResourceTemplate) -> None:
        """Register a resource template."""
        self._templates[template.uriTemplate] = template
        logger.debug(f"Registered template: {template.uriTemplate}")

    def unregister(self, uri_template: str) -> bool:
        """Unregister a template."""
        if uri_template in self._templates:
            del self._templates[uri_template]
            return True
        return False

    def match(self, uri: str) -> Tuple[Optional[ResourceTemplate], Optional[Dict[str, str]]]:
        """
        Find a template matching a URI.

        Args:
            uri: URI to match

        Returns:
            Tuple of (matching template, extracted variables) or (None, None)
        """
        for template in self._templates.values():
            params = template.extract(uri)
            if params is not None:
                return template, params

        return None, None

    def list_templates(self) -> List[Dict[str, Any]]:
        """List all registered templates in MCP format."""
        return [t.to_mcp_format() for t in self._templates.values()]

    async def resolve(self, uri: str) -> Optional[Dict[str, Any]]:
        """
        Resolve a URI to resource content.

        Args:
            uri: URI to resolve

        Returns:
            Resource content from template handler, or None if no match
        """
        template, params = self.match(uri)

        if template is None:
            return None

        if template.handler is None:
            logger.warning(f"Template {template.uriTemplate} has no handler")
            return None

        try:
            return await template.handler(params)
        except Exception as e:
            logger.error(f"Error resolving template {template.uriTemplate}: {e}")
            return None

    def get_template(self, uri_template: str) -> Optional[ResourceTemplate]:
        """Get a template by its URI template string."""
        return self._templates.get(uri_template)

    def clear(self) -> None:
        """Clear all registered templates."""
        self._templates.clear()

    def stats(self) -> Dict[str, Any]:
        """Get registry statistics."""
        return {
            "total_templates": len(self._templates),
            "templates": list(self._templates.keys()),
        }


def validate_uri_template(template: str) -> Tuple[bool, Optional[str]]:
    """
    Validate a URI template string.

    Args:
        template: URI template to validate

    Returns:
        Tuple of (is_valid, error_message)
    """
    # Check for basic structure
    if not template:
        return False, "Template cannot be empty"

    # Check for valid scheme
    if "://" not in template:
        return False, "Template must have a valid URI scheme"

    # Check for balanced braces
    open_count = template.count("{")
    close_count = template.count("}")
    if open_count != close_count:
        return False, "Unbalanced braces in template"

    # Check for valid variable syntax
    variable_pattern = r'\{([^}]+)\}'
    variables = re.findall(variable_pattern, template)

    for var in variables:
        # Check variable name is valid identifier (allowing modifiers)
        var_name = var.rstrip("*").split(":")[0]
        if not var_name.isidentifier():
            return False, f"Invalid variable name: {var_name}"

    # Try to compile
    try:
        test_template = ResourceTemplate(
            uriTemplate=template,
            name="test",
        )
        if test_template._pattern is None:
            return False, "Failed to compile template pattern"
    except Exception as e:
        return False, f"Template compilation error: {e}"

    return True, None


# Common template patterns
FILE_TEMPLATE = "file:///{path*}"
HTTP_TEMPLATE = "http://{host}/{path*}"
HTTPS_TEMPLATE = "https://{host}/{path*}"
UI_TEMPLATE = "ui://{server}/{component}"


def create_file_template(handler: Callable) -> ResourceTemplate:
    """Create a file:// resource template."""
    return ResourceTemplate(
        uriTemplate=FILE_TEMPLATE,
        name="File access",
        description="Read files from the filesystem",
        mimeType="application/octet-stream",
        handler=handler,
    )


def create_ui_template(server_name: str, handler: Callable) -> ResourceTemplate:
    """Create a ui:// resource template for a specific server."""
    return ResourceTemplate(
        uriTemplate=f"ui://{server_name}/{{component}}",
        name=f"UI components for {server_name}",
        description=f"Interactive UI components from {server_name}",
        mimeType="text/html",
        handler=handler,
    )
