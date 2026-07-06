"""
API Batch Importer
Handles batch import of data from external APIs.
"""

import logging
import requests
from pathlib import Path
from typing import Dict, Any, List, Optional
from .base import BaseBatchImporter
from modules.security.url_validator import validate_url_strict, SSRFValidationError

logger = logging.getLogger(__name__)

class APIBatchImporter(BaseBatchImporter):
    """Batch importer for API data sources."""
    
    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        self.api_config = config.get('api_config', {})
        self.endpoint = self.api_config.get('endpoint', '')
        self.headers = self.api_config.get('headers', {})
        self.timeout = self.api_config.get('timeout', 30)
    
    def can_process(self, file_path: Path) -> bool:
        """Check if this importer can process the given file."""
        # API importer doesn't process files directly
        return False
    
    def process_api_endpoint(self, endpoint: str = None) -> Dict[str, Any]:
        """Process data from an API endpoint."""
        try:
            url = endpoint or self.endpoint
            if not url:
                return {
                    'success': False,
                    'error': 'No API endpoint specified'
                }

            # SSRF protection: validate URL before making request
            try:
                validate_url_strict(url)
            except SSRFValidationError as e:
                logger.warning(f"SSRF validation failed for endpoint {url}: {e.reason}")
                return {
                    'success': False,
                    'error': f"URL validation failed: {e.reason}",
                    'endpoint': url
                }

            response = requests.get(
                url,
                headers=self.headers,
                timeout=self.timeout
            )
            response.raise_for_status()
            
            data = response.json()
            
            return {
                'success': True,
                'data': data,
                'metadata': {
                    'endpoint': url,
                    'status_code': response.status_code,
                    'content_type': response.headers.get('content-type', ''),
                    'record_count': self._count_records(data)
                }
            }
            
        except requests.exceptions.RequestException as e:
            logger.error(f"API request failed for {endpoint}: {e}")
            return {
                'success': False,
                'error': f"API request failed: {e}",
                'endpoint': endpoint
            }
        except Exception as e:
            logger.error(f"Error processing API endpoint {endpoint}: {e}")
            return {
                'success': False,
                'error': str(e),
                'endpoint': endpoint
            }
    
    def _count_records(self, data: Any) -> int:
        """Count the number of records in the API response."""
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
        
        total_records = sum(r.get('metadata', {}).get('record_count', 0) for r in successful)
        
        return {
            'total_endpoints': len(results),
            'successful_endpoints': len(successful),
            'failed_endpoints': len(failed),
            'total_records': total_records,
            'errors': [r.get('error') for r in failed if r.get('error')]
        } 