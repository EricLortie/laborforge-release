
import sys
sys.path.insert(0, '/app')

import logging
logging.basicConfig(level=logging.INFO, format='%(levelname)s:%(name)s:%(message)s')
logger = logging.getLogger(__name__)

from pathlib import Path
from modules.yaml_seeder import YAMLSeeder

def main():
    try:
        logger.info("Initializing YAMLSeeder for document seeding...")
        seeder = YAMLSeeder(config_dir=Path('imports'))
        
        limit_document_seeding = True
        if limit_document_seeding:
            logger.info("Document seeding limit enabled: max 5 documents per ecosystem/agent")
        
        logger.info("Calling seed_documents_only()...")
        result = seeder.seed_documents_only(limit_document_seeding=limit_document_seeding)
        
        if result.get("error"):
            logger.error(f"Document seeding failed: {result['error']}")
            return False
        
        logger.info("SUCCESS: Document seeding completed")
        logger.info(f"  Ecosystems processed: {result.get('ecosystems_processed', 0)}")
        logger.info(f"  Documents processed: {result.get('documents_processed', 0)}")
        
        return True
    except Exception as e:
        logger.error(f"ERROR: Failed to seed documents: {e}")
        import traceback
        traceback.print_exc()
        return False

if __name__ == '__main__':
    success = main()
    sys.exit(0 if success else 1)
