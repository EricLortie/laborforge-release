#!/usr/bin/env python3
"""Verify database provider tables were created successfully."""

from modules.database import engine
from sqlalchemy import inspect

def verify_tables():
    """Check if database provider tables exist."""
    inspector = inspect(engine)
    all_tables = inspector.get_table_names()
    
    db_provider_tables = [
        'database_providers',
        'ecosystem_database_configs',
        'data_residency_policies',
        'ecosystem_data_residency_configs'
    ]
    
    print("Database Provider Tables:")
    print("=" * 60)
    
    all_exist = True
    for table in db_provider_tables:
        exists = table in all_tables
        status = "[OK]" if exists else "[MISSING]"
        print(f"{status} {table}")
        if not exists:
            all_exist = False
    
    print("=" * 60)
    
    if all_exist:
        print("\n[SUCCESS] All database provider tables created successfully!")
        return 0
    else:
        print("\n[ERROR] Some tables are missing!")
        return 1

if __name__ == "__main__":
    exit(verify_tables())

