#!/usr/bin/env python3
import sys
import os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from modules.tool_registry_manager import get_tool_registry_manager
from modules.database import SessionLocal

def test_tools():
    db = SessionLocal()
    try:
        manager = get_tool_registry_manager(db)
        tools = manager.get_ecosystem_tools(1)
        print('Tools for admin ecosystem:')
        for tool in tools:
            print(f'  {tool.get("name", tool.get("tool_id"))}: enabled={tool.get("is_enabled")}')
    finally:
        db.close()

if __name__ == "__main__":
    test_tools() 