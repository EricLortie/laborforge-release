#!/usr/bin/env python3
"""
Update existing ecosystems with vector processing defaults.

This script adds the new vector processing fields to existing ecosystems
and sets appropriate defaults based on the cascading configuration system.
"""

import os
import sys
import logging
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

# Add the project root to the path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules.database import get_database_url
from modules.models import Base

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def update_ecosystem_vector_defaults():
    """Update existing ecosystems with vector processing defaults."""
    
    try:
        # Get database URL
        database_url = get_database_url()
        if not database_url:
            logger.error("Could not determine database URL")
            return False
        
        # Create engine
        engine = create_engine(database_url)
        
        with engine.connect() as conn:
            # Check if fields already exist
            result = conn.execute(text("""
                SELECT column_name 
                FROM information_schema.columns 
                WHERE table_name = 'ecosystems' 
                AND column_name = 'default_embedding_model'
            """))
            
            if result.fetchone():
                logger.info("Vector processing fields already exist in ecosystems table")
                return True
            
            # Add vector processing fields
            logger.info("Adding vector processing fields to ecosystems table...")
            
            # Add default_embedding_model field
            conn.execute(text("""
                ALTER TABLE ecosystems 
                ADD COLUMN default_embedding_model VARCHAR(100)
            """))
            
            # Add default_chunk_size field
            conn.execute(text("""
                ALTER TABLE ecosystems 
                ADD COLUMN default_chunk_size INTEGER DEFAULT 1000 NOT NULL
            """))
            
            # Add default_chunk_overlap field
            conn.execute(text("""
                ALTER TABLE ecosystems 
                ADD COLUMN default_chunk_overlap INTEGER DEFAULT 200 NOT NULL
            """))
            
            # Add default_vector_collection field
            conn.execute(text("""
                ALTER TABLE ecosystems 
                ADD COLUMN default_vector_collection VARCHAR(100) DEFAULT 'default' NOT NULL
            """))
            
            # Commit the changes
            conn.commit()
            
            logger.info("Successfully added vector processing fields to ecosystems table")
            
            # Set defaults for existing ecosystems
            logger.info("Setting vector processing defaults for existing ecosystems...")
            
            # Set admin ecosystem (id=1) defaults
            conn.execute(text("""
                UPDATE ecosystems 
                SET default_embedding_model = 'huggingface:intfloat/e5-large-v2',
                    default_chunk_size = 1000,
                    default_chunk_overlap = 200,
                    default_vector_collection = 'default'
                WHERE id = 1
            """))
            
            # Set other ecosystems to inherit from admin
            conn.execute(text("""
                UPDATE ecosystems 
                SET default_chunk_size = 1000,
                    default_chunk_overlap = 200,
                    default_vector_collection = 'default'
                WHERE id > 1
            """))
            
            conn.commit()
            
            logger.info("Successfully set vector processing defaults for all ecosystems")
            
            # Verify the changes
            result = conn.execute(text("""
                SELECT id, name, default_embedding_model, default_chunk_size, 
                       default_chunk_overlap, default_vector_collection
                FROM ecosystems 
                ORDER BY id
            """))
            
            ecosystems = result.fetchall()
            logger.info("Updated ecosystems:")
            for eco in ecosystems:
                logger.info(f"  - {eco[1]} (ID: {eco[0]}): "
                          f"model={eco[2]}, chunk_size={eco[3]}, "
                          f"chunk_overlap={eco[4]}, collection={eco[5]}")
            
            return True
            
    except SQLAlchemyError as e:
        logger.error(f"Database error: {e}")
        return False
    except Exception as e:
        logger.error(f"Unexpected error: {e}")
        return False

def main():
    """Main function to run the ecosystem update."""
    logger.info("Starting ecosystem vector processing defaults update...")
    
    success = update_ecosystem_vector_defaults()
    
    if success:
        logger.info("✅ Ecosystem vector processing defaults update completed successfully")
        logger.info("All ecosystems now have vector processing defaults configured")
    else:
        logger.error("❌ Ecosystem vector processing defaults update failed")
        sys.exit(1)

if __name__ == "__main__":
    main() 