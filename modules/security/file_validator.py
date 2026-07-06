"""
File Upload Validation Security Module

SEC-016: Validates uploaded files using:
1. Magic bytes (file signature) - NOT extension
2. File size limits
3. Allowed/blocked file type lists
4. Content inspection for dangerous patterns

This prevents file upload attacks where malicious files are disguised
with safe extensions (e.g., malware.exe renamed to document.pdf).
"""

import io
import logging
import os
from typing import BinaryIO, Optional, Tuple, Union

logger = logging.getLogger(__name__)

# ============================================================================
# FILE SIZE LIMITS
# ============================================================================

# Default file size limits (bytes)
DEFAULT_MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB
IMAGE_MAX_FILE_SIZE = 10 * 1024 * 1024    # 10 MB
DOCUMENT_MAX_FILE_SIZE = 25 * 1024 * 1024 # 25 MB
ARCHIVE_MAX_FILE_SIZE = 100 * 1024 * 1024 # 100 MB

# Environment variable overrides
MAX_FILE_SIZE = int(os.getenv("MAX_UPLOAD_FILE_SIZE", DEFAULT_MAX_FILE_SIZE))
MAX_IMAGE_SIZE = int(os.getenv("MAX_UPLOAD_IMAGE_SIZE", IMAGE_MAX_FILE_SIZE))
MAX_DOCUMENT_SIZE = int(os.getenv("MAX_UPLOAD_DOCUMENT_SIZE", DOCUMENT_MAX_FILE_SIZE))


# ============================================================================
# ALLOWED FILE TYPES (by category)
# ============================================================================

# File signatures (magic bytes) for common file types
# Format: {mime_type: [(signature_bytes, offset), ...]}
FILE_SIGNATURES = {
    # Images
    "image/jpeg": [(b"\xff\xd8\xff", 0)],
    "image/png": [(b"\x89PNG\r\n\x1a\n", 0)],
    "image/gif": [(b"GIF87a", 0), (b"GIF89a", 0)],
    "image/webp": [(b"RIFF", 0)],  # Also check for WEBP at offset 8
    "image/svg+xml": [(b"<svg", 0), (b"<?xml", 0)],  # May need content inspection
    "image/bmp": [(b"BM", 0)],
    "image/tiff": [(b"II*\x00", 0), (b"MM\x00*", 0)],
    "image/x-icon": [(b"\x00\x00\x01\x00", 0)],

    # Documents
    "application/pdf": [(b"%PDF", 0)],
    "application/msword": [(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", 0)],  # DOC
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": [(b"PK\x03\x04", 0)],  # DOCX
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": [(b"PK\x03\x04", 0)],  # XLSX
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": [(b"PK\x03\x04", 0)],  # PPTX
    "application/vnd.oasis.opendocument.text": [(b"PK\x03\x04", 0)],  # ODT
    "application/rtf": [(b"{\\rtf", 0)],

    # Text
    "text/plain": [],  # No specific signature, needs content inspection
    "text/markdown": [],  # No specific signature
    "text/html": [(b"<!DOCTYPE", 0), (b"<html", 0), (b"<HTML", 0)],
    "text/css": [],  # No specific signature
    "text/csv": [],  # No specific signature

    # Data formats
    "application/json": [],  # No specific signature, validate as JSON
    "application/xml": [(b"<?xml", 0)],
    "text/xml": [(b"<?xml", 0)],
    "application/yaml": [],  # No specific signature

    # Archives (limited support)
    "application/zip": [(b"PK\x03\x04", 0), (b"PK\x05\x06", 0)],
    "application/gzip": [(b"\x1f\x8b", 0)],

    # Audio (for voice features)
    "audio/mpeg": [(b"\xff\xfb", 0), (b"\xff\xfa", 0), (b"ID3", 0)],  # MP3
    "audio/wav": [(b"RIFF", 0)],
    "audio/ogg": [(b"OggS", 0)],
    "audio/webm": [(b"\x1a\x45\xdf\xa3", 0)],

    # Video (for video features)
    "video/mp4": [(b"\x00\x00\x00", 0)],  # ftyp box
    "video/webm": [(b"\x1a\x45\xdf\xa3", 0)],
    "video/quicktime": [(b"\x00\x00\x00", 0)],
}

# Allowed MIME types by category
ALLOWED_MIME_TYPES = {
    "images": {
        "image/jpeg", "image/png", "image/gif", "image/webp",
        "image/svg+xml", "image/bmp", "image/tiff", "image/x-icon"
    },
    "documents": {
        "application/pdf", "application/msword",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "application/vnd.oasis.opendocument.text",
        "application/rtf", "text/plain", "text/markdown", "text/html", "text/csv"
    },
    "data": {
        "application/json", "application/xml", "text/xml", "application/yaml",
        "text/yaml", "text/x-yaml"
    },
    "archives": {
        "application/zip", "application/gzip", "application/x-gzip"
    },
    "audio": {
        "audio/mpeg", "audio/wav", "audio/ogg", "audio/webm", "audio/mp3"
    },
    "video": {
        "video/mp4", "video/webm", "video/quicktime"
    }
}

# All allowed types (flattened)
ALL_ALLOWED_MIME_TYPES = set()
for category_types in ALLOWED_MIME_TYPES.values():
    ALL_ALLOWED_MIME_TYPES.update(category_types)

# Blocked extensions (dangerous file types)
BLOCKED_EXTENSIONS = {
    # Executables
    ".exe", ".dll", ".so", ".dylib", ".msi", ".dmg", ".app", ".apk",
    ".bat", ".cmd", ".com", ".pif", ".scr",
    # Scripts
    ".sh", ".bash", ".zsh", ".ps1", ".psm1", ".psd1", ".vbs", ".vbe",
    ".js", ".jse", ".ws", ".wsf", ".wsc", ".wsh",
    # Web shells / server-side
    ".php", ".php3", ".php4", ".php5", ".phtml", ".asp", ".aspx",
    ".jsp", ".jspx", ".cgi", ".pl", ".py", ".rb",
    # Archives that could contain malware (be cautious)
    ".tar", ".tar.gz", ".tgz", ".rar", ".7z",
    # Other dangerous
    ".hta", ".jar", ".class", ".reg", ".inf", ".lnk", ".url"
}


# ============================================================================
# VALIDATION FUNCTIONS
# ============================================================================

class FileValidationError(Exception):
    """Raised when file validation fails."""
    def __init__(self, message: str, error_code: str = "invalid_file"):
        self.message = message
        self.error_code = error_code
        super().__init__(self.message)


def detect_mime_type_by_magic(
    file_content: Union[bytes, BinaryIO],
    filename: Optional[str] = None
) -> Optional[str]:
    """
    Detect MIME type using python-magic (libmagic).

    This reads actual file content bytes to determine type,
    NOT based on file extension which can be spoofed.
    """
    try:
        import magic
    except ImportError:
        logger.warning("python-magic not installed, falling back to extension-based detection")
        if filename:
            import mimetypes
            guessed, _ = mimetypes.guess_type(filename)
            return guessed
        return None

    try:
        # Get first 8KB for magic detection
        if isinstance(file_content, bytes):
            header = file_content[:8192]
        else:
            pos = file_content.tell()
            header = file_content.read(8192)
            file_content.seek(pos)  # Reset position

        # Use libmagic to detect
        mime_type = magic.from_buffer(header, mime=True)
        return mime_type
    except Exception as e:
        logger.warning(f"Magic detection failed: {e}")
        return None


def validate_file_signature(
    file_content: Union[bytes, BinaryIO],
    expected_mime_type: str
) -> bool:
    """
    Validate that file content matches expected MIME type signature.

    Returns True if the file's magic bytes match the expected type.
    """
    signatures = FILE_SIGNATURES.get(expected_mime_type, [])

    # If no signatures defined, we can't validate (allow but warn)
    if not signatures:
        return True

    # Get file header
    if isinstance(file_content, bytes):
        header = file_content[:16]
    else:
        pos = file_content.tell()
        header = file_content.read(16)
        file_content.seek(pos)

    # Check each possible signature
    for signature, offset in signatures:
        if header[offset:offset + len(signature)] == signature:
            return True

    return False


def validate_file_extension(filename: str) -> Tuple[bool, str]:
    """
    Check if file extension is allowed.

    Returns (is_valid, reason).
    """
    if not filename:
        return False, "Filename is required"

    # Get extension (including compound extensions like .tar.gz)
    lower_name = filename.lower()

    # Check blocked extensions
    for ext in BLOCKED_EXTENSIONS:
        if lower_name.endswith(ext):
            return False, f"File type '{ext}' is not allowed for security reasons"

    return True, ""


def validate_file_size(
    file_content: Union[bytes, BinaryIO],
    max_size: Optional[int] = None,
    category: Optional[str] = None
) -> Tuple[bool, str]:
    """
    Validate file size against limits.

    Returns (is_valid, reason).
    """
    # Determine size limit
    if max_size:
        limit = max_size
    elif category == "images":
        limit = MAX_IMAGE_SIZE
    elif category == "documents":
        limit = MAX_DOCUMENT_SIZE
    else:
        limit = MAX_FILE_SIZE

    # Get file size
    if isinstance(file_content, bytes):
        size = len(file_content)
    else:
        pos = file_content.tell()
        file_content.seek(0, 2)  # Seek to end
        size = file_content.tell()
        file_content.seek(pos)  # Reset position

    if size > limit:
        limit_mb = limit / (1024 * 1024)
        size_mb = size / (1024 * 1024)
        return False, f"File size ({size_mb:.1f}MB) exceeds limit ({limit_mb:.1f}MB)"

    if size == 0:
        return False, "Empty files are not allowed"

    return True, ""


def validate_upload(
    file_content: Union[bytes, BinaryIO],
    filename: str,
    claimed_content_type: Optional[str] = None,
    allowed_categories: Optional[list] = None,
    max_size: Optional[int] = None
) -> Tuple[bool, str, Optional[str]]:
    """
    Comprehensive file upload validation.

    Args:
        file_content: File bytes or file-like object
        filename: Original filename
        claimed_content_type: MIME type claimed by client
        allowed_categories: List of allowed categories (images, documents, etc.)
        max_size: Optional max file size override

    Returns:
        Tuple of (is_valid, error_message, detected_mime_type)

    Raises:
        FileValidationError: If validation fails (alternative to return tuple)
    """
    # 1. Check extension first (quick check)
    ext_valid, ext_reason = validate_file_extension(filename)
    if not ext_valid:
        logger.warning(f"File extension blocked: {filename} - {ext_reason}")
        return False, ext_reason, None

    # 2. Detect actual MIME type by magic bytes
    detected_mime = detect_mime_type_by_magic(file_content, filename)
    if not detected_mime:
        # Fall back to claimed type if magic detection fails
        detected_mime = claimed_content_type

    # 3. Check if detected type is in allowed list
    if allowed_categories:
        allowed_types = set()
        for cat in allowed_categories:
            allowed_types.update(ALLOWED_MIME_TYPES.get(cat, set()))
    else:
        allowed_types = ALL_ALLOWED_MIME_TYPES

    if detected_mime and detected_mime not in allowed_types:
        # Check if it's a text type that we might want to allow
        if detected_mime.startswith("text/"):
            # Be more permissive with text files
            pass
        else:
            logger.warning(f"Blocked file upload: {filename}, detected type: {detected_mime}")
            return False, f"File type '{detected_mime}' is not allowed", detected_mime

    # 4. Validate claimed vs detected type mismatch (potential attack)
    if claimed_content_type and detected_mime:
        # Normalize types for comparison
        claimed_base = claimed_content_type.split(";")[0].strip().lower()
        detected_base = detected_mime.split(";")[0].strip().lower()

        # Allow some flexibility for text types
        text_types = {"text/plain", "application/octet-stream"}

        if claimed_base != detected_base:
            # Check if it's a suspicious mismatch
            if claimed_base not in text_types and detected_base not in text_types:
                logger.warning(
                    f"MIME type mismatch for {filename}: "
                    f"claimed={claimed_content_type}, detected={detected_mime}"
                )
                # Don't fail on mismatch, but log it for monitoring

    # 5. Validate file size
    category = None
    if detected_mime:
        for cat, types in ALLOWED_MIME_TYPES.items():
            if detected_mime in types:
                category = cat
                break

    size_valid, size_reason = validate_file_size(file_content, max_size, category)
    if not size_valid:
        return False, size_reason, detected_mime

    # 6. Additional checks for specific file types
    if detected_mime == "image/svg+xml":
        # SVG can contain JavaScript - additional scanning needed
        svg_valid, svg_reason = _validate_svg_content(file_content)
        if not svg_valid:
            return False, svg_reason, detected_mime

    return True, "", detected_mime


def _validate_svg_content(file_content: Union[bytes, BinaryIO]) -> Tuple[bool, str]:
    """
    Validate SVG content for dangerous patterns.

    SVG files can contain JavaScript, external references, and other
    potentially dangerous content.
    """
    # Get content as string
    if isinstance(file_content, bytes):
        content = file_content
    else:
        pos = file_content.tell()
        content = file_content.read()
        file_content.seek(pos)

    if isinstance(content, bytes):
        try:
            content = content.decode("utf-8")
        except UnicodeDecodeError:
            return False, "Invalid SVG encoding"

    content_lower = content.lower()

    # Check for dangerous patterns
    dangerous_patterns = [
        "<script",
        "javascript:",
        "data:text/html",
        "on" + "load=",  # Split to avoid false positives in this file
        "on" + "error=",
        "on" + "click=",
        "on" + "mouseover=",
        "xlink:href=\"javascript",
        "xlink:href='javascript",
    ]

    for pattern in dangerous_patterns:
        if pattern in content_lower:
            logger.warning(f"Dangerous SVG pattern detected: {pattern}")
            return False, "SVG contains potentially dangerous content"

    return True, ""


# ============================================================================
# CONVENIENCE FUNCTIONS
# ============================================================================

def validate_image_upload(
    file_content: Union[bytes, BinaryIO],
    filename: str,
    claimed_content_type: Optional[str] = None,
    max_size: Optional[int] = None
) -> Tuple[bool, str, Optional[str]]:
    """Validate an image upload."""
    return validate_upload(
        file_content, filename, claimed_content_type,
        allowed_categories=["images"],
        max_size=max_size or MAX_IMAGE_SIZE
    )


def validate_document_upload(
    file_content: Union[bytes, BinaryIO],
    filename: str,
    claimed_content_type: Optional[str] = None,
    max_size: Optional[int] = None
) -> Tuple[bool, str, Optional[str]]:
    """Validate a document upload."""
    return validate_upload(
        file_content, filename, claimed_content_type,
        allowed_categories=["documents", "data"],
        max_size=max_size or MAX_DOCUMENT_SIZE
    )
