"""
Batch Importer Factory
Dynamically creates instances of various batch importers.
"""

import logging
from typing import Dict, Any, List
from modules.batch_importers.base import BaseBatchImporter

logger = logging.getLogger(__name__)

class BatchImporterFactory:
    """Factory for creating batch importer instances."""
    
    @staticmethod
    def get_importer(importer_name: str, ecosystem_id: int, config: Dict[str, Any]) -> BaseBatchImporter:
        """Get a batch importer instance."""
        try:
            if importer_name == "document":
                from modules.batch_importers.document_importer import DocumentBatchImporter
                return DocumentBatchImporter(ecosystem_id, config)
            
            elif importer_name == "json":
                from modules.batch_importers.json_importer import JSONBatchImporter
                return JSONBatchImporter(ecosystem_id, config)
            
            elif importer_name == "api":
                from modules.batch_importers.api_importer import APIBatchImporter
                return APIBatchImporter(ecosystem_id, config)
            
            elif importer_name == "database":
                from modules.batch_importers.database_importer import DatabaseBatchImporter
                return DatabaseBatchImporter(ecosystem_id, config)
            
            elif importer_name == "web":
                from modules.batch_importers.web_importer import WebBatchImporter
                return WebBatchImporter(ecosystem_id, config)
            
            else:
                raise ValueError(f"Unknown batch importer: {importer_name}")
                
        except Exception as e:
            logger.error(f"Failed to create batch importer {importer_name}: {e}")
            raise
    
    @staticmethod
    def get_available_importers() -> Dict[str, Dict[str, Any]]:
        """Get metadata for all available batch importers."""
        return {
            "document": {
                "name": "document",
                "display_name": "Document Importer",
                "description": "Import documents from local files or directories",
                "type": "local",
                "features": ["file_support", "directory_scan", "format_detection"],
                "complexity": "low",
                "performance": "medium",
                "supported_formats": ["pdf", "docx", "txt", "md", "html", "json", "csv", "xml"]
            },
            "json": {
                "name": "json",
                "display_name": "JSON Importer",
                "description": "Import data from JSON files and APIs",
                "type": "both",
                "features": ["nested_data", "schema_validation", "api_integration"],
                "complexity": "medium",
                "performance": "high",
                "supported_formats": ["json", "jsonl"]
            },
            "api": {
                "name": "api",
                "display_name": "API Importer",
                "description": "Import data from external APIs and web services",
                "type": "remote",
                "features": ["authentication", "rate_limiting", "pagination"],
                "complexity": "medium",
                "performance": "medium",
                "supported_formats": ["json", "xml", "text"]
            },
            "database": {
                "name": "database",
                "display_name": "Database Importer",
                "description": "Import data from SQL databases",
                "type": "local",
                "features": ["sql_queries", "connection_pooling", "transactional"],
                "complexity": "high",
                "performance": "high",
                "supported_formats": ["sql", "table"]
            },
            "web": {
                "name": "web",
                "display_name": "Web Importer",
                "description": "Import data from web scraping and crawling",
                "type": "remote",
                "features": ["web_scraping", "crawling", "content_extraction"],
                "complexity": "high",
                "performance": "medium",
                "supported_formats": ["html", "text", "json"]
            }
        }
    
    @staticmethod
    def get_default_config(importer_name: str, ecosystem_id: int) -> Dict[str, Any]:
        """Get default configuration for a batch importer."""
        if importer_name == "document":
            return {
                "source_directory": f"/app/data/imports/ecosystem_{ecosystem_id}",
                "supported_formats": ["pdf", "docx", "txt", "md", "html", "json", "csv", "xml"],
                "recursive_scan": True,
                "max_file_size_mb": 50,
                "chunk_size": 1000,
                "chunk_overlap": 200
            }
        
        elif importer_name == "json":
            return {
                "encoding": "utf-8",
                "flatten_nested": True,
                "extract_text_fields": True,
                "batch_size": 100
            }
        
        elif importer_name == "api":
            return {
                "timeout": 30,
                "retry_attempts": 3,
                "rate_limit": 100,
                "rate_limit_window": 60,
                "authentication": {},
                "headers": {}
            }
        
        elif importer_name == "database":
            return {
                "connection_string": "",
                "query": "",
                "batch_size": 1000,
                "timeout": 60
            }
        
        elif importer_name == "web":
            return {
                "user_agent": "LaborForge-Bot/1.0",
                "timeout": 30,
                "retry_attempts": 3,
                "respect_robots_txt": True,
                "max_depth": 3,
                "rate_limit": 10
            }
        
        else:
            return {}
    
    @staticmethod
    def validate_config(importer_name: str, config: Dict[str, Any]) -> bool:
        """Validate configuration for a batch importer."""
        try:
            if importer_name == "document":
                required_fields = ["source_directory"]
            elif importer_name == "json":
                required_fields = ["encoding"]
            elif importer_name == "api":
                required_fields = ["timeout", "retry_attempts"]
            elif importer_name == "database":
                required_fields = ["connection_string", "query"]
            elif importer_name == "web":
                required_fields = ["user_agent", "timeout"]
            else:
                return False
            
            # Check if all required fields are present
            for field in required_fields:
                if field not in config:
                    return False
            
            return True
            
        except Exception as e:
            logger.error(f"Error validating config for {importer_name}: {e}")
            return False
    
    @staticmethod
    def get_importer_for_source(source: str) -> List[str]:
        """Get list of suitable importers for a given source."""
        suitable_importers = []
        
        # Check file extension - CSV files handled by document importer
        if source.endswith(('.json', '.jsonl')):
            suitable_importers.append('json')
        
        if source.endswith(('.pdf', '.docx', '.txt', '.md', '.html', '.xml')):
            suitable_importers.append('document')
        
        # Check if it's a URL
        if source.startswith(('http://', 'https://')):
            suitable_importers.extend(['api', 'web'])
        
        # Check if it's a database connection string
        if source.startswith(('postgresql://', 'mysql://', 'sqlite://')):
            suitable_importers.append('database')
        
        # Document importer is always suitable for files
        if not source.startswith(('http://', 'https://')) and '.' in source:
            if 'document' not in suitable_importers:
                suitable_importers.append('document')
        
        return suitable_importers 