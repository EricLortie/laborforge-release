"""
Agent Template Resolver.

Provides template inheritance for YAML agent definitions using the 'extends' keyword.

Templates enable DRY agent definitions by inheriting from base configurations:

    # imports/packages/templates/agents/base_assistant.yaml
    name: "Base Assistant"
    abstract: true
    provider: anthropic
    memory_scope: conversation
    tools:
      - save_agent_memory
      - recall_agent_memory

    # agents/researcher.yaml
    extends: base_assistant
    name: "Researcher"
    persona: "A research specialist..."
    tools:
      - $inherit  # Keep parent tools
      - rag_search_content
      - web_search
"""

import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

logger = logging.getLogger(__name__)


# Default templates directory
TEMPLATES_DIR = Path("imports/packages/templates/agents")

# Special token to inherit parent list items
INHERIT_TOKEN = "$inherit"


class TemplateResolutionError(Exception):
    """Error during template resolution."""
    pass


class AgentTemplateResolver:
    """
    Resolves template inheritance in agent YAML definitions.

    Supports:
    - Single inheritance via 'extends' keyword
    - Deep merging of nested dicts
    - List merging with $inherit token
    - Abstract templates (cannot be instantiated)
    - Template search paths
    """

    def __init__(
        self,
        templates_dir: Optional[Path] = None,
        additional_search_paths: Optional[List[Path]] = None,
    ):
        """
        Initialize the template resolver.

        Args:
            templates_dir: Primary directory for templates
            additional_search_paths: Additional directories to search for templates
        """
        self.templates_dir = Path(templates_dir) if templates_dir else TEMPLATES_DIR
        self.search_paths = [self.templates_dir]

        if additional_search_paths:
            self.search_paths.extend([Path(p) for p in additional_search_paths])

        # Cache for loaded templates
        self._template_cache: Dict[str, Dict[str, Any]] = {}

    def resolve(self, agent_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Resolve template inheritance in agent data.

        Args:
            agent_data: Agent YAML data that may contain 'extends' keyword

        Returns:
            Fully resolved agent configuration with inheritance applied

        Raises:
            TemplateResolutionError: If template cannot be found or resolved
        """
        if "extends" not in agent_data:
            return agent_data

        extends = agent_data["extends"]
        logger.debug(f"Resolving template inheritance: extends={extends}")

        # Load base template
        base = self._load_template(extends)

        # Check if base is abstract
        if base.get("abstract"):
            # Remove abstract flag from resolved config
            base = {k: v for k, v in base.items() if k != "abstract"}

        # Recursively resolve parent templates
        if "extends" in base:
            base = self.resolve(base)

        # Merge child on top of base
        merged = self._deep_merge(base, agent_data)

        # Handle special list merging for tools and capabilities
        merged["tools"] = self._merge_list_field(
            base.get("tools", []),
            agent_data.get("tools", []),
        )
        merged["capabilities"] = self._merge_list_field(
            base.get("capabilities", []),
            agent_data.get("capabilities", []),
        )

        # Remove extends keyword from final output
        merged.pop("extends", None)

        # Track base template for reference
        merged["_base_template"] = extends

        return merged

    def _load_template(self, template_name: str) -> Dict[str, Any]:
        """
        Load a template by name.

        Args:
            template_name: Name of the template (without .yaml extension)

        Returns:
            Template data as dictionary

        Raises:
            TemplateResolutionError: If template cannot be found
        """
        # Check cache
        if template_name in self._template_cache:
            return self._template_cache[template_name].copy()

        # Search for template file
        template_path = self._find_template(template_name)
        if not template_path:
            raise TemplateResolutionError(
                f"Template '{template_name}' not found. "
                f"Searched in: {[str(p) for p in self.search_paths]}"
            )

        # Load and parse template
        try:
            with open(template_path, "r", encoding="utf-8") as f:
                template_data = yaml.safe_load(f)

            if not isinstance(template_data, dict):
                raise TemplateResolutionError(
                    f"Template '{template_name}' is not a valid YAML dictionary"
                )

            # Cache the template
            self._template_cache[template_name] = template_data

            return template_data.copy()

        except yaml.YAMLError as e:
            raise TemplateResolutionError(
                f"Failed to parse template '{template_name}': {e}"
            )

    def _find_template(self, template_name: str) -> Optional[Path]:
        """
        Find a template file by name.

        Args:
            template_name: Name of the template

        Returns:
            Path to template file, or None if not found
        """
        # Try different extensions and paths
        extensions = [".yaml", ".yml", ""]
        filenames = [
            template_name,
            f"{template_name}_template",
            f"base_{template_name}",
        ]

        for search_path in self.search_paths:
            if not search_path.exists():
                continue

            for filename in filenames:
                for ext in extensions:
                    template_path = search_path / f"{filename}{ext}"
                    if template_path.exists():
                        return template_path

        return None

    def _deep_merge(
        self,
        base: Dict[str, Any],
        override: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Deep merge two dictionaries.

        Args:
            base: Base dictionary
            override: Dictionary to merge on top

        Returns:
            Merged dictionary
        """
        result = base.copy()

        for key, value in override.items():
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                # Recursively merge nested dicts
                result[key] = self._deep_merge(result[key], value)
            elif value is not None:
                # Override with new value
                result[key] = value

        return result

    def _merge_list_field(
        self,
        base_list: List[Any],
        child_list: List[Any],
    ) -> List[Any]:
        """
        Merge list fields with $inherit support.

        If child_list contains $inherit token, parent items are included
        at that position. Otherwise, child_list replaces base_list entirely.

        Args:
            base_list: Base list from parent template
            child_list: Child list from agent definition

        Returns:
            Merged list
        """
        if not child_list:
            return base_list

        if INHERIT_TOKEN not in child_list:
            # No inherit token - replace entirely
            return child_list

        # Build merged list with inheritance
        result = []
        for item in child_list:
            if item == INHERIT_TOKEN:
                # Insert all parent items at this position
                for base_item in base_list:
                    if base_item not in result:
                        result.append(base_item)
            elif item not in result:
                result.append(item)

        return result

    def list_templates(self) -> List[Dict[str, Any]]:
        """
        List available templates.

        Returns:
            List of template info dictionaries
        """
        templates = []

        for search_path in self.search_paths:
            if not search_path.exists():
                continue

            for yaml_file in search_path.glob("*.yaml"):
                try:
                    with open(yaml_file, "r", encoding="utf-8") as f:
                        data = yaml.safe_load(f)

                    if not isinstance(data, dict):
                        continue

                    template_name = yaml_file.stem

                    templates.append({
                        "name": template_name,
                        "path": str(yaml_file),
                        "abstract": data.get("abstract", False),
                        "display_name": data.get("name", template_name),
                        "description": data.get("description", data.get("persona", "")),
                        "tools_count": len(data.get("tools", [])),
                        "capabilities_count": len(data.get("capabilities", [])),
                    })

                except Exception as e:
                    logger.warning(f"Failed to read template {yaml_file}: {e}")

        return templates

    def validate_template(self, template_name: str) -> Dict[str, Any]:
        """
        Validate a template can be loaded and resolved.

        Args:
            template_name: Name of the template

        Returns:
            Validation result
        """
        try:
            template = self._load_template(template_name)

            # Check for required fields
            warnings = []
            if not template.get("name"):
                warnings.append("Template has no 'name' field")

            # Check if it has extends (circular reference check)
            if "extends" in template:
                try:
                    self.resolve(template)
                except TemplateResolutionError as e:
                    return {
                        "valid": False,
                        "error": f"Circular or broken inheritance: {e}",
                    }

            return {
                "valid": True,
                "template_name": template_name,
                "is_abstract": template.get("abstract", False),
                "warnings": warnings if warnings else None,
            }

        except TemplateResolutionError as e:
            return {
                "valid": False,
                "error": str(e),
            }

    def clear_cache(self):
        """Clear the template cache."""
        self._template_cache.clear()


def resolve_agent_template(
    agent_data: Dict[str, Any],
    templates_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Convenience function to resolve template inheritance.

    Args:
        agent_data: Agent YAML data
        templates_dir: Optional templates directory

    Returns:
        Resolved agent configuration
    """
    resolver = AgentTemplateResolver(templates_dir)
    return resolver.resolve(agent_data)


def deep_merge_dicts(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """
    Deep merge two dictionaries (exported for use by other modules).

    Args:
        base: Base dictionary
        override: Dictionary to merge on top

    Returns:
        Merged dictionary
    """
    result = base.copy()

    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = deep_merge_dicts(result[key], value)
        elif value is not None:
            result[key] = value

    return result
