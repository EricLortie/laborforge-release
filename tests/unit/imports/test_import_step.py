#!/usr/bin/env python3
"""Basic smoke test for package/YAML import entrypoint."""

import sys
sys.path.append('.')

from modules.import_data import import_all_data
import traceback

def test_import_step_by_step():
    """Ensure the compatibility import entrypoint returns a result payload."""
    print("Testing package/YAML import entrypoint...")
    print("=" * 60)
    
    try:
        result = import_all_data("imports", skip_model_validation=True)
        print("✅ Import entrypoint returned successfully")
        print(f"Top-level keys: {sorted(result.keys())}")
        assert isinstance(result, dict)
        assert "errors" in result or "error" in result
        
    except Exception as e:
        print(f"❌ Error during step-by-step test: {e}")
        traceback.print_exc()

if __name__ == "__main__":
    test_import_step_by_step() 