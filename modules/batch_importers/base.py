"""
Base Batch Importer
Abstract base class for all batch importers.
"""

import logging
from abc import ABC, abstractmethod
from typing import Dict, Any, List, Optional, Generator
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

class BaseBatchImporter(ABC):
    """Abstract base class for batch importers."""
    
    def __init__(self, ecosystem_id: int, config: Dict[str, Any]):
        self.ecosystem_id = ecosystem_id
        self.config = config
        self.logger = logging.getLogger(f"{__name__}.{self.__class__.__name__}")
    
    @abstractmethod
    def validate_source(self, source: str) -> bool:
        """Validate if the source can be processed by this importer."""
        pass
    
    @abstractmethod
    def get_source_info(self, source: str) -> Dict[str, Any]:
        """Get information about the source (file size, format, etc.)."""
        pass
    
    @abstractmethod
    def process_source(self, source: str, collection_name: str = "default") -> Dict[str, Any]:
        """Process a single source and return results."""
        pass
    
    @abstractmethod
    def process_batch(self, sources: List[str], collection_name: str = "default") -> Dict[str, Any]:
        """Process multiple sources in batch."""
        pass
    
    @abstractmethod
    def get_supported_formats(self) -> List[str]:
        """Get list of supported file formats."""
        pass
    
    @abstractmethod
    def get_importer_info(self) -> Dict[str, Any]:
        """Get importer metadata and capabilities."""
        pass
    
    def validate_config(self) -> bool:
        """Validate importer configuration."""
        try:
            required_fields = self.get_required_config_fields()
            for field in required_fields:
                if field not in self.config:
                    self.logger.error(f"Missing required config field: {field}")
                    return False
            return True
        except Exception as e:
            self.logger.error(f"Config validation failed: {e}")
            return False
    
    @abstractmethod
    def get_required_config_fields(self) -> List[str]:
        """Get list of required configuration fields."""
        pass
    
    def get_optional_config_fields(self) -> List[str]:
        """Get list of optional configuration fields."""
        return []
    
    def get_default_config(self) -> Dict[str, Any]:
        """Get default configuration for this importer."""
        return {}
    
    def preprocess_source(self, source: str) -> str:
        """Preprocess source before processing (override if needed)."""
        return source
    
    def postprocess_results(self, results: Dict[str, Any]) -> Dict[str, Any]:
        """Postprocess results after processing (override if needed)."""
        return results
    
    def validate_collection_name(self, collection_name: str) -> bool:
        """Validate collection name format."""
        if not collection_name or len(collection_name) > 100:
            return False
        
        # Check for invalid characters
        invalid_chars = ['/', '\\', ':', '*', '?', '"', '<', '>', '|']
        return not any(char in collection_name for char in invalid_chars)
    
    def create_batch_id(self) -> str:
        """Create a unique batch ID for tracking."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return f"batch_{self.ecosystem_id}_{timestamp}"
    
    def log_batch_start(self, batch_id: str, sources: List[str], collection_name: str):
        """Log batch processing start."""
        self.logger.info(f"Starting batch {batch_id} with {len(sources)} sources to collection '{collection_name}'")
    
    def log_batch_complete(self, batch_id: str, results: Dict[str, Any]):
        """Log batch processing completion."""
        success_count = results.get("success_count", 0)
        error_count = results.get("error_count", 0)
        self.logger.info(f"Completed batch {batch_id}: {success_count} successful, {error_count} errors")
    
    def log_batch_error(self, batch_id: str, error: Exception):
        """Log batch processing error."""
        self.logger.error(f"Batch {batch_id} failed: {error}")
    
    def get_processing_stats(self, results: Dict[str, Any]) -> Dict[str, Any]:
        """Extract processing statistics from results."""
        return {
            "total_sources": results.get("total_sources", 0),
            "success_count": results.get("success_count", 0),
            "error_count": results.get("error_count", 0),
            "total_documents": results.get("total_documents", 0),
            "total_chunks": results.get("total_chunks", 0),
            "processing_time_ms": results.get("processing_time_ms", 0),
            "batch_id": results.get("batch_id", ""),
            "collection_name": results.get("collection_name", "")
        } 