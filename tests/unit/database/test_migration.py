#!/usr/bin/env python3
"""
Test script to verify database connection and migration
"""

import os
import sys

# Add project root to path
ROOT_DIR = os.path.abspath(os.path.dirname(__file__))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from modules.database import SessionLocal
from modules.models import Base
from sqlalchemy import create_engine
from modules.utils import load_config

def test_database_connection():
    """Test database connection"""
    print("Testing database connection...")
    
    try:
        # Load config
        cfg = load_config()
        database_url = cfg["database"]["url"]
        print(f"Database URL: {database_url}")
        
        # Test connection
        engine = create_engine(database_url)
        with engine.connect() as conn:
            result = conn.execute("SELECT 1")
            print("✅ Database connection successful")
            
        return True
    except Exception as e:
        print(f"❌ Database connection failed: {e}")
        return False

def test_migration():
    """Test running the migration"""
    print("\nTesting migration...")
    
    try:
        # Import and run migration
        from alembic import command
        from alembic.config import Config
        
        alembic_cfg = Config("alembic.ini")
        command.upgrade(alembic_cfg, "head")
        print("✅ Migration successful")
        return True
    except Exception as e:
        print(f"❌ Migration failed: {e}")
        return False

def test_task_model():
    """Test Task model creation"""
    print("\nTesting Task model...")
    
    try:
        from modules.models import Task
        from datetime import datetime, timezone
        
        # Test creating a task
        db = SessionLocal()
        task = Task(
            task_id="test_task",
            description="Test task",
            created_by="test",
            provider="test",
            action_type="test",
            scheduled_for=datetime.now(timezone.utc),
            status="scheduled",
            requires_approval=False,
            priority="normal",
            task_type="business",
            task_category="workflow"
        )
        
        db.add(task)
        db.commit()
        print("✅ Task model creation successful")
        
        # Clean up
        db.delete(task)
        db.commit()
        db.close()
        
        return True
    except Exception as e:
        print(f"❌ Task model test failed: {e}")
        return False

if __name__ == "__main__":
    print("🧪 Testing unified task system...")
    
    # Test database connection
    if not test_database_connection():
        sys.exit(1)
    
    # Test migration
    if not test_migration():
        sys.exit(1)
    
    # Test Task model
    if not test_task_model():
        sys.exit(1)
    
    print("\n🎉 All tests passed! Unified task system is working correctly.") 