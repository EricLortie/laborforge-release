#!/usr/bin/env python3
"""
Test script to isolate the ecosystem creation issue.
"""

import sys
sys.path.append('.')

from modules.database import SessionLocal
from modules.models import Ecosystem
import traceback

def test_ecosystem_creation():
    """Test ecosystem creation specifically."""
    print("Testing ecosystem creation...")
    print("=" * 60)
    
    try:
        # Create database session
        print("1. Creating database session...")
        db = SessionLocal()
        print("✅ Database session created")
        
        # Test basic ecosystem creation
        print("\n2. Testing basic ecosystem creation...")
        
        # Create a simple ecosystem object
        ecosystem_data = {
            "name": "Test Ecosystem",
            "slug": "test-ecosystem",
            "description": "Test ecosystem for debugging",
            "ecosystem_prompt": "",
            "system_prompt": "",
            "logo_url": "",
            "website_url": "",
            "contact_email": "",
            "settings": {},
            "is_active": True
        }
        
        print(f"Ecosystem data: {ecosystem_data}")
        
        # Try to create the ecosystem
        ecosystem = Ecosystem(**ecosystem_data)
        print("✅ Ecosystem object created")
        
        # Try to add to database
        print("\n3. Adding ecosystem to database...")
        db.add(ecosystem)
        print("✅ Ecosystem added to session")
        
        # Try to commit
        print("\n4. Committing to database...")
        db.commit()
        print("✅ Database commit successful")
        
        # Try to refresh
        print("\n5. Refreshing ecosystem object...")
        db.refresh(ecosystem)
        print(f"✅ Ecosystem refreshed, ID: {ecosystem.id}")
        
        # Clean up
        print("\n6. Cleaning up test data...")
        db.delete(ecosystem)
        db.commit()
        print("✅ Test ecosystem deleted")
        
        db.close()
        print("\n✅ All tests passed!")
        
    except Exception as e:
        print(f"❌ Error during ecosystem creation test: {e}")
        traceback.print_exc()
        
        # Try to rollback if possible
        try:
            if 'db' in locals():
                db.rollback()
                print("✅ Rollback successful")
        except:
            print("❌ Rollback failed")

if __name__ == "__main__":
    test_ecosystem_creation() 