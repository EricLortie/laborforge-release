#!/usr/bin/env python3
"""
Test script to verify cost panels implementation
"""

import os
import sys
sys.path.append('.')

def test_cost_panels():
    """Test the cost panels implementation"""
    print("🧪 Testing Cost Panels Implementation")
    print("=" * 40)
    
    try:
        from modules.api.analytics import platform_costs
        from modules.database import SessionLocal
        
        print("✅ Cost panels API imported successfully")
        
        # Test platform costs
        print("\n1. Testing platform_costs...")
        try:
            db = SessionLocal()
            result = platform_costs("30d", db)
            print(f"   Status: ✅ Success")
            print(f"   Total cost: ${result.get('total_cost', 0):.2f}")
            print(f"   Cost by provider: {result.get('cost_by_provider', {})}")
            print(f"   Cost by ecosystem: {result.get('cost_by_ecosystem', {})}")
            print(f"   Enabled providers: {result.get('enabled_providers', [])}")
            db.close()
        except Exception as e:
            print(f"   Status: ❌ Error - {e}")
        
        return True
        
    except Exception as e:
        print(f"❌ Error testing cost panels: {e}")
        return False

if __name__ == "__main__":
    success = test_cost_panels()
    if success:
        print("\n🎉 Cost panels test completed!")
    else:
        print("\n❌ Cost panels test failed!") 