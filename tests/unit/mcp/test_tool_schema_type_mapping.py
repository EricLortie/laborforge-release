"""Tests for ``_type_to_json_schema`` — the Python-annotation → JSON-Schema mapper
used to build MCP tool ``input_schema`` fragments.

Regression focus: container types must map to their structural JSON Schema
equivalents (object / array) rather than collapsing to the ``{"type": "string"}``
fallback, and a parameter must NEVER be dropped — an unknown type degrades to a
permissive string instead of vanishing from the advertised schema.
"""

from typing import Any, Dict, List, Mapping, Optional, Sequence

from modules.mcp_servers._framework.decorators import _type_to_json_schema


def test_dict_maps_to_open_object():
    schema = _type_to_json_schema(Dict[str, Any])
    assert schema["type"] == "object"
    assert schema.get("additionalProperties") is True


def test_bare_dict_maps_to_open_object():
    schema = _type_to_json_schema(dict)
    assert schema["type"] == "object"
    assert schema.get("additionalProperties") is True


def test_optional_dict_maps_to_object():
    schema = _type_to_json_schema(Optional[Dict[str, Any]])
    assert schema["type"] == "object"
    assert schema.get("additionalProperties") is True


def test_mapping_maps_to_object():
    # Regression: Mapping[...] previously fell through to {"type": "string"}.
    schema = _type_to_json_schema(Mapping[str, Any])
    assert schema["type"] == "object"


def test_list_maps_to_array_with_items():
    # Regression: List[str].__name__ == "list", which used to short-circuit to a
    # bare {"type": "array"} and drop the element type.
    schema = _type_to_json_schema(List[str])
    assert schema["type"] == "array"
    assert schema["items"]["type"] == "string"


def test_sequence_maps_to_array_with_items():
    # Regression: Sequence[...] previously fell through to {"type": "string"}.
    schema = _type_to_json_schema(Sequence[int])
    assert schema["type"] == "array"
    assert schema["items"]["type"] == "integer"


def test_optional_list_maps_to_array():
    schema = _type_to_json_schema(Optional[List[str]])
    assert schema["type"] == "array"
    assert schema["items"]["type"] == "string"


def test_scalar_types_unchanged():
    assert _type_to_json_schema(str) == {"type": "string"}
    assert _type_to_json_schema(int) == {"type": "integer"}
    assert _type_to_json_schema(float) == {"type": "number"}
    assert _type_to_json_schema(bool) == {"type": "boolean"}


def test_unknown_type_falls_back_to_string_not_dropped():
    class Weird:
        pass

    # The contract is "never drop the param"; an unknown type degrades to string.
    assert _type_to_json_schema(Weird) == {"type": "string"}


def test_returned_schema_is_fresh_each_call():
    # The caller mutates the returned dict (to attach a default), so the mapper
    # must not hand back a shared object.
    a = _type_to_json_schema(Dict[str, Any])
    b = _type_to_json_schema(Dict[str, Any])
    a["default"] = {"x": 1}
    assert "default" not in b
