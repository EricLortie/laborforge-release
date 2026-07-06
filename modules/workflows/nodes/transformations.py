"""
Transformation Nodes for LangGraph Workflows

These nodes process and transform data, including JSON manipulation,
text processing, data merging, and template rendering.
"""

import logging
import json
import re
from typing import Dict, Any, List
from datetime import datetime

from modules.workflows.nodes.base import WorkflowNode, NodeExecutionError

logger = logging.getLogger(__name__)


class JSONTransformNode(WorkflowNode):
    """
    Transform JSON data, either by rendering a Jinja2 template or by applying a
    list of structured operations.

    Two config contracts are supported:

    1. Template contract (canonical — used by the content-creation workflow's
       ``store_expansion`` node and the structured ``author_document`` path):
        transform: Jinja2 template rendered against the full workflow context
            (``input.*``, ``state.*``, top-level keys, ``tojson`` etc.); the
            rendered text is parsed back into a native dict/list when it is JSON.
        output_key: Key to store the rendered value (default: "transformed_data")

    2. Operations contract (legacy):
        input_key: State key containing input data
        operations: List of transformation operations
            - type: "extract" | "filter" | "map" | "merge"
            - path: JSONPath-style dot path
        output_key: Key to store transformed data (default: "transformed_data")

    Output State:
        <output_key>: Transformed JSON data
    """

    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "json_transform", config, label)

    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        output_key = self._get_config_value("output_key", default="transformed_data")

        # Canonical template contract. `transform` is a Jinja2 template rendered
        # against the workflow state; `_interpolate` renders it through the full
        # template context and parses JSON-looking output into a native dict/list.
        transform_template = self._get_config_value("transform")
        if transform_template is not None:
            rendered = self._interpolate(transform_template, state)
            # `_interpolate` already returns a native dict/list when the rendered
            # text parses as JSON; if it stayed a string, try once more so
            # downstream nodes get structured data rather than a JSON string.
            if isinstance(rendered, str):
                stripped = rendered.strip()
                if stripped:
                    try:
                        rendered = json.loads(stripped)
                    except (json.JSONDecodeError, ValueError):
                        pass  # not JSON -- store the rendered string as-is
            return {
                "state": {
                    output_key: rendered
                },
                "logs": [f"JSON transform rendered template -> '{output_key}'"]
            }

        # Legacy operations contract. Read input from the dynamic state dict
        # (state.state) -- never the phantom "data" key, which never exists.
        input_key = self._get_config_value("input_key", required=True)
        operations = self._get_config_value("operations", default=[])

        input_data = self._get_input_value(state, input_key)
        if input_data is None:
            raise NodeExecutionError(
                self.node_id,
                f"Input key '{input_key}' not found in state"
            )

        # Apply transformations
        result = input_data

        for operation in operations:
            op_type = operation.get("type")

            if op_type == "extract":
                path = operation.get("path", "")
                result = self._extract_path(result, path)

            elif op_type == "filter":
                condition = operation.get("condition", {})
                result = self._filter_data(result, condition)

            elif op_type == "map":
                mapping = operation.get("mapping", {})
                result = self._map_data(result, mapping)

            elif op_type == "merge":
                merge_with = operation.get("merge_with", {})
                result = {**result, **merge_with}

        return {
            "state": {
                output_key: result
            },
            "logs": [f"JSON transformed: {len(operations)} operations applied"]
        }
    
    def _extract_path(self, data: Any, path: str) -> Any:
        """Extract data using dot notation path"""
        if not path:
            return data
        
        parts = path.split(".")
        current = data
        
        for part in parts:
            if isinstance(current, dict):
                current = current.get(part)
            elif isinstance(current, list) and part.isdigit():
                current = current[int(part)]
            else:
                return None
        
        return current
    
    def _filter_data(self, data: Any, condition: Dict[str, Any]) -> Any:
        """Filter list data based on condition"""
        if not isinstance(data, list):
            return data
        
        field = condition.get("field")
        operator = condition.get("operator", "==")
        value = condition.get("value")
        
        filtered = []
        for item in data:
            item_value = self._extract_path(item, field)
            
            if operator == "==" and item_value == value:
                filtered.append(item)
            elif operator == "!=" and item_value != value:
                filtered.append(item)
            elif operator == ">" and item_value > value:
                filtered.append(item)
            elif operator == "<" and item_value < value:
                filtered.append(item)
            elif operator == "contains" and value in str(item_value):
                filtered.append(item)
        
        return filtered
    
    def _map_data(self, data: Any, mapping: Dict[str, str]) -> Any:
        """Map/rename fields in data"""
        if isinstance(data, dict):
            return {mapping.get(k, k): v for k, v in data.items()}
        elif isinstance(data, list):
            return [self._map_data(item, mapping) for item in data]
        else:
            return data


class TextProcessNode(WorkflowNode):
    """
    Process text with various operations.
    
    Config:
        input_key: State key containing input text
        operations: List of text operations
            - type: "uppercase" | "lowercase" | "trim" | "replace" | "regex" | "split" | "join"
            - pattern: Regex pattern (for replace/regex)
            - replacement: Replacement string
            - delimiter: Delimiter for split/join
        output_key: Key to store processed text (default: "processed_text")
    
    Output State:
        <output_key>: Processed text
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "text_process", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Get configuration
        input_key = self._get_config_value("input_key", required=True)
        operations = self._get_config_value("operations", default=[])
        output_key = self._get_config_value("output_key", default="processed_text")
        
        # Get input text from the dynamic state dict (state.state)
        result = self._get_input_value(state, input_key)
        if result is None:
            raise NodeExecutionError(
                self.node_id,
                f"Input key '{input_key}' not found in state"
            )
        
        # Apply operations
        for operation in operations:
            op_type = operation.get("type")
            
            if op_type == "uppercase":
                result = result.upper()
            
            elif op_type == "lowercase":
                result = result.lower()
            
            elif op_type == "trim":
                result = result.strip()
            
            elif op_type == "replace":
                pattern = operation.get("pattern", "")
                replacement = operation.get("replacement", "")
                result = result.replace(pattern, replacement)
            
            elif op_type == "regex":
                pattern = operation.get("pattern", "")
                replacement = operation.get("replacement", "")
                result = re.sub(pattern, replacement, result)
            
            elif op_type == "split":
                delimiter = operation.get("delimiter", " ")
                result = result.split(delimiter)
            
            elif op_type == "join":
                delimiter = operation.get("delimiter", " ")
                if isinstance(result, list):
                    result = delimiter.join(str(item) for item in result)

        return {
            "state": {
                output_key: result
            },
            "logs": [f"Text processed: {len(operations)} operations applied"]
        }


class DataMergeNode(WorkflowNode):
    """
    Merge data from multiple state keys.
    
    Config:
        input_keys: List of state keys to merge
        merge_strategy: "shallow" | "deep" | "array" (default: "shallow")
            - shallow: Merge top-level keys (later keys override earlier)
            - deep: Recursively merge nested dicts
            - array: Concatenate all values into array
        output_key: Key to store merged data (default: "merged_data")
    
    Output State:
        <output_key>: Merged data
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "data_merge", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Get configuration
        input_keys = self._get_config_value("input_keys", required=True)
        if not isinstance(input_keys, list) or len(input_keys) < 2:
            raise NodeExecutionError(
                self.node_id,
                "input_keys must be a list with at least 2 keys"
            )
        
        merge_strategy = self._get_config_value("merge_strategy", default="shallow")
        output_key = self._get_config_value("output_key", default="merged_data")
        
        # Get input data from the dynamic state dict (state.state)
        input_data = []
        for key in input_keys:
            value = self._get_input_value(state, key)
            if value is not None:
                input_data.append(value)
        
        if not input_data:
            raise NodeExecutionError(
                self.node_id,
                f"None of the input keys {input_keys} found in state"
            )
        
        # Merge based on strategy
        if merge_strategy == "array":
            result = input_data
        elif merge_strategy == "deep":
            result = {}
            for data in input_data:
                if isinstance(data, dict):
                    result = self._deep_merge(result, data)
        else:  # shallow
            result = {}
            for data in input_data:
                if isinstance(data, dict):
                    result.update(data)

        return {
            "state": {
                output_key: result
            },
            "logs": [f"Data merged: {len(input_data)} sources using {merge_strategy} strategy"]
        }
    
    def _deep_merge(self, base: Dict, update: Dict) -> Dict:
        """Recursively merge two dictionaries"""
        result = base.copy()
        
        for key, value in update.items():
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = self._deep_merge(result[key], value)
            else:
                result[key] = value
        
        return result


class TemplateRenderNode(WorkflowNode):
    """
    Render Jinja2 templates with state data.
    
    Config:
        template: Jinja2 template string
        template_file: Path to template file (alternative to template)
        context_keys: List of state keys to include in template context
        output_key: Key to store rendered output (default: "rendered_output")
        output_format: "text" | "html" | "markdown" (default: "text")
    
    Output State:
        <output_key>: Rendered template output
    """
    
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "template_render", config, label)
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        from jinja2 import Environment, FileSystemLoader

        # Get configuration
        template_str = self._get_config_value("template")
        template_file = self._get_config_value("template_file")

        if not template_str and not template_file:
            raise NodeExecutionError(
                self.node_id,
                "Either 'template' or 'template_file' must be specified"
            )

        context_keys = self._get_config_value("context_keys", default=[])
        output_key = self._get_config_value("output_key", default="rendered_output")
        output_format = self._get_config_value("output_format", default="text")

        # Build template context from the dynamic workflow state. Use the same
        # rich context every other interpolating node uses (input.*, state.*,
        # top-level keys with dot-access, plus workflow metadata) so templates
        # that reference {{input.x}}, {{state.x}} or bare top-level keys resolve.
        # The node previously built its context from state.get("data", {}) -- a
        # key that never exists -- so it rendered every template against an empty
        # context and emitted empty/garbage output.
        context = self._build_template_context(state)

        # If specific context_keys are requested, ensure they are present as
        # top-level names (read from the dynamic state dict, dot-notation aware).
        if context_keys:
            for key in context_keys:
                value = self._get_input_value(state, key)
                if value is not None:
                    context[key] = value

        # Render template
        # Enable autoescape for HTML output to prevent XSS
        enable_autoescape = output_format.lower() in ("html", "htm", "xml")
        try:
            if template_str:
                env = Environment(autoescape=enable_autoescape)
                template = env.from_string(template_str)
                rendered = template.render(**context)
            else:
                # Load from file - use autoescape for HTML files
                env = Environment(
                    loader=FileSystemLoader("."),
                    autoescape=enable_autoescape
                )
                template = env.get_template(template_file)
                rendered = template.render(**context)

            return {
                "state": {
                    output_key: rendered
                },
                "logs": [f"Template rendered: {len(rendered)} characters, format={output_format}"]
            }

        except Exception as e:
            raise NodeExecutionError(
                self.node_id,
                f"Template rendering failed: {str(e)}",
                original_error=e
            )
