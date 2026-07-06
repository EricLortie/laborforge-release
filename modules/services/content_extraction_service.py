"""
Content Extraction Service

Handles content extraction from various file types including PDFs, Office documents,
images, and other formats with performance monitoring and caching.
"""

import os
import logging
import asyncio
import re
import hashlib
from typing import Dict, Any, List, Optional, Tuple, Union
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
import tempfile
import mimetypes

# Content extraction libraries — each tracked independently so a missing
# secondary library doesn't disable the whole MIME family. Previously
# pdfplumber + PyPDF2 were combined under a single PDF_AVAILABLE flag, which
# meant *every* PDF extraction silently 503'd whenever PyPDF2 wasn't installed
# (the modern lib is `pypdf`, not `PyPDF2` — the latter was abandoned in 2022).

try:
    import pdfplumber
    PDFPLUMBER_AVAILABLE = True
except ImportError:
    PDFPLUMBER_AVAILABLE = False

try:
    import pypdf  # modern fork; replaces PyPDF2
    PYPDF_AVAILABLE = True
except ImportError:
    PYPDF_AVAILABLE = False

# Either library alone is sufficient. pdfplumber wins layout-heavy docs;
# pypdf is the fast, simple fallback.
PDF_AVAILABLE = PDFPLUMBER_AVAILABLE or PYPDF_AVAILABLE

try:
    from docx import Document
    DOCX_AVAILABLE = True
except ImportError:
    DOCX_AVAILABLE = False

try:
    from PIL import Image
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False

try:
    import pytesseract
    PYTESSERACT_AVAILABLE = True
except ImportError:
    PYTESSERACT_AVAILABLE = False

# OCR requires both Pillow (for image loading) and pytesseract (for the OCR
# call). pytesseract additionally requires the system `tesseract` binary,
# which is a Dockerfile-level concern rather than a pip dep.
IMAGE_OCR_AVAILABLE = PIL_AVAILABLE and PYTESSERACT_AVAILABLE

# Log the OCR availability check ONCE at module-import time. Previously the
# `ImageExtractor.__init__` logged this warning per-instance, which made the
# seed log spam dozens of identical "Image OCR libraries not available"
# lines (one per processed document) on stacks where OCR libs aren't
# installed. The actual failure path (ImageExtractor.extract_content) still
# raises a clear RuntimeError if anything tries to OCR an image, so we
# don't lose the diagnostic — we just stop shouting it on every doc.
if not IMAGE_OCR_AVAILABLE:
    logger.info(
        "Image OCR libraries not available (PIL=%s, pytesseract=%s); "
        "image content extraction will raise RuntimeError if invoked",
        PIL_AVAILABLE, PYTESSERACT_AVAILABLE,
    )

try:
    import pandas as pd
    PANDAS_AVAILABLE = True
except ImportError:
    PANDAS_AVAILABLE = False

try:
    import openpyxl  # noqa: F401 — pandas uses this engine for .xlsx
    OPENPYXL_AVAILABLE = True
except ImportError:
    OPENPYXL_AVAILABLE = False

from modules.services.file_performance_monitor import file_performance_monitor, OperationType
from modules.services.file_cache_service import get_file_cache_service
from modules.services.file_message_bus import file_message_bus, FileProcessingEvent

logger = logging.getLogger(__name__)

# External URL extraction patterns
EXTERNAL_URL_PATTERNS = {
    # Standard markdown image: ![alt](url)
    'markdown_image': re.compile(r'!\[([^\]]*)\]\(([^)]+)\)'),
    # Empty markdown link used by Substack for images: [](url)
    'markdown_link_image': re.compile(r'(?<!!)\[([^\]]*)\]\((https?://[^)]+)\)'),
    # HTML img tag
    'html_img': re.compile(r'<img[^>]+src=["\']([^"\']+)["\']', re.IGNORECASE),
}

# Allowed image extensions for external asset localization
ALLOWED_IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.svg', '.bmp'}

# Known image CDN domains (URLs from these domains are likely images even without extensions)
IMAGE_CDN_DOMAINS = {
    'cdn.substack.com',
    'substackcdn.com',
    'images.substack.com',
    'bucketeer-e05bbc84-baa3-437e-9518-adb32be77984.s3.amazonaws.com',
    'i.imgur.com',
    'imgur.com',
    'cloudinary.com',
    'res.cloudinary.com',
    'images.unsplash.com',
    'cdn.medium.com',
    'miro.medium.com',
}

# URL path patterns that indicate an image (for CDNs without extensions)
IMAGE_URL_PATH_PATTERNS = [
    r'/image/',
    r'/images/',
    r'/photo/',
    r'/photos/',
    r'/img/',
    r'/picture/',
    r'/avatar/',
    r'/thumbnail/',
    r'_\d+x\d+\.',  # Dimension pattern like _1024x768.png
]

# =============================================================================
# EMBED URL PATTERNS (YouTube, Twitter, Spotify, Vimeo, etc.)
# =============================================================================

EMBED_URL_PATTERNS = {
    # YouTube
    'youtube': re.compile(
        r'(?:https?://)?(?:www\.)?(?:youtube\.com/watch\?v=|youtu\.be/|youtube\.com/embed/)([a-zA-Z0-9_-]{11})',
        re.IGNORECASE
    ),
    # Vimeo
    'vimeo': re.compile(
        r'(?:https?://)?(?:www\.)?(?:vimeo\.com/|player\.vimeo\.com/video/)(\d+)',
        re.IGNORECASE
    ),
    # Twitter/X
    'twitter': re.compile(
        r'(?:https?://)?(?:www\.)?(?:twitter\.com|x\.com)/([^/]+)/status/(\d+)',
        re.IGNORECASE
    ),
    # Spotify (tracks, albums, playlists)
    'spotify': re.compile(
        r'(?:https?://)?(?:open\.)?spotify\.com/(track|album|playlist|episode)/([a-zA-Z0-9]+)',
        re.IGNORECASE
    ),
    # SoundCloud
    'soundcloud': re.compile(
        r'(?:https?://)?(?:www\.)?soundcloud\.com/([^/]+/[^\s\)\]]+)',
        re.IGNORECASE
    ),
    # TikTok
    'tiktok': re.compile(
        r'(?:https?://)?(?:www\.)?(?:tiktok\.com/@[^/]+/video/|vm\.tiktok\.com/)(\d+)',
        re.IGNORECASE
    ),
    # Instagram posts
    'instagram': re.compile(
        r'(?:https?://)?(?:www\.)?instagram\.com/(?:p|reel)/([a-zA-Z0-9_-]+)',
        re.IGNORECASE
    ),
    # Twitch clips and videos
    'twitch': re.compile(
        r'(?:https?://)?(?:www\.)?(?:twitch\.tv/(?:[^/]+/clip/|videos/)|clips\.twitch\.tv/)([a-zA-Z0-9_-]+)',
        re.IGNORECASE
    ),
    # Loom
    'loom': re.compile(
        r'(?:https?://)?(?:www\.)?loom\.com/share/([a-zA-Z0-9]+)',
        re.IGNORECASE
    ),
    # Figma
    'figma': re.compile(
        r'(?:https?://)?(?:www\.)?figma\.com/(file|design)/([a-zA-Z0-9]+)',
        re.IGNORECASE
    ),
    # Google Drive (docs, sheets, slides)
    'google_drive': re.compile(
        r'(?:https?://)?(?:docs|drive)\.google\.com/(?:document|spreadsheets|presentation)/d/([a-zA-Z0-9_-]+)',
        re.IGNORECASE
    ),
    # Notion
    'notion': re.compile(
        r'(?:https?://)?(?:www\.)?notion\.so/(?:[^/]+/)?([a-f0-9]{32})',
        re.IGNORECASE
    ),
    # CodePen
    'codepen': re.compile(
        r'(?:https?://)?(?:www\.)?codepen\.io/([^/]+)/(?:pen|full)/([a-zA-Z0-9]+)',
        re.IGNORECASE
    ),
    # GitHub Gist
    'github_gist': re.compile(
        r'(?:https?://)?gist\.github\.com/([^/]+)/([a-f0-9]+)',
        re.IGNORECASE
    ),
}

# oEmbed endpoint URLs for supported providers
OEMBED_ENDPOINTS = {
    'youtube': 'https://www.youtube.com/oembed',
    'vimeo': 'https://vimeo.com/api/oembed.json',
    'twitter': 'https://publish.twitter.com/oembed',
    'spotify': 'https://open.spotify.com/oembed',
    'soundcloud': 'https://soundcloud.com/oembed',
    'tiktok': 'https://www.tiktok.com/oembed',
    'instagram': 'https://graph.facebook.com/v10.0/instagram_oembed',
    'loom': 'https://www.loom.com/v1/oembed',
    'figma': 'https://www.figma.com/api/oembed',
    'codepen': 'https://codepen.io/api/oembed',
}

# Markdown heading pattern
HEADING_PATTERN = re.compile(r'^(#{1,6})\s+(.+)$', re.MULTILINE)

# Average reading speed (words per minute)
READING_SPEED_WPM = 200

class ContentExtractor:
    """Base class for content extractors"""
    
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
        self.cache_service = get_file_cache_service(ecosystem_id)
        self.supported_mime_types: List[str] = []
        self.extractor_name: str = "base"
    
    async def can_extract(self, mime_type: str) -> bool:
        """Check if this extractor can handle the given MIME type"""
        return mime_type in self.supported_mime_types
    
    async def extract_content(self, file_path: str, mime_type: str, 
                            metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Extract content from file - to be implemented by subclasses"""
        raise NotImplementedError
    
    async def get_extraction_stats(self) -> Dict[str, Any]:
        """Get extraction statistics for this extractor"""
        return {
            "extractor_name": self.extractor_name,
            "supported_mime_types": self.supported_mime_types,
            "ecosystem_id": self.ecosystem_id
        }

class PDFExtractor(ContentExtractor):
    """PDF content extractor using multiple libraries for best results"""
    
    def __init__(self, ecosystem_id: int):
        super().__init__(ecosystem_id)
        self.extractor_name = "pdf_extractor"
        self.supported_mime_types = ["application/pdf"]
        
        if not PDF_AVAILABLE:
            logger.warning("PDF extraction libraries not available")
    
    async def extract_content(self, file_path: str, mime_type: str, 
                            metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Extract text content from PDF files"""
        if not PDF_AVAILABLE:
            raise RuntimeError("PDF extraction libraries not available")
        
        extraction_result = {
            "extractor": self.extractor_name,
            "mime_type": mime_type,
            "file_path": file_path,
            "extraction_methods": [],
            "text_content": "",
            "metadata": {},
            "pages": [],
            "extraction_time": 0,
            "success": False,
            "error": None
        }
        
        start_time = datetime.now(timezone.utc)
        
        try:
            # Try pdfplumber first (better for complex layouts)
            if PDFPLUMBER_AVAILABLE:
                try:
                    with pdfplumber.open(file_path) as pdf:
                        pages = []
                        full_text = ""

                        for page_num, page in enumerate(pdf.pages):
                            page_text = page.extract_text() or ""
                            pages.append({
                                "page_number": page_num + 1,
                                "text": page_text,
                                "width": page.width,
                                "height": page.height
                            })
                            full_text += page_text + "\n"

                        extraction_result["text_content"] = full_text.strip()
                        extraction_result["pages"] = pages
                        extraction_result["extraction_methods"].append("pdfplumber")
                        extraction_result["success"] = True

                        # Extract PDF metadata
                        if hasattr(pdf, 'metadata') and pdf.metadata:
                            extraction_result["metadata"] = {
                                "title": pdf.metadata.get("Title"),
                                "author": pdf.metadata.get("Author"),
                                "subject": pdf.metadata.get("Subject"),
                                "creator": pdf.metadata.get("Creator"),
                                "producer": pdf.metadata.get("Producer"),
                                "creation_date": pdf.metadata.get("CreationDate"),
                                "modification_date": pdf.metadata.get("ModDate")
                            }

                        logger.info(f"PDF extraction successful using pdfplumber: {len(pages)} pages")

                except Exception as e:
                    logger.warning(f"pdfplumber extraction failed: {e}")
                    # Fall back to pypdf below

            # Fallback to pypdf if pdfplumber failed or wasn't available.
            # pypdf shares its API surface with the abandoned PyPDF2; we call the
            # same PdfReader / page.extract_text / page.mediabox methods.
            if not extraction_result["success"] and PYPDF_AVAILABLE:
                try:
                    with open(file_path, 'rb') as file:
                        pdf_reader = pypdf.PdfReader(file)

                        pages = []
                        full_text = ""

                        for page_num, page in enumerate(pdf_reader.pages):
                            page_text = page.extract_text() or ""
                            pages.append({
                                "page_number": page_num + 1,
                                "text": page_text,
                                "width": page.mediabox.width if hasattr(page, 'mediabox') else None,
                                "height": page.mediabox.height if hasattr(page, 'mediabox') else None
                            })
                            full_text += page_text + "\n"

                        extraction_result["text_content"] = full_text.strip()
                        extraction_result["pages"] = pages
                        extraction_result["extraction_methods"].append("pypdf")
                        extraction_result["success"] = True

                        # Extract PDF metadata (pypdf returns a DocumentInformation
                        # dict-like; cast values to plain str to be JSON-safe)
                        if hasattr(pdf_reader, 'metadata') and pdf_reader.metadata:
                            extraction_result["metadata"] = {
                                key: str(value) if value is not None else None
                                for key, value in dict(pdf_reader.metadata).items()
                            }

                        logger.info(f"PDF extraction successful using pypdf: {len(pages)} pages")

                except Exception as e:
                    logger.error(f"pypdf extraction also failed: {e}")
                    extraction_result["error"] = f"Both pdfplumber and pypdf failed: {e}"

            if not extraction_result["success"]:
                raise Exception("All PDF extraction methods failed")
            
            # Calculate extraction time
            extraction_result["extraction_time"] = (datetime.now(timezone.utc) - start_time).total_seconds()
            
            # Cache extraction result
            cache_key = f"pdf_extraction:{os.path.basename(file_path)}"
            await self.cache_service.cache_file_metadata(cache_key, extraction_result)
            
            return extraction_result
            
        except Exception as e:
            extraction_result["error"] = str(e)
            extraction_result["extraction_time"] = (datetime.now(timezone.utc) - start_time).total_seconds()
            logger.error(f"PDF extraction failed for {file_path}: {e}")
            return extraction_result

class OfficeDocumentExtractor(ContentExtractor):
    """Office document content extractor (Word, Excel, PowerPoint)"""
    
    def __init__(self, ecosystem_id: int):
        super().__init__(ecosystem_id)
        self.extractor_name = "office_extractor"
        self.supported_mime_types = [
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",  # .docx
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",      # .xlsx
            "application/vnd.openxmlformats-officedocument.presentationml.presentation", # .pptx
            "application/msword",  # .doc
            "application/vnd.ms-excel",  # .xls
            "application/vnd.ms-powerpoint"  # .ppt
        ]
    
    async def extract_content(self, file_path: str, mime_type: str, 
                            metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Extract content from Office documents"""
        extraction_result = {
            "extractor": self.extractor_name,
            "mime_type": mime_type,
            "file_path": file_path,
            "extraction_methods": [],
            "text_content": "",
            "metadata": {},
            "structure": {},
            "extraction_time": 0,
            "success": False,
            "error": None
        }
        
        start_time = datetime.now(timezone.utc)
        
        try:
            file_extension = Path(file_path).suffix.lower()
            
            if file_extension == '.docx' and DOCX_AVAILABLE:
                # Extract from Word document
                try:
                    doc = Document(file_path)
                    
                    # Extract text from paragraphs
                    paragraphs = []
                    for para in doc.paragraphs:
                        if para.text.strip():
                            paragraphs.append(para.text.strip())
                    
                    # Extract text from tables
                    tables = []
                    for table in doc.tables:
                        table_data = []
                        for row in table.rows:
                            row_data = []
                            for cell in row.cells:
                                row_data.append(cell.text.strip())
                            table_data.append(row_data)
                        tables.append(table_data)
                    
                    extraction_result["text_content"] = "\n\n".join(paragraphs)
                    extraction_result["structure"] = {
                        "paragraphs": len(paragraphs),
                        "tables": len(tables),
                        "table_data": tables
                    }
                    extraction_result["extraction_methods"].append("python-docx")
                    extraction_result["success"] = True
                    
                    # Extract document properties
                    if hasattr(doc, 'core_properties'):
                        core_props = doc.core_properties
                        extraction_result["metadata"] = {
                            "title": core_props.title,
                            "author": core_props.author,
                            "subject": core_props.subject,
                            "keywords": core_props.keywords,
                            "created": core_props.created.isoformat() if core_props.created else None,
                            "modified": core_props.modified.isoformat() if core_props.modified else None,
                            "revision": core_props.revision
                        }
                    
                    logger.info(f"Word document extraction successful: {len(paragraphs)} paragraphs, {len(tables)} tables")
                    
                except Exception as e:
                    logger.error(f"Word document extraction failed: {e}")
                    extraction_result["error"] = str(e)
            
            elif file_extension in ['.xlsx', '.xls'] and PANDAS_AVAILABLE:
                # Extract from Excel document
                try:
                    # Read Excel file
                    excel_data = pd.read_excel(file_path, sheet_name=None)
                    
                    sheets = []
                    all_text = []
                    
                    for sheet_name, df in excel_data.items():
                        sheet_info = {
                            "sheet_name": sheet_name,
                            "rows": len(df),
                            "columns": len(df.columns),
                            "column_names": df.columns.tolist(),
                            "data_preview": df.head(10).to_dict('records')
                        }
                        sheets.append(sheet_info)
                        
                        # Convert DataFrame to text
                        sheet_text = f"Sheet: {sheet_name}\n"
                        sheet_text += f"Columns: {', '.join(df.columns)}\n"
                        sheet_text += df.to_string(index=False, max_rows=100)
                        all_text.append(sheet_text)
                    
                    extraction_result["text_content"] = "\n\n".join(all_text)
                    extraction_result["structure"] = {
                        "sheets": len(sheets),
                        "sheet_details": sheets
                    }
                    extraction_result["extraction_methods"].append("pandas")
                    extraction_result["success"] = True
                    
                    logger.info(f"Excel document extraction successful: {len(sheets)} sheets")
                    
                except Exception as e:
                    logger.error(f"Excel document extraction failed: {e}")
                    extraction_result["error"] = str(e)
            
            elif file_extension in ['.pptx', '.ppt']:
                # Extract from PowerPoint document
                try:
                    # For now, we'll extract basic text from slides
                    # This could be enhanced with python-pptx library
                    extraction_result["text_content"] = f"PowerPoint document: {os.path.basename(file_path)}"
                    extraction_result["structure"] = {
                        "document_type": "presentation",
                        "extraction_method": "basic"
                    }
                    extraction_result["extraction_methods"].append("basic_pptx")
                    extraction_result["success"] = True
                    
                    logger.info(f"PowerPoint document extraction successful (basic)")
                    
                except Exception as e:
                    logger.error(f"PowerPoint document extraction failed: {e}")
                    extraction_result["error"] = str(e)
            
            else:
                extraction_result["error"] = f"Unsupported file type: {file_extension}"
            
            if not extraction_result["success"]:
                raise Exception(extraction_result["error"])
            
            # Calculate extraction time
            extraction_result["extraction_time"] = (datetime.now(timezone.utc) - start_time).total_seconds()
            
            # Cache extraction result
            cache_key = f"office_extraction:{os.path.basename(file_path)}"
            await self.cache_service.cache_file_metadata(cache_key, extraction_result)
            
            return extraction_result
            
        except Exception as e:
            extraction_result["error"] = str(e)
            extraction_result["extraction_time"] = (datetime.now(timezone.utc) - start_time).total_seconds()
            logger.error(f"Office document extraction failed for {file_path}: {e}")
            return extraction_result

class ImageExtractor(ContentExtractor):
    """Image content extractor with OCR capabilities"""
    
    def __init__(self, ecosystem_id: int):
        super().__init__(ecosystem_id)
        self.extractor_name = "image_extractor"
        self.supported_mime_types = [
            "image/jpeg", "image/jpg", "image/png", "image/gif",
            "image/bmp", "image/tiff", "image/webp"
        ]
        # OCR-availability is logged once at module-load (above); per-instance
        # warning here just spammed the seed log. extract_content() raises
        # RuntimeError if anything actually tries to OCR.

    async def extract_content(self, file_path: str, mime_type: str,
                            metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Extract content from images using OCR and metadata extraction"""
        if not IMAGE_OCR_AVAILABLE:
            raise RuntimeError("Image OCR libraries not available")
        
        extraction_result = {
            "extractor": self.extractor_name,
            "mime_type": mime_type,
            "file_path": file_path,
            "extraction_methods": [],
            "text_content": "",
            "metadata": {},
            "image_info": {},
            "ocr_results": {},
            "extraction_time": 0,
            "success": False,
            "error": None
        }
        
        start_time = datetime.now(timezone.utc)
        
        try:
            # Open image and extract basic information
            with Image.open(file_path) as img:
                extraction_result["image_info"] = {
                    "format": img.format,
                    "mode": img.mode,
                    "size": img.size,
                    "width": img.width,
                    "height": img.height,
                    "dpi": getattr(img.info, 'dpi', None)
                }
                
                # Extract image metadata
                if hasattr(img, 'info'):
                    extraction_result["metadata"] = {
                        "format": img.format,
                        "mode": img.mode,
                        "size": img.size,
                        "info": img.info
                    }
                
                # Perform OCR if image is text-heavy
                try:
                    # Use pytesseract for OCR
                    ocr_text = pytesseract.image_to_string(img)
                    
                    if ocr_text.strip():
                        extraction_result["text_content"] = ocr_text.strip()
                        extraction_result["ocr_results"] = {
                            "text": ocr_text.strip(),
                            "confidence": "high"  # Could be enhanced with confidence scores
                        }
                        extraction_result["extraction_methods"].append("pytesseract_ocr")
                    
                    # Try to get OCR data with more details
                    try:
                        ocr_data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
                        extraction_result["ocr_results"]["detailed_data"] = {
                            "word_count": len(ocr_data.get('text', [])),
                            "confidence_scores": ocr_data.get('conf', [])
                        }
                    except Exception as ocr_detail_error:
                        logger.debug(f"Detailed OCR data extraction failed: {ocr_detail_error}")
                    
                    extraction_result["extraction_methods"].append("pytesseract")
                    
                except Exception as ocr_error:
                    logger.warning(f"OCR extraction failed: {ocr_error}")
                    # Continue without OCR
                
                # If no OCR text, create descriptive content
                if not extraction_result["text_content"]:
                    extraction_result["text_content"] = f"Image: {os.path.basename(file_path)} - {img.format} format, {img.width}x{img.height} pixels"
                    extraction_result["extraction_methods"].append("metadata_only")
                
                extraction_result["success"] = True
                
                logger.info(f"Image extraction successful: {img.format} format, {img.width}x{img.height} pixels")
            
            # Calculate extraction time
            extraction_result["extraction_time"] = (datetime.now(timezone.utc) - start_time).total_seconds()
            
            # Cache extraction result
            cache_key = f"image_extraction:{os.path.basename(file_path)}"
            await self.cache_service.cache_file_metadata(cache_key, extraction_result)
            
            return extraction_result
            
        except Exception as e:
            extraction_result["error"] = str(e)
            extraction_result["extraction_time"] = (datetime.now(timezone.utc) - start_time).total_seconds()
            logger.error(f"Image extraction failed for {file_path}: {e}")
            return extraction_result

class TextFileExtractor(ContentExtractor):
    """Plain text file extractor"""
    
    def __init__(self, ecosystem_id: int):
        super().__init__(ecosystem_id)
        self.extractor_name = "text_extractor"
        self.supported_mime_types = [
            "text/plain", "text/csv", "text/html", "text/xml", "text/json",
            "application/json", "application/xml", "text/markdown"
        ]
    
    async def extract_content(self, file_path: str, mime_type: str, 
                            metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Extract content from text files"""
        extraction_result = {
            "extractor": self.extractor_name,
            "mime_type": mime_type,
            "file_path": file_path,
            "extraction_methods": [],
            "text_content": "",
            "metadata": {},
            "structure": {},
            "extraction_time": 0,
            "success": False,
            "error": None
        }
        
        start_time = datetime.now(timezone.utc)
        
        try:
            # Read file content
            with open(file_path, 'r', encoding='utf-8', errors='ignore') as file:
                content = file.read()
            
            extraction_result["text_content"] = content
            extraction_result["extraction_methods"].append("direct_read")
            
            # Parse structured formats
            if mime_type == "application/json":
                try:
                    import json
                    parsed_json = json.loads(content)
                    extraction_result["structure"] = {
                        "type": "json",
                        "keys": list(parsed_json.keys()) if isinstance(parsed_json, dict) else [],
                        "is_array": isinstance(parsed_json, list),
                        "array_length": len(parsed_json) if isinstance(parsed_json, list) else None
                    }
                    extraction_result["extraction_methods"].append("json_parser")
                except Exception as json_error:
                    logger.warning(f"JSON parsing failed: {json_error}")
            
            elif mime_type == "text/csv" and PANDAS_AVAILABLE:
                try:
                    df = pd.read_csv(file_path)
                    extraction_result["structure"] = {
                        "type": "csv",
                        "rows": len(df),
                        "columns": len(df.columns),
                        "column_names": df.columns.tolist(),
                        "data_preview": df.head(5).to_dict('records')
                    }
                    extraction_result["extraction_methods"].append("pandas_csv")
                except Exception as csv_error:
                    logger.warning(f"CSV parsing failed: {csv_error}")
            
            elif mime_type == "text/markdown":
                extraction_result["structure"] = {
                    "type": "markdown",
                    "line_count": len(content.split('\n')),
                    "has_headers": any(line and line.startswith('#') for line in content.split('\n')),
                    "has_code_blocks": '```' in content
                }
                extraction_result["extraction_methods"].append("markdown_parser")
            
            extraction_result["success"] = True
            
            # Calculate extraction time
            extraction_result["extraction_time"] = (datetime.now(timezone.utc) - start_time).total_seconds()
            
            # Cache extraction result
            cache_key = f"text_extraction:{os.path.basename(file_path)}"
            await self.cache_service.cache_file_metadata(cache_key, extraction_result)
            
            return extraction_result
            
        except Exception as e:
            extraction_result["error"] = str(e)
            extraction_result["extraction_time"] = (datetime.now(timezone.utc) - start_time).total_seconds()
            logger.error(f"Text file extraction failed for {file_path}: {e}")
            return extraction_result

class ContentExtractionService:
    """Main service for coordinating content extraction from various file types"""
    
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
        self.cache_service = get_file_cache_service(ecosystem_id)
        
        # Initialize extractors
        self.extractors = [
            PDFExtractor(ecosystem_id),
            OfficeDocumentExtractor(ecosystem_id),
            ImageExtractor(ecosystem_id),
            TextFileExtractor(ecosystem_id)
        ]
        
        # Build MIME type to extractor mapping
        self.mime_type_map = {}
        for extractor in self.extractors:
            for mime_type in extractor.supported_mime_types:
                self.mime_type_map[mime_type] = extractor
    
    async def get_supported_mime_types(self) -> List[str]:
        """Get all supported MIME types for content extraction"""
        return list(self.mime_type_map.keys())
    
    async def can_extract(self, mime_type: str) -> bool:
        """Check if content extraction is supported for the given MIME type"""
        return mime_type in self.mime_type_map

    def _is_likely_image_url(self, url: str, parsed_url) -> bool:
        """
        Determine if a URL is likely an image based on extension, domain, or path patterns.

        Handles:
        - Standard image extensions (.jpg, .png, etc.)
        - Known image CDN domains (cdn.substack.com, imgur, etc.)
        - URL path patterns that indicate images (/image/, /images/, dimensions like _1024x768)
        """
        path_lower = parsed_url.path.lower()
        domain = parsed_url.netloc.lower()

        # Check for standard image extensions
        if any(path_lower.endswith(ext) for ext in ALLOWED_IMAGE_EXTENSIONS):
            return True

        # Check for known image CDN domains
        for cdn_domain in IMAGE_CDN_DOMAINS:
            if cdn_domain in domain:
                return True

        # Check URL path for image-related patterns
        full_url_lower = url.lower()
        for pattern in IMAGE_URL_PATH_PATTERNS:
            if re.search(pattern, full_url_lower):
                return True

        # Check if URL contains encoded image extension (common in CDN proxy URLs)
        # e.g., ...%2Fimages%2F...1024x768.png or ...%2F...jpg
        decoded_indicators = ['.jpg', '.jpeg', '.png', '.gif', '.webp', '_768.', '_1024.', '_2304.']
        for indicator in decoded_indicators:
            if indicator in full_url_lower:
                return True

        return False

    async def _extract_external_urls(self, content: str) -> List[Dict[str, Any]]:
        """
        Extract external image URLs from content (markdown or HTML).

        Identifies external images that could be localized for reliability and performance.
        Handles multiple formats:
        - Standard markdown images: ![alt](url)
        - Substack-style empty links: [](url) where URL points to image CDN
        - HTML img tags: <img src="url">

        Returns list of dictionaries with URL info for each external image found.
        """
        results = []
        seen_urls = set()

        for url_type, pattern in EXTERNAL_URL_PATTERNS.items():
            for match in pattern.finditer(content):
                # Extract URL and alt text based on pattern type
                if url_type == 'markdown_image':
                    alt_text, url = match.groups()
                elif url_type == 'markdown_link_image':
                    alt_text, url = match.groups()
                else:  # html_img
                    url = match.group(1)
                    alt_text = None

                # Skip non-HTTP URLs
                if not url.startswith(('http://', 'https://')):
                    continue

                # Skip already-seen URLs
                if url in seen_urls:
                    continue
                seen_urls.add(url)

                # Parse URL and check if it's likely an image
                parsed = urlparse(url)
                if not self._is_likely_image_url(url, parsed):
                    continue

                results.append({
                    'url': url,
                    'url_hash': hashlib.sha256(url.encode()).hexdigest(),
                    'url_type': url_type,
                    'alt_text': alt_text,
                    'position': match.start(),
                    'domain': parsed.netloc,
                })

        return results

    async def _extract_embed_urls(self, content: str) -> List[Dict[str, Any]]:
        """
        Extract embeddable media URLs from content.

        Identifies URLs for YouTube, Twitter, Spotify, Vimeo, etc. that support
        oEmbed metadata fetching for rich previews.

        Returns list of dictionaries with embed URL info.
        """
        results = []
        seen_urls = set()

        for provider, pattern in EMBED_URL_PATTERNS.items():
            for match in pattern.finditer(content):
                # Get the full matched URL
                url = match.group(0)

                # Ensure it starts with http/https
                if not url.startswith(('http://', 'https://')):
                    url = 'https://' + url

                # Skip already-seen URLs
                if url in seen_urls:
                    continue
                seen_urls.add(url)

                # Extract provider-specific ID
                groups = match.groups()
                embed_id = groups[-1] if groups else None  # Usually the last group is the ID

                parsed = urlparse(url)

                results.append({
                    'url': url,
                    'url_hash': hashlib.sha256(url.encode()).hexdigest(),
                    'provider': provider,
                    'embed_id': embed_id,
                    'position': match.start(),
                    'domain': parsed.netloc,
                    'has_oembed': provider in OEMBED_ENDPOINTS,
                    'oembed_endpoint': OEMBED_ENDPOINTS.get(provider),
                })

        return results

    async def _extract_headings(self, content: str) -> Dict[str, Any]:
        """
        Extract heading structure from markdown content.

        Returns hierarchical heading data for TOC generation and navigation.
        """
        headings = []

        for match in HEADING_PATTERN.finditer(content):
            level = len(match.group(1))  # Number of # characters
            text = match.group(2).strip()

            # Generate a slug/id for the heading
            slug = re.sub(r'[^\w\s-]', '', text.lower())
            slug = re.sub(r'[-\s]+', '-', slug).strip('-')

            headings.append({
                'level': level,
                'text': text,
                'slug': slug,
                'position': match.start(),
            })

        # Calculate structure metrics
        max_depth = max((h['level'] for h in headings), default=0)

        return {
            'headings': headings,
            'heading_count': len(headings),
            'max_heading_depth': max_depth,
        }

    async def _calculate_content_stats(self, content: str) -> Dict[str, Any]:
        """
        Calculate content statistics including reading time, word count, etc.

        Returns content statistics useful for UI display and content analysis.
        """
        # Word count (simple whitespace split)
        words = content.split()
        word_count = len(words)

        # Reading time at average reading speed
        reading_time_minutes = max(1, round(word_count / READING_SPEED_WPM))

        # Character count (excluding whitespace)
        character_count = len(content.replace(' ', '').replace('\n', '').replace('\t', ''))

        # Paragraph count (split by double newlines or detect paragraph patterns)
        paragraphs = [p for p in re.split(r'\n\s*\n', content) if p.strip()]
        paragraph_count = len(paragraphs)

        # Simple sentence count (approximate by counting sentence-ending punctuation)
        sentence_count = len(re.findall(r'[.!?]+', content))

        # Link counts
        internal_links = len(re.findall(r'\[([^\]]*)\]\((?!/|https?://|mailto:)([^)]+)\)', content))
        external_links = len(re.findall(r'\[([^\]]*)\]\((https?://[^)]+)\)', content))

        # Image count (already extracted elsewhere, but quick count here)
        image_count = len(re.findall(r'!\[([^\]]*)\]\(([^)]+)\)', content))

        return {
            'word_count': word_count,
            'reading_time_minutes': reading_time_minutes,
            'character_count': character_count,
            'paragraph_count': paragraph_count,
            'sentence_count': sentence_count,
            'internal_link_count': internal_links,
            'external_link_count': external_links,
            'image_count': image_count,
        }

    async def extract_content(self, file_path: str, mime_type: str,
                            metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Extract content from file using appropriate extractor"""
        
        # Check cache first
        cache_key = f"content_extraction:{os.path.basename(file_path)}:{mime_type}"
        cached_result = await self.cache_service.get_cached_file_metadata(cache_key)
        if cached_result:
            logger.debug(f"Cache hit for content extraction: {file_path}")
            return cached_result
        
        # Find appropriate extractor
        extractor = self.mime_type_map.get(mime_type)
        if not extractor:
            return {
                "success": False,
                "error": f"No extractor available for MIME type: {mime_type}",
                "supported_types": await self.get_supported_mime_types()
            }
        
        # Monitor extraction performance
        async with file_performance_monitor.monitor_operation(
            operation_type=OperationType.CONTENT_EXTRACTION,
            provider=extractor.extractor_name,
            ecosystem_id=self.ecosystem_id,
            file_size=os.path.getsize(file_path) if os.path.exists(file_path) else 0,
            metadata={
                "operation": "content_extraction",
                "mime_type": mime_type,
                "extractor": extractor.extractor_name,
                "file_path": file_path
            }
        ):
            # Perform extraction
            extraction_result = await extractor.extract_content(file_path, mime_type, metadata)

            # Extract external URLs from text content (for asset localization)
            if extraction_result.get("success") and extraction_result.get("text_content"):
                text_content = extraction_result["text_content"]

                # External image URLs for localization
                extraction_result["external_urls"] = await self._extract_external_urls(text_content)

                # Embed URLs (YouTube, Twitter, Spotify, etc.) for metadata
                extraction_result["embed_urls"] = await self._extract_embed_urls(text_content)

                # Heading structure for TOC/navigation
                extraction_result["content_structure"] = await self._extract_headings(text_content)

                # Content statistics (word count, reading time, etc.)
                extraction_result["content_stats"] = await self._calculate_content_stats(text_content)
            else:
                extraction_result["external_urls"] = []
                extraction_result["embed_urls"] = []
                extraction_result["content_structure"] = {'headings': [], 'heading_count': 0, 'max_heading_depth': 0}
                extraction_result["content_stats"] = {}

            # Cache result
            await self.cache_service.cache_file_metadata(cache_key, extraction_result)

            # Publish extraction completion event
            if extraction_result["success"]:
                file_message_bus.publish_event(
                    FileProcessingEvent.CONTENT_EXTRACTED,
                    {
                        "file_path": file_path,
                        "mime_type": mime_type,
                        "extractor": extractor.extractor_name,
                        "text_length": len(extraction_result.get("text_content", "")),
                        "extraction_time": extraction_result.get("extraction_time", 0)
                    },
                    self.ecosystem_id
                )
            
            return extraction_result
    
    async def batch_extract(self, files: List[Tuple[str, str, Optional[Dict[str, Any]]]]) -> List[Dict[str, Any]]:
        """Extract content from multiple files concurrently"""
        tasks = []
        for file_path, mime_type, metadata in files:
            task = self.extract_content(file_path, mime_type, metadata)
            tasks.append(task)
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Process results and handle exceptions
        processed_results = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                processed_results.append({
                    "success": False,
                    "error": str(result),
                    "file_path": files[i][0],
                    "mime_type": files[i][1]
                })
            else:
                processed_results.append(result)
        
        return processed_results
    
    async def get_extraction_stats(self) -> Dict[str, Any]:
        """Get statistics about content extraction capabilities"""
        stats = {
            "ecosystem_id": self.ecosystem_id,
            "total_extractors": len(self.extractors),
            "supported_mime_types": await self.get_supported_mime_types(),
            "extractor_details": []
        }
        
        for extractor in self.extractors:
            extractor_stats = await extractor.get_extraction_stats()
            stats["extractor_details"].append(extractor_stats)
        
        return stats
    
    async def cleanup_temp_files(self, temp_files: List[str]) -> bool:
        """Clean up temporary files created during extraction"""
        try:
            for temp_file in temp_files:
                if os.path.exists(temp_file):
                    os.remove(temp_file)
                    logger.debug(f"Cleaned up temporary file: {temp_file}")
            return True
        except Exception as e:
            logger.error(f"Failed to cleanup temporary files: {e}")
            return False

# Global extraction service instances (one per ecosystem)
_ecosystem_extraction_services: Dict[int, ContentExtractionService] = {}

def get_content_extraction_service(ecosystem_id: int) -> ContentExtractionService:
    """Get or create content extraction service for ecosystem"""
    if ecosystem_id not in _ecosystem_extraction_services:
        _ecosystem_extraction_services[ecosystem_id] = ContentExtractionService(ecosystem_id)
    
    return _ecosystem_extraction_services[ecosystem_id] 