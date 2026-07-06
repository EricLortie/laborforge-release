"""
Template Engine for Skill Prompt Resolution

Provides Handlebars-like template resolution for skill prompt templates.

Supported syntax:
- {{variable}} - Variable substitution
- {{#if condition}}...{{/if}} - Conditional blocks
- {{#unless condition}}...{{/unless}} - Inverse conditional blocks
- {{else}} - Else clause for conditionals

Future support (not yet implemented):
- {{#each items}}...{{/each}} - Iteration
- {{#with context}}...{{/with}} - Context switching

Workflow node templates (`modules/workflows/nodes/base.py`) use **Jinja2** instead; packaged
`workflows.yaml` may still contain legacy `{{#if}}` / `{{#each}}` markers, which are normalized
to Jinja before rendering.
"""

import re
import logging
from typing import Dict, Any, Optional, List

logger = logging.getLogger(__name__)


class TemplateEngine:
    """
    Simple Handlebars-like template engine for skill prompts.

    Resolves variables and conditional blocks in template strings.
    """

    # Block openers after `{{#` that are implemented in resolve()
    _ALLOWED_BLOCK_HELPERS = frozenset({"if", "unless"})

    # Regex patterns
    VARIABLE_PATTERN = re.compile(r'\{\{([a-zA-Z_][a-zA-Z0-9_\.]*)\}\}')
    IF_PATTERN = re.compile(
        r'\{\{#if\s+([a-zA-Z_][a-zA-Z0-9_\.]*)\}\}(.*?)(?:\{\{else\}\}(.*?))?\{\{/if\}\}',
        re.DOTALL
    )
    UNLESS_PATTERN = re.compile(
        r'\{\{#unless\s+([a-zA-Z_][a-zA-Z0-9_\.]*)\}\}(.*?)(?:\{\{else\}\}(.*?))?\{\{/unless\}\}',
        re.DOTALL
    )

    def __init__(self, context: Optional[Dict[str, Any]] = None):
        """
        Initialize template engine with optional context.

        Args:
            context: Dictionary of variables for template resolution
        """
        self.context = context or {}

    def resolve(self, template: str, context: Optional[Dict[str, Any]] = None) -> str:
        """
        Resolve a template string with the given context.

        Args:
            template: Template string with {{variable}} placeholders
            context: Optional context to merge with instance context

        Returns:
            Resolved template string
        """
        # Merge contexts (provided context overrides instance context)
        merged_context = {**self.context, **(context or {})}

        # Process conditionals first (they may contain variables)
        result = self._process_conditionals(template, merged_context)

        # Then substitute variables
        result = self._substitute_variables(result, merged_context)

        return result

    def _get_value(self, key: str, context: Dict[str, Any]) -> Any:
        """
        Get a value from context by key, supporting dot notation.

        Args:
            key: Variable key (may use dot notation like "user.name")
            context: Context dictionary

        Returns:
            Value from context or None if not found
        """
        parts = key.split('.')
        value = context

        for part in parts:
            if isinstance(value, dict):
                value = value.get(part)
            elif hasattr(value, part):
                value = getattr(value, part)
            else:
                return None

            if value is None:
                return None

        return value

    def _is_truthy(self, value: Any) -> bool:
        """
        Check if a value is truthy for conditional evaluation.

        Args:
            value: Value to check

        Returns:
            True if value is truthy
        """
        if value is None:
            return False
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return len(value.strip()) > 0
        if isinstance(value, (list, dict)):
            return len(value) > 0
        if isinstance(value, (int, float)):
            return value != 0
        return bool(value)

    def _process_conditionals(self, template: str, context: Dict[str, Any]) -> str:
        """
        Process {{#if}} and {{#unless}} blocks.

        Args:
            template: Template string
            context: Context dictionary

        Returns:
            Template with conditionals resolved
        """
        result = template

        # Process {{#if variable}}...{{/if}} blocks
        def replace_if(match):
            variable = match.group(1)
            if_content = match.group(2)
            else_content = match.group(3) if match.group(3) else ""

            value = self._get_value(variable, context)

            if self._is_truthy(value):
                return if_content
            else:
                return else_content

        result = self.IF_PATTERN.sub(replace_if, result)

        # Process {{#unless variable}}...{{/unless}} blocks
        def replace_unless(match):
            variable = match.group(1)
            unless_content = match.group(2)
            else_content = match.group(3) if match.group(3) else ""

            value = self._get_value(variable, context)

            if not self._is_truthy(value):
                return unless_content
            else:
                return else_content

        result = self.UNLESS_PATTERN.sub(replace_unless, result)

        return result

    def _substitute_variables(self, template: str, context: Dict[str, Any]) -> str:
        """
        Substitute {{variable}} placeholders with values from context.

        Args:
            template: Template string
            context: Context dictionary

        Returns:
            Template with variables substituted
        """
        def replace_variable(match):
            key = match.group(1)
            value = self._get_value(key, context)

            if value is None:
                # Leave placeholder for missing values
                logger.debug(f"Template variable '{key}' not found in context")
                return ""

            return str(value)

        return self.VARIABLE_PATTERN.sub(replace_variable, template)

    def get_required_variables(self, template: str) -> List[str]:
        """
        Extract all variable names used in a template.

        Args:
            template: Template string

        Returns:
            List of unique variable names
        """
        variables = set()

        # Find all {{variable}} patterns
        for match in self.VARIABLE_PATTERN.finditer(template):
            variables.add(match.group(1))

        # Find variables in {{#if variable}} patterns
        for match in self.IF_PATTERN.finditer(template):
            variables.add(match.group(1))

        # Find variables in {{#unless variable}} patterns
        for match in self.UNLESS_PATTERN.finditer(template):
            variables.add(match.group(1))

        return sorted(list(variables))

    def validate_template(self, template: str) -> List[str]:
        """
        Validate a template for syntax errors.

        Args:
            template: Template string

        Returns:
            List of validation errors (empty if valid)
        """
        errors = []

        # Check for unbalanced if blocks
        if_opens = len(re.findall(r'\{\{#if\s+', template))
        if_closes = len(re.findall(r'\{\{/if\}\}', template))
        if if_opens != if_closes:
            errors.append(f"Unbalanced #if blocks: {if_opens} opens, {if_closes} closes")

        # Check for unbalanced unless blocks
        unless_opens = len(re.findall(r'\{\{#unless\s+', template))
        unless_closes = len(re.findall(r'\{\{/unless\}\}', template))
        if unless_opens != unless_closes:
            errors.append(f"Unbalanced #unless blocks: {unless_opens} opens, {unless_closes} closes")

        # Check for empty variable names
        empty_vars = re.findall(r'\{\{\s*\}\}', template)
        if empty_vars:
            errors.append(f"Found {len(empty_vars)} empty variable placeholders")

        # Unsupported Handlebars-style block openers (only if / unless are implemented)
        for match in re.finditer(r"\{\{#\s*([a-zA-Z_][a-zA-Z0-9_]*)\b", template):
            helper = match.group(1)
            if helper not in self._ALLOWED_BLOCK_HELPERS:
                errors.append(
                    f"Unsupported block helper {{#{helper} ...}} — only "
                    f"{', '.join(sorted(self._ALLOWED_BLOCK_HELPERS))} are implemented"
                )

        if "{{/each}}" in template:
            errors.append("Found {{/each}} — iteration blocks are not implemented in skill templates")
        if "{{/eq}}" in template:
            errors.append("Found {{/eq}} — equality blocks are not implemented in skill templates")

        if re.search(r"\{\{\s*this\s*\}\}", template):
            errors.append(
                "{{this}} is not supported in skill templates — use named fields from "
                "the skill input schema (e.g. {{labels}}) or prose instructions"
            )

        return list(dict.fromkeys(errors))


def resolve_template(template: str, context: Dict[str, Any]) -> str:
    """
    Convenience function to resolve a template with context.

    Args:
        template: Template string
        context: Context dictionary

    Returns:
        Resolved template string
    """
    engine = TemplateEngine()
    return engine.resolve(template, context)


def get_template_variables(template: str) -> List[str]:
    """
    Convenience function to get variables used in a template.

    Args:
        template: Template string

    Returns:
        List of variable names
    """
    engine = TemplateEngine()
    return engine.get_required_variables(template)


def validate_template(template: str) -> List[str]:
    """
    Convenience function to validate a template.

    Args:
        template: Template string

    Returns:
        List of validation errors (empty if valid)
    """
    engine = TemplateEngine()
    return engine.validate_template(template)
