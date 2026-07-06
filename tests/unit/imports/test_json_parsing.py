#!/usr/bin/env python3
"""
Test script to test JSON parsing in the settings field.
"""

import json
import traceback

def test_json_parsing():
    """Test JSON parsing for the settings field."""
    print("Testing JSON parsing for settings field...")
    print("=" * 60)
    
    # This is the exact value from the CSV
    settings_value = '{"admin_only": true}'
    print(f"Settings value: {repr(settings_value)}")
    
    try:
        # Test the exact logic from _parse_json_field
        print("\n1. Testing _parse_json_field logic:")
        
        if not settings_value.strip():
            result = []
            print("  Empty value, returning: []")
        else:
            cleaned_value = settings_value.strip()
            cleaned_value = cleaned_value.strip('"\'')
            print(f"  Cleaned value: {repr(cleaned_value)}")
            
            if cleaned_value.startswith('[') and cleaned_value.endswith(']'):
                result = json.loads(cleaned_value)
                print(f"  JSON array detected, parsed: {result}")
            elif ',' in cleaned_value and not cleaned_value.startswith('['):
                items = [item.strip().strip('"\'') for item in cleaned_value.split(',')]
                result = [item for item in items if item]
                print(f"  Comma-separated values detected, parsed: {result}")
            else:
                result = [cleaned_value] if cleaned_value else []
                print(f"  Single value detected, wrapped in array: {result}")
        
        print(f"  Final result: {result}")
        print(f"  Result type: {type(result)}")
        
        # Test if the result can be used as a dict
        print(f"\n2. Testing if result can be used as a dict:")
        if isinstance(result, dict):
            print(f"  ✅ Result is a dict, can access keys")
            print(f"  admin_only: {result.get('admin_only')}")
        elif isinstance(result, list):
            print(f"  ⚠️ Result is a list, not a dict")
            print(f"  This might be the issue!")
            
            # Test what happens when we try to access with string key
            try:
                test_access = result['admin_only']
                print(f"  ❌ ERROR: List supports string indexing: {test_access}")
                print(f"  This is the 'list indices must be integers or slices, not str' error!")
            except (TypeError, IndexError):
                print(f"  ✅ List does not support string indexing (expected)")
            except Exception as e:
                print(f"  ❌ Unexpected error: {e}")
        else:
            print(f"  ❌ Result is neither dict nor list: {type(result)}")
        
    except Exception as e:
        print(f"❌ Error during JSON parsing test: {e}")
        traceback.print_exc()

if __name__ == "__main__":
    test_json_parsing() 