"""
Content RAG Eligibility Service

Determines whether a file should be processed for RAG (Retrieval-Augmented Generation).
This service provides a centralized, configurable way to filter out files that cannot
or should not be processed for vector search.

Key Features:
- MIME type checking (primary method)
- File extension fallback (when MIME type is unknown)
- Ecosystem-level configuration support
- Extensible for future file type detection methods
- Comprehensive coverage of non-text file types

Usage:
    from modules.services.content_rag_eligibility import ContentRAGEligibilityService
    
    service = ContentRAGEligibilityService(ecosystem_id, db)
    if service.is_eligible_for_rag(content_id, filename, mime_type):
        # Create RAG task
    else:
        # Skip RAG processing
"""

import logging
from typing import Optional, Set, Dict, Any
from pathlib import Path
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class ContentRAGEligibilityService:
    """
    Service for determining if content is eligible for RAG processing.
    
    Provides centralized logic to prevent processing of:
    - Image files (PNG, JPEG, GIF, WebP, SVG, etc.)
    - Video files (MP4, AVI, MOV, etc.)
    - Audio files (MP3, WAV, OGG, etc.)
    - Binary executables
    - Archive files (ZIP, TAR, etc.)
    - Other non-text formats
    
    Can be extended with ecosystem-level configuration for custom rules.
    """
    
    # MIME types that should NOT be processed for RAG
    # These are binary formats that cannot be meaningfully vectorized
    NON_RAG_MIME_TYPES: Set[str] = {
        # Images
        'image/png',
        'image/jpeg',
        'image/jpg',
        'image/gif',
        'image/webp',
        'image/svg+xml',
        'image/bmp',
        'image/tiff',
        'image/x-icon',
        'image/vnd.microsoft.icon',
        'image/x-ms-bmp',
        'image/heic',
        'image/heif',
        
        # Videos
        'video/mp4',
        'video/mpeg',
        'video/quicktime',
        'video/x-msvideo',
        'video/x-ms-wmv',
        'video/webm',
        'video/ogg',
        'video/x-matroska',
        'video/x-flv',
        'video/3gpp',
        'video/3gpp2',
        
        # Audio
        'audio/mpeg',
        'audio/mp3',
        'audio/wav',
        'audio/wave',
        'audio/x-wav',
        'audio/ogg',
        'audio/webm',
        'audio/aac',
        'audio/flac',
        'audio/x-m4a',
        'audio/x-ms-wma',
        
        # Archives
        'application/zip',
        'application/x-zip-compressed',
        'application/x-tar',
        'application/gzip',
        'application/x-gzip',
        'application/x-bzip2',
        'application/x-7z-compressed',
        'application/x-rar-compressed',
        'application/x-rar',
        
        # Executables
        'application/x-executable',
        'application/x-msdownload',
        'application/x-sharedlib',
        'application/x-elf',
        'application/x-mach-binary',
        'application/vnd.microsoft.portable-executable',
        
        # Fonts
        'font/ttf',
        'font/otf',
        'font/woff',
        'font/woff2',
        'application/font-ttf',
        'application/font-otf',
        'application/font-woff',
        'application/font-woff2',
        
        # Other binaries
        'application/octet-stream',  # Generic binary (often images/videos with wrong MIME)
        'application/x-binary',
        'application/x-unknown',
        
        # Database files
        'application/x-sqlite3',
        'application/x-sqlite',
        'application/vnd.sqlite3',
        
        # Spreadsheets (can be processed but often binary formats)
        'application/vnd.ms-excel',
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'application/vnd.oasis.opendocument.spreadsheet',
    }
    
    # File extensions that should NOT be processed (fallback when MIME type is unknown)
    NON_RAG_EXTENSIONS: Set[str] = {
        # Images
        '.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.bmp', '.tiff', '.ico',
        '.heic', '.heif', '.avif', '.raw', '.cr2', '.nef', '.orf', '.sr2',
        
        # Videos
        '.mp4', '.avi', '.mov', '.wmv', '.flv', '.webm', '.mkv', '.m4v', '.3gp',
        '.3g2', '.mpg', '.mpeg', '.ogv',
        
        # Audio
        '.mp3', '.wav', '.ogg', '.flac', '.aac', '.m4a', '.wma', '.opus',
        
        # Archives
        '.zip', '.tar', '.gz', '.bz2', '.7z', '.rar', '.xz',
        
        # Executables
        '.exe', '.dll', '.so', '.dylib', '.bin', '.app',
        
        # Fonts
        '.ttf', '.otf', '.woff', '.woff2', '.eot',
        
        # Database
        '.db', '.sqlite', '.sqlite3',
        
        # Other binaries (PDFs and Excel are now supported with special handling)
        # '.pdf',  # PDFs are now supported - removed from exclusions
        '.xlsx', '.xls',  # Excel files - can be processed but require special handling
    }
    
    # MIME types that SHOULD be processed (text-based formats)
    RAG_ELIGIBLE_MIME_TYPES: Set[str] = {
        'text/plain',
        'text/markdown',
        'text/html',
        'text/xml',
        'text/csv',
        'text/javascript',
        'text/css',
        'text/yaml',
        'text/x-yaml',
        'application/json',
        'application/xml',
        'application/yaml',
        'application/x-yaml',
        'application/x-python',
        'application/x-sh',
        'application/x-bash',
        'application/x-shellscript',
        'text/x-python',
        'text/x-sh',
        'text/x-bash',
        'text/x-shellscript',
        'text/x-sql',
        'application/sql',
        'application/pdf',  # PDFs are supported with text extraction
    }
    
    def __init__(self, ecosystem_id: int, db: Session):
        """
        Initialize the eligibility service.
        
        Args:
            ecosystem_id: Ecosystem ID for potential per-ecosystem configuration
            db: Database session for accessing ecosystem settings
        """
        self.ecosystem_id = ecosystem_id
        self.db = db
        self._ecosystem_config: Optional[Dict[str, Any]] = None
    
    def _load_ecosystem_config(self) -> Dict[str, Any]:
        """Load ecosystem-specific configuration for RAG eligibility rules."""
        if self._ecosystem_config is not None:
            return self._ecosystem_config
        
        # Try to load from ecosystem settings
        # This allows per-ecosystem customization in the future
        try:
            from modules.models import Ecosystem
            ecosystem = self.db.query(Ecosystem).filter(
                Ecosystem.id == self.ecosystem_id
            ).first()
            
            if ecosystem and hasattr(ecosystem, 'settings') and ecosystem.settings:
                rag_config = ecosystem.settings.get('rag_eligibility', {})
                if rag_config:
                    self._ecosystem_config = rag_config
                    return rag_config
        except Exception as e:
            logger.debug(f"Could not load ecosystem RAG eligibility config: {e}")
        
        self._ecosystem_config = {}
        return {}
    
    def is_eligible_for_rag(
        self,
        content_id: Optional[int] = None,
        filename: Optional[str] = None,
        mime_type: Optional[str] = None,
        content_type: Optional[str] = None  # Alias for mime_type (for compatibility)
    ) -> tuple[bool, str]:
        """
        Determine if content is eligible for RAG processing.
        
        Args:
            content_id: Optional content ID (for loading from database)
            filename: Optional filename (for extension-based detection)
            mime_type: Optional MIME type (primary detection method)
            content_type: Alias for mime_type (for compatibility with Content model)
        
        Returns:
            Tuple of (is_eligible: bool, reason: str)
            - is_eligible: True if file should be processed for RAG
            - reason: Human-readable explanation of the decision
        """
        # Normalize MIME type (use content_type if mime_type not provided)
        detected_mime = mime_type or content_type
        
        # Load content from database if content_id provided
        if content_id:
            try:
                from modules.models import Content
                content = self.db.query(Content).filter(Content.id == content_id).first()
                if content:
                    # Use content's metadata if available
                    if not detected_mime:
                        # Try to infer from filename or metadata
                        if hasattr(content, 'content_type') and content.content_type:
                            detected_mime = content.content_type
                        elif filename is None:
                            filename = content.filename
            except Exception as e:
                logger.warning(f"Could not load content {content_id} for eligibility check: {e}")
        
        # Check ecosystem configuration for overrides
        config = self._load_ecosystem_config()
        
        # 1. Check explicit MIME type exclusions
        if detected_mime:
            detected_mime_lower = detected_mime.lower().strip()
            
            # Check ecosystem-specific exclusions
            ecosystem_exclusions = config.get('excluded_mime_types', [])
            if detected_mime_lower in [m.lower() for m in ecosystem_exclusions]:
                return False, f"MIME type '{detected_mime}' is excluded by ecosystem configuration"
            
            # Check global exclusions
            if detected_mime_lower in self.NON_RAG_MIME_TYPES:
                # Special handling for application/octet-stream (generic binary)
                if detected_mime_lower == 'application/octet-stream':
                    # For octet-stream, check filename extension as fallback
                    if filename:
                        ext = Path(filename).suffix.lower()
                        if ext in self.NON_RAG_EXTENSIONS:
                            return False, f"File extension '{ext}' indicates non-text format (MIME: {detected_mime})"
                        # If extension suggests text, allow it (will fail gracefully in processing)
                        if ext in ['.txt', '.md', '.json', '.yaml', '.yml', '.xml', '.html', '.csv']:
                            return True, f"MIME type '{detected_mime}' but extension '{ext}' suggests text format"
                    # Without filename, be conservative and exclude octet-stream
                    return False, f"MIME type '{detected_mime}' is generic binary format (no filename to verify)"
                return False, f"MIME type '{detected_mime}' is not suitable for RAG processing"
            
            # Check explicit inclusions (text-based formats)
            if detected_mime_lower in self.RAG_ELIGIBLE_MIME_TYPES:
                return True, f"MIME type '{detected_mime}' is eligible for RAG processing"
            
            # Check ecosystem-specific inclusions
            ecosystem_inclusions = config.get('included_mime_types', [])
            if detected_mime_lower in [m.lower() for m in ecosystem_inclusions]:
                return True, f"MIME type '{detected_mime}' is included by ecosystem configuration"
        
        # 2. Fallback to filename extension check
        if filename:
            ext = Path(filename).suffix.lower()
            
            # Check ecosystem-specific exclusions
            ecosystem_excluded_exts = config.get('excluded_extensions', [])
            if ext in [e.lower() for e in ecosystem_excluded_exts]:
                return False, f"File extension '{ext}' is excluded by ecosystem configuration"
            
            # Check global exclusions
            if ext in self.NON_RAG_EXTENSIONS:
                return False, f"File extension '{ext}' indicates non-text format"
            
            # Check ecosystem-specific inclusions
            ecosystem_included_exts = config.get('included_extensions', [])
            if ext in [e.lower() for e in ecosystem_included_exts]:
                return True, f"File extension '{ext}' is included by ecosystem configuration"
            
            # Text-like extensions are eligible
            text_extensions = {'.txt', '.md', '.markdown', '.json', '.yaml', '.yml', 
                             '.xml', '.html', '.htm', '.csv', '.tsv', '.log',
                             '.py', '.js', '.ts', '.jsx', '.tsx', '.java', '.cpp', 
                             '.c', '.h', '.hpp', '.cs', '.go', '.rs', '.rb', '.php',
                             '.sh', '.bash', '.zsh', '.sql', '.r', '.m', '.swift',
                             '.kt', '.scala', '.clj', '.hs', '.ml', '.fs', '.vb',
                             '.pdf'}  # PDFs are supported with text extraction
            if ext in text_extensions:
                return True, f"File extension '{ext}' suggests text format"
        
        # 3. Default behavior: if we can't determine, be conservative
        # Unknown files are excluded unless explicitly included
        if detected_mime:
            return False, f"Unknown MIME type '{detected_mime}' - excluded by default (add to ecosystem config to include)"
        elif filename:
            return False, f"Unknown file extension '{Path(filename).suffix}' - excluded by default (add to ecosystem config to include)"
        else:
            return False, "No MIME type or filename provided - cannot determine eligibility"
    
    def should_skip_rag_processing(
        self,
        content_id: Optional[int] = None,
        filename: Optional[str] = None,
        mime_type: Optional[str] = None,
        content_type: Optional[str] = None
    ) -> bool:
        """
        Convenience method that returns only the boolean result.
        
        Returns True if RAG processing should be SKIPPED (file is NOT eligible).
        """
        is_eligible, _ = self.is_eligible_for_rag(
            content_id=content_id,
            filename=filename,
            mime_type=mime_type,
            content_type=content_type
        )
        return not is_eligible

