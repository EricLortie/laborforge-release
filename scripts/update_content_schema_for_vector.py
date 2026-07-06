#!/usr/bin/env python3
"""
Update Content table schema for vector processing integration.

This script adds the necessary fields to the content table to support
vector processing status tracking and RAG integration.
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

def update_content_schema():
    """Update the content table with vector processing fields."""
    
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
                WHERE table_name = 'content' 
                AND column_name = 'vector_processing_status'
            """))
            
            if result.fetchone():
                logger.info("Vector processing fields already exist in content table")
                return True
            
            # Add vector processing fields
            logger.info("Adding vector processing fields to content table...")
            
            # Add vector_processing_status field
            conn.execute(text("""
                ALTER TABLE content 
                ADD COLUMN vector_processing_status VARCHAR(20) DEFAULT 'not_started' NOT NULL
            """))
            
            # Add vector_document_id field
            conn.execute(text("""
                ALTER TABLE content 
                ADD COLUMN vector_document_id INTEGER REFERENCES ecosystem_documents(id)
            """))
            
            # Add vector_collection_id field
            conn.execute(text("""
                ALTER TABLE content 
                ADD COLUMN vector_collection_id INTEGER REFERENCES ecosystem_vector_collections(id)
            """))
            
            # Add vector_processed_at field
            conn.execute(text("""
                ALTER TABLE content 
                ADD COLUMN vector_processed_at TIMESTAMP
            """))
            
            # Add vector_processing_error field
            conn.execute(text("""
                ALTER TABLE content 
                ADD COLUMN vector_processing_error TEXT
            """))
            
            # Commit the changes
            conn.commit()
            
            logger.info("Successfully added vector processing fields to content table")
            
            # Verify the changes
            result = conn.execute(text("""
                SELECT column_name, data_type, is_nullable, column_default
                FROM information_schema.columns 
                WHERE table_name = 'content' 
                AND column_name LIKE 'vector_%'
                ORDER BY column_name
            """))
            
            columns = result.fetchall()
            logger.info("New columns added to content table:")
            for column in columns:
                logger.info(f"  - {column[0]}: {column[1]} (nullable: {column[2]}, default: {column[3]})")
            
            return True
            
    except SQLAlchemyError as e:
        logger.error(f"Database error: {e}")
        return False
    except Exception as e:
        logger.error(f"Unexpected error: {e}")
        return False

def main():
    """Main function to run the schema update."""
    logger.info("Starting content table schema update for vector processing...")
    
    success = update_content_schema()
    
    if success:
        logger.info("✅ Content table schema update completed successfully")
        logger.info("The content table now supports vector processing status tracking")
    else:
        logger.error("❌ Content table schema update failed")
        sys.exit(1)

if __name__ == "__main__":
    main() 