"""
JSON Batch Importer
Handles batch import of JSON data files.
"""

import json
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional
from .base import BaseBatchImporter

logger = logging.getLogger(__name__)

class JSONBatchImporter(BaseBatchImporter):
    """Batch importer for JSON data files."""
    
    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        self.supported_extensions = ['.json']
    
    def can_process(self, file_path: Path) -> bool:
        """Check if this importer can process the given file."""
        return file_path.suffix.lower() in self.supported_extensions
    
    def process_file(self, file_path: Path) -> Dict[str, Any]:
        """Process a JSON file and return structured data."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            # Extract metadata from filename
            metadata = self._extract_metadata(file_path)
            
            return {
                'success': True,
                'data': data,
                'metadata': metadata,
                'file_path': str(file_path),
                'record_count': self._count_records(data)
            }
            
        except json.JSONDecodeError as e:
            logger.error(f"Invalid JSON in {file_path}: {e}")
            return {
                'success': False,
                'error': f"Invalid JSON: {e}",
                'file_path': str(file_path)
            }
        except Exception as e:
            logger.error(f"Error processing {file_path}: {e}")
            return {
                'success': False,
                'error': str(e),
                'file_path': str(file_path)
            }
    
    def _extract_metadata(self, file_path: Path) -> Dict[str, Any]:
        """Extract metadata from the file path."""
        return {
            'filename': file_path.name,
            'size_bytes': file_path.stat().st_size,
            'modified_time': file_path.stat().st_mtime
        }
    
    def _count_records(self, data: Any) -> int:
        """Count the number of records in the JSON data."""
        if isinstance(data, list):
            return len(data)
        elif isinstance(data, dict):
            # For dict, count top-level keys as records
            return len(data)
        else:
            return 1
    
    def validate_data(self, data: Dict[str, Any]) -> bool:
        """Validate the processed data."""
        if not data.get('success', False):
            return False
        
        if 'data' not in data:
            return False
        
        return True
    
    def get_import_summary(self, results: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Generate a summary of the import results."""
        successful = [r for r in results if r.get('success', False)]
        failed = [r for r in results if not r.get('success', False)]
        
        total_records = sum(r.get('record_count', 0) for r in successful)
        
        return {
            'total_files': len(results),
            'successful_files': len(successful),
            'failed_files': len(failed),
            'total_records': total_records,
            'errors': [r.get('error') for r in failed if r.get('error')]
        } 