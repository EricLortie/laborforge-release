"""
Document Batch Importer
Handles batch import of documents from local files and directories.
"""

import os
import logging
import mimetypes
from typing import Dict, Any, List, Optional
from pathlib import Path
from datetime import datetime
import hashlib

from modules.batch_importers.base import BaseBatchImporter
from modules.document_processor import DocumentProcessor
from modules.database import SessionLocal

logger = logging.getLogger(__name__)

class DocumentBatchImporter(BaseBatchImporter):
    """Batch importer for document files."""
    
    def __init__(self, ecosystem_id: int, config: Dict[str, Any]):
        super().__init__(ecosystem_id, config)
        self.db = SessionLocal()
        self.processor = DocumentProcessor(self.db, ecosystem_id)
        
        # Set default config
        default_config = {
            "source_directory": f"/app/data/imports/ecosystem_{ecosystem_id}",
            "supported_formats": ["pdf", "docx", "txt", "md", "html", "json", "csv", "xml"],
            "recursive_scan": True,
            "max_file_size_mb": 50,
            "chunk_size": 1000,
            "chunk_overlap": 200,
            "exclude_patterns": [".DS_Store", "Thumbs.db", "*.tmp", "index.json", "manifest.json"],
            "include_patterns": []
        }
        
        # Merge with provided config
        for key, value in default_config.items():
            if key not in self.config:
                self.config[key] = value
    
    def validate_source(self, source: str) -> bool:
        """Validate if the source can be processed."""
        try:
            source_path = Path(source)
            
            # Check if file exists
            if not source_path.exists():
                return False
            
            # Check if it's a file
            if not source_path.is_file():
                return False
            
            # Check file size
            file_size_mb = source_path.stat().st_size / (1024 * 1024)
            if file_size_mb > self.config.get("max_file_size_mb", 50):
                return False
            
            # Check file extension
            file_ext = source_path.suffix.lower().lstrip('.')
            supported_formats = self.config.get("supported_formats", [])
            
            if file_ext not in supported_formats:
                return False
            
            # Check exclude patterns
            exclude_patterns = self.config.get("exclude_patterns", [])
            for pattern in exclude_patterns:
                if pattern in source_path.name:
                    return False
            
            return True
            
        except Exception as e:
            self.logger.error(f"Error validating source {source}: {e}")
            return False
    
    def get_source_info(self, source: str) -> Dict[str, Any]:
        """Get information about the source file."""
        try:
            source_path = Path(source)
            
            if not source_path.exists():
                return {"error": "File does not exist"}
            
            stat = source_path.stat()
            file_ext = source_path.suffix.lower().lstrip('.')
            
            # Get MIME type
            mime_type, _ = mimetypes.guess_type(str(source_path))
            
            return {
                "filename": source_path.name,
                "file_path": str(source_path),
                "file_size_bytes": stat.st_size,
                "file_size_mb": stat.st_size / (1024 * 1024),
                "extension": file_ext,
                "mime_type": mime_type,
                "created_time": datetime.fromtimestamp(stat.st_ctime).isoformat(),
                "modified_time": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                "is_valid": self.validate_source(source)
            }
            
        except Exception as e:
            self.logger.error(f"Error getting source info for {source}: {e}")
            return {"error": str(e)}
    
    async def process_source(self, source: str, collection_name: str = "default", category: str = "general") -> Dict[str, Any]:
        """Process a single document source."""
        start_time = datetime.now()
        
        try:
            # Validate source
            if not self.validate_source(source):
                return {
                    "success": False,
                    "error": "Invalid source",
                    "source": source,
                    "processing_time_ms": 0
                }
            
            # Get source info
            source_info = self.get_source_info(source)
            if "error" in source_info:
                return {
                    "success": False,
                    "error": source_info["error"],
                    "source": source,
                    "processing_time_ms": 0
                }
            
            # Process document using storage providers
            # We need to read the file and create a file-like object
            import io
            with open(source, 'rb') as f:
                file_data = io.BytesIO(f.read())
            
            success, message = await self.processor.process_document(
                file_data=file_data,
                filename=source_info["filename"],
                collection_name=collection_name,
                category=category,
                chunk_size=None,  # Use provider defaults
                chunk_overlap=None  # Use provider defaults
            )
            
            processing_time = (datetime.now() - start_time).total_seconds() * 1000
            
            if success:
                return {
                    "success": True,
                    "message": message,
                    "source": source,
                    "filename": source_info["filename"],
                    "file_size_bytes": source_info["file_size_bytes"],
                    "processing_time_ms": processing_time,
                    "collection_name": collection_name
                }
            else:
                return {
                    "success": False,
                    "error": message,
                    "source": source,
                    "processing_time_ms": processing_time
                }
                
        except Exception as e:
            processing_time = (datetime.now() - start_time).total_seconds() * 1000
            self.logger.error(f"Error processing source {source}: {e}")
            return {
                "success": False,
                "error": str(e),
                "source": source,
                "processing_time_ms": processing_time
            }
    
    async def process_batch(self, sources: List[str], collection_name: str = "default") -> Dict[str, Any]:
        """Process multiple document sources in batch."""
        batch_id = self.create_batch_id()
        start_time = datetime.now()
        
        self.log_batch_start(batch_id, sources, collection_name)
        
        results = {
            "batch_id": batch_id,
            "collection_name": collection_name,
            "total_sources": len(sources),
            "success_count": 0,
            "error_count": 0,
            "total_documents": 0,
            "total_chunks": 0,
            "results": [],
            "errors": []
        }
        
        try:
            for source in sources:
                # Infer category from subdirectory if possible
                category = "general"
                try:
                    source_path = Path(source)
                    # config['source_directory'] is the root import dir
                    root_dir = Path(self.config.get("source_directory", ""))
                    if root_dir.name and root_dir in source_path.parents:
                        rel_path = source_path.relative_to(root_dir)
                        if len(rel_path.parts) > 1:
                            # First part of relative path is the category (e.g. blog/post.md -> blog)
                            category = rel_path.parts[0]
                except Exception as e:
                    self.logger.warning(f"Could not infer category for {source}: {e}")

                result = await self.process_source(source, collection_name, category=category)
                results["results"].append(result)
                
                if result["success"]:
                    results["success_count"] += 1
                    # Extract document and chunk counts if available
                    if "document_id" in result:
                        results["total_documents"] += 1
                    if "chunk_count" in result:
                        results["total_chunks"] += result["chunk_count"]
                else:
                    results["error_count"] += 1
                    results["errors"].append({
                        "source": source,
                        "error": result.get("error", "Unknown error")
                    })
            
            processing_time = (datetime.now() - start_time).total_seconds() * 1000
            results["processing_time_ms"] = processing_time
            
            self.log_batch_complete(batch_id, results)
            return results
            
        except Exception as e:
            self.log_batch_error(batch_id, e)
            results["error"] = str(e)
            return results
    
    def scan_directory(self, directory: str) -> List[str]:
        """Scan directory for valid document files."""
        try:
            source_dir = Path(directory)
            if not source_dir.exists() or not source_dir.is_dir():
                return []
            
            sources = []
            recursive = self.config.get("recursive_scan", True)
            
            if recursive:
                pattern = "**/*"
            else:
                pattern = "*"
            
            for file_path in source_dir.glob(pattern):
                if file_path.is_file():
                    if self.validate_source(str(file_path)):
                        sources.append(str(file_path))
            
            return sources
            
        except Exception as e:
            self.logger.error(f"Error scanning directory {directory}: {e}")
            return []
    
    def get_supported_formats(self) -> List[str]:
        """Get list of supported file formats."""
        return self.config.get("supported_formats", [
            "pdf", "docx", "txt", "md", "html", "json", "csv", "xml"
        ])
    
    def get_importer_info(self) -> Dict[str, Any]:
        """Get importer metadata and capabilities."""
        return {
            "name": "document",
            "display_name": "Document Importer",
            "description": "Import documents from local files and directories",
            "type": "local",
            "features": ["file_support", "directory_scan", "format_detection"],
            "complexity": "low",
            "performance": "medium",
            "supported_formats": self.get_supported_formats(),
            "config": {
                "source_directory": self.config.get("source_directory"),
                "max_file_size_mb": self.config.get("max_file_size_mb"),
                "recursive_scan": self.config.get("recursive_scan"),
                "chunk_size": self.config.get("chunk_size"),
                "chunk_overlap": self.config.get("chunk_overlap")
            }
        }
    
    def get_required_config_fields(self) -> List[str]:
        """Get list of required configuration fields."""
        return ["source_directory"]
    
    def get_default_config(self) -> Dict[str, Any]:
        """Get default configuration for this importer."""
        return {
            "source_directory": f"/app/data/imports/ecosystem_{self.ecosystem_id}",
            "supported_formats": ["pdf", "docx", "txt", "md", "html", "json", "csv", "xml"],
            "recursive_scan": True,
            "max_file_size_mb": 50,
            "chunk_size": 1000,
            "chunk_overlap": 200,
            "exclude_patterns": [".DS_Store", "Thumbs.db", "*.tmp", "index.json", "manifest.json"],
            "include_patterns": []
        }
    
    def __del__(self):
        """Clean up database connection."""
        if hasattr(self, 'db') and self.db:
            self.db.close() 