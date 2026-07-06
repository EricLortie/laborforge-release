"""RFC 8785 JSON Canonicalization Scheme."""

from __future__ import annotations

import pytest

from modules.federation.vc.jcs import canonicalize

BS = chr(92)  # backslash, to keep escape expectations unambiguous
QT = chr(34)  # double quote


def test_keys_are_sorted():
    assert canonicalize({"b": 1, "a": 2}) == b'{"a":2,"b":1}'


def test_nested_objects_sorted_arrays_preserved():
    out = canonicalize({"z": [3, 1, 2], "a": {"y": 1, "x": 2}})
    assert out == b'{"a":{"x":2,"y":1},"z":[3,1,2]}'


def test_integers_bools_null():
    assert canonicalize({"n": 0, "m": -5}) == b'{"m":-5,"n":0}'
    assert canonicalize({"t": True, "f": False, "z": None}) == b'{"f":false,"t":true,"z":null}'


def test_string_escapes():
    assert canonicalize({"k": QT}) == ('{"k":"' + BS + QT + '"}').encode()
    assert canonicalize({"k": BS}) == ('{"k":"' + BS + BS + '"}').encode()
    assert canonicalize({"k": "\n"}) == ('{"k":"' + BS + 'n"}').encode()
    assert canonicalize({"k": "\t"}) == ('{"k":"' + BS + 't"}').encode()
    assert canonicalize({"k": chr(1)}) == ('{"k":"' + BS + 'u0001"}').encode()


def test_non_ascii_emitted_as_utf8():
    assert canonicalize({"k": "é"}) == '{"k":"é"}'.encode("utf-8")


def test_floats_rejected():
    with pytest.raises(ValueError):
        canonicalize({"x": 1.5})


def test_deterministic_regardless_of_input_order():
    a = canonicalize({"a": 1, "b": {"d": 4, "c": 3}})
    b = canonicalize({"b": {"c": 3, "d": 4}, "a": 1})
    assert a == b == b'{"a":1,"b":{"c":3,"d":4}}'
