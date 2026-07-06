"""
Prompt Template Utilities

Utility functions for working with prompt templates including variable extraction,
validation, and formatting.
"""

import re
import logging
from typing import List, Dict, Any, Tuple

logger = logging.getLogger(__name__)


def extract_template_variables(content: str) -> List[str]:
    """
    Extract {variable} names from template string.
    
    Args:
        content: Template string with {variable} placeholders
        
    Returns:
        List of unique variable names found in template
        
    Example:
        >>> extract_template_variables("Hello {name}, today is {date}")
        ['name', 'date']
    """
    # Pattern matches {variable} or {variable_name}
    # Handles nested braces like {{literal}} by looking for single braces
    pattern = r'\{([^}]+)\}'
    
    matches = re.findall(pattern, content)
    
    # Remove duplicates and return sorted list
    unique_vars = sorted(list(set(matches)))
    
    return unique_vars


def validate_template_variables(
    content: str,
    provided_variables: Dict[str, Any]
) -> Tuple[bool, List[str]]:
    """
    Validate all variables in template are provided.
    
    Args:
        content: Template string with {variable} placeholders
        provided_variables: Dictionary of variable names to values
        
    Returns:
        Tuple of (is_valid, missing_variables)
        - is_valid: True if all required variables are provided
        - missing_variables: List of variable names that are missing
        
    Example:
        >>> validate_template_variables(
        ...     "Hello {name}, today is {date}",
        ...     {"name": "Alice"}
        ... )
        (False, ['date'])
    """
    required_variables = extract_template_variables(content)
    provided_keys = set(provided_variables.keys())
    required_keys = set(required_variables)
    
    missing = sorted(list(required_keys - provided_keys))
    is_valid = len(missing) == 0
    
    return is_valid, missing


def format_template(
    content: str,
    variables: Dict[str, Any],
    strict: bool = True
) -> str:
    """
    Format template with variable substitution.
    
    Args:
        content: Template string with {variable} placeholders
        variables: Dictionary of variable names to values
        strict: If True, raise KeyError for missing variables. If False, leave placeholder.
        
    Returns:
        Formatted string with variables substituted
        
    Example:
        >>> format_template(
        ...     "Hello {name}, today is {date}",
        ...     {"name": "Alice", "date": "2025-01-01"}
        ... )
        'Hello Alice, today is 2025-01-01'
        
    Raises:
        KeyError: If strict=True and variable is missing
    """
    if strict:
        # Validate all variables are provided
        is_valid, missing = validate_template_variables(content, variables)
        if not is_valid:
            raise KeyError(f"Missing required template variables: {', '.join(missing)}")
        
        # Use format with strict validation
        try:
            return content.format(**variables)
        except KeyError as e:
            logger.error(f"Template formatting failed: {e}")
            raise
    else:
        # Non-strict: Use safe_substitute-like behavior
        # Replace only variables that exist, leave others as-is
        result = content
        for key, value in variables.items():
            pattern = r'\{' + re.escape(key) + r'\}'
            result = re.sub(pattern, str(value), result)
        return result


def get_template_variable_types(content: str) -> Dict[str, str]:
    """
    Infer variable types from template content (optional enhancement).
    
    This could be extended to detect variable types based on usage patterns,
    but for now just returns 'str' for all variables.
    
    Args:
        content: Template string
        
    Returns:
        Dictionary mapping variable names to inferred types
    """
    variables = extract_template_variables(content)
    # Default to string type for all variables
    # Could be enhanced to detect types from context
    return {var: "str" for var in variables}


