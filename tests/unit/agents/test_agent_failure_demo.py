#!/usr/bin/env python3
"""
Demo test file that intentionally fails to demonstrate failed test file generation.
"""

import os
import pytest


# This file intentionally contains failing tests for demo/UX validation.
# It must be opt-in so normal CI/local runs can pass.
if os.getenv("RUN_DEMO_FAILING_TESTS", "false").lower() != "true":
    pytest.skip("Skipping demo failing tests (set RUN_DEMO_FAILING_TESTS=true to enable)", allow_module_level=True)


def test_this_will_fail():
    """This test will fail to demonstrate the failed test file generation."""
    assert False, "This test is designed to fail for demonstration purposes"

def test_this_will_error():
    """This test will error to demonstrate error file generation."""
    raise ValueError("This test is designed to error for demonstration purposes")

def test_this_will_pass():
    """This test will pass to show mixed results."""
    assert True

def test_another_failure():
    """Another failing test."""
    assert 1 == 2, "One should not equal two"

if __name__ == "__main__":
    pytest.main([__file__, "-v"]) 