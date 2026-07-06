#!/usr/bin/env python3
"""
Simple API test to check basic functionality
"""

import sys
import os
import jwt
from datetime import datetime, timezone, timedelta
import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from modules.database import get_db
from modules.models import User

# API base URL for Docker container
API_BASE_URL = "http://localhost:8000"

# JWT Secret (should match the one in auth.py)
JWT_SECRET = os.getenv("AUTH_SECRET", "CHANGE_ME")

def test_simple_api():
    """Test basic API functionality."""
    print("🧪 Testing basic API functionality...")
    
    db = next(get_db())
    
    try:
        # Get test user
        test_user = db.query(User).filter(User.username == "eric1").first()
        if not test_user:
            print("❌ Test user not found")
            return
        
        print(f"👤 Test user: ID={test_user.id}, Username={test_user.username}")
        
        # Create JWT token
        payload = {
            "sub": str(test_user.id),
            "email": test_user.email,
            "roles": ["user"],
            "ecosystems": [1],
            "exp": datetime.now(timezone.utc) + timedelta(hours=1)
        }
        token = jwt.encode(payload, JWT_SECRET, algorithm="HS256")
        
        # Test 1: Get conversations list
        headers = {
            "Authorization": f"Bearer {token}",
            "X-Ecosystem-ID": "1"
        }
        
        print("📋 Testing GET /api/conversations...")
        response = requests.get(f"{API_BASE_URL}/api/conversations", headers=headers)
        print(f"   Status: {response.status_code}")
        if response.status_code == 200:
            conversations = response.json()
            print(f"   ✅ Found {len(conversations)} conversations")
        else:
            print(f"   ❌ Failed: {response.text}")
        
        # Test 2: Create a conversation
        print("\n💬 Testing POST /api/conversations...")
        conversation_data = {
            "agent_id": 3,  # Judge agent
            "title": "Simple Test Conversation"
        }
        
        response = requests.post(
            f"{API_BASE_URL}/api/conversations",
            headers=headers,
            json=conversation_data
        )
        
        print(f"   Status: {response.status_code}")
        if response.status_code == 200:
            result = response.json()
            conversation_id = result.get('id')
            print(f"   ✅ Created conversation (ID: {conversation_id})")
            
            # Test 3: Add a simple message
            print(f"\n💬 Testing POST /api/conversations/{conversation_id}/messages...")
            message_data = {
                "content": "Hello, this is a test message.",
                "content_type": "text",
                "metadata": {}
            }
            
            response = requests.post(
                f"{API_BASE_URL}/api/conversations/{conversation_id}/messages",
                headers=headers,
                json=message_data
            )
            
            print(f"   Status: {response.status_code}")
            if response.status_code == 200:
                result = response.json()
                print(f"   ✅ Added message (ID: {result.get('id')})")
                print(f"   Content: {result.get('content')[:50]}...")
            else:
                print(f"   ❌ Failed: {response.text}")
        else:
            print(f"   ❌ Failed: {response.text}")
        
    except Exception as e:
        print(f"❌ Exception: {e}")
        import traceback
        traceback.print_exc()
    finally:
        db.close()

if __name__ == "__main__":
    test_simple_api() 