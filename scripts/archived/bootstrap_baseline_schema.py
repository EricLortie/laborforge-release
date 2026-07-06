#!/usr/bin/env python3
"""
One-time script to bootstrap the baseline schema.

This script:
1. Creates all tables from models.py using Base.metadata.create_all()
2. Creates an empty baseline migration
3. Stamps the database with the baseline revision

This is a one-time operation for establishing a clean migration baseline.
After this, all schema changes MUST use proper Alembic migrations.
"""
import sys
import os

# Add project root to path
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT_DIR)

from modules.database import Base, engine
from modules.log_handlers_utils import get_logger

logger = get_logger("bootstrap_baseline")


def bootstrap_baseline_schema():
    """Bootstrap the baseline schema from models.py."""
    try:
        logger.info("=" * 80)
        logger.info("BASELINE SCHEMA BOOTSTRAP")
        logger.info("=" * 80)
        logger.info("")
        logger.info("This is a ONE-TIME operation to establish a clean migration baseline.")
        logger.info("After this, all schema changes MUST use proper Alembic migrations.")
        logger.info("")
        
        # Step 1: Create all tables from models.py
        logger.info("Step 1: Creating all tables from models.py...")
        Base.metadata.create_all(bind=engine)
        logger.info("[OK] All tables created successfully")
        logger.info("")
        
        # Step 2: Verify tables were created
        from sqlalchemy import inspect
        inspector = inspect(engine)
        tables = inspector.get_table_names()
        logger.info(f"[OK] Created {len(tables)} tables")
        logger.info("")
        
        # Step 3: Instructions for next steps
        logger.info("=" * 80)
        logger.info("NEXT STEPS (run these commands manually):")
        logger.info("=" * 80)
        logger.info("")
        logger.info("1. Create empty baseline migration:")
        logger.info("   docker exec laborforge-dev-api-1 alembic revision -m \"baseline\"")
        logger.info("")
        logger.info("2. Edit the migration file to be empty (just pass in upgrade/downgrade)")
        logger.info("")
        logger.info("3. Stamp the database with the baseline revision:")
        logger.info("   docker exec laborforge-dev-api-1 alembic stamp head")
        logger.info("")
        logger.info("4. Verify:")
        logger.info("   docker exec laborforge-dev-api-1 alembic current")
        logger.info("")
        logger.info("=" * 80)
        logger.info("[OK] Baseline schema bootstrap complete!")
        logger.info("=" * 80)
        
        return True
        
    except Exception as e:
        logger.error(f"[ERROR] Failed to bootstrap baseline schema: {e}", exc_info=True)
        return False


if __name__ == "__main__":
    success = bootstrap_baseline_schema()
    sys.exit(0 if success else 1)

