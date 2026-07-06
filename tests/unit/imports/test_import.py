#!/usr/bin/env python3
"""Test script for package/YAML import functionality."""

from modules.import_data import import_all_data

def main():
    print("Testing package/YAML import functionality...")
    
    try:
        result = import_all_data()
        print("\nImport Results:")
        print(f"Ecosystems: {len(result['ecosystems'])}")
        print(f"Users: {len(result['users'])}")
        print(f"Agents: {len(result['agents'])}")
        print(f"Errors: {len(result['errors'])}")
        
        if result['ecosystems']:
            print("\nEcosystem details:")
            for eco in result['ecosystems']:
                print(f"  - {eco}")
        
        if result['users']:
            print("\nUser details:")
            for user in result['users']:
                print(f"  - {user}")
                
        if result['agents']:
            print("\nAgent details:")
            for agent in result['agents']:
                print(f"  - {agent}")
                
        if result['errors']:
            print("\nErrors:")
            for error in result['errors']:
                print(f"  - {error}")
                
    except Exception as e:
        print(f"Error during import: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    main() 